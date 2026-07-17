"""Parsers PARCIAIS pra linguagens de query nao-SQL — cada um converte pra Semantic Operation IR
(`semantic/operations.py`), nunca renderiza direto (ver `docs/guide.md` pra pipeline obrigatorio).
Nivel `partial`: reconhecem um subconjunto real e testado da linguagem, reportam o resto como
`unrecognized`, nunca adivinham."""

from . import cql, cypher, elasticsearch_dsl, mongo_query  # noqa: F401

__all__ = ["cql", "cypher", "elasticsearch_dsl", "mongo_query"]
