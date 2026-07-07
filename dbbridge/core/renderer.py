"""Contrato base do renderer: todo dialeto implementa `DialectRenderer.render_schema(schema) -> str`,
convertendo a IR de volta pra DDL do dialeto destino. Onde a IR não tem informação suficiente pra
gerar algo seguro (ex: Trigger — corpo é texto bruto do dialeto ORIGEM, quase sempre incompatível
com o destino), o renderer devolve isso como uma `RenderFinding` REVIEW_REQUIRED em vez de copiar
o texto original cegamente (isso seria "inventar tradução perigosa").
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from .ir import Schema
from .types import Ambiguity


@dataclass
class RenderFinding:
    kind: Ambiguity
    target: str  # nome da tabela/view/trigger afetada
    reason: str


@dataclass
class RenderResult:
    sql: str
    findings: list[RenderFinding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return len(self.findings) == 0


class DialectRenderer(ABC):
    name: str

    @abstractmethod
    def render_schema(self, schema: Schema) -> RenderResult:
        raise NotImplementedError


_RENDERERS: dict[str, DialectRenderer] = {}


def register_renderer(dialect: str, renderer: DialectRenderer) -> None:
    _RENDERERS[dialect] = renderer


def get_renderer(dialect: str) -> DialectRenderer:
    try:
        return _RENDERERS[dialect]
    except KeyError:
        raise ValueError(f"Dialeto sem renderer registrado: {dialect!r}. "
                          f"Disponíveis: {sorted(_RENDERERS)}") from None


def available_renderers() -> list[str]:
    return sorted(_RENDERERS)
