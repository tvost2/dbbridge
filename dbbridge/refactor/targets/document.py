"""Estilo native-driver pra MongoDB — unico banco documental com `rewrite=True` em
`capabilities.py` (ver justificativa la: simulacao real ja existe, apply de producao nao)."""

from __future__ import annotations

from .base import TargetStyleGenerator, register_target_style


class MongoDbTargetStyle(TargetStyleGenerator):
    database = "mongodb"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "from pymongo import MongoClient"
        if language in ("javascript", "typescript"):
            return "const { MongoClient } = require('mongodb');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra mongodb.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"MongoClient({dsn_expr_text})"
        if language in ("javascript", "typescript"):
            return f"new MongoClient({dsn_expr_text})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra mongodb.")


register_target_style(MongoDbTargetStyle())
