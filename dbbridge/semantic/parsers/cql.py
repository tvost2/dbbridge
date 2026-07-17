"""Parser PARCIAL de CQL (Cassandra/ScyllaDB) -> `WideColumnOperation` (Semantic IR).

Reconhece `SELECT ... FROM <table> WHERE ...` (extraindo particao/clustering candidatos da
clausula WHERE), `CREATE TABLE ... PRIMARY KEY ((partition), clustering)`, `TTL`, `CONSISTENCY
LEVEL`, e a presenca de `BATCH`/`IF NOT EXISTS` (lightweight transaction). Sintaxe fora disso
(`FROZEN`, UDT, colecoes aninhadas complexas) fica fora do escopo — reportada, nao adivinhada.
Nivel `partial`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..operations import OperationKind, WideColumnOperation

_SELECT_PATTERN = re.compile(r"SELECT\s+.+?\s+FROM\s+([\w.]+)", re.IGNORECASE | re.DOTALL)
_WHERE_PATTERN = re.compile(r"WHERE\s+(.+?)(?:ORDER BY|LIMIT|ALLOW FILTERING|$)", re.IGNORECASE | re.DOTALL)
_WHERE_COLUMN_PATTERN = re.compile(r"([\w]+)\s*(?:=|IN|>|<|>=|<=)")
_PRIMARY_KEY_PATTERN = re.compile(r"PRIMARY KEY\s*\(\s*\(([^)]+)\)\s*(?:,\s*([^)]+))?\)", re.IGNORECASE)
_TTL_PATTERN = re.compile(r"\bTTL\s+(\d+)", re.IGNORECASE)
_CONSISTENCY_PATTERN = re.compile(r"\bCONSISTENCY\s+(\w+)", re.IGNORECASE)
_CREATE_TABLE_PATTERN = re.compile(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?([\w.]+)", re.IGNORECASE)


@dataclass
class CqlParseResult:
    operation: WideColumnOperation | None
    unrecognized_fragments: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "operation": self.operation.to_dict() if self.operation else None,
            "unrecognized_fragments": self.unrecognized_fragments,
        }


def parse_cql_statement(statement: str) -> CqlParseResult:
    unrecognized: list[str] = []
    ttl_match = _TTL_PATTERN.search(statement)
    ttl_seconds = int(ttl_match.group(1)) if ttl_match else None
    consistency_match = _CONSISTENCY_PATTERN.search(statement)
    consistency_level = consistency_match.group(1).upper() if consistency_match else None
    lightweight_transaction = "IF NOT EXISTS" in statement.upper() or "IF EXISTS" in statement.upper()
    batch = statement.strip().upper().startswith("BEGIN BATCH") or "APPLY BATCH" in statement.upper()

    create_match = _CREATE_TABLE_PATTERN.search(statement)
    if create_match:
        table = create_match.group(1)
        pk_match = _PRIMARY_KEY_PATTERN.search(statement)
        partition_key: list[str] = []
        clustering_key: list[str] = []
        if pk_match:
            partition_key = [c.strip() for c in pk_match.group(1).split(",") if c.strip()]
            if pk_match.group(2):
                clustering_key = [c.strip() for c in pk_match.group(2).split(",") if c.strip()]
        else:
            unrecognized.append("PRIMARY KEY nao encontrada na forma esperada ((partition), clustering).")
        op = WideColumnOperation(
            kind=OperationKind.SCHEMA,
            table=table,
            partition_key=partition_key,
            clustering_key=clustering_key,
            ttl_seconds=ttl_seconds,
            consistency_level=consistency_level,
            lightweight_transaction=lightweight_transaction,
            batch=batch,
        )
        return CqlParseResult(operation=op, unrecognized_fragments=unrecognized)

    select_match = _SELECT_PATTERN.search(statement)
    if select_match:
        table = select_match.group(1)
        filters = []
        where_match = _WHERE_PATTERN.search(statement)
        partition_key = []
        if where_match:
            columns = _WHERE_COLUMN_PATTERN.findall(where_match.group(1))
            filters = [{"column": c} for c in columns]
            partition_key = columns  # melhor esforco: colunas do WHERE sao candidatas a partition key
        op = WideColumnOperation(
            kind=OperationKind.READ,
            table=table,
            partition_key=partition_key,
            filters=filters,
            ttl_seconds=ttl_seconds,
            consistency_level=consistency_level,
            lightweight_transaction=lightweight_transaction,
            batch=batch,
        )
        if not where_match:
            unrecognized.append("SELECT sem WHERE — Cassandra normalmente exige partition key na clausula WHERE.")
        return CqlParseResult(operation=op, unrecognized_fragments=unrecognized)

    return CqlParseResult(operation=None, unrecognized_fragments=[statement.strip()])


__all__ = ["CqlParseResult", "parse_cql_statement"]
