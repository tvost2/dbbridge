"""Matriz comercial de capacidades por target.

Esta camada e deliberadamente conservadora: ela descreve o que a DBBridgeKit consegue fazer hoje,
o que so existe como blueprint seguro e o que ainda precisa de adaptador real antes de qualquer
uso em producao.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.renderer import available_renderers
from ..core.types import DataModel
from .targets import TARGET_PROFILES, TargetProfile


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


def _relational_capability(profile: TargetProfile) -> TargetCapability:
    renderers = set(available_renderers())
    common_sql = profile.name in renderers
    # MySQL entrou pro Compatibility Mode em tempo real (compat/runtime.py::connect(), via
    # pymysql) na mesma leva que ganhou tradução de erro — deixou de ser só DDL/schema.
    core_runtime = profile.name in {"sqlite", "postgres", "mysql"}
    status = "production_core" if core_runtime else "ddl_supported"
    tier = "commercial_core" if core_runtime else "commercial_ddl"
    return TargetCapability(
        name=profile.name,
        model=profile.model,
        aliases=profile.aliases,
        parser=common_sql,
        renderer=common_sql,
        blueprint=True,
        simulation=core_runtime,
        apply_schema=core_runtime,
        data_migration=core_runtime,
        code_migration=core_runtime,
        error_translation=common_sql,
        production_ready=core_runtime,
        commercial_tier=tier,
        status=status,
        evidence=("unit_tests", "round_trip_ddl") if common_sql else (),
        next_action="Adicionar driver/runtime e testes de integracao para aplicacao real."
        if not core_runtime
        else "Validar DSN do cliente e rodar shadow migration antes do cutover.",
        notes=(),
    )


def _mongodb_capability(profile: TargetProfile) -> TargetCapability:
    return TargetCapability(
        name=profile.name,
        model=profile.model,
        aliases=profile.aliases,
        parser=True,
        renderer=True,
        blueprint=True,
        simulation=True,
        apply_schema=False,
        data_migration=False,
        code_migration=True,
        error_translation=True,
        production_ready=False,
        commercial_tier="commercial_simulation",
        status="simulation_ready",
        evidence=("unit_tests", "optional_integration_test", "pymongo_simulation"),
        next_action="Implementar migracao incremental e cutover controlado antes de liberar apply NoSQL.",
        notes=("Simulacao usa database temporario e remove por padrao.",),
    )


def _blueprint_only_capability(profile: TargetProfile) -> TargetCapability:
    return TargetCapability(
        name=profile.name,
        model=profile.model,
        aliases=profile.aliases,
        blueprint=True,
        commercial_tier="blueprint",
        status="adapter_required",
        evidence=("semantic_blueprint",),
        next_action=f"Implementar adaptador real de simulacao/validacao para {profile.name}.",
        notes=("Plano semantico e bloqueio seguro existem; execucao real ainda nao.",),
    )


def target_capability(profile: TargetProfile) -> TargetCapability:
    if profile.model == DataModel.RELATIONAL:
        return _relational_capability(profile)
    if profile.name == "mongodb":
        return _mongodb_capability(profile)
    return _blueprint_only_capability(profile)


def build_capability_matrix() -> CapabilityMatrix:
    return CapabilityMatrix([target_capability(profile) for profile in TARGET_PROFILES])
