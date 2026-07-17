"""Relatório executivo — pega o `RecommendationReport` já calculado por `refactor/recommend.py`
(nunca recalcula/traduz o schema de novo) e produz uma apresentação polida pra UM candidato
específico: resumo, estatísticas, score, compatibilidade, riscos, itens convertidos/parciais/não
convertidos, e duas estimativas categóricas (complexidade, esforço manual) — NUNCA um número de
horas/tempo fabricado (ver `_complexity_tier`/`_manual_effort_tier` pra o motivo e a fórmula exata,
sempre documentada, nunca escondida atrás de uma aparência de precisão que os dados não sustentam).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .recommend import RecommendationReport, TargetScore


@dataclass
class ExecutiveReport:
    title: str
    summary: str
    source_dialect: str
    target: str
    is_most_recommended: bool
    is_easiest_migration: bool
    score: float
    support_level: str
    estimated_conversion_pct: float
    total_constructs: int
    converted_items: int
    partially_converted_items: int
    not_converted_items: int
    ambiguous_items: int
    risks: list[str] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)
    ambiguities: list[str] = field(default_factory=list)
    complexity_tier: str = ""
    complexity_reason: str = ""
    manual_effort_tier: str = ""
    manual_effort_reason: str = ""
    recommendations: list[str] = field(default_factory=list)
    alternative_note: str | None = None

    def to_dict(self) -> dict:
        return {
            "title": self.title,
            "summary": self.summary,
            "source_dialect": self.source_dialect,
            "target": self.target,
            "is_most_recommended": self.is_most_recommended,
            "is_easiest_migration": self.is_easiest_migration,
            "score": round(self.score, 1),
            "support_level": self.support_level,
            "estimated_conversion_pct": round(self.estimated_conversion_pct, 1),
            "total_constructs": self.total_constructs,
            "converted_items": self.converted_items,
            "partially_converted_items": self.partially_converted_items,
            "not_converted_items": self.not_converted_items,
            "ambiguous_items": self.ambiguous_items,
            "risks": self.risks,
            "blockers": self.blockers,
            "ambiguities": self.ambiguities,
            "complexity_tier": self.complexity_tier,
            "complexity_reason": self.complexity_reason,
            "manual_effort_tier": self.manual_effort_tier,
            "manual_effort_reason": self.manual_effort_reason,
            "recommendations": self.recommendations,
            "alternative_note": self.alternative_note,
        }


def _complexity_tier(candidate: TargetScore) -> tuple[str, str]:
    """Categórico, nunca uma duração fabricada — DBBridge não tem dado histórico real de quanto
    tempo uma migração leva (dependeria de fatores fora do schema: equipe, ambiente, dados reais),
    então qualquer número de horas seria inventado. A fórmula é simples e sempre exposta: proporção
    de constructs com algum finding (parcial+incompatível+ambíguo) sobre o total."""
    total = candidate.total_constructs
    issues = candidate.compatibility.partial + candidate.compatibility.incompatible + candidate.compatibility.ambiguous
    if total == 0 or issues == 0:
        return "baixa", "Nenhum construct do schema precisou de revisão manual."
    ratio = issues / total
    if ratio < 0.25:
        return "média", f"{issues} de {total} constructs ({ratio:.0%}) precisam de revisão manual."
    return "alta", f"{issues} de {total} constructs ({ratio:.0%}) precisam de revisão manual."


def _manual_effort_tier(candidate: TargetScore) -> tuple[str, str]:
    """Categórico também, baseado especificamente em incompatíveis+ambíguos (os dois tipos que
    exigem uma DECISÃO humana, não só uma checagem — parcial já tem uma tradução aplicada, só com
    fidelidade reduzida)."""
    hard = candidate.compatibility.incompatible + candidate.compatibility.ambiguous
    if hard == 0:
        return "baixo", "Nenhum bloqueador ou ambiguidade encontrado — revisão de confirmação apenas."
    if hard <= 2:
        return "médio", f"{hard} item(ns) exigem decisão humana (bloqueador ou ambiguidade)."
    return "alto", f"{hard} itens exigem decisão humana (bloqueador ou ambiguidade)."


def _recommendations_for(candidate: TargetScore) -> list[str]:
    recs: list[str] = []
    if candidate.compatibility.blockers:
        recs.append(
            f"Revisar manualmente os {len(candidate.compatibility.blockers)} bloqueador(es) antes de "
            "prosseguir — construções não reconhecidas pelo parser exigem tradução manual."
        )
    if candidate.compatibility.ambiguities:
        recs.append(
            f"Confirmar a intenção original dos {len(candidate.compatibility.ambiguities)} item(ns) "
            "ambíguo(s) antes de aplicar o schema gerado — a tradução automática não teve certeza "
            "suficiente pra decidir sozinha."
        )
    if candidate.alternative_note:
        recs.append(candidate.alternative_note)
    recs.append(
        "Nenhuma migração deve ser aplicada automaticamente em produção sem validação prévia contra "
        "um ambiente de teste real — este relatório descreve um plano, não uma execução."
    )
    return recs


def build_executive_report(report: RecommendationReport, *, target: str | None = None) -> ExecutiveReport:
    """`target=None` usa `report.most_recommended`. Lança `ValueError` se `target` não estiver
    entre os candidatos do `report` (nunca gera um relatório pra um banco que não foi comparado)."""
    resolved_target = target or report.most_recommended
    candidate = next((c for c in report.candidates if c.target == resolved_target), None)
    if candidate is None:
        raise ValueError(f"'{resolved_target}' não está entre os candidatos deste relatório de recomendação.")

    complexity_tier, complexity_reason = _complexity_tier(candidate)
    effort_tier, effort_reason = _manual_effort_tier(candidate)

    summary = (
        f"Migrar de {report.source_dialect} para {candidate.target}: "
        f"{candidate.estimated_conversion_pct:.0f}% do schema converte automaticamente sem revisão "
        f"(nível de suporte do DBBridge: {candidate.support_level}). "
        f"Complexidade estimada: {complexity_tier}. Esforço manual estimado: {effort_tier}."
    )

    return ExecutiveReport(
        title=f"Relatório executivo — {report.source_dialect} → {candidate.target}",
        summary=summary,
        source_dialect=report.source_dialect,
        target=candidate.target,
        is_most_recommended=candidate.target == report.most_recommended,
        is_easiest_migration=candidate.target == report.easiest_migration,
        score=candidate.score,
        support_level=candidate.support_level,
        estimated_conversion_pct=candidate.estimated_conversion_pct,
        total_constructs=candidate.total_constructs,
        converted_items=candidate.compatibility.compatible,
        partially_converted_items=candidate.compatibility.partial,
        not_converted_items=candidate.compatibility.incompatible,
        ambiguous_items=candidate.compatibility.ambiguous,
        risks=candidate.risks,
        blockers=candidate.compatibility.blockers,
        ambiguities=candidate.compatibility.ambiguities,
        complexity_tier=complexity_tier,
        complexity_reason=complexity_reason,
        manual_effort_tier=effort_tier,
        manual_effort_reason=effort_reason,
        recommendations=_recommendations_for(candidate),
        alternative_note=candidate.alternative_note,
    )


def render_markdown(report: ExecutiveReport) -> str:
    lines = [
        f"# {report.title}",
        "",
        "## Resumo",
        "",
        report.summary,
        "",
        "## Estatísticas",
        "",
        f"- **Score**: {report.score:.1f}/100",
        f"- **Nível de suporte**: {report.support_level}",
        f"- **% de conversão estimada**: {report.estimated_conversion_pct:.1f}%",
        f"- **Total de constructs do schema**: {report.total_constructs}",
        f"- **Convertidos sem revisão**: {report.converted_items}",
        f"- **Convertidos parcialmente** (fidelidade reduzida): {report.partially_converted_items}",
        f"- **Não convertidos** (construção não reconhecida): {report.not_converted_items}",
        f"- **Ambíguos** (intenção original incerta): {report.ambiguous_items}",
        "",
        "## Complexidade e esforço",
        "",
        f"- **Complexidade estimada**: {report.complexity_tier} — {report.complexity_reason}",
        f"- **Esforço manual estimado**: {report.manual_effort_tier} — {report.manual_effort_reason}",
        "",
    ]

    if report.blockers:
        lines += ["## Itens bloqueados", ""]
        lines += [f"- {b}" for b in report.blockers]
        lines.append("")

    if report.ambiguities:
        lines += ["## Ambiguidades", ""]
        lines += [f"- {a}" for a in report.ambiguities]
        lines.append("")

    if report.risks:
        lines += ["## Riscos", ""]
        lines += [f"- {r}" for r in report.risks]
        lines.append("")

    lines += ["## Recomendações", ""]
    lines += [f"- {r}" for r in report.recommendations]
    lines.append("")

    badges = []
    if report.is_most_recommended:
        badges.append("mais recomendado")
    if report.is_easiest_migration:
        badges.append("mais fácil de migrar")
    if badges:
        lines += ["## Selo", "", f"Este alvo é: {', '.join(badges)}.", ""]

    return "\n".join(lines)


__all__ = ["ExecutiveReport", "build_executive_report", "render_markdown"]
