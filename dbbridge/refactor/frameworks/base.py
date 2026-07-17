"""Registro central de frameworks/drivers reconhecidos pelo `eject`.

Reaproveita o principio ja usado em `automation/code_analysis.py::FRAMEWORK_PATTERNS` (regex por
framework), mas em escopo bem mais amplo — inclui drivers nativos (DB-API, node drivers) alem dos
ORMs/query builders que aquele modulo ja cobre pro relatorio de prontidao do `auto`. Nao duplica: os
padroes de `code_analysis.py` continuam sendo a fonte de verdade pro relatorio de `auto`; este
registro e o usado pelo scanner do `eject` (escopo de deteccao diferente, mesmo principio).
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class FrameworkInfo:
    name: str
    ecosystem: str  # "python" | "javascript" | "typescript"
    category: str  # "driver" | "orm" | "query_builder" | "odm"
    pattern: re.Pattern
    primary_databases: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "ecosystem": self.ecosystem,
            "category": self.category,
            "primary_databases": list(self.primary_databases),
        }


FRAMEWORK_REGISTRY: dict[str, FrameworkInfo] = {}


def register_framework(info: FrameworkInfo) -> None:
    FRAMEWORK_REGISTRY[info.name] = info


def detect_frameworks(text: str, *, ecosystem: str | tuple[str, ...] | None = None) -> set[str]:
    allowed = (ecosystem,) if isinstance(ecosystem, str) else ecosystem
    found = set()
    for info in FRAMEWORK_REGISTRY.values():
        if allowed and info.ecosystem not in allowed:
            continue
        if info.pattern.search(text):
            found.add(info.name)
    return found


def known_frameworks() -> list[str]:
    return sorted(FRAMEWORK_REGISTRY)
