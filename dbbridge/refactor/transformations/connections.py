"""Gera patches de REESCRITA de conexao — dbbridge.connect()/driver nativo de origem vira driver
nativo do banco-alvo. So gera `Patch` (nada e escrito aqui; `patches.py`/`ejector.py` decidem
dry-run vs apply). Python usa `ast` de verdade pra extrair a expressao do DSN original (preserva
literal, variavel ou chamada exatamente como estava — nunca reavalia ou reformata); import novo e
inserido uma vez por arquivo.
"""

from __future__ import annotations

import ast
import textwrap

from ..confidence import ConfidenceLevel
from ..models import ConnectionReference
from ..patches import Patch
from ..targets.base import get_target_style


def _extract_dsn_expr_text(original_text: str) -> str | None:
    dedented = textwrap.dedent(original_text)
    try:
        tree = ast.parse(dedented)
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg in ("dsn", "target_dsn", "database"):
                    return ast.get_source_segment(dedented, kw.value)
            if node.args:
                return ast.get_source_segment(dedented, node.args[-1])
    return None


def generate_connection_patch(
    connection: ConnectionReference,
    *,
    target_database: str,
    confidence: ConfidenceLevel,
) -> Patch | None:
    """Uma patch por conexao — substitui so a linha/bloco da CHAMADA (nao mexe no resto do
    arquivo). O import nativo, quando necessario, e responsabilidade de `imports.py` (uma vez por
    arquivo, nao uma vez por conexao — evita import duplicado quando ha varias conexoes)."""
    style = get_target_style(target_database)
    dsn_expr = _extract_dsn_expr_text(connection.original_text)
    if dsn_expr is None:
        return None
    try:
        native_expr = style.native_connect_expression(connection.language, dsn_expr)
    except NotImplementedError:
        return None

    original = connection.original_text.rstrip("\n")
    first_line = original.splitlines()[0] if original.splitlines() else original
    indent = first_line[: len(first_line) - len(first_line.lstrip())]

    dedented_original = textwrap.dedent(original)
    lhs = dedented_original.split("=", 1)[0].strip() if "=" in dedented_original.split("(")[0] else None
    after_body = f"{lhs} = {native_expr}" if lhs else native_expr
    after = indent + after_body

    return Patch(
        file=connection.span.file,
        start_line=connection.span.start_line,
        end_line=connection.span.end_line,
        before=original,
        after=after,
        reason=f"Conexao reescrita para driver nativo de '{target_database}'.",
        confidence=confidence.value,
    )


__all__ = ["generate_connection_patch"]
