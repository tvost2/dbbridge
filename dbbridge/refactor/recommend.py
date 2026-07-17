"""Recomendação de melhor banco-alvo — dado um schema de origem, traduz de verdade contra cada
banco candidato (reaproveitando `core.planner.translate`, o mesmo pipeline parser->IR->renderer que
`dbbridge translate`/`plan` já usam) e produz um RANKING real, nunca uma opinião estática.

Escopo desta versão: só os dialetos SQL relacionais (`DataModel.RELATIONAL`) entram no ranking
principal — comparar "% do schema convertido sem revisão" entre um banco relacional e um documental/
grafo é uma métrica bem menos honesta (são modelos de dados diferentes, não variações do mesmo).
Nenhuma adivinhação: cada `TargetScore` vem de uma tradução real (`TranslationResult`), com
`parse_findings`/`render_findings` genuínos — a mesma disciplina "nunca fingir suporte" do resto do
projeto, aplicada a um ranking em vez de uma tradução única.

Dois destaques SEMPRE expostos separadamente no relatório (nunca escondidos dentro do ranking):
- `most_recommended`: maior `score` (combina nível de suporte real + % de conversão limpa).
- `easiest_migration`: maior `estimated_conversion_pct` sozinho — pode ser um alvo DIFERENTE do mais
  recomendado (ex: um banco com nível de suporte mais baixo mas que, para ESTE schema especificamente,
  não perdeu nada na tradução) — o usuário decide o que pesa mais pro caso dele, o relatório não
  esconde a divergência.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.parser import ParseFinding
from ..core.planner import TranslationResult, translate
from ..core.renderer import RenderFinding
from ..core.types import Ambiguity, DataModel
from .capabilities import DatabaseCapabilities, SupportLevel, databases_by_family, get_database_capabilities

# Categorização honesta por `Ambiguity` real (nunca uma severidade inventada): cada finding já
# carrega o MOTIVO exato de não ter sido traduzido automaticamente (ver `core/types.py::Ambiguity`)
# — esta tabela só agrupa esses motivos já existentes em baldes que fazem sentido pra quem está
# decidindo um banco-alvo, não introduz nenhum julgamento novo sobre o dado em si.
#
# - "partial": a coluna/constraint AINDA EXISTE no destino, só com fidelidade reduzida (um tipo sem
#   equivalente exato virou TEXT, por exemplo) — funciona, mas com perda.
# - "incompatible": o parser não reconheceu a construção NENHUMA — ela desaparece do schema
#   traduzido por completo, não é um "quase funciona".
# - "ambiguous": o problema não é falta de suporte, é falta de CERTEZA sobre a intenção original
#   (um DEFAULT que podia significar mais de uma coisa, um statement dividido de forma ambígua) —
#   sempre precisa de um humano confirmando, mesmo que o banco-alvo suporte a construção em si.
_PARTIAL_KINDS = {Ambiguity.UNSUPPORTED_TYPE, Ambiguity.UNSUPPORTED_EXPRESSION}
_INCOMPATIBLE_KINDS = {Ambiguity.UNRECOGNIZED_DDL}
_AMBIGUOUS_KINDS = {Ambiguity.AMBIGUOUS_DEFAULT, Ambiguity.MULTIPLE_STATEMENTS_IN_ONE}


@dataclass
class CompatibilityBreakdown:
    """Contagem de constructs do schema de origem por categoria REAL (derivada do `Ambiguity` de
    cada finding, nunca inventada) — ver tabela de categorização acima do módulo."""

    compatible: int
    partial: int
    incompatible: int
    ambiguous: int
    blockers: list[str] = field(default_factory=list)  # textos dos findings incompatible (UNRECOGNIZED_DDL)
    ambiguities: list[str] = field(default_factory=list)  # textos dos findings ambiguous
    requires_manual_review: bool = False

    def to_dict(self) -> dict:
        return {
            "compatible": self.compatible,
            "partial": self.partial,
            "incompatible": self.incompatible,
            "ambiguous": self.ambiguous,
            "blockers": self.blockers,
            "ambiguities": self.ambiguities,
            "requires_manual_review": self.requires_manual_review,
        }


# Nivel de suporte -> peso base (0-100). So os niveis que aparecem entre os dialetos SQL hoje
# (fully_supported/partial) tem uso real agora, mas o mapa cobre a escala inteira pra nao quebrar
# se um alvo relacional futuro entrar em outro nivel.
_SUPPORT_TIER_SCORE: dict[SupportLevel, float] = {
    SupportLevel.FULLY_SUPPORTED: 100.0,
    SupportLevel.MIGRATION_SUPPORTED: 95.0,
    SupportLevel.REWRITE_SUPPORTED: 80.0,
    SupportLevel.PARTIAL: 60.0,
    SupportLevel.BLUEPRINT_ONLY: 30.0,
    SupportLevel.ANALYZE_ONLY: 10.0,
    SupportLevel.UNSUPPORTED: 0.0,
}


@dataclass
class TargetScore:
    target: str
    support_level: str
    score: float
    estimated_conversion_pct: float
    clean_constructs: int
    total_constructs: int
    findings_count: int
    compatibility: CompatibilityBreakdown
    reasons: list[str] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)  # "mais_recomendado" | "mais_facil_de_migrar"
    alternative_note: str | None = None
    translation: TranslationResult | None = field(default=None, repr=False)

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "support_level": self.support_level,
            "score": round(self.score, 1),
            "estimated_conversion_pct": round(self.estimated_conversion_pct, 1),
            "clean_constructs": self.clean_constructs,
            "total_constructs": self.total_constructs,
            "findings_count": self.findings_count,
            "compatibility": self.compatibility.to_dict(),
            "reasons": self.reasons,
            "risks": self.risks,
            "labels": self.labels,
            "alternative_note": self.alternative_note,
        }


@dataclass
class RecommendationReport:
    source_dialect: str
    candidates: list[TargetScore]  # ordenado do melhor score pro pior
    most_recommended: str
    easiest_migration: str
    ai_narrative: str | None = None
    ai_used: bool = False

    def to_dict(self) -> dict:
        return {
            "source_dialect": self.source_dialect,
            "candidates": [c.to_dict() for c in self.candidates],
            "most_recommended": self.most_recommended,
            "easiest_migration": self.easiest_migration,
            "ai_narrative": self.ai_narrative,
            "ai_used": self.ai_used,
        }


def _count_total_constructs(translation: TranslationResult) -> int:
    """Denominador do heuristico de conversao: toda coluna + FK + unique constraint + check
    constraint + indice do schema PARSEADO (nao do texto original) — cada um e um lugar onde uma
    tradução poderia genuinamente perder informação. Deliberadamente NAO conta tabelas/views em si
    (a existência da tabela quase nunca é o que se perde; o que se perde é um detalhe dentro dela)."""
    total = 0
    for table in translation.schema.tables:
        total += len(table.columns)
        total += len(table.foreign_keys)
        total += len(table.unique_constraints)
        total += len(table.check_constraints)
        total += len(table.indexes)
    return total


def _dedupe_preserve_order(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _build_compatibility_breakdown(
    clean: int, findings: list[ParseFinding | RenderFinding]
) -> CompatibilityBreakdown:
    partial = incompatible = ambiguous = 0
    blockers: list[str] = []
    ambiguities: list[str] = []
    for f in findings:
        if f.kind in _PARTIAL_KINDS:
            partial += 1
        elif f.kind in _INCOMPATIBLE_KINDS:
            incompatible += 1
            blockers.append(f.reason)
        elif f.kind in _AMBIGUOUS_KINDS:
            ambiguous += 1
            ambiguities.append(f.reason)
        else:
            # Categoria de `Ambiguity` desconhecida por este módulo (nunca deveria acontecer com o
            # enum atual, mas se um novo valor for adicionado no futuro sem atualizar as 3 tabelas
            # acima, cai aqui como "parcial" — a suposição mais conservadora, nunca descartado
            # silenciosamente do total).
            partial += 1
    return CompatibilityBreakdown(
        compatible=clean,
        partial=partial,
        incompatible=incompatible,
        ambiguous=ambiguous,
        blockers=_dedupe_preserve_order(blockers),
        ambiguities=_dedupe_preserve_order(ambiguities),
        requires_manual_review=bool(findings),
    )


def _score_candidate(target: str, caps: DatabaseCapabilities, translation: TranslationResult) -> TargetScore:
    total = _count_total_constructs(translation)
    all_findings: list[ParseFinding | RenderFinding] = [*translation.parse_findings, *translation.render_findings]
    findings_count = len(all_findings)
    # Um finding pode ser sobre uma coluna/tabela/view (nao so um "construct" do denominador acima)
    # -- por isso o numero de findings pode, em teoria, exceder o denominador. Aplicar clamp em vez
    # de deixar a porcentagem virar negativa e a escolha conservadora (o heuristico já é uma
    # estimativa, nunca uma métrica exata — ver docstring do módulo).
    if total > 0:
        clean = max(0, total - findings_count)
        conversion_pct = 100.0 * clean / total
    else:
        # Schema vazio ou sem nenhum construct contável -- nao ha nada pra perder, entao 100% e
        # honesto (nao um chute otimista).
        clean = 0
        conversion_pct = 100.0

    tier_score = _SUPPORT_TIER_SCORE.get(caps.level, 0.0)
    score = 0.5 * tier_score + 0.5 * conversion_pct

    reasons: list[str] = []
    risks: list[str] = []

    if caps.level == SupportLevel.FULLY_SUPPORTED:
        reasons.append(
            "Suporte total no DBBridge: migração de schema e dados reais, com validação — nível mais alto do projeto."
        )
    elif caps.level == SupportLevel.PARTIAL:
        risks.append(
            "Suporte parcial no DBBridge: parser/renderer reais e testados, mas sem validação contra um "
            "servidor real ainda — trate o SQL gerado como um rascunho para revisão, não aplicação direta."
        )

    if findings_count == 0:
        reasons.append("Nenhuma perda detectada — 100% do schema de origem traduziu sem ambiguidade.")
    else:
        reasons.append(f"{conversion_pct:.0f}% do schema convertido automaticamente sem revisão.")
        risk_texts = _dedupe_preserve_order([f.reason for f in all_findings])
        risks.extend(risk_texts[:5])
        if len(risk_texts) > 5:
            risks.append(f"...e mais {len(risk_texts) - 5} observação(ões) — ver relatório completo de tradução.")

    compatibility = _build_compatibility_breakdown(clean, all_findings)

    return TargetScore(
        target=target,
        support_level=caps.level.value,
        score=score,
        estimated_conversion_pct=conversion_pct,
        clean_constructs=clean,
        total_constructs=total,
        findings_count=findings_count,
        compatibility=compatibility,
        reasons=reasons,
        risks=risks,
        translation=translation,
    )


def recommend_targets(
    source_schema_sql: str,
    source_dialect: str,
    *,
    candidates: list[str] | None = None,
) -> RecommendationReport:
    """Traduz `source_schema_sql` contra cada candidato relacional (exceto o proprio dialeto de
    origem) e devolve um ranking real, ordenado do melhor `score` pro pior.

    `candidates=None` usa todo banco `DataModel.RELATIONAL` conhecido no registro de capacidades do
    eject (hoje: sqlite/postgres/mysql/sqlserver/oracle/db2/snowflake/bigquery/redshift/duckdb) —
    passe uma lista explícita pra restringir a um subconjunto."""
    if candidates is None:
        candidate_names = [c.name for c in databases_by_family(DataModel.RELATIONAL)]
    else:
        candidate_names = list(candidates)
    candidate_names = [name for name in candidate_names if name != source_dialect]

    scores: list[TargetScore] = []
    for name in candidate_names:
        caps = get_database_capabilities(name)
        if caps is None or caps.level == SupportLevel.UNSUPPORTED:
            continue
        translation = translate(source_schema_sql, source_dialect, name)
        scores.append(_score_candidate(name, caps, translation))

    scores.sort(key=lambda s: s.score, reverse=True)

    most_recommended = scores[0].target if scores else ""
    easiest = max(scores, key=lambda s: s.estimated_conversion_pct) if scores else None
    easiest_migration = easiest.target if easiest else ""

    if scores:
        scores[0].labels.append("mais_recomendado")
        if easiest_migration and easiest_migration != most_recommended:
            next(s for s in scores if s.target == easiest_migration).labels.append("mais_facil_de_migrar")
        elif easiest_migration == most_recommended:
            scores[0].labels.append("mais_facil_de_migrar")

    # Alternativa real, nunca inventada: quando um candidato NAO chegou a 100% de conversao limpa,
    # aponta o candidato de MELHOR score dentro do MESMO lote que chegou (se existir algum) — dado
    # ja calculado nesta mesma chamada, comparando o schema de origem real contra os dois, nunca uma
    # sugestao generica desconectada do schema que o usuario realmente forneceu.
    perfect_candidates = [s for s in scores if s.estimated_conversion_pct == 100.0]  # scores ja ordenado por score
    best_perfect = perfect_candidates[0] if perfect_candidates else None
    if best_perfect is not None:
        for s in scores:
            if s.compatibility.requires_manual_review and s.target != best_perfect.target:
                s.alternative_note = (
                    f"Se conversão 100% automática do schema pesar mais que os outros fatores, "
                    f"'{best_perfect.target}' converteu este mesmo schema sem nenhuma perda detectada."
                )

    return RecommendationReport(
        source_dialect=source_dialect,
        candidates=scores,
        most_recommended=most_recommended,
        easiest_migration=easiest_migration,
    )


__all__ = ["TargetScore", "RecommendationReport", "recommend_targets"]
