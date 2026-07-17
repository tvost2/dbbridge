"""Rollback do `eject` — restaura CODIGO e arquivos de DEPENDENCIA a partir dos backups gravados em
`.dbbridge/backups/` (ver `patches.py`, que grava um backup ANTES de qualquer escrita, com o
caminho inteiro codificado no nome pra nunca colidir entre arquivos de mesmo nome em pastas
diferentes). Rollback de DADOS e um problema DIFERENTE e deliberadamente FORA de escopo aqui — mesma
razao de `migration/rollback.py::DatabaseSnapshot`: a forma correta de reverter dados ja migrados e
restaurar o backup do BANCO DE ORIGEM feito antes da migracao, nunca desfazer via SQL/comandos
reversos no destino.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from pathlib import Path

from .manifest import manifest_root, read_manifest, write_manifest


@dataclass
class RollbackResult:
    restored_files: list[str] = field(default_factory=list)
    missing_backups: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"restored_files": self.restored_files, "missing_backups": self.missing_backups}


def _safe_name_for(path: Path) -> str:
    return str(path.resolve()).replace(":", "_").replace("\\", "__").replace("/", "__")


def rollback_eject(project_root: str | Path) -> RollbackResult:
    root = Path(project_root)
    manifest = read_manifest(root)
    if manifest is None:
        raise ValueError(
            f"Nenhum manifesto de eject encontrado em {manifest_root(root)} — nada para reverter."
        )
    if not manifest.rollback_available:
        raise ValueError("Manifesto existe mas nao marca rollback disponivel (nenhuma escrita foi aplicada ainda?).")

    backups_dir = manifest_root(root) / "backups"
    result = RollbackResult()

    for changed in manifest.files_changed:
        path = Path(changed)
        safe_name = _safe_name_for(path)
        backups = sorted(backups_dir.glob(f"{safe_name}.*.bak"), key=lambda p: p.stat().st_mtime)
        if not backups:
            result.missing_backups.append(str(path))
            continue
        oldest = backups[0]
        shutil.copy2(oldest, path)
        result.restored_files.append(str(path))

    manifest.rollback_available = False
    manifest.finalized = False
    manifest.mode_history.append("rollback")
    write_manifest(root, manifest)
    return result


__all__ = ["RollbackResult", "rollback_eject"]
