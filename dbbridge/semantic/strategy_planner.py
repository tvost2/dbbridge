"""Strategy Planner — decide COMO uma operacao/relacao deve ser convertida (embed, reference,
normalizar, projetar, ...), sempre depois do `capability_analyzer.py` ja ter dito SE o banco-alvo
consegue suportar a operacao em questao. Cada decisao registra motivo, confianca, riscos,
capacidades usadas e alternativas consideradas — nunca uma escolha muda, sempre auditavel.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from ..core.types import DataModel
from .capability_analyzer import CapabilityVerdict, Verdict


class Strategy(str, Enum):
    EMBED = "embed"
    REFERENCE = "reference"
    NORMALIZE = "normalize"
    DENORMALIZE = "denormalize"
    PROJECTION = "projection"
    MATERIALIZED_PROJECTION = "materialized_projection"
    SCHEMA_TRANSLATION = "schema_translation"
    REPOSITORY_REWRITE = "repository_rewrite"
    QUERY_REWRITE = "query_rewrite"
    MANUAL_REVIEW = "manual_review"
    BLOCKED = "blocked"


@dataclass
class StrategyContext:
    source_family: DataModel
    target_family: DataModel
    cardinality: str | None = None  # "one_to_one" | "one_to_many_small" | "one_to_many_large" | "many_to_many"
    read_frequency: str | None = None  # "high" | "medium" | "low"
    write_frequency: str | None = None  # "high" | "medium" | "low"
    requires_transaction: bool = False
    requires_join: bool = False
    document_size_estimate_bytes: int | None = None
    nesting_depth: int = 0
    capability_verdict: CapabilityVerdict | None = None


@dataclass
class StrategyDecision:
    strategy: Strategy
    reason: str
    confidence: float
    risks: list[str] = field(default_factory=list)
    capabilities_used: list[str] = field(default_factory=list)
    alternatives_considered: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "strategy": self.strategy.value,
            "reason": self.reason,
            "confidence": self.confidence,
            "risks": self.risks,
            "capabilities_used": self.capabilities_used,
            "alternatives_considered": self.alternatives_considered,
        }


_DOCUMENT_SIZE_LIMIT_BYTES = 16 * 1024 * 1024  # limite MongoDB — referencia conservadora pra qualquer documental


def _relational_to_document(ctx: StrategyContext) -> StrategyDecision:
    alternatives = [Strategy.EMBED.value, Strategy.REFERENCE.value, Strategy.DENORMALIZE.value]
    if ctx.document_size_estimate_bytes and ctx.document_size_estimate_bytes > _DOCUMENT_SIZE_LIMIT_BYTES:
        return StrategyDecision(
            Strategy.REFERENCE,
            f"Tamanho estimado do documento ({ctx.document_size_estimate_bytes} bytes) excede o limite "
            f"pratico de {_DOCUMENT_SIZE_LIMIT_BYTES} — embutir geraria documento grande demais.",
            0.9,
            risks=["Referencia exige leitura adicional (join manual na aplicacao)."],
            alternatives_considered=alternatives,
        )
    if ctx.cardinality in ("one_to_one", "one_to_many_small") and not ctx.requires_join:
        return StrategyDecision(
            Strategy.EMBED,
            f"Cardinalidade '{ctx.cardinality}' e baixo volume favorecem embutir — leitura em 1 consulta.",
            0.85,
            risks=["Atualizacao do lado embutido exige reescrever o documento pai inteiro."],
            alternatives_considered=alternatives,
        )
    if ctx.cardinality in ("one_to_many_large", "many_to_many"):
        return StrategyDecision(
            Strategy.REFERENCE,
            f"Cardinalidade '{ctx.cardinality}' tornaria o documento embutido grande/instavel — referenciar.",
            0.8,
            risks=["Sem JOIN nativo — resolucao de referencia fica na aplicacao ou via $lookup (mais lento)."],
            alternatives_considered=alternatives,
        )
    if ctx.requires_join and ctx.read_frequency == "high":
        return StrategyDecision(
            Strategy.MATERIALIZED_PROJECTION,
            "Leitura frequente com join complexo — projecao materializada evita recalcular a cada leitura.",
            0.6,
            risks=["Projecao materializada fica desatualizada ate o proximo refresh — definir estrategia de invalidacao."],
            alternatives_considered=[*alternatives, Strategy.MATERIALIZED_PROJECTION.value],
        )
    return StrategyDecision(
        Strategy.MANUAL_REVIEW,
        "Informacao insuficiente (cardinalidade/frequencia de leitura) pra decidir embed vs reference com confianca.",
        0.3,
        alternatives_considered=alternatives,
    )


def plan_strategy(ctx: StrategyContext) -> StrategyDecision:
    verdict = ctx.capability_verdict
    if verdict is not None:
        if verdict.verdict == Verdict.BLOCKED:
            return StrategyDecision(
                Strategy.BLOCKED, verdict.reason, 1.0, capabilities_used=missing_capabilities(verdict)
            )
        if verdict.verdict == Verdict.UNSUPPORTED:
            return StrategyDecision(
                Strategy.BLOCKED,
                f"{verdict.reason} Sem estrategia automatica de contorno.",
                0.9,
                capabilities_used=missing_capabilities(verdict),
            )
        if verdict.verdict in (Verdict.MANUAL_REVIEW, Verdict.SUGGEST_ALTERNATIVE):
            reason = verdict.reason
            if verdict.suggested_alternative:
                reason = f"{reason} Sugestao: {verdict.suggested_alternative}"
            return StrategyDecision(
                Strategy.MANUAL_REVIEW,
                reason,
                0.5,
                capabilities_used=missing_capabilities(verdict),
                alternatives_considered=[verdict.suggested_alternative] if verdict.suggested_alternative else [],
            )

    if ctx.target_family == DataModel.SEARCH:
        # Elasticsearch/OpenSearch complementam, nunca substituem o banco relacional automaticamente
        # (ver spec: "keep relational database + create search projection", nunca "replace").
        return StrategyDecision(
            Strategy.PROJECTION,
            "Destino e familia de busca — tratado como projecao complementar, nunca substituicao do banco de origem.",
            0.85,
            risks=["Indice de busca pode ficar desatualizado em relacao a fonte de verdade sem pipeline de sincronizacao."],
        )

    if ctx.source_family == DataModel.RELATIONAL and ctx.target_family == DataModel.DOCUMENT:
        return _relational_to_document(ctx)

    if ctx.source_family == ctx.target_family:
        detail = "SQL -> SQL usa traducao direta de schema via IR." if ctx.source_family == DataModel.RELATIONAL else (
            f"Mesma familia ('{ctx.source_family.value}') dos dois lados e capacidade ja confirmada — "
            "operacao roda como esta, sem transformacao estrutural."
        )
        return StrategyDecision(Strategy.SCHEMA_TRANSLATION, detail, 0.95)

    if ctx.source_family != DataModel.RELATIONAL and ctx.target_family == DataModel.RELATIONAL:
        return StrategyDecision(
            Strategy.NORMALIZE,
            f"Origem '{ctx.source_family.value}' -> relacional: infere entidades/campos e normaliza em tabelas.",
            0.6,
            risks=["Campo aninhado/heterogeneo pode exigir tabela auxiliar ou JSON nativo — revisar caso a caso."],
        )

    return StrategyDecision(
        Strategy.MANUAL_REVIEW,
        f"Combinacao '{ctx.source_family.value}' -> '{ctx.target_family.value}' sem estrategia automatica "
        "conhecida nesta versao.",
        0.2,
    )


def missing_capabilities(verdict: CapabilityVerdict) -> list[str]:
    return list(verdict.missing_features)


__all__ = ["Strategy", "StrategyContext", "StrategyDecision", "plan_strategy"]
