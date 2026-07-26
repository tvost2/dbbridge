"""Validação pós-migração: contagem de linhas (sempre) e checksum por tabela (quando possível) —
prova que os dados migrados são os mesmos, não só "a mesma quantidade"."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass, field

from ..core.sql_lex import quote_identifier_for_dialect


@dataclass
class TableValidation:
    table: str
    source_count: int
    target_count: int
    source_checksum: str | None
    target_checksum: str | None

    @property
    def counts_match(self) -> bool:
        return self.source_count == self.target_count

    @property
    def checksums_match(self) -> bool | None:
        if self.source_checksum is None or self.target_checksum is None:
            return None  # não calculado (ex: tabela grande demais, ver skip_checksum_above)
        return self.source_checksum == self.target_checksum

    @property
    def ok(self) -> bool:
        return self.counts_match and (self.checksums_match is not False)


@dataclass
class ValidationReport:
    tables: list[TableValidation] = field(default_factory=list)

    @property
    def all_ok(self) -> bool:
        return all(t.ok for t in self.tables)

    def to_dict(self) -> dict:
        return {
            "all_ok": self.all_ok,
            "tables": [
                {
                    "table": t.table,
                    "source_count": t.source_count,
                    "target_count": t.target_count,
                    "counts_match": t.counts_match,
                    "checksums_match": t.checksums_match,
                }
                for t in self.tables
            ],
        }


def _row_checksum(connection, table: str, columns: list[str]) -> str:
    """Concatena todas as linhas (ordenadas por todas as colunas, pra não depender de ordem física
    de armazenamento) e faz hash — barato o bastante pra tabelas de tamanho moderado; ver
    `skip_checksum_above` em `validate_table` pra tabelas grandes onde isso seria caro demais."""
    dialect = getattr(connection, "target_dialect", None)
    quoted_table = quote_identifier_for_dialect(table, dialect)
    col_list = ",".join(quote_identifier_for_dialect(c, dialect) for c in columns)
    rows = connection.execute(f"SELECT {col_list} FROM {quoted_table} ORDER BY {col_list}").fetchall()
    h = hashlib.sha256()
    for row in rows:
        values = [row[c] if hasattr(row, "keys") else row[i] for i, c in enumerate(columns)]
        h.update("|".join(str(v) for v in values).encode("utf-8", errors="replace"))
        h.update(b"\x00")
    return h.hexdigest()


def validate_table(
    source_connection,
    target_connection,
    table: str,
    columns: list[str] | None = None,
    skip_checksum_above: int = 100_000,
) -> TableValidation:
    source_table = quote_identifier_for_dialect(table, getattr(source_connection, "target_dialect", None))
    target_table = quote_identifier_for_dialect(table, getattr(target_connection, "target_dialect", None))
    source_count = source_connection.execute(f"SELECT COUNT(*) FROM {source_table}").fetchone()[0]
    target_count = target_connection.execute(f"SELECT COUNT(*) FROM {target_table}").fetchone()[0]

    source_checksum = target_checksum = None
    if columns and source_count <= skip_checksum_above:
        source_checksum = _row_checksum(source_connection, table, columns)
        target_checksum = _row_checksum(target_connection, table, columns)

    return TableValidation(
        table=table,
        source_count=source_count,
        target_count=target_count,
        source_checksum=source_checksum,
        target_checksum=target_checksum,
    )


def validate(
    source_connection, target_connection, tables: dict[str, list[str] | None], skip_checksum_above: int = 100_000
) -> ValidationReport:
    """`tables`: mapa nome_tabela -> lista de colunas (ou None pra pular checksum, só contar)."""
    report = ValidationReport()
    for table, columns in tables.items():
        report.tables.append(validate_table(source_connection, target_connection, table, columns, skip_checksum_above))
    return report
