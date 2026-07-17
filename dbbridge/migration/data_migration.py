"""Migração de DADOS: copia linhas de uma conexão origem pra uma conexão destino, tabela por tabela,
em lotes. Não infere schema aqui — recebe a lista de tabelas (normalmente as mesmas que
`schema_migration.py` acabou de criar no destino) e usa introspecção simples via SQL padrão
(SELECT * FROM tabela) pra descobrir as colunas de cada lado.

Nunca faz DROP/TRUNCATE sozinho — se a tabela destino já tem linha, ver `on_conflict` (default:
'append', nunca sobrescreve sem pedir)."""

from __future__ import annotations

from dataclasses import dataclass, field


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


def _table_columns(connection, table: str) -> list[str]:
    """Introspecção genérica via SELECT com LIMIT 0 — funciona em qualquer dialeto que devolva
    `cursor.description` (sqlite3 e psycopg fazem), sem precisar de PRAGMA/information_schema
    específico de dialeto pra esta finalidade pontual."""
    cur = connection.execute(f"SELECT * FROM {table} WHERE 1=0")
    return [d[0] if not hasattr(d, "name") else d.name for d in cur.description]


def migrate_table_data(source_connection, target_connection, table: str, batch_size: int = 500) -> TableMigrationResult:
    columns = _table_columns(source_connection, table)
    col_list = ",".join(columns)
    placeholders = ",".join(["?"] * len(columns))

    cur = source_connection.execute(f"SELECT {col_list} FROM {table}")
    copied = 0
    while True:
        rows = cur.fetchmany(batch_size) if hasattr(cur, "fetchmany") else cur.fetchall()
        if not rows:
            break
        for row in rows:
            values = tuple(row[c] if hasattr(row, "keys") else row[i] for i, c in enumerate(columns))
            target_connection.execute(f"INSERT INTO {table}({col_list}) VALUES({placeholders})", values)
            copied += 1
        if not hasattr(cur, "fetchmany"):
            break
    if hasattr(target_connection, "commit"):
        target_connection.commit()

    source_count = source_connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    target_count = target_connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]

    return TableMigrationResult(table=table, rows_copied=copied, source_count=source_count, target_count=target_count)


def migrate_data(source_connection, target_connection, tables: list[str], batch_size: int = 500) -> DataMigrationResult:
    result = DataMigrationResult()
    for table in tables:
        result.tables.append(migrate_table_data(source_connection, target_connection, table, batch_size))
    return result
