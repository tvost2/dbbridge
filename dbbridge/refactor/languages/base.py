"""Contrato de linguagem do `eject` — cada linguagem suportada implementa isto pra participar do
scanner. Deliberadamente pequeno: a linguagem so precisa saber "quais arquivos sao meus" e "onde
estao os pontos de persistencia dentro de um arquivo meu"; decisao de planejamento e transformacao
moram em `planner.py`/`transformations/`, nao aqui.

Linguagens futuras (Java, C#, Go, PHP, Ruby, Rust) implementam a mesma classe — nenhuma delas
existe ainda nesta versao (ver `docs/guide.md`), so o contrato.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path

from ..models import ConfigurationReference, ConnectionReference, ModelReference, QueryReference


class LanguageAdapter(ABC):
    name: str
    file_extensions: tuple[str, ...]

    def matches_file(self, path: Path) -> bool:
        return path.suffix.lower() in self.file_extensions

    @abstractmethod
    def detect_frameworks(self, text: str) -> set[str]:
        """Nomes de framework/driver detectados no texto (chaves reconhecidas por
        `frameworks/*`) — nao precisa ser exaustivo, so o que este adaptador sabe reconhecer."""
        raise NotImplementedError

    @abstractmethod
    def find_connection_sites(self, path: Path, text: str) -> list[ConnectionReference]:
        raise NotImplementedError

    @abstractmethod
    def find_query_sites(self, path: Path, text: str) -> list[QueryReference]:
        raise NotImplementedError

    def find_model_sites(self, path: Path, text: str) -> list[ModelReference]:
        return []

    def find_configuration_sites(self, path: Path, text: str) -> list[ConfigurationReference]:
        return []


_LANGUAGES: dict[str, LanguageAdapter] = {}


def register_language(adapter: LanguageAdapter) -> None:
    _LANGUAGES[adapter.name] = adapter


def get_language(name: str) -> LanguageAdapter | None:
    return _LANGUAGES.get(name)


def all_languages() -> list[LanguageAdapter]:
    return list(_LANGUAGES.values())


def language_for_file(path: Path) -> LanguageAdapter | None:
    for adapter in _LANGUAGES.values():
        if adapter.matches_file(path):
            return adapter
    return None
