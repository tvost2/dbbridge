"""Orquestra o pipeline inteiro: SQL origem -> parser do dialeto origem -> IR -> renderer do dialeto
destino -> SQL destino. É o módulo que `cli.py translate`/`scan`/`patch` chamam — a única peça que
precisa saber que a pipeline tem essas 2 etapas; parsers/renderers continuam sem se conhecerem.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .ir import Schema
from .parser import ParseFinding, get_parser
from .renderer import RenderFinding, get_renderer


@dataclass
class TranslationResult:
    source_dialect: str
    target_dialect: str
    schema: Schema
    sql: str
    parse_findings: list[ParseFinding] = field(default_factory=list)
    render_findings: list[RenderFinding] = field(default_factory=list)

    @property
    def review_required(self) -> bool:
        return bool(self.parse_findings or self.render_findings)


def translate(sql: str, source_dialect: str, target_dialect: str) -> TranslationResult:
    """Ponto de entrada único da pipeline completa. Nunca lança por DDL não reconhecido — reporta via
    `parse_findings`/`render_findings` e devolve o que CONSEGUIU converter, marcando o resto."""
    parser = get_parser(source_dialect)
    renderer = get_renderer(target_dialect)

    parse_result = parser.parse(sql)
    render_result = renderer.render_schema(parse_result.schema)

    return TranslationResult(
        source_dialect=source_dialect,
        target_dialect=target_dialect,
        schema=parse_result.schema,
        sql=render_result.sql,
        parse_findings=parse_result.findings,
        render_findings=render_result.findings,
    )
