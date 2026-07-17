"""Relatorios da camada semantica — cada `SemanticAnalysisEntry` amarra UMA operacao ao veredito de
capacidade e a decisao de estrategia que ela recebeu, e `render_reports()` gera os 7 relatorios em
markdown a partir dessa lista (nunca inventa dado que nao esta nas entries)."""

from __future__ import annotations

from dataclasses import dataclass

from .capabilities import FeatureSet, get_feature_set
from .capability_analyzer import CapabilityVerdict, Verdict
from .operations import SemanticOperation
from .strategy_planner import Strategy, StrategyDecision


@dataclass
class SemanticAnalysisEntry:
    label: str  # identificador legivel (ex: "users.find() -> orders lookup")
    operation: SemanticOperation
    verdict: CapabilityVerdict
    decision: StrategyDecision


def _operation_summary(operation: SemanticOperation) -> str:
    data = operation.to_dict()
    kind = data.get("kind", "?")
    target = data.get("entity") or data.get("collection") or data.get("table") or data.get("index") or data.get("key_pattern") or "?"
    return f"{kind} em `{target}`"


def render_semantic_analysis_report(entries: list[SemanticAnalysisEntry]) -> str:
    lines = ["# Analise Semantica", ""]
    for entry in entries:
        lines.append(f"## {entry.label}")
        lines.append(f"- Operacao: {_operation_summary(entry.operation)}")
        lines.append(f"- Veredito de capacidade: `{entry.verdict.verdict.value}`")
        lines.append(f"- Estrategia: `{entry.decision.strategy.value}` (confianca {entry.decision.confidence:.2f})")
        lines.append("")
    return "\n".join(lines)


def render_capabilities_report(databases: list[str]) -> str:
    lines = ["# Relatorio de Capacidades", "", "| Banco | Feature | Suportado |", "|---|---|---|"]
    for db in databases:
        fs: FeatureSet = get_feature_set(db)
        for feature, value in fs.to_dict().items():
            if feature == "notes":
                continue
            lines.append(f"| {db} | {feature} | {'sim' if value else 'nao'} |")
        for note in fs.notes:
            lines.append(f"| {db} | _nota_ | {note} |")
    return "\n".join(lines)


def render_planner_report(entries: list[SemanticAnalysisEntry]) -> str:
    lines = ["# Relatorio do Planner", ""]
    by_strategy: dict[str, list[SemanticAnalysisEntry]] = {}
    for entry in entries:
        by_strategy.setdefault(entry.decision.strategy.value, []).append(entry)
    for strategy, group in sorted(by_strategy.items()):
        lines.append(f"## {strategy} ({len(group)})")
        for entry in group:
            lines.append(f"- {entry.label}: {entry.decision.reason}")
        lines.append("")
    return "\n".join(lines)


def render_unsupported_features_report(entries: list[SemanticAnalysisEntry]) -> str:
    unsupported = [e for e in entries if e.verdict.verdict in (Verdict.UNSUPPORTED, Verdict.BLOCKED)]
    lines = ["# Recursos Nao Suportados", ""]
    if not unsupported:
        lines.append("Nenhum recurso sem suporte identificado nesta analise.")
        return "\n".join(lines)
    for entry in unsupported:
        lines.append(f"- **{entry.label}**: {entry.verdict.reason} (faltando: {', '.join(entry.verdict.missing_features)})")
    return "\n".join(lines)


def render_manual_review_report(entries: list[SemanticAnalysisEntry]) -> str:
    review = [e for e in entries if e.decision.strategy == Strategy.MANUAL_REVIEW]
    lines = ["# Itens que Exigem Revisao Manual", ""]
    if not review:
        lines.append("Nenhum item pendente de revisao manual nesta analise.")
        return "\n".join(lines)
    for entry in review:
        lines.append(f"- **{entry.label}**: {entry.decision.reason}")
        if entry.decision.alternatives_considered:
            lines.append(f"  - Alternativas consideradas: {', '.join(entry.decision.alternatives_considered)}")
    return "\n".join(lines)


def render_risk_analysis_report(entries: list[SemanticAnalysisEntry]) -> str:
    lines = ["# Analise de Riscos", ""]
    any_risk = False
    for entry in entries:
        if not entry.decision.risks:
            continue
        any_risk = True
        lines.append(f"## {entry.label}")
        for risk in entry.decision.risks:
            lines.append(f"- {risk}")
        lines.append("")
    if not any_risk:
        lines.append("Nenhum risco registrado nesta analise.")
    return "\n".join(lines)


def render_strategy_selection_report(entries: list[SemanticAnalysisEntry]) -> str:
    lines = ["# Selecao de Estrategia", "", "| Operacao | Estrategia | Confianca | Motivo |", "|---|---|---|---|"]
    for entry in entries:
        reason = entry.decision.reason.replace("|", "\\|")
        lines.append(f"| {entry.label} | {entry.decision.strategy.value} | {entry.decision.confidence:.2f} | {reason} |")
    return "\n".join(lines)


def render_all_reports(entries: list[SemanticAnalysisEntry], *, databases: list[str]) -> dict[str, str]:
    return {
        "semantic-analysis.md": render_semantic_analysis_report(entries),
        "capabilities-report.md": render_capabilities_report(databases),
        "planner-report.md": render_planner_report(entries),
        "unsupported-features.md": render_unsupported_features_report(entries),
        "manual-review.md": render_manual_review_report(entries),
        "risk-analysis.md": render_risk_analysis_report(entries),
        "strategy-selection.md": render_strategy_selection_report(entries),
    }


__all__ = [
    "SemanticAnalysisEntry",
    "render_semantic_analysis_report",
    "render_capabilities_report",
    "render_planner_report",
    "render_unsupported_features_report",
    "render_manual_review_report",
    "render_risk_analysis_report",
    "render_strategy_selection_report",
    "render_all_reports",
]
