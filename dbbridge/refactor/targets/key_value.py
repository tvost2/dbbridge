"""Estilo native-driver pra Redis — nivel `partial` (Semantic IR + Capability Analyzer + Strategy
Planner + schema-as-code real, sem validacao contra servidor). DynamoDB continua sem gerador
concreto — cai no `UnsupportedTargetStyleGenerator` generico de `base.py`."""

from __future__ import annotations

from .base import TargetStyleGenerator, register_target_style


class RedisTargetStyle(TargetStyleGenerator):
    database = "redis"

    def native_import(self, language: str) -> str | None:
        if language == "python":
            return "import redis"
        if language in ("javascript", "typescript"):
            return "const Redis = require('ioredis');"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra redis.")

    def native_connect_expression(self, language: str, dsn_expr_text: str) -> str:
        if language == "python":
            return f"redis.Redis.from_url({dsn_expr_text})"
        if language in ("javascript", "typescript"):
            return f"new Redis({dsn_expr_text})"
        raise NotImplementedError(f"Linguagem '{language}' sem template nativo pra redis.")


register_target_style(RedisTargetStyle())
