"""Base para dialetos experimentais nao registrados no catalogo comercial."""

from __future__ import annotations

from ..core.parser import DialectParser, ParseResult
from ..core.renderer import DialectRenderer, RenderResult


class NotImplementedDialectParser(DialectParser):
    def __init__(self, name: str, phase: str):
        self.name = name
        self._phase = phase

    def parse(self, sql: str) -> ParseResult:
        raise NotImplementedError(
            f"Parser do dialeto '{self.name}' ainda não implementado (planejado pra {self._phase}). "
            f"Estrutura do módulo já existe em dialects/{self.name}.py — ver README.md/ROADMAP."
        )


class NotImplementedDialectRenderer(DialectRenderer):
    def __init__(self, name: str, phase: str):
        self.name = name
        self._phase = phase

    def render_schema(self, schema) -> RenderResult:
        raise NotImplementedError(
            f"Renderer do dialeto '{self.name}' ainda não implementado (planejado pra {self._phase}). "
            f"Estrutura do módulo já existe em dialects/{self.name}.py — ver README.md/ROADMAP."
        )
