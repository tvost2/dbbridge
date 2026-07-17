"""Exemplo: escanear um mini-projeto Python em busca de SQL incompatível SQLite->PostgreSQL, e
aplicar as mudanças de código seguras automaticamente (com backup + rollback).

Rodar: python examples/scan_and_patch_project.py
"""

import shutil
import tempfile
import textwrap
from pathlib import Path

from dbbridge.codemod.codemod import apply_changes, plan_file
from dbbridge.migration.rollback import rollback_code_changes
from dbbridge.scanner.scanner import scan_project

APP_CODE = """
def get_user(conn, user_id):
    return conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


def upsert_setting(conn, key, value):
    conn.execute("INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)", (key, value))


def list_tables(conn):
    return conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
"""


def main():
    project = Path(tempfile.mkdtemp(prefix="dbbridge_example_"))
    (project / "app.py").write_text(textwrap.dedent(APP_CODE), encoding="utf-8")

    try:
        print(f"Projeto de exemplo criado em: {project}\n")

        # 1. Scan — só relata, não muda nada.
        report = scan_project(project, source="sqlite", target="postgres")
        print("--- Scan ---")
        print(report.to_text())

        # 2. Patch (dry-run) — mostra o que SERIA mudado.
        changes = plan_file(project / "app.py", source="sqlite", target="postgres")
        print("\n--- Plano de mudanças (dry-run) ---")
        for c in changes:
            print(f"  [{c.status}] linha {c.line}: {c.reason}")

        # 3. Apply — aplica só os casos seguros, com backup automático.
        backup_dir = project / ".dbbridge_backups"
        apply_changes(project / "app.py", changes, backup_dir)
        print("\n--- Código depois do apply ---")
        print((project / "app.py").read_text(encoding="utf-8"))

        # 4. Rollback — desfaz a partir do backup.
        restored = rollback_code_changes(project)
        print(f"Rollback: {restored} arquivo(s) restaurado(s).")

    finally:
        shutil.rmtree(project, ignore_errors=True)


if __name__ == "__main__":
    main()
