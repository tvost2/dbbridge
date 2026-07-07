"""Contrato base do parser: todo dialeto implementa `DialectParser.parse(sql) -> ParseResult`,
convertendo DDL do dialeto pra `Schema` (IR). Não é um parser SQL genérico de propósito — cada
dialeto reconhece SÓ o subconjunto de sintaxe que ele mesmo produz/aceita, e qualquer coisa que não
reconheça vira uma `Ambiguity` reportada, nunca uma adivinhação.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .ir import Schema
from .types import Ambiguity


@dataclass
class ParseFinding:
    kind: Ambiguity
    statement: str
    reason: str


@dataclass
class ParseResult:
    schema: Schema
    findings: list[ParseFinding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.findings) == 0


class DialectParser(ABC):
    """Uma instância por dialeto (ver dialects/sqlite.py, dialects/postgres.py)."""

    name: str

    @abstractmethod
    def parse(self, sql: str) -> ParseResult:
        """Recebe um script SQL (1+ statements) e devolve o Schema (IR) reconhecido, mais qualquer
        finding de statement não reconhecido (nunca lançar exceção pra DDL desconhecido — reportar)."""
        raise NotImplementedError


_PARSERS: dict[str, DialectParser] = {}


def register_parser(dialect: str, parser: DialectParser) -> None:
    _PARSERS[dialect] = parser


def get_parser(dialect: str) -> DialectParser:
    try:
        return _PARSERS[dialect]
    except KeyError:
        raise ValueError(f"Dialeto sem parser registrado: {dialect!r}. "
                          f"Disponíveis: {sorted(_PARSERS)}") from None


def available_parsers() -> list[str]:
    return sorted(_PARSERS)
