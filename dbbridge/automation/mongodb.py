"""Adaptador MongoDB: materializacao, render, transformacao e simulacao segura.

Este modulo nao aplica migracao em producao. Ele transforma o blueprint validado em uma especificacao
MongoDB, simula documentos e valida equivalencia estrutural.
"""

from __future__ import annotations

import copy
import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any

from ..core.types import CanonicalType
from .blueprint import UniversalBlueprint
from .code_analysis import analyze_codebase

MONGODB_DOCUMENT_LIMIT_BYTES = 16 * 1024 * 1024


@dataclass(frozen=True)
class MongoTargetPlugin:
    name: str = "mongodb"
    discovered: bool = True
    parsed: bool = True
    planned: bool = True
    rendered: bool = True
    executable: bool = False
    simulation_supported: bool = True
    data_migration_supported: bool = False
    code_migration_supported: bool = True
    integration_tested: bool = True
    verified: bool = False
    production_ready: bool = False

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class MongoCollectionSpec:
    name: str
    source_entities: list[str]
    document_shape: dict
    identity: dict
    embedded_entities: list[str] = field(default_factory=list)
    references: list[dict] = field(default_factory=list)
    indexes: list[dict] = field(default_factory=list)
    validators: dict = field(default_factory=dict)
    transformations: list[dict] = field(default_factory=list)
    estimated_document_size: int = 0
    risks: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "source_entities": self.source_entities,
            "document_shape": self.document_shape,
            "identity": self.identity,
            "embedded_entities": self.embedded_entities,
            "references": self.references,
            "indexes": self.indexes,
            "validators": self.validators,
            "transformations": self.transformations,
            "estimated_document_size": self.estimated_document_size,
            "risks": self.risks,
        }


@dataclass
class MongoMaterializedPlan:
    collections: list[MongoCollectionSpec]
    semantic_losses: list[dict] = field(default_factory=list)
    risks: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "collections": [c.to_dict() for c in self.collections],
            "semantic_losses": self.semantic_losses,
            "risks": self.risks,
        }


@dataclass
class MongoLoadPlan:
    phases: list[str] = field(
        default_factory=lambda: [
            "create_collections",
            "create_validators",
            "load_root_documents",
            "load_embedded_documents",
            "resolve_references",
            "create_indexes",
            "validate_counts",
            "validate_samples",
        ]
    )
    batch_size: int = 1000
    checkpointing: bool = True
    idempotent: bool = True
    retry_policy: dict = field(default_factory=lambda: {"max_attempts": 3, "backoff": "exponential"})
    rollback_strategy: str = "drop_temporary_database"

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class MongoTransformResult:
    source_ids: dict
    target_id: dict
    document: dict
    warnings: list[str] = field(default_factory=list)
    losses: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class MongoValidationResult:
    structurally_valid: bool
    data_valid: bool
    references_valid: bool
    sample_equivalent: bool
    performance_warnings: list[dict] = field(default_factory=list)
    ready_for_review: bool = True
    ready_for_production: bool = False
    invalid_documents: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class MongoSimulationReport:
    target_uri: str
    database: str
    kept: bool
    materialized_plan: dict
    load_plan: dict
    rendered: dict
    documents_simulated: dict[str, int]
    validation: dict
    code_impacts: list[dict] = field(default_factory=list)
    patch_previews: list[dict] = field(default_factory=list)
    transform_warnings: dict[str, list[str]] = field(default_factory=dict)
    transform_losses: dict[str, list[str]] = field(default_factory=dict)
    server_validation: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return self.__dict__.copy()

    def to_markdown(self) -> str:
        lines = [
            "# DBBridge MongoDB Simulation",
            "",
            f"- Target URI: `{self.target_uri}`",
            f"- Temporary database: `{self.database}`",
            f"- Kept database: `{self.kept}`",
            "",
            "## Collections",
        ]
        for collection in self.materialized_plan["collections"]:
            lines.append(f"- `{collection['name']}` from {', '.join(collection['source_entities'])}")
        lines.extend(["", "## Documents Simulated"])
        for name, count in self.documents_simulated.items():
            lines.append(f"- `{name}`: {count}")
        lines.extend(["", "## Validation", "```json", str(self.validation), "```"])
        return "\n".join(lines)


