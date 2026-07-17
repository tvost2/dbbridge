"""Consultas de conveniencia sobre um `ProjectPersistenceIR` ja montado — usadas pelo `planner.py`
e pelos relatorios da CLI. A deteccao BRUTA (arquivo por arquivo) mora em `scanner.py`/`languages/`;
aqui e so leitura/derivacao sobre o resultado ja pronto, pra nao duplicar a varredura."""

from __future__ import annotations

from collections import Counter

from .capabilities import SupportLevel, get_database_capabilities
from .models import ProjectPersistenceIR


def detect_source_databases(ir: ProjectPersistenceIR) -> tuple[str, ...]:
    return ir.source_databases


def detect_primary_source_database(ir: ProjectPersistenceIR) -> str | None:
    """A origem mais provavel quando ha mais de uma (ex: projeto migrando aos poucos) — a que
    aparece em mais `connection_sites`, empate desfeito pela ordem alfabetica pra ser deterministico."""
    counts = Counter(c.source_database for c in ir.connection_sites if c.source_database)
    if not counts:
        return None
    max_count = max(counts.values())
    candidates = sorted(db for db, n in counts.items() if n == max_count)
    return candidates[0]


def is_dbbridge_present(ir: ProjectPersistenceIR) -> bool:
    return any(c.style == "dbbridge_compat" for c in ir.connection_sites) or any(
        d.role == "dbbridge" for d in ir.dependency_sites
    )


def unsupported_database_names(ir: ProjectPersistenceIR) -> tuple[str, ...]:
    return tuple(sorted({u.database for u in ir.unsupported_sites}))


def target_support_level(ir: ProjectPersistenceIR) -> SupportLevel:
    caps = get_database_capabilities(ir.target_database)
    return caps.level if caps else SupportLevel.UNSUPPORTED


__all__ = [
    "detect_source_databases",
    "detect_primary_source_database",
    "is_dbbridge_present",
    "unsupported_database_names",
    "target_support_level",
]
