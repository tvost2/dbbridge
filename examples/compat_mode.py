"""Exemplo: Compatibility Mode — código escrito em sintaxe SQLite roda de verdade contra SQLite,
sem qualquer mudança de código, trocando só o `dsn`. (Troque target_dialect="sqlite" por "postgres"
e o DSN por uma connection string de Postgres pra rodar o MESMO código contra Postgres de verdade.)

Rodar: python examples/compat_mode.py
"""

import tempfile
from pathlib import Path

from dbbridge import connect


def run_app_logic(db):
    """Código de aplicação escrito em sintaxe SQLite — não sabe (nem precisa saber) contra qual
    banco de verdade está rodando."""
    db.execute("CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL)")
    db.execute("INSERT INTO users(name) VALUES (?)", ("Ana",))
    db.execute("INSERT OR IGNORE INTO users(id, name) VALUES (?, ?)", (1, "Duplicada"))
    db.commit()
    return db.execute("SELECT * FROM users WHERE name=?", ("Ana",)).fetchone()


def main():
    db_path = Path(tempfile.mkdtemp(prefix="dbbridge_example_")) / "app.db"

    with connect(source_dialect="sqlite", target_dialect="sqlite", dsn=str(db_path)) as db:
        row = run_app_logic(db)
        print(f"Usuário encontrado: id={row['id']} name={row['name']!r}")

    print("\nPra rodar o MESMO run_app_logic() contra PostgreSQL de verdade, sem mudar uma linha:")
    print('    connect(source_dialect="sqlite", target_dialect="postgres", dsn="host=... dbname=...")')


if __name__ == "__main__":
    main()
