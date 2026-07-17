"""Execucao real contra OpenSearch.

OpenSearch (não Elasticsearch) foi escolhido como o alvo real desta extensão porque é o fork
genuinamente open source (Apache 2.0) — a licença atual do Elasticsearch (desde a 7.11, Elastic
License/SSPL) não é OSI-approved open source, e o pedido que motivou esta rodada foi
explicitamente "todas open source disponíveis". `search_target.py::render_search_index_mappings`
já documenta os dois como "mesmo formato de mapping", então o mapping gerado é compatível com
ambos — só a camada de EXECUÇÃO real (este módulo) foi escrita e testada contra OpenSearch.

`render_search_index_mappings` já gera o mapping (schema puro, sem rede, já existente e intocado
aqui). Este módulo aplica esse mapping de verdade contra um servidor OpenSearch real: cria os
índices reais, indexa documentos reais, e valida por contagem E conteúdo (checksum) — mesmo par de
garantias do MongoDB/Neo4j (`automation/mongodb.py`, `automation/neo4j_execution.py`).

Isolamento é mais simples que o do Neo4j: OpenSearch já é nativamente multi-índice (cada entidade
já virava seu próprio índice em `render_search_index_mappings`, antes desta sessão) — a limpeza é
só apagar os índices que a própria execução criou (prefixados com `dbbridge_sim_`), sem precisar de
propriedade marcadora como no Neo4j (Community Edition, sem múltiplos bancos por instância).

Tipos de valor são mais permissivos que grafo/documento — JSON nativo aceita `Decimal`/`datetime`/
dict aninhado sem erro nenhum (verificado empiricamente contra uma instância real). Mas `Decimal`
é sempre convertido em `float` pelo serializador JSON por baixo dos panos de qualquer forma (perda
de precisão real, só que SILENCIOSA se não tratada explicitamente) — por isso a coerção explícita
com aviso aqui, mesma transparência do Neo4j, mesmo já sendo tecnicamente aceito sem coação.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .blueprint import UniversalBlueprint
from .search_target import SearchIndexRendering, render_search_index_mappings

_INDEX_PREFIX = "dbbridge_sim_"


def is_safe_opensearch_target(
    hosts: list[dict], *, environment: str = "development", confirm_production: bool = False
) -> bool:
    lowered = json.dumps(hosts).lower()
    prod_hint = any(token in lowered for token in ("prod", "production", "primary", "main-db"))
    if environment == "production":
        return confirm_production
    if prod_hint and not confirm_production:
        return False
    return confirm_production or "localhost" in lowered or "127.0.0.1" in lowered


def _coerce_value(value: Any) -> tuple[Any, list[str], list[str]]:
    """OpenSearch aceita Decimal/datetime/dict aninhado nativamente via JSON (verificado
    empiricamente), mas Decimal vira `float` de qualquer forma no serializador -- coercao
    explicita aqui so pra documentar a perda de precisao, nunca deixar acontecer calada."""
    warnings: list[str] = []
    losses: list[str] = []
    if isinstance(value, Decimal):
        warnings.append("Decimal convertido pra float -- JSON nao tem tipo de ponto fixo nativo, perda de precisao possivel")
        return float(value), warnings, losses
    if isinstance(value, bytes):
        losses.append("bytes/BLOB bloqueado: precisaria de codificacao base64 explicita (tipo 'binary' do OpenSearch), nao suportado ainda")
        return None, warnings, losses
    if isinstance(value, (datetime, date, str, int, float, bool, dict, list)) or value is None:
        return value, warnings, losses
    return str(value), warnings, losses


def _coerce_row(row: dict) -> tuple[dict, list[str], list[str]]:
    coerced: dict[str, Any] = {}
    warnings: list[str] = []
    losses: list[str] = []
    for key, value in row.items():
        coerced_value, field_warnings, field_losses = _coerce_value(value)
        coerced[key] = coerced_value
        warnings.extend(field_warnings)
        losses.extend(field_losses)
    return coerced, warnings, losses


def _canonical_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, default=str)


def _document_checksum(doc: dict) -> str:
    return hashlib.sha256(_canonical_json(doc).encode("utf-8")).hexdigest()


def _index_content_checksum(documents: list[dict], identity_fields: list[str]) -> str:
    """Mesmo principio do checksum SQL (`migration/validator.py::_row_checksum`) e dos checksums
    MongoDB/Neo4j (`automation/mongodb.py`/`automation/neo4j_execution.py`): ordena por
    identidade (nunca ordem de indexacao/leitura do cliente) e encadeia hash por documento."""

    def sort_key(doc: dict) -> str:
        return _canonical_json({f: doc.get(f) for f in identity_fields})

    ordered = sorted(documents, key=sort_key)
    h = hashlib.sha256()
    for doc in ordered:
        h.update(_document_checksum(doc).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


@dataclass
class OpenSearchSimulationReport:
    hosts: list[dict]
    kept: bool
    mappings: dict
    documents_simulated: dict[str, int] = field(default_factory=dict)
    transform_warnings: dict[str, list[str]] = field(default_factory=dict)
    transform_losses: dict[str, list[str]] = field(default_factory=dict)
    server_validation: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "hosts": self.hosts,
            "kept": self.kept,
            "mappings": self.mappings,
            "documents_simulated": self.documents_simulated,
            "transform_warnings": self.transform_warnings,
            "transform_losses": self.transform_losses,
            "server_validation": self.server_validation,
        }


class OpenSearchSimulationExecutor:
    def simulate(
        self,
        blueprint: UniversalBlueprint | dict,
        *,
        hosts: list[dict] | None = None,
        http_auth: tuple[str, str] = ("admin", "admin"),
        use_ssl: bool = True,
        verify_certs: bool = False,
        fixtures: dict[str, list[dict]] | None = None,
        keep_simulation: bool = False,
        environment: str = "development",
        confirm_production: bool = False,
    ) -> OpenSearchSimulationReport:
        hosts = hosts or [{"host": "localhost", "port": 9200}]
        if not is_safe_opensearch_target(hosts, environment=environment, confirm_production=confirm_production):
            raise ValueError("OpenSearch simulation blocked: target host does not look local/safe.")

        try:
            import opensearchpy
        except ImportError as exc:
            raise RuntimeError("OpenSearch simulation requires: pip install dbbridgekit[opensearch]") from exc

        bp = blueprint if isinstance(blueprint, UniversalBlueprint) else UniversalBlueprint(**blueprint)
        rendering: SearchIndexRendering = render_search_index_mappings(bp)
        fixtures = fixtures or {}

        identity_by_entity: dict[str, list[str]] = {}
        for entity in bp.entities:
            pk_fields = [f["name"] for f in entity.get("fields", []) if f.get("primary_key")]
            if not pk_fields and entity.get("fields"):
                pk_fields = [entity["fields"][0]["name"]]
            identity_by_entity[entity["name"]] = pk_fields

        transform_warnings: dict[str, list[str]] = {}
        transform_losses: dict[str, list[str]] = {}
        intended_docs: dict[str, list[dict]] = {}
        for entity_name, rows in fixtures.items():
            coerced_rows = []
            for row in rows:
                coerced, warnings, losses = _coerce_row(row)
                coerced_rows.append(coerced)
                if warnings:
                    transform_warnings.setdefault(entity_name, []).extend(warnings)
                if losses:
                    transform_losses.setdefault(entity_name, []).extend(losses)
            intended_docs[entity_name] = coerced_rows

        client = opensearchpy.OpenSearch(
            hosts=hosts, http_auth=http_auth, use_ssl=use_ssl, verify_certs=verify_certs, ssl_show_warn=False
        )
        indices_created: list[str] = []
        try:
            client.info()

            for entity_name, mapping in rendering.mappings.items():
                index_name = f"{_INDEX_PREFIX}{entity_name}"
                if client.indices.exists(index=index_name):
                    client.indices.delete(index=index_name)
                client.indices.create(index=index_name, body=mapping)
                indices_created.append(index_name)

            documents_simulated: dict[str, int] = {}
            for entity_name, rows in intended_docs.items():
                index_name = f"{_INDEX_PREFIX}{entity_name}"
                identity_fields = identity_by_entity.get(entity_name) or []
                for row in rows:
                    doc_id = (
                        "|".join(str(row.get(f)) for f in identity_fields) if identity_fields else None
                    )
                    client.index(index=index_name, id=doc_id, body=row, op_type="create" if doc_id else "index")
                if rows:
                    client.indices.refresh(index=index_name)
                documents_simulated[entity_name] = len(rows)

            content_checksums_match: dict[str, bool] = {}
            for entity_name, rows in intended_docs.items():
                if not rows:
                    continue
                index_name = f"{_INDEX_PREFIX}{entity_name}"
                identity_fields = identity_by_entity.get(entity_name) or list(rows[0].keys())
                result = client.search(index=index_name, body={"query": {"match_all": {}}, "size": 10000})
                actual_docs = [hit["_source"] for hit in result["hits"]["hits"]]
                expected_checksum = _index_content_checksum(rows, identity_fields)
                actual_checksum = _index_content_checksum(actual_docs, identity_fields)
                content_checksums_match[entity_name] = expected_checksum == actual_checksum

            if not keep_simulation:
                for index_name in indices_created:
                    client.indices.delete(index=index_name, ignore=[404])

            return OpenSearchSimulationReport(
                hosts=hosts,
                kept=keep_simulation,
                mappings=rendering.to_dict(),
                documents_simulated=documents_simulated,
                transform_warnings=transform_warnings,
                transform_losses=transform_losses,
                server_validation={
                    "executed": True,
                    "indices_created": indices_created,
                    "content_checksums_match": content_checksums_match,
                    "dropped_after": not keep_simulation,
                },
            )
        except opensearchpy.exceptions.OpenSearchException as exc:
            raise translate_error(exc) from exc
        finally:
            client.close()


def translate_error(exc: Exception):
    """Traduz excecoes do driver oficial `opensearch-py` pra mesma hierarquia canonica usada por
    sqlite/postgres/mysql/duckdb/snowflake/mongodb/neo4j -- ver `core/errors.py::translate_error`.
    Mapeamento verificado empiricamente contra uma instancia OpenSearch real: indexar com `_id`
    repetido e `op_type=create` levanta `ConflictError` (409, `version_conflict_engine_exception`)
    -- unico jeito de OpenSearch aplicar algo parecido com unicidade (indices de busca nao tem
    UNIQUE constraint nativo, so unicidade de `_id`); erro de tipo de campo levanta `RequestError`
    (400) com `.error == "mapper_parsing_exception"`; erro de sintaxe de query DSL tambem e
    `RequestError` mas com `.error == "parsing_exception"` -- os dois soh se distinguem pelo campo
    `.error` do proprio cliente, nunca pela classe Python (a mesma classe cobre os dois casos)."""
    from ..core.errors import (
        DatabaseConnectionError,
        DataError,
        ProgrammingError,
        UniqueViolationError,
        UnknownDatabaseError,
    )

    try:
        import opensearchpy.exceptions as os_errors
    except ImportError:
        return UnknownDatabaseError(str(exc), original=exc, dialect="opensearch")

    msg = str(exc)
    error_type = getattr(exc, "error", None)

    if isinstance(exc, os_errors.ConflictError):
        return UniqueViolationError(msg, original=exc, dialect="opensearch")
    if isinstance(exc, os_errors.RequestError):
        if error_type == "mapper_parsing_exception":
            return DataError(msg, original=exc, dialect="opensearch")
        return ProgrammingError(msg, original=exc, dialect="opensearch")
    if isinstance(exc, os_errors.NotFoundError):
        return ProgrammingError(msg, original=exc, dialect="opensearch")
    if isinstance(exc, os_errors.ConnectionError):
        return DatabaseConnectionError(msg, original=exc, dialect="opensearch")
    return UnknownDatabaseError(msg, original=exc, dialect="opensearch")


__all__ = [
    "OpenSearchSimulationExecutor",
    "OpenSearchSimulationReport",
    "is_safe_opensearch_target",
    "translate_error",
]
