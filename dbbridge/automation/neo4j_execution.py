"""Execucao real contra Neo4j.

`graph_target.py::render_graph_schema` ja gera o Cypher de schema (constraints/indices) de forma
pura, sem rede -- deliberadamente sem conexao real (ver docstring daquele modulo). Este modulo
aplica esse Cypher de verdade contra um servidor Neo4j real, carrega nos/relacionamentos reais a
partir de fixtures, e valida por contagem E conteudo (checksum) -- mesmo par de garantias do
`automation/mongodb.py::MongoSimulationExecutor`, adaptado ao modelo de grafo de propriedades.

Diferenca de isolamento importante em relacao ao MongoDB (verificada empiricamente, nao suposta):
Neo4j COMMUNITY EDITION (ao contrario do Enterprise) nao suporta multiplos bancos por instancia --
`CREATE DATABASE` levanta `Neo.ClientError.Statement.UnsupportedAdministrationCommand`. Por isso a
limpeza aqui nao pode "derrubar um banco temporario inteiro" como o MongoDB faz -- cada no criado
por uma simulacao recebe uma propriedade marcadora unica (`_dbbridge_simulation_id`), e a limpeza
usa essa marca pra remover exatamente (e so) o que essa simulacao criou, nunca dado pre-existente
do usuario. Constraints/indices criados tambem sao dropados pelo nome ao final, pra nao deixar
metadado de schema acumulando entre execucoes repetidas contra o mesmo banco default (`neo4j`).

Tipos de propriedade tambem sao mais restritos que documento (verificado empiricamente): Neo4j
aceita `datetime`/`date` nativamente, mas REJEITA `Decimal` (`ValueError: Values of type
<class 'decimal.Decimal'> are not supported`) e qualquer mapa aninhado como valor de propriedade
(`Property values can only be of primitive types or arrays thereof`) -- ambos exigem coercao
explicita, nunca uma tentativa silenciosa que falharia em runtime.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from .blueprint import UniversalBlueprint
from .graph_target import GraphSchemaRendering, _label_for, _relationship_type_for, render_graph_schema

_SIMULATION_MARKER = "_dbbridge_simulation_id"


def is_safe_neo4j_target(uri: str, *, environment: str = "development", confirm_production: bool = False) -> bool:
    lowered = uri.lower()
    prod_hint = any(token in lowered for token in ("prod", "production", "primary", "main-db"))
    if environment == "production":
        return confirm_production
    if prod_hint and not confirm_production:
        return False
    return confirm_production or "localhost" in lowered or "127.0.0.1" in lowered


def _coerce_property_value(value: Any) -> tuple[Any, list[str], list[str]]:
    """Neo4j so aceita tipo primitivo ou array de primitivos como propriedade -- Decimal e mapa
    aninhado nao tem representacao nativa (verificado empiricamente, ver docstring do modulo)."""
    warnings: list[str] = []
    losses: list[str] = []
    if isinstance(value, Decimal):
        warnings.append("Decimal convertido pra float -- Neo4j nao tem tipo de ponto fixo nativo, perda de precisao possivel")
        return float(value), warnings, losses
    if isinstance(value, bytes):
        losses.append("bytes/BLOB bloqueado: Neo4j nao tem tipo binario utilizavel como propriedade de no")
        return None, warnings, losses
    if isinstance(value, dict):
        warnings.append("valor aninhado serializado como JSON -- Neo4j so aceita primitivo/array de primitivo como propriedade")
        return json.dumps(value, sort_keys=True), warnings, losses
    if isinstance(value, (datetime, date, str, int, float, bool, list)) or value is None:
        return value, warnings, losses
    return str(value), warnings, losses


def _coerce_row(row: dict) -> tuple[dict, list[str], list[str]]:
    coerced: dict[str, Any] = {}
    warnings: list[str] = []
    losses: list[str] = []
    for key, value in row.items():
        coerced_value, field_warnings, field_losses = _coerce_property_value(value)
        coerced[key] = coerced_value
        warnings.extend(field_warnings)
        losses.extend(field_losses)
    return coerced, warnings, losses


def _canonical_property_json(properties: dict) -> str:
    return json.dumps(properties, sort_keys=True, default=str)


def _node_checksum(properties: dict) -> str:
    canonical = _canonical_property_json(properties)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _collection_content_checksum(nodes: list[dict], identity_fields: list[str]) -> str:
    """Mesmo principio do checksum SQL (`migration/validator.py::_row_checksum`) e do checksum
    MongoDB (`automation/mongodb.py::_collection_content_checksum`), adaptado ao modelo de grafo:
    ordena por identidade (nunca ordem de insercao/leitura do driver) e encadeia hash por no."""

    def sort_key(node: dict) -> str:
        return _canonical_property_json({f: node.get(f) for f in identity_fields})

    ordered = sorted(nodes, key=sort_key)
    h = hashlib.sha256()
    for node in ordered:
        h.update(_node_checksum(node).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


@dataclass
class Neo4jNodeLoadResult:
    label: str
    entity_name: str
    intended_properties: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    losses: list[str] = field(default_factory=list)


@dataclass
class Neo4jSimulationReport:
    target_uri: str
    database: str
    kept: bool
    schema: dict
    nodes_simulated: dict[str, int] = field(default_factory=dict)
    relationships_simulated: int = 0
    transform_warnings: dict[str, list[str]] = field(default_factory=dict)
    transform_losses: dict[str, list[str]] = field(default_factory=dict)
    server_validation: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "target_uri": self.target_uri,
            "database": self.database,
            "kept": self.kept,
            "schema": self.schema,
            "nodes_simulated": self.nodes_simulated,
            "relationships_simulated": self.relationships_simulated,
            "transform_warnings": self.transform_warnings,
            "transform_losses": self.transform_losses,
            "server_validation": self.server_validation,
        }


class Neo4jSimulationExecutor:
    def simulate(
        self,
        blueprint: UniversalBlueprint | dict,
        *,
        target_uri: str = "bolt://localhost:7687",
        auth: tuple[str, str] = ("neo4j", "neo4j"),
        database: str = "neo4j",
        fixtures: dict[str, list[dict]] | None = None,
        keep_simulation: bool = False,
        environment: str = "development",
        confirm_production: bool = False,
    ) -> Neo4jSimulationReport:
        if not is_safe_neo4j_target(target_uri, environment=environment, confirm_production=confirm_production):
            raise ValueError("Neo4j simulation blocked: target URI does not look local/safe.")

        try:
            import neo4j
        except ImportError as exc:
            raise RuntimeError("Neo4j simulation requires: pip install dbbridgekit[neo4j]") from exc

        bp = blueprint if isinstance(blueprint, UniversalBlueprint) else UniversalBlueprint(**blueprint)
        rendering: GraphSchemaRendering = render_graph_schema(bp)
        fixtures = fixtures or {}
        simulation_id = uuid.uuid4().hex

        identity_by_entity: dict[str, list[str]] = {}
        label_by_entity: dict[str, str] = {}
        for entity in bp.entities:
            label_by_entity[entity["name"]] = _label_for(entity["name"])
            pk_fields = [f["name"] for f in entity.get("fields", []) if f.get("primary_key")]
            if not pk_fields and entity.get("fields"):
                pk_fields = [entity["fields"][0]["name"]]
            identity_by_entity[entity["name"]] = pk_fields

        transform_warnings: dict[str, list[str]] = {}
        transform_losses: dict[str, list[str]] = {}
        intended_nodes: dict[str, list[dict]] = {}
        for entity_name, rows in fixtures.items():
            coerced_rows = []
            for row in rows:
                coerced, warnings, losses = _coerce_row(row)
                coerced[_SIMULATION_MARKER] = simulation_id
                coerced_rows.append(coerced)
                if warnings:
                    transform_warnings.setdefault(entity_name, []).extend(warnings)
                if losses:
                    transform_losses.setdefault(entity_name, []).extend(losses)
            intended_nodes[entity_name] = coerced_rows

        driver = neo4j.GraphDatabase.driver(target_uri, auth=auth)
        constraints_created: list[str] = []
        indexes_created: list[str] = []
        try:
            with driver.session(database=database) as session:
                # Linhas de comentario (anotacao de relacionamento, sem ";") sao filtradas ANTES do
                # split por ";" -- nao dependemos de elas so aparecerem no fim do texto gerado.
                schema_only = "\n".join(
                    line for line in rendering.cypher.splitlines() if not line.strip().startswith("//")
                )
                for statement in schema_only.split(";"):
                    statement = statement.strip()
                    if not statement:
                        continue
                    session.run(statement).consume()
                    name = statement.split(" IF NOT EXISTS", 1)[0].split(maxsplit=2)
                    if statement.startswith("CREATE CONSTRAINT") and len(name) >= 3:
                        constraints_created.append(name[2])
                    elif statement.startswith("CREATE INDEX") and len(name) >= 3:
                        indexes_created.append(name[2])

                nodes_simulated: dict[str, int] = {}
                for entity_name, rows in intended_nodes.items():
                    label = label_by_entity.get(entity_name, _label_for(entity_name))
                    for row in rows:
                        session.run(f"CREATE (n:`{label}` $props)", props=row).consume()
                    nodes_simulated[entity_name] = len(rows)

                relationships_created = 0
                for rel in bp.relationships:
                    if rel.get("kind") != "foreign_key":
                        continue
                    source_entity = rel["source_entity"]
                    target_entity = rel["target_entity"]
                    if source_entity not in intended_nodes or target_entity not in intended_nodes:
                        continue
                    source_label = label_by_entity.get(source_entity, _label_for(source_entity))
                    target_label = label_by_entity.get(target_entity, _label_for(target_entity))
                    rel_type = _relationship_type_for(source_entity, target_entity)
                    source_fields = rel.get("source_fields", [])
                    target_fields = rel.get("target_fields", [])
                    if len(source_fields) != 1 or len(target_fields) != 1:
                        continue
                    source_field, target_field = source_fields[0], target_fields[0]
                    for row in intended_nodes[source_entity]:
                        fk_value = row.get(source_field)
                        if fk_value is None:
                            continue
                        result = session.run(
                            f"MATCH (a:`{source_label}` {{{source_field}: $sim_id_a, {_SIMULATION_MARKER}: $sim_id}}), "
                            f"(b:`{target_label}` {{{target_field}: $fk_value, {_SIMULATION_MARKER}: $sim_id}}) "
                            f"CREATE (a)-[r:`{rel_type}`]->(b) RETURN r",
                            sim_id_a=row.get(source_field),
                            fk_value=fk_value,
                            sim_id=simulation_id,
                        )
                        relationships_created += len(list(result))

                content_checksums_match: dict[str, bool] = {}
                for entity_name, rows in intended_nodes.items():
                    if not rows:
                        continue
                    label = label_by_entity.get(entity_name, _label_for(entity_name))
                    identity_fields = identity_by_entity.get(entity_name) or list(rows[0].keys())
                    result = session.run(
                        f"MATCH (n:`{label}` {{{_SIMULATION_MARKER}: $sim_id}}) RETURN properties(n) AS props",
                        sim_id=simulation_id,
                    )
                    actual_nodes = [dict(record["props"]) for record in result]
                    expected_checksum = _collection_content_checksum(rows, identity_fields)
                    actual_checksum = _collection_content_checksum(actual_nodes, identity_fields)
                    content_checksums_match[entity_name] = expected_checksum == actual_checksum

                if not keep_simulation:
                    session.run(
                        f"MATCH (n {{{_SIMULATION_MARKER}: $sim_id}}) DETACH DELETE n", sim_id=simulation_id
                    ).consume()
                    for constraint_name in constraints_created:
                        session.run(f"DROP CONSTRAINT `{constraint_name}` IF EXISTS").consume()
                    for index_name in indexes_created:
                        session.run(f"DROP INDEX `{index_name}` IF EXISTS").consume()

            return Neo4jSimulationReport(
                target_uri=target_uri,
                database=database,
                kept=keep_simulation,
                schema=rendering.to_dict(),
                nodes_simulated=nodes_simulated,
                relationships_simulated=relationships_created,
                transform_warnings=transform_warnings,
                transform_losses=transform_losses,
                server_validation={
                    "executed": True,
                    "simulation_id": simulation_id,
                    "constraints_created": constraints_created,
                    "indexes_created": indexes_created,
                    "content_checksums_match": content_checksums_match,
                    "dropped_after": not keep_simulation,
                },
            )
        except neo4j.exceptions.GqlError as exc:
            # GqlError e a base comum real de `Neo4jError` (erros do lado do servidor, ex:
            # ConstraintError/CypherSyntaxError) E `DriverError` (erros do lado do driver/conexao,
            # ex: ServiceUnavailable/SessionExpired) -- as duas hierarquias NAO tem uma relacao de
            # heranca direta entre si (verificado via `.__mro__` real), entao capturar so
            # `Neo4jError` deixaria erro de conexao vazar sem traducao nenhuma.
            raise translate_error(exc) from exc
        finally:
            driver.close()


def translate_error(exc: Exception):
    """Traduz excecoes do driver oficial `neo4j` pra mesma hierarquia canonica usada por
    sqlite/postgres/mysql/duckdb/snowflake/mongodb -- ver `core/errors.py::translate_error`.
    Mapeamento verificado empiricamente contra uma instancia Neo4j real (nao suposto): violacao de
    constraint `IS UNIQUE` levanta `ConstraintError` com codigo
    `Neo.ClientError.Schema.ConstraintValidationFailed` (o unico tipo de constraint que
    `graph_target.py::render_graph_schema` gera hoje -- por isso mapeado direto pra
    `UniqueViolationError`, sem tentar distinguir uma categoria que o schema atual nao produz).
    Erro de sintaxe Cypher (`CypherSyntaxError`) e erro de tipo de propriedade
    (`CypherTypeError` -- ex: mapa aninhado, tambem verificado empiricamente) tem codigos e causas
    bem diferentes: o primeiro e "quem escreveu a query errou", o segundo e "o DADO em si nao serve
    pro Neo4j", por isso vao pra categorias canonicas diferentes."""
    from ..core.errors import (
        DatabaseConnectionError,
        DataError,
        ProgrammingError,
        UniqueViolationError,
        UnknownDatabaseError,
    )

    try:
        import neo4j.exceptions as neo4j_errors
    except ImportError:
        return UnknownDatabaseError(str(exc), original=exc, dialect="neo4j")

    msg = str(exc)

    if isinstance(exc, neo4j_errors.ConstraintError):
        return UniqueViolationError(msg, original=exc, dialect="neo4j")
    if isinstance(exc, neo4j_errors.CypherTypeError):
        return DataError(msg, original=exc, dialect="neo4j")
    if isinstance(exc, neo4j_errors.CypherSyntaxError):
        return ProgrammingError(msg, original=exc, dialect="neo4j")
    if isinstance(exc, (neo4j_errors.ServiceUnavailable, neo4j_errors.SessionExpired, neo4j_errors.AuthError)):
        return DatabaseConnectionError(msg, original=exc, dialect="neo4j")
    if isinstance(exc, neo4j_errors.ClientError):
        return ProgrammingError(msg, original=exc, dialect="neo4j")
    return UnknownDatabaseError(msg, original=exc, dialect="neo4j")


__all__ = ["Neo4jSimulationExecutor", "Neo4jSimulationReport", "is_safe_neo4j_target", "translate_error"]
