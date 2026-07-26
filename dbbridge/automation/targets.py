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
    if profile is not None:
        return profile.model
    # `TARGET_PROFILES` acima e deliberadamente restrito ao catalogo comercial (ver
    # `automation/capabilities.py` e o teste-guarda `test_capability_matrix_does_not_advertise_
    # unvalidated_targets`) — mas o registro mais amplo do `eject` (`refactor/capabilities.py`, ~21
    # bancos) ja sabe a familia semantica correta de cada um. Sem este fallback, `--to neo4j`/
    # `--to cassandra`/etc. caiam silenciosamente em DataModel.RELATIONAL (default abaixo) e
    # `_plan_relational` respondia com uma mensagem enganosa ("target relacional ainda nao tem
    # renderer") para um banco que na verdade e grafo/wide-column/document e tem parser/blueprint
    # reais — nao muda nenhuma capacidade comercial, so corrige o roteamento pro planejador certo.
    from ..refactor.capabilities import get_database_capabilities

    caps = get_database_capabilities(target)
    if caps is not None:
        return caps.family
    return DataModel.RELATIONAL


def known_targets() -> list[str]:
    return sorted(p.name for p in TARGET_PROFILES)
