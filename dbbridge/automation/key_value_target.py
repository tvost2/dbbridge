"""Schema-as-code pra Redis — Redis nao tem DDL (e chave-valor puro), entao "renderizar schema" aqui
significa decidir a ESTRUTURA de chave e o TIPO de valor certo pra intencao semantica de cada
entidade, nao gerar comandos de criacao (nao existem). Ver `docs/guide.md`: cache -> string+TTL,
sessao -> hash+TTL, ranking -> sorted set, essas heuristicas sao INTENCIONAIS, nunca aplicadas
sem revisao humana (toda saida cai em `manual_review`, nunca em decisao automatica final).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint

_STRUCTURE_HINTS = {
    "session": ("hash", "sessao de usuario — TTL recomendado, um campo por atributo"),
    "cache": ("string", "valor serializado (JSON) com TTL — cache simples de leitura"),
    "rank": ("sorted_set", "ranking/leaderboard — score numerico, ZADD/ZRANGE"),
    "leaderboard": ("sorted_set", "ranking/leaderboard — score numerico, ZADD/ZRANGE"),
    "queue": ("list", "fila FIFO — LPUSH/RPOP"),
    "log": ("stream", "sequencia append-only de eventos — XADD/XREAD"),
    "event": ("stream", "sequencia append-only de eventos — XADD/XREAD"),
}
_DEFAULT_STRUCTURE = ("hash", "sem heuristica de nome reconhecida — hash generico, um campo por coluna")


@dataclass
class RedisKeySpec:
    entity: str
    key_pattern: str
    structure: str
    reason: str
    ttl_suggested: bool

    def to_dict(self) -> dict:
        return {
            "entity": self.entity,
            "key_pattern": self.key_pattern,
            "structure": self.structure,
            "reason": self.reason,
            "ttl_suggested": self.ttl_suggested,
        }


@dataclass
class KeyValueSchemaRendering:
    keys: list[RedisKeySpec] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"keys": [k.to_dict() for k in self.keys], "warnings": self.warnings}


def _structure_for(entity_name: str) -> tuple[str, str]:
    lowered = entity_name.lower()
    for hint, (structure, reason) in _STRUCTURE_HINTS.items():
        if hint in lowered:
            return structure, reason
    return _DEFAULT_STRUCTURE


def render_key_value_schema(blueprint: UniversalBlueprint) -> KeyValueSchemaRendering:
    keys: list[RedisKeySpec] = []
    warnings: list[str] = [
        "Toda estrutura sugerida aqui e uma INTENCAO semantica, nunca uma migracao automatica — "
        "Redis nao tem DDL; revisao humana e sempre necessaria antes de aplicar (manual_review)."
    ]

    for entity in blueprint.entities:
        fields = entity.get("fields", [])
        pk_fields = [f["name"] for f in fields if f.get("primary_key")] or ["id"]
        structure, reason = _structure_for(entity["name"])
        key_pattern = f"{entity['name']}:{{{'/'.join(pk_fields)}}}"
        keys.append(
            RedisKeySpec(
                entity=entity["name"],
                key_pattern=key_pattern,
                structure=structure,
                reason=reason,
                ttl_suggested=structure in ("string", "hash") and any(h in entity["name"].lower() for h in ("session", "cache")),
            )
        )

    return KeyValueSchemaRendering(keys=keys, warnings=warnings)


__all__ = ["RedisKeySpec", "KeyValueSchemaRendering", "render_key_value_schema"]
