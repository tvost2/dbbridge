"""Matriz comercial de capacidades por target.

Esta camada e deliberadamente conservadora: ela descreve o que a DBBridgeKit consegue fazer hoje,
o que so existe como blueprint seguro e o que ainda precisa de adaptador real antes de qualquer
uso em producao.

Todo campo é derivado MECANICAMENTE do registro único de verdade
(`refactor/capabilities.py::DATABASE_REGISTRY`) — esta camada não mantém uma segunda cópia escrita
à mão de "qual banco faz o quê". Antes desta versão, esta camada cobria só 4 bancos hardcoded
(sqlite/postgres/mysql/mongodb) enquanto o registro principal já cobria ~21 — nenhum bug de
divergência chegou a existir aqui só porque a lista era pequena demais pra divergir, mas o mesmo
padrão (duas fontes de verdade descrevendo o mesmo banco) foi exatamente a causa do bug real
corrigido em `refactor/capabilities.py` nesta sessão (ver `docs/limitations.md`). Ampliar pra todo
o catálogo através de uma derivação mecânica (sem lista de nomes hardcoded) evita reintroduzir essa
classe de bug."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.errors import SUPPORTED_ERROR_TARGETS
from ..core.types import DataModel
from ..refactor.capabilities import DATABASE_REGISTRY, DatabaseCapabilities, SupportLevel, level_at_least


@dataclass(frozen=True)
class TargetCapability:
    name: str
    model: DataModel
    aliases: tuple[str, ...] = ()
    parser: bool = False
    renderer: bool = False
    blueprint: bool = False
    simulation: bool = False
    apply_schema: bool = False
    data_migration: bool = False
    code_migration: bool = False
    error_translation: bool = False
    production_ready: bool = False
    commercial_tier: str = "blueprint"
    status: str = "blocked"
    evidence: tuple[str, ...] = ()
    next_action: str = ""
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "model": self.model.value,
            "aliases": list(self.aliases),
            "parser": self.parser,
            "renderer": self.renderer,
            "blueprint": self.blueprint,
            "simulation": self.simulation,
            "apply_schema": self.apply_schema,
            "data_migration": self.data_migration,
            "code_migration": self.code_migration,
            "error_translation": self.error_translation,
            "production_ready": self.production_ready,
            "commercial_tier": self.commercial_tier,
            "status": self.status,
            "evidence": list(self.evidence),
            "next_action": self.next_action,
            "notes": list(self.notes),
        }


@dataclass(frozen=True)
class CapabilityMatrix:
    targets: list[TargetCapability]
    safety_policy: tuple[str, ...] = (
        "NoSQL apply em producao fica bloqueado ate existir adaptador validado por destino.",
        "Casos com perda semantica, trigger/procedure ou relacao ambigua exigem revisao humana.",
        "A camada de IA pode sugerir decisoes, mas nao substitui os gates deterministicos de seguranca.",
    )

    def to_dict(self) -> dict:
        return {
            "targets": [target.to_dict() for target in self.targets],
            "safety_policy": list(self.safety_policy),
        }


def _commercial_tier(*, production_ready: bool, simulation: bool, blueprint: bool) -> str:
    if production_ready:
        return "commercial_core"
    if simulation:
        return "commercial_simulation"
    if blueprint:
        return "commercial_ddl"
    return "blueprint"


def target_capability(caps: DatabaseCapabilities) -> TargetCapability:
    """Deriva a capacidade comercial mecanicamente do registro real — nenhum campo aqui é uma
    opinião nova, cada um reflete um campo já verificado/testado de `DatabaseCapabilities` (ou,
    pra `error_translation`, o registro real e único em `core/errors.py::SUPPORTED_ERROR_TARGETS`,
    que cobre tanto os dialetos SQL via `compat/runtime.py` quanto NoSQL via os simulation
    executors — nunca uma segunda lista mantida à mão aqui)."""
    error_translation = caps.name in SUPPORTED_ERROR_TARGETS
    simulation = level_at_least(caps.level, SupportLevel.REWRITE_SUPPORTED) and caps.validation
    production_ready = caps.level == SupportLevel.FULLY_SUPPORTED and caps.production_apply
    blueprint = level_at_least(caps.level, SupportLevel.BLUEPRINT_ONLY)

    return TargetCapability(
        name=caps.name,
        model=caps.family,
        aliases=caps.aliases,
        parser=caps.analyze,
        renderer=caps.analyze,
        blueprint=blueprint,
        simulation=simulation,
        apply_schema=caps.schema_migration,
        data_migration=caps.data_migration,
        code_migration=caps.rewrite,
        error_translation=error_translation,
        production_ready=production_ready,
        commercial_tier=_commercial_tier(production_ready=production_ready, simulation=simulation, blueprint=blueprint),
        status=caps.level.value,
        evidence=("unit_tests", "round_trip_ddl") if caps.analyze else (),
        # Reaproveita o MESMO texto de `limitations` já escrito e mantido em
        # `refactor/capabilities.py` pra este banco — nunca duplica/inventa uma segunda descrição.
        next_action=caps.limitations[0] if caps.limitations else "Sem observação adicional registrada.",
        notes=caps.limitations[1:],
    )


def build_capability_matrix() -> CapabilityMatrix:
    return CapabilityMatrix([target_capability(caps) for caps in DATABASE_REGISTRY.values()])
