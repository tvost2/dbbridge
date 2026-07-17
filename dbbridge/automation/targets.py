"""Catalogo de bancos/targets conhecidos.

O catalogo nao promete suporte completo. Ele permite que a automacao reconheca a familia semantica
do destino, use adaptadores implementados quando existirem e bloqueie com mensagem clara quando
faltarem parser/renderer/projetor.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..core.types import DataModel


@dataclass(frozen=True)
class TargetProfile:
    name: str
    model: DataModel
    implemented: bool
    aliases: tuple[str, ...] = ()
    capabilities: dict | None = None


TARGET_PROFILES = [
    TargetProfile("sqlite", DataModel.RELATIONAL, True, ("sqlite3",)),
    TargetProfile("postgres", DataModel.RELATIONAL, True, ("postgresql", "pg")),
    TargetProfile("mysql", DataModel.RELATIONAL, True, ("mariadb",)),
    TargetProfile(
        "mongodb",
        DataModel.DOCUMENT,
        # `implemented=True`: tem adaptador de SIMULACAO real (automation/mongodb.py, PyMongo de
        # verdade) — deixou de ser "sem adaptador nenhum". `executable=False` logo abaixo continua
        # correto e é o gate SEPARADO que importa de verdade: aplicação real em produção continua
        # bloqueada até existir cutover validado (ver planner.py::_plan_document, executor.py).
        True,
        ("mongo",),
        {
            "discovered": True,
            "parsed": True,
            "planned": True,
            "rendered": True,
            "executable": False,
            "simulation_supported": True,
            "data_migration_supported": False,
            "code_migration_supported": True,
            "integration_tested": True,
            "verified": False,
            "production_ready": False,
        },
    ),
]


def get_target_profile(target: str) -> TargetProfile | None:
    normalized = target.lower().replace("-", "").replace("_", "")
    for profile in TARGET_PROFILES:
        names = (profile.name, *profile.aliases)
        if normalized in {n.lower().replace("-", "").replace("_", "") for n in names}:
            return profile
    return None


def infer_data_model(target: str, requested: DataModel | str = "auto") -> DataModel:
    if isinstance(requested, DataModel):
        return requested
    if requested != "auto":
        return DataModel(requested)
    profile = get_target_profile(target)
    return profile.model if profile else DataModel.RELATIONAL


def known_targets() -> list[str]:
    return sorted(p.name for p in TARGET_PROFILES)
