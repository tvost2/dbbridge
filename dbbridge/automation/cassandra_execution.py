"""Execucao real contra Cassandra (protocolo CQL, compativel com ScyllaDB -- nao validado
separadamente contra um servidor ScyllaDB real nesta sessao).

`wide_column_target.py::render_wide_column_schema` ja gera o CQL de schema (partition/clustering
key, schema puro, sem rede, ja existente e intocado). Este modulo aplica esse CQL de verdade
contra um servidor Cassandra real: cria um keyspace isolado por execucao, cria as tabelas reais,
insere linhas reais, e valida por contagem E conteudo (checksum) -- mesmo par de garantias do
MongoDB/Neo4j/OpenSearch.

Isolamento e o mais simples dos 4 ate agora: Cassandra tem KEYSPACE como unidade nativa de
isolamento (ao contrario do Neo4j Community, que nao tem bancos multiplos) -- a limpeza e so
`DROP KEYSPACE` do keyspace criado pra essa execucao.

Cassandra e o alvo mais permissivo/preciso em tipo de valor dos 4 ate agora (verificado
empiricamente): `Decimal` tem tipo CQL `decimal` nativo e preciso (sem coercao pra float, ao
contrario de Neo4j/OpenSearch), `bytes` tem tipo `blob` nativo (ao contrario do "blob bloqueado"
do MongoDB/Neo4j/OpenSearch), e `datetime`/`date` sao aceitos diretamente. A unica coercao real
necessaria e no CHECKSUM (nao no dado em si): o driver devolve `date` como `cassandra.util.Date`
(nao `datetime.date` puro), que precisa de canonicalizacao explicita pra comparar de forma estavel.

Diferenca de comportamento real e importante (verificada empiricamente, documentada explicitamente
pra nunca ser tratada como bug do DBBridge): Cassandra usa semantica de UPSERT em `INSERT` -- uma
chave primaria duplicada NAO levanta excecao nenhuma, apenas sobrescreve a linha existente
(confirmado: inserir a mesma PK duas vezes deixa a contagem em 1, com o segundo valor vencendo).
Isso e fundamentalmente diferente de MongoDB/Neo4j/OpenSearch (que tem uma nocao de "unicidade"
com erro real) -- por isso nao existe um teste de "violacao de unicidade" aqui, seria inventar uma
garantia que o proprio banco nao da.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from .blueprint import UniversalBlueprint
from .wide_column_target import WideColumnSchemaRendering, render_wide_column_schema

_KEYSPACE_PREFIX = "dbbridge_sim_"
_DEFAULT_CONNECT_TIMEOUT = 20.0


def is_safe_cassandra_target(
    contact_points: list[str], *, environment: str = "development", confirm_production: bool = False
) -> bool:
    lowered = json.dumps(contact_points).lower()
    prod_hint = any(token in lowered for token in ("prod", "production", "primary", "main-db"))
    if environment == "production":
        return confirm_production
    if prod_hint and not confirm_production:
        return False
    return confirm_production or "localhost" in lowered or "127.0.0.1" in lowered


def _canonical_value(value: Any) -> Any:
    """Cassandra aceita Decimal/bytes/datetime nativamente (sem coercao no DADO em si, verificado
    empiricamente) -- so o CHECKSUM precisa de forma canonica. `bytes` nao serializa de forma
    estavel via `json.dumps` sozinho (vira hex). `Decimal` precisa de comparacao por VALOR, nao
    por string exata -- verificado empiricamente que o round-trip real do driver normaliza escala
    (`Decimal('19.90')` inserido volta como `Decimal('19.9')`, mesmo valor numerico, representacao
    textual diferente); comparar como `float` evita falso-positivo de "conteudo divergiu" quando
    na verdade só a escala textual mudou, sem perda de valor."""
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, Decimal):
        return float(value)
    return str(value) if value is not None else None


def _row_checksum(row: dict) -> str:
    canonical = json.dumps({k: _canonical_value(v) for k, v in row.items()}, sort_keys=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _table_content_checksum(rows: list[dict], identity_fields: list[str]) -> str:
    """Mesmo principio do checksum SQL (`migration/validator.py::_row_checksum`) e dos checksums
    MongoDB/Neo4j/OpenSearch: ordena por identidade (nunca ordem de insercao/leitura do driver) e
    encadeia hash por linha."""

    def sort_key(row: dict) -> str:
        return json.dumps({f: _canonical_value(row.get(f)) for f in identity_fields}, sort_keys=True)

    ordered = sorted(rows, key=sort_key)
    h = hashlib.sha256()
    for row in ordered:
        h.update(_row_checksum(row).encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()


@dataclass
class CassandraSimulationReport:
    contact_points: list[str]
    keyspace: str
    kept: bool
    schema: dict
    rows_simulated: dict[str, int] = field(default_factory=dict)
    server_validation: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "contact_points": self.contact_points,
            "keyspace": self.keyspace,
            "kept": self.kept,
            "schema": self.schema,
            "rows_simulated": self.rows_simulated,
            "server_validation": self.server_validation,
        }


class CassandraSimulationExecutor:
    def simulate(
        self,
        blueprint: UniversalBlueprint | dict,
        *,
        contact_points: list[str] | None = None,
        port: int = 9042,
        fixtures: dict[str, list[dict]] | None = None,
        keep_simulation: bool = False,
        environment: str = "development",
        confirm_production: bool = False,
        connect_timeout: float = _DEFAULT_CONNECT_TIMEOUT,
    ) -> CassandraSimulationReport:
        contact_points = contact_points or ["127.0.0.1"]
        if not is_safe_cassandra_target(contact_points, environment=environment, confirm_production=confirm_production):
            raise ValueError("Cassandra simulation blocked: contact points do not look local/safe.")

        try:
            from cassandra.cluster import Cluster
        except ImportError as exc:
            raise RuntimeError("Cassandra simulation requires: pip install dbbridgekit[cassandra]") from exc

        bp = blueprint if isinstance(blueprint, UniversalBlueprint) else UniversalBlueprint(**blueprint)
        keyspace = f"{_KEYSPACE_PREFIX}{uuid.uuid4().hex[:16]}"
        rendering: WideColumnSchemaRendering = render_wide_column_schema(bp, keyspace=keyspace)
        fixtures = fixtures or {}

        identity_by_entity: dict[str, list[str]] = {}
        for entity in bp.entities:
            pk_fields = [f["name"] for f in entity.get("fields", []) if f.get("primary_key")]
            identity_by_entity[entity["name"]] = pk_fields

        cluster = Cluster(contact_points, port=port, connect_timeout=connect_timeout)
        keyspace_created = False
        try:
            session = cluster.connect()
            # Timeout de query por sessao (nao so de conexao inicial) -- o default do driver
            # (~10s) e curto demais sob carga concorrente real (varios servidores de banco reais
            # rodando ao mesmo tempo no mesmo ambiente de teste), causando falso "timeout" mesmo
            # quando a operacao teve sucesso no servidor.
            session.default_timeout = connect_timeout
            session.execute(
                f"CREATE KEYSPACE IF NOT EXISTS {keyspace} "
                "WITH replication = {'class': 'SimpleStrategy', 'replication_factor': 1}"
            )
            keyspace_created = True

            for statement in rendering.cql.split(";"):
                statement = statement.strip()
                if not statement or statement.startswith("--"):
                    continue
                session.execute(statement)

            rows_simulated: dict[str, int] = {}
            for entity_name, rows in fixtures.items():
                if entity_name in rendering.tables_blocked:
                    continue
                for row in rows:
                    columns = list(row.keys())
                    placeholders = ", ".join(["%s"] * len(columns))
                    column_list = ", ".join(columns)
                    session.execute(
                        f"INSERT INTO {keyspace}.{entity_name} ({column_list}) VALUES ({placeholders})",
                        [row[c] for c in columns],
                    )
                rows_simulated[entity_name] = len(rows)

            content_checksums_match: dict[str, bool] = {}
            for entity_name, rows in fixtures.items():
                if not rows or entity_name in rendering.tables_blocked:
                    continue
                identity_fields = identity_by_entity.get(entity_name) or list(rows[0].keys())
                result = session.execute(f"SELECT * FROM {keyspace}.{entity_name}")
                actual_rows = [dict(row._asdict()) for row in result]
                expected_checksum = _table_content_checksum(rows, identity_fields)
                actual_checksum = _table_content_checksum(actual_rows, identity_fields)
                content_checksums_match[entity_name] = expected_checksum == actual_checksum

            if not keep_simulation:
                session.execute(f"DROP KEYSPACE {keyspace}")

            return CassandraSimulationReport(
                contact_points=contact_points,
                keyspace=keyspace,
                kept=keep_simulation,
                schema=rendering.to_dict(),
                rows_simulated=rows_simulated,
                server_validation={
                    "executed": True,
                    "content_checksums_match": content_checksums_match,
                    "dropped_after": not keep_simulation,
                },
            )
        except Exception as exc:
            if keyspace_created and not keep_simulation:
                try:
                    cluster.connect().execute(f"DROP KEYSPACE IF EXISTS {keyspace}")
                except Exception:
                    pass
            raise translate_error(exc) from exc
        finally:
            cluster.shutdown()


def translate_error(exc: Exception):
    """Traduz excecoes do driver oficial `cassandra-driver` pra mesma hierarquia canonica usada
    por sqlite/postgres/mysql/duckdb/snowflake/mongodb/neo4j/opensearch -- ver
    `core/errors.py::translate_error`. Mapeamento verificado empiricamente contra uma instancia
    Cassandra real: `SyntaxException` (classe propria, distinta) e sempre erro de sintaxe CQL ->
    `ProgrammingError`; `InvalidRequest` (code 2200) e uma classe GENERICA que cobre tanto erro de
    tipo de dado ("... for \"campo\" of type ...") quanto referencia inexistente ("unconfigured
    table"/"unconfigured keyspace") -- as duas so se distinguem pela MENSAGEM, nunca pela classe
    Python (mesmo principio do RequestError do OpenSearch, que tambem precisa de desambiguacao por
    mensagem/atributo em vez de classe)."""
    from ..core.errors import (
        DatabaseConnectionError,
        DataError,
        ProgrammingError,
        UnknownDatabaseError,
    )

    try:
        import cassandra as cassandra_pkg
        import cassandra.cluster as cassandra_cluster
    except ImportError:
        return UnknownDatabaseError(str(exc), original=exc, dialect="cassandra")

    msg = str(exc)

    if isinstance(exc, cassandra_pkg.protocol.SyntaxException):
        return ProgrammingError(msg, original=exc, dialect="cassandra")
    if isinstance(exc, cassandra_pkg.InvalidRequest):
        if "unconfigured table" in msg.lower() or "unconfigured keyspace" in msg.lower():
            return ProgrammingError(msg, original=exc, dialect="cassandra")
        if "of type" in msg.lower():
            return DataError(msg, original=exc, dialect="cassandra")
        return ProgrammingError(msg, original=exc, dialect="cassandra")
    if isinstance(exc, (cassandra_cluster.NoHostAvailable, cassandra_pkg.OperationTimedOut)):
        return DatabaseConnectionError(msg, original=exc, dialect="cassandra")
    return UnknownDatabaseError(msg, original=exc, dialect="cassandra")


__all__ = [
    "CassandraSimulationExecutor",
    "CassandraSimulationReport",
    "is_safe_cassandra_target",
    "translate_error",
]
