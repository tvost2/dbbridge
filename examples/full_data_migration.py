"""Exemplo: migração completa SQLite -> PostgreSQL — schema, dados e validação.

Precisa de um PostgreSQL de verdade acessível. Defina a variável de ambiente
DBBRIDGE_EXAMPLE_PG_DSN antes de rodar, ex:

    export DBBRIDGE_EXAMPLE_PG_DSN="host=localhost dbname=dbbridge_example user=postgres"
    python examples/full_data_migration.py

Sem a variável definida, o exemplo só imprime instruções e sai (não inventa um fallback que
esconderia o que de fato está sendo demonstrado: migração cross-dialeto de verdade).
"""

import os
import sqlite3
import sys
import tempfile
from pathlib import Path

from dbbridge.compat.runtime import connect
from dbbridge.migration.data_migration import migrate_data
from dbbridge.migration.schema_migration import migrate_schema
from dbbridge.migration.validator import validate
from dbbridge.reports.report import render_report

SOURCE_SCHEMA = "CREATE TABLE products(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, price REAL)"


def main():
    pg_dsn = os.environ.get("DBBRIDGE_EXAMPLE_PG_DSN")
    if not pg_dsn:
        print(__doc__)
        sys.exit(1)

    sqlite_path = Path(tempfile.mkdtemp(prefix="dbbridge_example_")) / "source.db"

    # 1. Popula o banco ORIGEM (SQLite) com alguns dados de teste.
    raw = sqlite3.connect(sqlite_path)
    raw.execute(SOURCE_SCHEMA)
    for i in range(5):
        raw.execute("INSERT INTO products(name, price) VALUES (?, ?)", (f"Produto {i}", 10.0 + i))
    raw.commit()
    raw.close()

    source = connect("sqlite", "sqlite", str(sqlite_path))
    target = connect("sqlite", "postgres", pg_dsn)

    # 2. Schema: traduz SQLite -> Postgres e aplica (aditivo, nunca DROP/TRUNCATE).
    schema_result = migrate_schema(SOURCE_SCHEMA, "sqlite", "postgres", target_connection=target)
    print(render_report("Migração de schema", schema_result))

    # 3. Dados: copia em lotes, sempre acrescenta.
    data_result = migrate_data(source, target, tables=["products"])
    print(render_report("Migração de dados", data_result))

    # 4. Validação: contagens + checksum.
    report = validate(source, target, tables={"products": ["id", "name", "price"]})
    print(render_report("Validação", report))

    if report.all_ok:
        print("\nMigração validada com sucesso.")
    else:
        print("\nDivergências encontradas — ver relatório acima antes de prosseguir.")
        sys.exit(1)

    source.close()
    target.close()


if __name__ == "__main__":
    main()