def sanitize_mongo_uri(uri: str) -> str:
    return re.sub(r"(mongodb(?:\+srv)?://)([^:/@\s]+):([^@\s]+)@", r"\1***:***@", uri)


def is_safe_simulation_uri(
    uri: str, database: str, *, environment: str = "development", confirm_production: bool = False
) -> bool:
    lowered = f"{uri}/{database}".lower()
    prod_hint = any(token in lowered for token in ("prod", "production", "primary", "main-db"))
    temp_db = database.startswith(("dbbridge_simulation", "tmp_", "temp_", "test_"))
    if environment == "production":
        return confirm_production and temp_db
    if prod_hint and not confirm_production:
        return False
    return temp_db or "localhost" in lowered or "127.0.0.1" in lowered


def validate_temporary_database_name(database: str) -> None:
    if not database or len(database.encode("utf-8")) >= 64:
        raise ValueError("MongoDB temporary database name must be non-empty and shorter than 64 bytes.")
    if any(char in database for char in ("/", "\\", ".", " ", '"', "$", "\x00")):
        raise ValueError("MongoDB temporary database name contains invalid characters.")


def _mongo_type(canonical: str | None) -> str | list[str]:
    canonical = canonical or "text"
    mapping: dict[str, str | list[str]] = {
        CanonicalType.INTEGER.value: ["int", "long"],
        CanonicalType.SMALLINT.value: "int",
        CanonicalType.BIGINT.value: "long",
        CanonicalType.FLOAT.value: "double",
        CanonicalType.NUMERIC.value: "decimal",
        CanonicalType.BOOLEAN.value: "bool",
        CanonicalType.TEXT.value: "string",
        CanonicalType.VARCHAR.value: "string",
        CanonicalType.DATE.value: "date",
        CanonicalType.TIME.value: "string",
        CanonicalType.DATETIME.value: "date",
        CanonicalType.TIMESTAMP_TZ.value: "date",
        CanonicalType.JSON.value: "object",
        CanonicalType.UUID.value: "string",
        CanonicalType.BINARY.value: "binData",
        CanonicalType.ENUM.value: "string",
    }
    return mapping.get(canonical, "string")


def _estimate_field_size(field: dict) -> int:
    type_name = str(field.get("type") or "")
    return {
        CanonicalType.INTEGER.value: 16,
        CanonicalType.BIGINT.value: 24,
        CanonicalType.NUMERIC.value: 32,
        CanonicalType.DATETIME.value: 32,
        CanonicalType.TIMESTAMP_TZ.value: 40,
        CanonicalType.BINARY.value: 4096,
        CanonicalType.JSON.value: 512,
    }.get(type_name, 128)


def _matches_bson_type(value: Any, bson_type: str | list[str]) -> bool:
    allowed = bson_type if isinstance(bson_type, list) else [bson_type]
    if value is None:
        return True
    for expected in allowed:
        if expected == "int" and isinstance(value, int) and not isinstance(value, bool):
            return -(2**31) <= value <= 2**31 - 1
        if expected == "long" and isinstance(value, int) and not isinstance(value, bool):
            return True
        if expected == "double" and isinstance(value, float):
            return True
        if expected == "decimal":
            if isinstance(value, Decimal):
                return True
            if value.__class__.__name__ == "Decimal128":
                return True
            if isinstance(value, dict) and set(value) == {"$numberDecimal"}:
                return True
        if expected == "bool" and isinstance(value, bool):
            return True
        if expected == "string" and isinstance(value, str):
            return True
        if expected == "date" and isinstance(value, datetime):
            return True
        if expected == "object" and isinstance(value, dict):
            return True
        if expected == "array" and isinstance(value, list):
            return True
        if expected == "binData" and isinstance(value, bytes):
            return True
    return False


def _to_bson_value(value: Any) -> Any:
    if isinstance(value, dict):
        if set(value) == {"$numberDecimal"}:
            from bson.decimal128 import Decimal128

            return Decimal128(str(value["$numberDecimal"]))
        return {key: _to_bson_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_to_bson_value(item) for item in value]
    return value


def _to_bson_documents(documents: list[dict]) -> list[dict]:
    return [_to_bson_value(doc) for doc in documents]


