"""Base compartilhada dos dialetos "estrutura preparada, não implementados ainda" (mysql, sqlserver
nesta fase — ver README.md/ENTREGA do projeto pra fases). Registrar um stub (em vez de simplesmente
não registrar nada) permite que `available_parsers()`/`available_renderers()` e a CLI mostrem esses
dialetos como "conhecidos, ainda não implementados" com uma mensagem clara — melhor experiência que
um erro genérico de "dialeto desconhecido"."""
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
            f"Estrutura do módulo já existe em dialects/{self.name}.py — ver README.md/ROADMAP.")


class NotImplementedDialectRenderer(DialectRenderer):
    def __init__(self, name: str, phase: str):
        self.name = name
        self._phase = phase

    def render_schema(self, schema) -> RenderResult:
        raise NotImplementedError(
            f"Renderer do dialeto '{self.name}' ainda não implementado (planejado pra {self._phase}). "
            f"Estrutura do módulo já existe em dialects/{self.name}.py — ver README.md/ROADMAP.")
