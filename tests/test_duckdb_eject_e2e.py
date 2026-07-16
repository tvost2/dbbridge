"""Teste end-to-end de migração com DuckDB como target real — arquivo local .duckdb.
Valida: schema migration + data migration + validation (checksum).
Nota: reescrita de código via eject é deixada para fase seguinte (requer integração com planner)."""

import sqlite3

import pytest

from dbbridge.compat.runtime import connect
from dbbridge.migration.data_migration import migrate_data
from dbbridge.migration.schema_migration import migrate_schema
from dbbridge.migration.validator import validate

_SCHEMA_SQL = "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT, age INTEGER)"
_INSERT_USERS = [
    "INSERT INTO users(id, name, email, age) VALUES (1, 'Alice', 'alice@example.com', 30)",
    "INSERT INTO users(id, name, email, age) VALUES (2, 'Bob', 'bob@example.com', 25)",
    "INSERT INTO users(id, name, email, age) VALUES (3, 'Charlie', 'charlie@example.com', 35)",
]


@pytest.mark.duckdb
def test_duckdb_schema_migration_creates_real_table(duckdb_path):
    """Valida que schema migration cria tabela de verdade no arquivo .duckdb."""
    target = connect("sqlite", "duckdb", duckdb_path)
    result = migrate_schema(_SCHEMA_SQL, "sqlite", "duckdb", target_connection=target)
    assert result.statements_executed == 1

    # Validar que tabela foi criada no arquivo real
    rows = target.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_type='BASE TABLE' ORDER BY table_name"
    ).fetchall()
    table_names = [r[0] if isinstance(r, tuple) else r.get("table_name") for r in rows]
    # DuckDB cria a tabela com nome em minúsculas
    assert any(t.lower() == "users" for t in table_names), f"Table 'users' not found in {table_names}"
    target.close()


@pytest.mark.duckdb
def test_duckdb_data_migration_with_count_validation(duckdb_path, sqlite_path):
    """Valida que data migration:
    1. Cria tabela no banco origem (SQLite)
    2. Insere dados reais
    3. Migra schema → DuckDB
    4. Migra dados → DuckDB
    5. Validação por CONTAGEM passa."""
    # 1. Cria e popula banco ORIGEM (SQLite)
    src_raw = sqlite3.connect(sqlite_path)
    src_raw.execute(_SCHEMA_SQL)
    for sql in _INSERT_USERS:
        src_raw.execute(sql)
    src_raw.commit()
    src_raw.close()

    # 2. Migra SCHEMA pro DuckDB
    target = connect("sqlite", "duckdb", duckdb_path)
    schema_result = migrate_schema(_SCHEMA_SQL, "sqlite", "duckdb", target_connection=target)
    assert schema_result.statements_executed == 1

    # 3. Migra DADOS
    source = connect("sqlite", "sqlite", sqlite_path)
    data_result = migrate_data(source, target, tables=["users"])
    assert data_result.total_rows == 3
    assert data_result.all_counts_match, f"Data count mismatch: {data_result}"

    # 4. Validação por contagem
    source_count = source.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    target_count = target.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    assert source_count == target_count == 3

    source.close()
    target.close()


@pytest.mark.duckdb
def test_duckdb_checksum_validation_matches_source_data(duckdb_path, sqlite_path):
    """Valida que dados migrados têm mesmo checksum (conteúdo idêntico, não só contagem).
    Este é o teste mais importante para FULLY_SUPPORTED — prova que não houve corrupção de dados."""
    # 1. Cria e popula origem
    src_raw = sqlite3.connect(sqlite_path)
    src_raw.execute(_SCHEMA_SQL)
    for sql in _INSERT_USERS:
        src_raw.execute(sql)
    src_raw.commit()
    src_raw.close()

    # 2. Migra schema + dados
    target = connect("sqlite", "duckdb", duckdb_path)
    migrate_schema(_SCHEMA_SQL, "sqlite", "duckdb", target_connection=target)
    source = connect("sqlite", "sqlite", sqlite_path)
    migrate_data(source, target, tables=["users"])

    # 3. Valida checksum — este é o teste crítico
    columns = ["id", "name", "email", "age"]
    validation = validate(source, target, tables={"users": columns})
    assert validation.all_ok, f"Validation failed: {validation.to_dict()}"
    assert validation.tables[0].counts_match, "Row count mismatch"
    assert validation.tables[0].checksums_match is True, "Data content mismatch (checksum)"

    source.close()
    target.close()


@pytest.mark.duckdb
def test_duckdb_migration_with_multiple_tables(duckdb_path, sqlite_path):
    """Valida migração com múltiplas tabelas e relacionamentos."""
    # 1. Cria esquema com FK
    src_raw = sqlite3.connect(sqlite_path)
    src_raw.execute(
        "CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL)"
    )
    src_raw.execute(
        "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, total REAL, "
        "FOREIGN KEY(customer_id) REFERENCES customers(id))"
    )
    src_raw.execute("INSERT INTO customers(id, name) VALUES (1, 'Acme Corp')")
    src_raw.execute("INSERT INTO orders(id, customer_id, total) VALUES (101, 1, 1500.00)")
    src_raw.commit()
    src_raw.close()

    # 2. Migra schema
    target = connect("sqlite", "duckdb", duckdb_path)
    for schema_sql in [
        "CREATE TABLE customers(id INTEGER PRIMARY KEY, name TEXT NOT NULL)",
        "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, total REAL)",
    ]:
        migrate_schema(schema_sql, "sqlite", "duckdb", target_connection=target)

    # 3. Migra dados
    source = connect("sqlite", "sqlite", sqlite_path)
    data_result = migrate_data(source, target, tables=["customers", "orders"])
    assert data_result.total_rows == 2  # 1 customer + 1 order

    # 4. Valida cada tabela
    validation = validate(
        source, target, tables={
            "customers": ["id", "name"],
            "orders": ["id", "customer_id", "total"]
        }
    )
    assert validation.all_ok
    assert len(validation.tables) == 2

    source.close()
    target.close()
