"""Codemod genérico: localiza via `ast` (nunca regex solto no arquivo inteiro) os argumentos de
`.execute()`/`.executemany()` e reescreve SÓ os casos sem ambiguidade — o mesmo princípio de
PostgresModel, generalizado pra qualquer par de dialetos suportado (a diferença real é qual
placeholder o destino espera: `?` pro SQLite, `%s` pro Postgres/MySQL).

Edição é cirúrgica por span de texto-fonte (via lineno/col_offset/end_lineno/end_col_offset) — nunca
um `ast.unparse()` do arquivo inteiro, que reformataria tudo.
"""

from __future__ import annotations

import ast
import re
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

REVIEW_REQUIRED = "REVIEW_REQUIRED"
APPLIED = "APPLIED"
SKIPPED_COMPLEX = "SKIPPED_COMPLEX_EXPRESSION"

_PLACEHOLDER_STYLE = {"sqlite": "?", "postgres": "%s", "mysql": "%s"}

_AMBIGUOUS_PATTERNS = [
    (re.compile(r"\bINSERT\s+OR\s+REPLACE\b", re.IGNORECASE), "INSERT OR REPLACE precisa da coluna de conflito."),
    (re.compile(r"\bsqlite_master\b", re.IGNORECASE), "sqlite_master não tem equivalente direto fora do SQLite."),
    (re.compile(r"\bPRAGMA\s+\w+", re.IGNORECASE), "PRAGMA é específico do SQLite."),
    (
        re.compile(r'(=|,|\(|\|\|)\s*"[^"]*"'),
        "Aspas duplas podem ser string literal (SQLite) ou identificador — ambíguo sem revisão.",
    ),
]


@dataclass
class CodemodChange:
    file: Path
    line: int
    status: str
    before: str
    after: str | None
    reason: str


def _translate_placeholder(sql: str, source: str, target: str) -> str:
    src_ph = _PLACEHOLDER_STYLE.get(source, "?")
    tgt_ph = _PLACEHOLDER_STYLE.get(target, "?")
    if src_ph == tgt_ph:
        return sql
    if src_ph == "?":
        return sql.replace("?", tgt_ph)
    return sql.replace(src_ph, "?") if tgt_ph == "?" else sql


def _has_ambiguity(sql: str) -> str | None:
    for pattern, reason in _AMBIGUOUS_PATTERNS:
        if pattern.search(sql):
            return reason
    return None


def _quote_style(raw: str) -> tuple[str, str]:
    prefix = ""
    while raw and raw[0].lower() in ("f", "r", "b", "u"):
        prefix += raw[0]
        raw = raw[1:]
    for delim in ('"""', "'''", '"', "'"):
        if raw.startswith(delim) and raw.endswith(delim) and len(raw) >= 2 * len(delim):
            return prefix + delim, raw[len(delim) : -len(delim)]
    raise ValueError(f"Não reconheci o estilo de aspas de: {raw!r}")


def _rewrap(inner: str, original_delim: str) -> str:
    prefix = original_delim.rstrip("'\"")
    bare_delim = original_delim[len(prefix) :]
    if bare_delim in ('"""', "'''"):
        return prefix + bare_delim + inner + bare_delim
    quote_char = bare_delim
    if quote_char not in inner:
        return prefix + quote_char + inner + quote_char
    other = '"' if quote_char == "'" else "'"
    if other not in inner:
        return prefix + other + inner + other
    raise ValueError("texto contém os dois tipos de aspas — precisa de escape manual")


def _get_span_text(lines: list[str], lineno: int, col_offset: int, end_lineno: int, end_col_offset: int) -> str:
    if lineno == end_lineno:
        return lines[lineno - 1][col_offset:end_col_offset]
    parts = [lines[lineno - 1][col_offset:]]
    parts.extend(lines[lineno : end_lineno - 1])
    parts.append(lines[end_lineno - 1][:end_col_offset])
    return "".join(parts)


