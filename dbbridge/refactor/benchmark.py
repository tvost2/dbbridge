"""Benchmark real de desempenho do motor DBBridge (parser/renderer/planner/recomendação) através
dos dialetos SQL suportados — mede tempo de parede (`time.perf_counter`) e pico de memória real
(`tracemalloc`), nunca uma estimativa ou número fabricado.

"Planner" aqui é o mesmo `core.planner.translate()` que já orquestra parse+render em produção —
medido tanto como pipeline completo quanto decomposto em parse/render isolados, reaproveitando os
mesmos `get_parser()`/`get_renderer()` que `translate()` já usa por baixo (nunca duplica lógica de
tradução, só instrumenta os dois passos separadamente pra decompor onde o tempo/memória vai).

"Complexidade" do schema é uma contagem real e documentada (tabelas + colunas + índices + foreign
keys, ver `_schema_complexity`), nunca uma nota subjetiva ou um tempo de conversão fabricado.
"""

from __future__ import annotations

import time
import tracemalloc
from dataclasses import dataclass, field
from typing import Callable, TypeVar

from ..core.ir import Schema
from ..core.parser import get_parser
from ..core.planner import translate
from ..core.renderer import get_renderer
from ..core.sql_lex import split_statements
from ..core.types import DataModel
from .capabilities import databases_by_family
from .recommend import recommend_targets

T = TypeVar("T")

_COMPLEXITY_FORMULA = "tabelas + colunas + índices + foreign keys (contagem real da IR do schema)"


def _schema_complexity(schema: Schema) -> int:
    total = 0
    for tbl in schema.tables:
        total += 1 + len(tbl.columns) + len(tbl.indexes) + len(tbl.foreign_keys)
    return total


def _measure(fn: Callable[[], T]) -> tuple[T, "StageBenchmark"]:
    tracemalloc.start()
    start = time.perf_counter()
    result = fn()
    elapsed_ms = (time.perf_counter() - start) * 1000
    _current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return result, StageBenchmark(time_ms=elapsed_ms, peak_memory_kb=peak / 1024)


@dataclass
class StageBenchmark:
    time_ms: float
    peak_memory_kb: float

    def to_dict(self) -> dict:
        return {"time_ms": round(self.time_ms, 4), "peak_memory_kb": round(self.peak_memory_kb, 2)}


@dataclass
class TargetBenchmark:
    target: str
    parser_stage: StageBenchmark
    renderer_stage: StageBenchmark
    planner_stage: StageBenchmark
    statements_rendered: int
    findings_count: int

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "parser_stage": self.parser_stage.to_dict(),
            "renderer_stage": self.renderer_stage.to_dict(),
            "planner_stage": self.planner_stage.to_dict(),
            "statements_rendered": self.statements_rendered,
            "findings_count": self.findings_count,
        }


@dataclass
class BenchmarkReport:
    source_dialect: str
    schema_complexity: int
    complexity_formula: str
    recommendation_stage: StageBenchmark
    targets: list[TargetBenchmark] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source_dialect": self.source_dialect,
            "schema_complexity": self.schema_complexity,
            "complexity_formula": self.complexity_formula,
            "recommendation_stage": self.recommendation_stage.to_dict(),
            "targets": [t.to_dict() for t in self.targets],
        }


def run_benchmark(source_sql: str, source_dialect: str, *, candidates: list[str] | None = None) -> BenchmarkReport:
    """Roda o mesmo schema de origem através de parser/renderer/planner pra cada dialeto candidato
    e através da recomendação completa uma única vez, medindo tempo e memória reais de cada etapa.

    `candidates=None` usa todo banco `DataModel.RELATIONAL` conhecido no registro de capacidades
    (mesmo default de `recommend_targets`), exceto o próprio dialeto de origem."""
    if candidates is None:
        candidate_names = [c.name for c in databases_by_family(DataModel.RELATIONAL) if c.name != source_dialect]
    else:
        candidate_names = [c for c in candidates if c != source_dialect]

    source_parser = get_parser(source_dialect)
    base_parse_result = source_parser.parse(source_sql)
    schema_complexity = _schema_complexity(base_parse_result.schema)

    targets: list[TargetBenchmark] = []
    for target in candidate_names:
        renderer = get_renderer(target)

        # Aquecimento não-medido: a PRIMEIRA chamada a um parser/renderer paga custo de import/
        # compilação de regex que não tem nada a ver com desempenho do dialeto em si — sem isto, o
        # primeiro alvo da lista sempre pareceria artificialmente mais lento que os seguintes.
        renderer.render_schema(base_parse_result.schema)

        render_result, renderer_stage = _measure(lambda: renderer.render_schema(base_parse_result.schema))

        target_parser = get_parser(target)
        target_parser.parse(render_result.sql)  # aquecimento, mesmo motivo do renderer acima
        _reparsed, parser_stage = _measure(lambda: target_parser.parse(render_result.sql))

        translate(source_sql, source_dialect, target)  # aquecimento
        _translation, planner_stage = _measure(lambda: translate(source_sql, source_dialect, target))

        targets.append(
            TargetBenchmark(
                target=target,
                parser_stage=parser_stage,
                renderer_stage=renderer_stage,
                planner_stage=planner_stage,
                statements_rendered=len(split_statements(render_result.sql)),
                findings_count=len(render_result.findings),
            )
        )

    recommend_targets(source_sql, source_dialect, candidates=candidate_names)  # aquecimento
    _report, recommendation_stage = _measure(lambda: recommend_targets(source_sql, source_dialect, candidates=candidate_names))

    return BenchmarkReport(
        source_dialect=source_dialect,
        schema_complexity=schema_complexity,
        complexity_formula=_COMPLEXITY_FORMULA,
        recommendation_stage=recommendation_stage,
        targets=targets,
    )


__all__ = ["BenchmarkReport", "StageBenchmark", "TargetBenchmark", "run_benchmark"]
