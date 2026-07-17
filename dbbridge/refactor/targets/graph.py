"""Estilo native-driver pra Neo4j — nivel `partial` em `capabilities.py` (parser Cypher parcial +
Semantic IR + Capability Analyzer + Strategy Planner + renderer Cypher real, sem validacao contra
servidor). JanusGraph continua sem gerador concreto (usa Gremlin, nao Cypher) — cai no
`UnsupportedTargetStyleGenerator` generico de `base.py`.
"""

from __future__ import annotations

from .base import TargetStyleGenerator, register_target_style


class Neo4jTargetStyle(TargetStyleGenerator):
    database = "neo4j"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "from neo4j import GraphDatabase"
        if language in ("javascript", "typescript"):
            return "const neo4j = require('neo4j-driver');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra neo4j.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"GraphDatabase.driver({dsn_expr_text})"
        if language in ("javascript", "typescript"):
            return f"neo4j.driver({dsn_expr_text})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra neo4j.")


register_target_style(Neo4jTargetStyle())
