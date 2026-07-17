"""Gera patches pra troca de IMPORT — insere o import nativo do banco-alvo (uma vez por arquivo) e
remove o import do dbbridge (so na etapa de finalizacao, nunca em `--apply`, pra o codigo continuar
rodando com dbbridge como fallback ate a migracao real estar validada — ver `ejector.py`).
"""

from __future__ import annotations

import ast
from pathlib import Path

from ..patches import Patch
from ..targets.base import get_target_style


def find_dbbridge_import_lines(text: str) -> list[tuple[int, int, str]]:
    """Retorna (start_line, end_line, texto) de cada import que referencia `dbbridge`."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    lines = text.splitlines()
    found: list[tuple[int, int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            is_dbbridge = any(a.name.split(".")[0] == "dbbridge" for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            is_dbbridge = node.module is not None and node.module.split(".")[0] == "dbbridge"
        else:
            continue
        if is_dbbridge:
            end = getattr(node, "end_lineno", node.lineno)
            found.append((node.lineno, end, "\n".join(lines[node.lineno - 1 : end])))
    return found


def generate_add_native_import_patch(path: Path, text: str, *, target_database: str, language: str) -> Patch | None:
    style = get_target_style(target_database)
    try:
        import_stmt = style.native_import(language)
    except NotImplementedError:
        return None
    if import_stmt is None:
        return None
    if import_stmt in text:
        return None  # ja presente — nada a fazer.

    if language != "python":
        return None  # JS/TS: sem AST real, insercao de import fica por conta de revisao manual.

    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    import_nodes = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) and getattr(n, "col_offset", 0) == 0]
    lines = text.splitlines()
    if not lines:
        return None
    insert_after_line = max((getattr(n, "end_lineno", n.lineno) for n in import_nodes), default=0) or 1
    anchor_line = lines[insert_after_line - 1]
    if insert_after_line == 1 and not import_nodes:
        # sem import nenhum no arquivo — insere ANTES da primeira linha em vez de depois dela.
        after_text = import_stmt + "\n" + anchor_line
    else:
        after_text = anchor_line + "\n" + import_stmt
    return Patch(
        path,
        insert_after_line,
        insert_after_line,
        anchor_line,
        after_text,
        f"Import nativo de '{target_database}' adicionado.",
        "deterministic",
    )


def generate_remove_dbbridge_import_patches(path: Path, text: str) -> list[Patch]:
    patches = []
    for start, end, original in find_dbbridge_import_lines(text):
        patches.append(
            Patch(
                file=path,
                start_line=start,
                end_line=end,
                before=original,
                after="",
                reason="Import do dbbridge removido — finalizacao confirmou que nenhuma chamada dbbridge restante.",
                confidence="deterministic",
            )
        )
    return patches


__all__ = ["find_dbbridge_import_lines", "generate_add_native_import_patch", "generate_remove_dbbridge_import_patches"]