class _ExecuteArgVisitor(ast.NodeVisitor):
    def __init__(self):
        self.simple_string_args: list[ast.Constant] = []
        self.complex_args: list[ast.AST] = []

    def visit_Call(self, node: ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("execute", "executemany"):
            if node.args:
                arg = node.args[0]
                if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                    self.simple_string_args.append(arg)
                else:
                    self.complex_args.append(arg)
        self.generic_visit(node)


def plan_file(path: Path, source: str, target: str) -> list[CodemodChange]:
    source_text = path.read_text(encoding="utf-8-sig")
    lines = source_text.splitlines(keepends=True)
    tree = ast.parse(source_text, filename=str(path))
    visitor = _ExecuteArgVisitor()
    visitor.visit(tree)

    changes: list[CodemodChange] = []

    for arg in visitor.complex_args:
        changes.append(
            CodemodChange(
                path,
                getattr(arg, "lineno", 0),
                SKIPPED_COMPLEX,
                "<f-string, concatenação ou expressão dinâmica>",
                None,
                "Codemod só reescreve literais de string simples.",
            )
        )

    for arg in visitor.simple_string_args:
        sql = arg.value
        ambiguity_reason = _has_ambiguity(sql)
        if ambiguity_reason:
            changes.append(CodemodChange(path, arg.lineno, REVIEW_REQUIRED, sql, None, ambiguity_reason))
            continue

        translated = _translate_placeholder(sql, source, target)
        if translated == sql:
            continue

        original_span = _get_span_text(lines, arg.lineno, arg.col_offset, arg.end_lineno, arg.end_col_offset)
        try:
            delim, _inner = _quote_style(original_span)
            new_literal = _rewrap(translated, delim)
        except ValueError as e:
            changes.append(
                CodemodChange(
                    path, arg.lineno, REVIEW_REQUIRED, sql, None, f"Não consegui re-serializar com segurança: {e}"
                )
            )
            continue

        changes.append(
            CodemodChange(
                path,
                arg.lineno,
                APPLIED,
                original_span,
                new_literal,
                f"Placeholder '{_PLACEHOLDER_STYLE.get(source, '?')}' -> "
                f"'{_PLACEHOLDER_STYLE.get(target, '?')}', sem ambiguidade.",
            )
        )

    return changes


def apply_changes(path: Path, changes: list[CodemodChange], backup_dir: Path) -> bool:
    applied = [c for c in changes if c.status == APPLIED and c.after is not None]
    if not applied:
        return True

    source_text = path.read_text(encoding="utf-8-sig")
    lines = source_text.splitlines(keepends=True)

    tree = ast.parse(source_text, filename=str(path))
    visitor = _ExecuteArgVisitor()
    visitor.visit(tree)
    by_line = {a.lineno: a for a in visitor.simple_string_args}

    for change in sorted(applied, key=lambda c: c.line, reverse=True):
        arg = by_line.get(change.line)
        if arg is None:
            continue
        before = _get_span_text(lines, arg.lineno, arg.col_offset, arg.end_lineno, arg.end_col_offset)
        if before != change.before:
            continue
        if arg.lineno == arg.end_lineno:
            line = lines[arg.lineno - 1]
            lines[arg.lineno - 1] = line[: arg.col_offset] + change.after + line[arg.end_col_offset :]
        else:
            first = lines[arg.lineno - 1][: arg.col_offset]
            last = lines[arg.end_lineno - 1][arg.end_col_offset :]
            lines[arg.lineno - 1 : arg.end_lineno] = [first + change.after + last]

    new_source = "".join(lines)

    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_path = backup_dir / f"{path.name}.{stamp}.bak"
    shutil.copy2(path, backup_path)

    path.write_text(new_source, encoding="utf-8")

    try:
        ast.parse(new_source, filename=str(path))
    except SyntaxError:
        shutil.copy2(backup_path, path)
        return False

    return True
