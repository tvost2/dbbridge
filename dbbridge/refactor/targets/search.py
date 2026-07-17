"""Estilo native-driver pra Elasticsearch/OpenSearch — nivel `partial` (parser de query DSL
parcial + Semantic IR + Capability Analyzer + Strategy Planner + projetor de mapping real, sem
validacao contra servidor). Tratado pelo planner como PROJECAO complementar, nunca substituto do
banco relacional de origem (ver `semantic/strategy_planner.py::plan_strategy`)."""

from __future__ import annotations

from .base import TargetStyleGenerator, register_target_style


class ElasticsearchTargetStyle(TargetStyleGenerator):
    database = "elasticsearch"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "from elasticsearch import Elasticsearch"
        if language in ("javascript", "typescript"):
            return "const { Client } = require('@elastic/elasticsearch');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra elasticsearch.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"Elasticsearch({dsn_expr_text})"
        if language in ("javascript", "typescript"):
            return f"new Client({{ node: {dsn_expr_text} }})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra elasticsearch.")


class OpenSearchTargetStyle(TargetStyleGenerator):
    database = "opensearch"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "from opensearchpy import OpenSearch"
        if language in ("javascript", "typescript"):
            return "const { Client } = require('@opensearch-project/opensearch');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra opensearch.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"OpenSearch({dsn_expr_text})"
        if language in ("javascript", "typescript"):
            return f"new Client({{ node: {dsn_expr_text} }})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra opensearch.")


register_target_style(ElasticsearchTargetStyle())
register_target_style(OpenSearchTargetStyle())
