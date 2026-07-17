"""Rollback: desfaz mudanças de CÓDIGO aplicadas pelo codemod (via backup automático — ver
codemod/codemod.py, que já salva uma cópia de cada arquivo ANTES de escrever). Rollback de DADOS/
SCHEMA é dialeto-específico de propósito — a forma correta de reverter um schema/dado já migrado é
restaurar o backup do BANCO ORIGEM (nunca tentar "desfazer" writes já commitados no destino via SQL
reverso, que é frágil e pode mascarar erro). Ver README.md pra orientação de backup do banco antes
de qualquer `migrate-data`.
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path


def rollback_code_changes(project_root: Path, backup_dir: Path | None = None) -> int:
    """Restaura cada arquivo Python a partir do backup MAIS ANTIGO salvo em `backup_dir` (o estado
    de antes da primeira mudança aplicada nesta sessão de codemod) — mesma lógica e mesmo diretório
    que `codemod.apply_changes()` já usa pra criar os backups."""
    import shutil

    backup_dir = backup_dir or (Path(project_root) / ".dbbridge_backups")
    if not backup_dir.exists():
        return 0

    by_original: dict[str, list[Path]] = defaultdict(list)
    for backup in backup_dir.glob("*.bak"):
        original_name = backup.name.split(".")[0] + ".py"
        by_original[original_name].append(backup)

    restored = 0
    for original_name, backups in by_original.items():
        oldest = sorted(backups, key=lambda p: p.stat().st_mtime)[0]
        matches = list(Path(project_root).rglob(original_name))
        if matches:
            shutil.copy2(oldest, matches[0])
            restored += 1
    return restored


class DatabaseSnapshot:
    """Ponto de extensão pra rollback de BANCO — deliberadamente sem implementação concreta de
    dialeto aqui (backup de SQLite via `.backup()` nativo, backup de Postgres via `pg_dump`, cada
    um com ferramentas/permissões próprias — ver scripts equivalentes já usados em produção nesta
    mesma base de código, `backend/scripts/backup_db.py` e `migrate_to_postgres.py`, como
    referência de padrão a seguir quando isso for implementado de verdade pra cada dialeto)."""

    def __init__(self, dialect: str):
        self.dialect = dialect

    def create(self, dsn: str, dest_path: Path) -> None:
        raise NotImplementedError(
            f"Snapshot de banco pro dialeto '{self.dialect}' ainda não implementado — "
            "faça backup manual antes de rodar migrate-data (ver README.md)."
        )

    def restore(self, dsn: str, snapshot_path: Path) -> None:
        raise NotImplementedError(
            f"Restore de banco pro dialeto '{self.dialect}' ainda não implementado — "
            "restaure o backup manual feito antes da migração."
        )
