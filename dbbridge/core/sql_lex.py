"""Utilitários de split de texto SQL respeitando parênteses e aspas — usados por TODO dialeto pra
separar statements (`;`) e itens de coluna dentro de um `CREATE TABLE(...)` (`,`). Não é um
tokenizer/parser SQL completo (não entende gramática, só profundidade de parênteses e strings) —
o suficiente pra dividir texto corretamente sem cortar no meio de uma expressão como
`CHECK(price >= 0 AND price <= 1000)` ou um default `DEFAULT 'a, b'`.
"""
from __future__ import annotations


def _split_respecting_parens_and_quotes(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    quote_char: str | None = None
    current: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if quote_char:
            current.append(ch)
            if ch == quote_char:
                # aspa duplicada dentro de string ('' ou "") = escape, não fecha a string
                if i + 1 < len(text) and text[i + 1] == quote_char:
                    current.append(text[i + 1])
                    i += 1
                else:
                    quote_char = None
        elif ch in ("'", '"'):
            quote_char = ch
            current.append(ch)
        elif ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth -= 1
            current.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1
    if current:
        parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def split_statements(sql: str) -> list[str]:
    """Separa um script em statements individuais por `;` no nível 0 de parênteses/aspas."""
    return _split_respecting_parens_and_quotes(sql, ";")


def split_top_level_commas(text: str) -> list[str]:
    """Separa por `,` no nível 0 — usado pra dividir os itens dentro de `CREATE TABLE nome(...)`."""
    return _split_respecting_parens_and_quotes(text, ",")


def strip_outer_parens(text: str) -> str:
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        return text[1:-1].strip()
    return text
