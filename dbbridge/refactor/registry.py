"""Fachada central do `eject` — um so lugar pra perguntar "o que sei fazer com esse banco/
linguagem/framework?", combinando `capabilities.py` (nivel de suporte), `languages/` (adaptadores
de linguagem), `frameworks/` (deteccao) e `targets/` (geradores de estilo). Existe especificamente
pra nao repetir o bug ja corrigido nesta base uma vez (MongoDB com flags contraditorias em dois
arquivos): qualquer consumidor (CLI, `ejector.py`, testes) deve perguntar AQUI, nunca reconstruir a
verdade lendo os submodulos direto.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import frameworks as _frameworks  # noqa: F401 - garante registro
from . import languages as _languages  # noqa: F401 - garante registro
from . import targets as _targets  # noqa: F401 - garante registro
from .capabilities import DatabaseCapabilities, SupportLevel, get_database_capabilities, known_databases
from .frameworks.base import known_frameworks
from .languages.base import all_languages
from .targets.base import UnsupportedTargetStyleGenerator, get_target_style


@dataclass(frozen=True)
class DatabaseDescription:
    capabilities: DatabaseCapabilities
    has_rewrite_generator: bool

    def to_dict(self) -> dict:
        return {**self.capabilities.to_dict(), "has_rewrite_generator": self.has_rewrite_generator}


def describe_database(name: str) -> DatabaseDescription | None:
    caps = get_database_capabilities(name)
    if caps is None:
        return None
    generator = get_target_style(caps.name)
    return DatabaseDescription(capabilities=caps, has_rewrite_generator=not isinstance(generator, UnsupportedTargetStyleGenerator))


def known_language_names() -> list[str]:
    return sorted(adapter.name for adapter in all_languages())


def registry_summary() -> dict:
    databases: dict[str, dict] = {}
    for name in known_databases():
        description = describe_database(name)
        assert description is not None  # known_databases() so devolve nomes que describe_database resolve.
        databases[name] = description.to_dict()
    return {
        "databases": databases,
        "languages": known_language_names(),
        "frameworks": known_frameworks(),
    }


__all__ = ["DatabaseDescription", "SupportLevel", "describe_database", "known_language_names", "registry_summary"]
