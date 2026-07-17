"""Patch generico do `eject` — mesma garantia de seguranca de `codemod/codemod.py`
(`plan_file`/`apply_changes`): dry-run nunca escreve nada, apply sempre faz backup ANTES de
escrever e reverte sozinho se o arquivo resultante nao reparsear como Python valido. Generaliza pra
qualquer SPAN de texto (nao so o primeiro argumento de `.execute()`), porque o `eject` precisa
reescrever import, chamada de conexao e dependencia — nao so literal de query.
"""

from __future__ import annotations

import ast
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

PLANNED = "PLANNED"
APPLIED = "APPLIED"
FAILED_SYNTAX = "FAILED_SYNTAX_CHECK"
SKIPPED_STALE = "SKIPPED_STALE_SOURCE"


@dataclass
class Patch:
    file: Path
    start_line: int
    end_line: int
    before: str
    after: str
    reason: str
    confidence: str  # ConfidenceLevel.value — string pra nao criar dependencia circular com confidence.py
    status: str = PLANNED

    def to_dict(self) -> dict:
        return {
            "file": str(self.file),
            "start_line": self.start_line,
            "end_line": self.end_line,
            "before": self.before,
            "after": self.after,
            "reason": self.reason,
            "confidence": self.confidence,
            "status": self.status,
        }


def _line_span_text(lines: list[str], start_line: int, end_line: int) -> str:
    return "".join(lines[start_line - 1 : end_line])


def _safe_backup_name(path: Path) -> str:
    return str(path.resolve()).replace(":", "_").replace("\\", "__").replace("/", "__")


def backup_file(path: Path, backup_dir: Path) -> Path:
    """Copia `path` pra `backup_dir` ANTES de qualquer escrita — mesmo esquema de nome usado por
    `apply_patches_to_file` (caminho inteiro codificado, nunca so o filename), pra
    `rollback.py::rollback_eject` conseguir achar e restaurar depois. Usado tanto pelas patches de
    codigo quanto pelas mudancas de arquivo de dependencia (`executor.py::apply_dependency_changes`,
    finalizacao), que sem isso ficavam SEM backup e portanto irreversiveis."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = backup_dir / f"{_safe_backup_name(path)}.{stamp}.bak"
    shutil.copy2(path, backup_path)
    return backup_path


def apply_patches_to_file(path: Path, patches: list[Patch], backup_dir: Path) -> tuple[bool, list[Patch]]:
    """Aplica so os patches cujo `before` ainda bate com o texto ATUAL do arquivo (protege contra
    aplicar um patch calculado sobre uma versao antiga do arquivo). Sempre por linha inteira (nunca
    span parcial de coluna) — mais simples e suficiente pros casos que o `eject` gera (import inteiro,
    chamada de conexao inteira), diferente do `codemod.py` que precisa de precisao de coluna pra
    literais dentro de uma linha maior."""
    if not patches:
        return True, []

    original_text = path.read_text(encoding="utf-8-sig")
    lines = original_text.splitlines(keepends=True)

    applied: list[Patch] = []
    skipped: list[Patch] = []
    for patch in sorted(patches, key=lambda p: p.start_line, reverse=True):
        current = _line_span_text(lines, patch.start_line, patch.end_line)
        if current.strip("\n") != patch.before.strip("\n"):
            patch.status = SKIPPED_STALE
            skipped.append(patch)
            continue
        new_block = patch.after if patch.after.endswith("\n") else patch.after + "\n"
        lines[patch.start_line - 1 : patch.end_line] = [new_block]
        patch.status = APPLIED
        applied.append(patch)

    if not applied:
        return True, skipped

    new_source = "".join(lines)
    backup_path = backup_file(path, backup_dir)

    path.write_text(new_source, encoding="utf-8")

    if path.suffix == ".py":
        try:
            ast.parse(new_source, filename=str(path))
        except SyntaxError:
            shutil.copy2(backup_path, path)
            for patch in applied:
                patch.status = FAILED_SYNTAX
            return False, [*applied, *skipped]

    return True, [*applied, *skipped]


__all__ = ["Patch", "PLANNED", "APPLIED", "FAILED_SYNTAX", "SKIPPED_STALE", "apply_patches_to_file", "backup_file"]
