"""Camada semantica — Semantic Operation IR, Capability Analyzer e Strategy Planner.

Pipeline obrigatorio (ver `docs/guide.md`):

    Parser especifico -> Semantic Operation IR -> Capability Analyzer -> Strategy Planner
    -> Renderer/Projector/Rewriter -> Validator

Nenhum modulo do projeto deve renderizar direto da saida de um parser sem passar por aqui —
`capability_analyzer.py` e quem decide SE o banco-alvo aguenta a operacao, `strategy_planner.py`
decide COMO (embed/reference/normalize/...), sempre com motivo/confianca/riscos registrados.
"""

from .capabilities import FeatureSet, get_feature_set
from .capability_analyzer import CapabilityVerdict, Verdict, analyze_operation
from .operations import (
    DocumentOperation,
    GraphOperation,
    KeyValueOperation,
    OperationKind,
    RelationalOperation,
    SearchOperation,
    SemanticOperation,
    WideColumnOperation,
)
from .reports import SemanticAnalysisEntry, render_all_reports
from .strategy_planner import Strategy, StrategyContext, StrategyDecision, plan_strategy

__all__ = [
    "FeatureSet",
    "get_feature_set",
    "CapabilityVerdict",
    "Verdict",
    "analyze_operation",
    "OperationKind",
    "RelationalOperation",
    "DocumentOperation",
    "GraphOperation",
    "SearchOperation",
    "KeyValueOperation",
    "WideColumnOperation",
    "SemanticOperation",
    "Strategy",
    "StrategyContext",
    "StrategyDecision",
    "plan_strategy",
    "SemanticAnalysisEntry",
    "render_all_reports",
]
