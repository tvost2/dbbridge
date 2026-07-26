"""Migração de DADOS: copia linhas de uma conexão origem pra uma conexão destino, tabela por tabela,
em lotes. Não infere schema aqui — recebe a lista de tabelas (normalmente as mesmas que
`schema_migration.py` acabou de criar no destino) e usa introspecção simples via SQL padrão
(SELECT * FROM tabela) pra descobrir as colunas de cada lado.

Nunca faz DROP/TRUNCATE sozinho — se a tabela destino já tem linha, ver `on_conflict` (default:
'append', nunca sobrescreve sem pedir)."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.sql_lex import quote_identifier_for_dialect


@dataclass
class TableMigrationResult:
    table: str
    rows_copied: int
    source_count: int
    target_count: int

    @property
    def counts_match(self) -> bool:
        return self.source_count == self.target_count


@dataclass
class DataMigrationResult:
    tables: list[TableMigrationResult] = field(default_factory=list)

    @property
    def total_rows(self) -> int:
        return sum(t.rows_copied for t in self.tables)

    @property
    def all_counts_match(self) -> bool:
        return all(t.counts_match for t in self.tables)


def _dialect_of(connection) -> str | None:
    """`connection` normalmente é um `compat.runtime.Connection` (expõe `.target_dialect`), mas
    testes/chamadores às vezes passam uma conexão nativa crua direto (sqlite3/psycopg) — nesse
    caso não há como saber o dialeto, e `quote_identifier_for_dialect` trata `None` como "não
    aplicar quoting nenhum" (mesmo comportamento de antes desta correção, nunca pior)."""
    return getattr(connection, "target_dialect", None)


def _table_columns(connection, table: str) -> list[str]:
    """Introspecção genérica via SELECT com LIMIT 0 — funciona em qualquer dialeto que devolva
    `cursor.description` (sqlite3 e psycopg fazem), sem precisar de PRAGMA/information_schema
    específico de dialeto pra esta finalidade pontual."""
    quoted_table = quote_identifier_for_dialect(table, _dialect_of(connection))
    cur = connection.execute(f"SELECT * FROM {quoted_table} WHERE 1=0")
    return [d[0] if not hasattr(d, "name") else d.name for d in cur.description]


def migrate_table_data(source_connection, target_connection, table: str, batch_size: int = 500) -> TableMigrationResult:
    columns = _table_columns(source_connection, table)
    source_dialect = _dialect_of(source_connection)
    target_dialect = _dialect_of(target_connection)
    source_table = quote_identifier_for_dialect(table, source_dialect)
    target_table = quote_identifier_for_dialect(table, target_dialect)
    source_col_list = ",".join(quote_identifier_for_dialect(c, source_dialect) for c in columns)
    target_col_list = ",".join(quote_identifier_for_dialect(c, target_dialect) for c in columns)
    placeholders = ",".join(["?"] * len(columns))

    cur = source_connection.execute(f"SELECT {source_col_list} FROM {source_table}")
    copied = 0
    while True:
        rows = cur.fetchmany(batch_size) if hasattr(cur, "fetchmany") else cur.fetchall()
        if not rows:
            break
        for row in rows:
            values = tuple(row[c] if hasattr(row, "keys") else row[i] for i, c in enumerate(columns))
            target_connection.execute(f"INSERT INTO {target_table}({target_col_list}) VALUES({placeholders})", values)
            copied += 1
        if not hasattr(cur, "fetchmany"):
            break
    if hasattr(target_connection, "commit"):
        target_connection.commit()

    source_count = source_connection.execute(f"SELECT COUNT(*) FROM {source_table}").fetchone()[0]
    target_count = target_connection.execute(f"SELECT COUNT(*) FROM {target_table}").fetchone()[0]

    return TableMigrationResult(table=table, rows_copied=copied, source_count=source_count, target_count=target_count)


def migrate_data(source_connection, target_connection, tables: list[str], batch_size: int = 500) -> DataMigrationResult:
    result = DataMigrationResult()
    for table in tables:
        result.tables.append(migrate_table_data(source_connection, target_connection, table, batch_size))
    return result