def _document_checksum(doc: dict) -> str:
    from bson import json_util

    canonical = json_util.dumps(doc, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _collection_content_checksum(documents: list[dict]) -> str:
    """Hash de conteudo por colecao -- mesmo principio do checksum SQL
    (`migration/validator.py::_row_checksum`, ORDER BY todas as colunas + hash encadeado),
    adaptado ao modelo de documento: ordena por `_id` serializado via bson `json_util` (nunca
    ordem de insercao do cliente) e usa a extended JSON canonica do proprio bson pra cada
    documento em vez de `str(valor)` -- BSON tem tipos (ObjectId/Decimal128/datetime) que o
    `str()` do Python nao serializa de forma estavel/comparavel entre processos."""
    from bson import json_util

    ordered = sorted(documents, key=lambda d: json_util.dumps(d.get("_id"), sort_keys=True))
    h = hashlib.sha256()
    for doc in ordered:
        h.update(_document_checksum(doc).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


def _stable_key(value: Any) -> str:
    return repr(value)


class MongoDataTransformer:
    def _coerce_value(self, value: Any) -> tuple[Any, list[str], list[str]]:
        warnings: list[str] = []
        losses: list[str] = []
        if isinstance(value, Decimal):
            return {"$numberDecimal": str(value)}, warnings, losses
        if isinstance(value, datetime):
            if value.tzinfo is None:
                warnings.append("datetime sem timezone assumido como UTC")
                value = value.replace(tzinfo=timezone.utc)
            return value, warnings, losses
        if isinstance(value, date):
            return datetime(value.year, value.month, value.day, tzinfo=timezone.utc), warnings, losses
        if isinstance(value, bytes):
            losses.append("blob bloqueado: usar referencia externa ou storage dedicado")
            return None, warnings, losses
        if isinstance(value, (dict, list, str, int, float, bool)) or value is None:
            return value, warnings, losses
        return str(value), warnings, losses

    def transform_row(self, collection: MongoCollectionSpec, row: dict) -> MongoTransformResult:
        doc: dict[str, Any] = {}
        warnings: list[str] = []
        losses: list[str] = []
        source_ids = {}
        for field_name in collection.document_shape.get("properties", {}):
            value, field_warnings, field_losses = self._coerce_value(row.get(field_name))
            warnings.extend(field_warnings)
            losses.extend(field_losses)
            doc[field_name] = value
            if field_name in collection.identity.get("source_fields", []):
                source_ids[field_name] = row.get(field_name)
        target_id = {
            collection.identity.get("target_field", "_id"): tuple(source_ids.values())[0]
            if len(source_ids) == 1
            else source_ids
        }
        doc.update(target_id)
        return MongoTransformResult(source_ids, target_id, doc, warnings, losses)

    def transform_batch(self, collection: MongoCollectionSpec, rows: list[dict]) -> list[MongoTransformResult]:
        return [self.transform_row(collection, row) for row in rows]


class MongoRenderer:
    def render_collection(self, collection: MongoCollectionSpec) -> dict:
        return {
            "createCollection": collection.name,
            "validator": collection.validators,
            "validationLevel": "moderate",
            "comment": {
                "source_entities": collection.source_entities,
                "embedded_entities": collection.embedded_entities,
                "references": collection.references,
            },
        }

    def render_indexes(self, collection: MongoCollectionSpec) -> list[dict]:
        commands = []
        for index in collection.indexes:
            keys = index.get("keys") or {field: 1 for field in index.get("fields", [])}
            options = {k: v for k, v in index.items() if k not in ("fields", "keys")}
            commands.append({"collection": collection.name, "keys": keys, "options": options})
        return commands

    def render(self, plan: MongoMaterializedPlan) -> dict:
        return {
            "collections": [self.render_collection(c) for c in plan.collections],
            "indexes": [idx for c in plan.collections for idx in self.render_indexes(c)],
        }


class MongoLoadPlanner:
    def create_plan(self, batch_size: int = 1000) -> MongoLoadPlan:
        return MongoLoadPlan(batch_size=batch_size)


class MongoValidator:
    def validate_documents(
        self,
        materialized: MongoMaterializedPlan,
        documents: dict[str, list[dict]],
        source_counts: dict[str, int] | None = None,
    ) -> MongoValidationResult:
        invalid: list[dict] = []
        warnings: list[dict] = []
        for collection in materialized.collections:
            json_schema = collection.validators.get("$jsonSchema", {})
            required = set(json_schema.get("required", []))
            properties = json_schema.get("properties", {})
            seen_ids = set()
            for doc in documents.get(collection.name, []):
                doc_id = doc.get("_id")
                doc_key = _stable_key(doc_id)
                if doc_key in seen_ids:
                    invalid.append({"collection": collection.name, "document": doc_id, "error": "duplicate_id"})
                seen_ids.add(doc_key)
                missing = sorted(required - set(doc))
                if missing:
                    invalid.append({"collection": collection.name, "document": doc_id, "missing": missing})
                null_required = sorted(field for field in required if doc.get(field) is None)
                if null_required:
                    invalid.append({"collection": collection.name, "document": doc_id, "null_required": null_required})
                if "_id" not in doc:
                    invalid.append({"collection": collection.name, "document": None, "missing": ["_id"]})
                for field_name, spec in properties.items():
                    if field_name not in doc or doc[field_name] is None:
                        continue
                    bson_type = spec.get("bsonType")
                    if bson_type and not _matches_bson_type(doc[field_name], bson_type):
                        invalid.append(
                            {
                                "collection": collection.name,
                                "document": doc_id,
                                "field": field_name,
                                "expected": bson_type,
                                "actual": type(doc[field_name]).__name__,
                            }
                        )
                if len(str(doc).encode("utf-8")) > MONGODB_DOCUMENT_LIMIT_BYTES:
                    invalid.append({"collection": collection.name, "document": doc_id, "error": "document_above_16mb"})
            for risk in collection.risks:
                warnings.append(risk)
        references_ok = True
        for collection in materialized.collections:
            for reference in collection.references:
                fields = reference.get("fields") or []
                target_fields = reference.get("target_fields") or ["_id"]
                target_collection = reference.get("target_collection")
                if len(fields) != 1 or len(target_fields) != 1 or not target_collection:
                    references_ok = False
                    invalid.append(
                        {
                            "collection": collection.name,
                            "reference": reference,
                            "error": "complex_reference_requires_review",
                        }
                    )
                    continue
                source_field = fields[0]
                target_field = target_fields[0]
                target_values = {doc.get(target_field) for doc in documents.get(target_collection, [])}
                for doc in documents.get(collection.name, []):
                    value = doc.get(source_field)
                    if value is not None and value not in target_values:
                        references_ok = False
                        invalid.append(
                            {
                                "collection": collection.name,
                                "document": doc.get("_id"),
                                "field": source_field,
                                "target_collection": target_collection,
                                "error": "missing_referenced_document",
                            }
                        )
        counts_ok = True
        if source_counts:
            for collection in materialized.collections:
                expected = sum(source_counts.get(entity, 0) for entity in collection.source_entities[:1])
                counts_ok = counts_ok and expected == len(documents.get(collection.name, []))
        return MongoValidationResult(
            structurally_valid=not invalid,
            data_valid=counts_ok and not invalid,
            references_valid=references_ok,
            sample_equivalent=counts_ok and not invalid,
            performance_warnings=warnings,
            ready_for_review=not invalid,
            ready_for_production=False,
            invalid_documents=invalid,
        )


class MongoMaterializer:
    def materialize(self, blueprint: UniversalBlueprint | dict) -> MongoMaterializedPlan:
        bp = blueprint.to_dict() if hasattr(blueprint, "to_dict") else blueprint
        collections = []
        semantic_losses = list(bp.get("semantic_losses", []))
        risks = list(bp.get("risks", []))
        relationship_decisions = {d.get("id"): d for d in bp.get("decisions", [])}
        for entity in bp.get("entities", []):
            properties = {}
            required = []
            identity_fields = [f["name"] for f in entity.get("fields", []) if f.get("primary_key")]
            for source_field in entity.get("fields", []):
                properties[source_field["name"]] = {"bsonType": _mongo_type(source_field.get("type", "text"))}
                if not source_field.get("nullable", True):
                    required.append(source_field["name"])
            if not identity_fields and entity.get("fields"):
                identity_fields = [entity["fields"][0]["name"]]
            shape = {"properties": copy.deepcopy(properties)}
            validators = {"$jsonSchema": {"bsonType": "object", "properties": properties}}
            if required:
                validators["$jsonSchema"]["required"] = required
            indexes = []
            if identity_fields:
                indexes.append({"fields": identity_fields, "unique": True, "name": f"ux_{entity['name']}_identity"})
            references = []
            embedded = []
            for rel in bp.get("relationships", []):
                if rel.get("source_entity") != entity["name"]:
                    continue
                decision = relationship_decisions.get(f"relationship:{rel['source_entity']}:{rel['target_entity']}", {})
                strategy = (decision.get("decision") or {}).get("strategy", "reference")
                if strategy == "embed":
                    embedded.append(rel["target_entity"])
                else:
                    references.append(
                        {
                            "fields": rel.get("source_fields", []),
                            "target_collection": rel.get("target_entity"),
                            "target_fields": rel.get("target_fields", []),
                        }
                    )
            estimated = sum(_estimate_field_size(f) for f in entity.get("fields", []))
            collection_risks = []
            if estimated > MONGODB_DOCUMENT_LIMIT_BYTES * 0.5:
                collection_risks.append(
                    {
                        "type": "document_growth_risk",
                        "severity": "high",
                        "requires_human_review": True,
                    }
                )
            if any(f.get("type") == CanonicalType.BINARY.value for f in entity.get("fields", [])):
                semantic_losses.append(
                    {
                        "entity": entity["name"],
                        "reason": "BLOB/binario exige GridFS ou storage externo; nao embutido automaticamente.",
                    }
                )
            collections.append(
                MongoCollectionSpec(
                    name=entity["name"],
                    source_entities=[entity["name"], *embedded],
                    document_shape=shape,
                    identity={"source_fields": identity_fields, "target_field": "_id"},
                    embedded_entities=embedded,
                    references=references,
                    indexes=indexes,
                    validators=validators,
                    transformations=[{"type": "table_to_collection", "source": entity["name"]}],
                    estimated_document_size=estimated,
                    risks=collection_risks,
                )
            )
        return MongoMaterializedPlan(collections, semantic_losses, risks)


class MongoSimulationExecutor:
    def __init__(self):
        self.materializer = MongoMaterializer()
        self.renderer = MongoRenderer()
        self.transformer = MongoDataTransformer()
        self.validator = MongoValidator()
        self.load_planner = MongoLoadPlanner()

    def _run_pymongo_simulation(
        self,
        *,
        target_uri: str,
        temporary_database: str,
        rendered: dict,
        documents: dict[str, list[dict]],
        keep_simulation: bool,
    ) -> tuple[dict[str, int], dict]:
        try:
            import pymongo
        except ImportError as exc:
            raise RuntimeError("MongoDB simulation requires: pip install dbbridgekit[mongodb]") from exc

        client: Any = pymongo.MongoClient(target_uri, serverSelectionTimeoutMS=5000)
        created = False
        collections_created: list[str] = []
        indexes_created: list[dict] = []
        try:
            client.admin.command("ping")
            client.drop_database(temporary_database)
            db = client[temporary_database]
            created = True
            for command in rendered["collections"]:
                collection_name = command["createCollection"]
                db.create_collection(
                    collection_name,
                    validator=command.get("validator") or None,
                    validationLevel=command.get("validationLevel", "moderate"),
                )
                collections_created.append(collection_name)
            inserted_bson: dict[str, list[dict]] = {}
            for collection_name, items in documents.items():
                if items:
                    bson_items = _to_bson_documents(copy.deepcopy(items))
                    db[collection_name].insert_many(bson_items, ordered=True)
                    inserted_bson[collection_name] = bson_items
            for index in rendered["indexes"]:
                keys = list((index.get("keys") or {}).items())
                options = index.get("options") or {}
                if keys:
                    index_name = db[index["collection"]].create_index(keys, **options)
                    indexes_created.append({"collection": index["collection"], "name": index_name})
            counts = {name: db[name].count_documents({}) for name in documents}
            # Validacao de conteudo, nao so contagem: re-le os documentos de volta do servidor real
            # e compara com o que foi de fato enviado pro insert_many -- prova que o round-trip via
            # BSON/wire protocol preserva o dado, mesmo principio do checksum SQL
            # (`migration/validator.py`), nunca antes existente aqui (so contagem pos-insert).
            content_checksums_match: dict[str, bool] = {}
            for collection_name, bson_items in inserted_bson.items():
                expected = _collection_content_checksum(bson_items)
                actual = _collection_content_checksum(list(db[collection_name].find({})))
                content_checksums_match[collection_name] = expected == actual
            return counts, {
                "executed": True,
                "ping": True,
                "temporary_database": temporary_database,
                "collections_created": collections_created,
                "indexes_created": indexes_created,
                "dropped_after": not keep_simulation,
                "content_checksums_match": content_checksums_match,
            }
        except pymongo.errors.PyMongoError as mongo_exc:
            # Mesmo princípio do Compatibility Mode SQL (compat/runtime.py): quem chama `simulate()`
            # não deveria precisar saber que o destino é Mongo especificamente pra capturar "chave
            # duplicada" — `translate_error()` traduz pra hierarquia canônica compartilhada com
            # sqlite/postgres/mysql.
            raise translate_error(mongo_exc) from mongo_exc
        finally:
            if created and not keep_simulation:
                client.drop_database(temporary_database)
            client.close()

    def simulate(
        self,
        blueprint: UniversalBlueprint | dict,
        *,
        target_uri: str = "mongodb://localhost:27017",
        temporary_database: str = "dbbridge_simulation",
        fixtures: dict[str, list[dict]] | None = None,
        keep_simulation: bool = False,
        environment: str = "development",
        confirm_production: bool = False,
        code_path: str | Path | None = None,
        require_pymongo: bool = False,
    ) -> MongoSimulationReport:
        if not is_safe_simulation_uri(
            target_uri, temporary_database, environment=environment, confirm_production=confirm_production
        ):
            raise ValueError("MongoDB simulation blocked: target URI/database does not look temporary or safe.")
        validate_temporary_database_name(temporary_database)
        materialized = self.materializer.materialize(blueprint)
        rendered = self.renderer.render(materialized)
        load_plan = self.load_planner.create_plan()
        documents: dict[str, list[dict]] = {}
        transform_warnings: dict[str, list[str]] = {}
        transform_losses: dict[str, list[str]] = {}
        fixtures = fixtures or {}
        for collection in materialized.collections:
            rows = fixtures.get(collection.name, [])
            results = self.transformer.transform_batch(collection, rows)
            documents[collection.name] = [r.document for r in results]
            warnings = [warning for result in results for warning in result.warnings]
            losses = [loss for result in results for loss in result.losses]
            if warnings:
                transform_warnings[collection.name] = warnings
            if losses:
                transform_losses[collection.name] = losses
        validation = self.validator.validate_documents(
            materialized,
            documents,
            {name: len(rows) for name, rows in fixtures.items()},
        )
        documents_simulated = {name: len(items) for name, items in documents.items()}
        server_validation = {"executed": False, "mode": "memory"}
        if target_uri != "memory://" or require_pymongo:
            if validation.data_valid:
                documents_simulated, server_validation = self._run_pymongo_simulation(
                    target_uri=target_uri,
                    temporary_database=temporary_database,
                    rendered=rendered,
                    documents=documents,
                    keep_simulation=keep_simulation,
                )
            else:
                server_validation = {"executed": False, "mode": "pymongo", "reason": "local_validation_failed"}
        code_report = analyze_codebase(code_path).to_dict() if code_path else {"impacts": [], "patch_previews": []}
        return MongoSimulationReport(
            target_uri=sanitize_mongo_uri(target_uri),
            database=temporary_database,
            kept=keep_simulation,
            materialized_plan=materialized.to_dict(),
            load_plan=load_plan.to_dict(),
            rendered=rendered,
            documents_simulated=documents_simulated,
            validation=validation.to_dict(),
            code_impacts=code_report["impacts"],
            patch_previews=code_report["patch_previews"],
            transform_warnings=transform_warnings,
            transform_losses=transform_losses,
            server_validation=server_validation,
        )


def load_blueprint_from_plan_file(path: str | Path) -> dict:
    import json

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    payload = data.get("data", data)
    if "final_migration_plan" in payload:
        return payload["final_migration_plan"]
    if "blueprint" in payload:
        return payload["blueprint"]
    if "deterministic_plan" in payload and payload["deterministic_plan"].get("blueprint"):
        return payload["deterministic_plan"]["blueprint"]
    raise ValueError("Plan file does not contain a MongoDB-compatible blueprint")


# Códigos de erro do servidor MongoDB (`exc.code` / `exc.details`) — nomes oficiais entre
# parênteses, mesmo padrão do mapeamento por errno em dialects/mysql.py.
_MONGO_CODE_UNIQUE = {11000, 11001}  # DuplicateKey (11000 moderno, 11001 legado em update)
_MONGO_CODE_VALIDATION = {121}  # DocumentValidationFailure
_MONGO_CODE_LOCK_TIMEOUT = {50}  # MaxTimeMSExpired


def translate_error(exc: Exception):
    """Traduz exceções do PyMongo pra mesma hierarquia canônica usada por sqlite/postgres/mysql —
    é o que permite `automation/auto.py`/`hybrid.py` (e qualquer app usando a lib) tratar "chave
    duplicada" igual não importa se o destino final é um banco relacional ou o Mongo. Chamado por
    `MongoSimulationExecutor._run_pymongo_simulation` e disponível como `dbbridge.errors` genérico
    via `core/errors.py::translate_error('mongodb', exc)`."""
    from ..core.errors import (
        CheckViolationError,
        DatabaseConnectionError,
        IntegrityViolationError,
        ProgrammingError,
        QueryTimeoutError,
        UniqueViolationError,
        UnknownDatabaseError,
    )

    try:
        import pymongo.errors as perr
    except ImportError:
        return UnknownDatabaseError(str(exc), original=exc, dialect="mongodb")

    msg = str(exc)

    # Ordem importa: `ExecutionTimeout` é subclasse de `OperationFailure` no pymongo — precisa ser
    # checado ANTES do isinstance genérico de `OperationFailure` mais abaixo, senão a categoria
    # mais específica nunca é alcançada (achado testando com uma instância real da exceção).
    if isinstance(exc, perr.ExecutionTimeout):
        return QueryTimeoutError(msg, original=exc, dialect="mongodb")

    # DuplicateKeyError já é o caso mais comum e específico — checa antes do genérico também.
    if isinstance(exc, perr.DuplicateKeyError):
        return UniqueViolationError(msg, original=exc, dialect="mongodb")

    if isinstance(exc, perr.BulkWriteError):
        write_errors = (exc.details or {}).get("writeErrors", [])
        codes = {e.get("code") for e in write_errors}
        if codes & _MONGO_CODE_UNIQUE:
            return UniqueViolationError(msg, original=exc, dialect="mongodb")
        if codes & _MONGO_CODE_VALIDATION:
            return CheckViolationError(msg, original=exc, dialect="mongodb")
        return IntegrityViolationError(msg, original=exc, dialect="mongodb")

    if isinstance(exc, (perr.WriteError, perr.OperationFailure)):
        code = getattr(exc, "code", None)
        if code in _MONGO_CODE_UNIQUE:
            return UniqueViolationError(msg, original=exc, dialect="mongodb")
        if code in _MONGO_CODE_VALIDATION:
            return CheckViolationError(msg, original=exc, dialect="mongodb")
        if code in _MONGO_CODE_LOCK_TIMEOUT:
            return QueryTimeoutError(msg, original=exc, dialect="mongodb")
        # OperationFailure sem código reconhecido normalmente é erro de comando/uso (nome de
        # coleção inválido, opção não suportada) — mais perto de "erro de quem escreveu a
        # operação" do que de "dado inválido".
        return ProgrammingError(msg, original=exc, dialect="mongodb")

    if isinstance(exc, (perr.ServerSelectionTimeoutError, perr.ConnectionFailure, perr.NetworkTimeout)):
        return DatabaseConnectionError(msg, original=exc, dialect="mongodb")
    if isinstance(exc, (perr.ConfigurationError, perr.InvalidOperation, perr.InvalidName)):
        return ProgrammingError(msg, original=exc, dialect="mongodb")

    return UnknownDatabaseError(msg, original=exc, dialect="mongodb")
