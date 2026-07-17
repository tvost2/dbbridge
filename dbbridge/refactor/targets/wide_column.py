"""Estilo native-driver pra Cassandra/ScyllaDB — nivel `partial` (parser CQL parcial + Semantic IR
+ Capability Analyzer + Strategy Planner + renderer CQL real, sem validacao contra servidor)."""

from __future__ import annotations

from .base import TargetStyleGenerator, register_target_style


class CassandraTargetStyle(TargetStyleGenerator):
    database = "cassandra"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "from cassandra.cluster import Cluster"
        if language in ("javascript", "typescript"):
            return "const cassandra = require('cassandra-driver');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra cassandra.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"Cluster([{dsn_expr_text}]).connect()"
        if language in ("javascript", "typescript"):
            return f"new cassandra.Client({{ contactPoints: [{dsn_expr_text}] }})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra cassandra.")


class ScyllaDbTargetStyle(CassandraTargetStyle):
    database = "scylladb"


register_target_style(CassandraTargetStyle())
register_target_style(ScyllaDbTargetStyle())
