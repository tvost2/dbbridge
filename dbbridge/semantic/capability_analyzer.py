"""Capability Analyzer — compara uma `SemanticOperation` (o que a aplicacao PRECISA fazer) contra
o `FeatureSet` real do banco-alvo (o que ele REALMENTE suporta). Nunca assume que "tem renderer"
implica suporte — so este modulo decide isso, e so depois de olhar pras flags reais.

Exemplos do proprio principio do projeto:
- MongoDB change streams -> PostgreSQL: PostgreSQL nao tem `supports_change_streams`, mas TEM
  `supports_pubsub` (LISTEN/NOTIFY) — vira `suggest_alternative`, nunca um `unsupported` seco.
- Cypher `shortestPath()` -> MySQL: MySQL nao tem `supports_shortest_path` nem alternativa
  conhecida — vira `manual_review`, nunca SQL incorreto so pra ter alguma saida.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .capabilities import FeatureSet, get_feature_set
from .operations import (
    DocumentOperation,
    GraphOperation,
    KeyValueOperation,
    RelationalOperation,
    SearchOperation,
    SemanticOperation,
    WideColumnOperation,
)


class Verdict(str, Enum):
    SUPPORTED = "supported"
    SUGGEST_ALTERNATIVE = "suggest_alternative"
    MANUAL_REVIEW = "manual_review"
    UNSUPPORTED = "unsupported"
    BLOCKED = "blocked"


@dataclass
class CapabilityVerdict:
    verdict: Verdict
    reason: str
    required_features: list[str] = field(default_factory=list)
    missing_features: list[str] = field(default_factory=list)
    suggested_alternative: str | None = None

    def to_dict(self) -> dict:
        return {
            "verdict": self.verdict.value,
            "reason": self.reason,
            "required_features": self.required_features,
            "missing_features": self.missing_features,
            "suggested_alternative": self.suggested_alternative,
        }


# feature ausente -> (feature alternativa que, se presente, vira SUGGEST_ALTERNATIVE, texto da sugestao)
_ALTERNATIVE_IF_PRESENT: dict[str, tuple[str, str]] = {
    "supports_change_streams": (
        "supports_pubsub",
        "Usar LISTEN/NOTIFY (near-real-time) ou replicacao logica (mais robusto pra volume alto) "
        "em vez de change streams nativo.",
    ),
    "supports_recursive_cte": (
        "supports_graph_traversal",
        "Banco-alvo tem travessia de grafo nativa — usar padrao de caminho em vez de CTE recursivo.",
    ),
    "supports_pubsub": (
        "supports_streams",
        "Usar um stream (ex: Redis Streams, MongoDB change streams) como fila durável em vez de pub/sub efêmero.",
    ),
}

# features sem alternativa conhecida, mas que sempre exigem julgamento humano (nunca bloqueiam
# nem passam automaticamente).
_ALWAYS_MANUAL_REVIEW = {
    "supports_shortest_path",
    "supports_vector_search",
    "supports_atomic_scripts",
    "supports_multi_document_transactions",
}

# features estruturais: sem elas, a operacao e estruturalmente impossivel nesse banco (nao e so
# "faltou uma funcao", e uma exigencia de modelagem que nao pode ser contornada por revisao).
_STRUCTURAL_REQUIREMENTS = {"supports_partition_keys", "supports_clustering_keys"}


def _required_features(operation: SemanticOperation) -> list[str]:
    required: list[str] = []
    if isinstance(operation, RelationalOperation):
        if operation.in_transaction:
            required.append("supports_transactions")
        if operation.recursive_cte:
            required.append("supports_recursive_cte")
        if operation.window_functions:
            required.append("supports_window_functions")
        if operation.upsert:
            required.append("supports_upsert")
    elif isinstance(operation, DocumentOperation):
        if operation.change_stream:
            required.append("supports_change_streams")
        if operation.in_transaction:
            required.append("supports_multi_document_transactions")
        if operation.pipeline_stages:
            required.append("supports_aggregation_pipeline")
        if operation.schema_validation is not None:
            required.append("supports_schema_validation")
        if operation.upsert:
            required.append("supports_upsert")
    elif isinstance(operation, GraphOperation):
        if operation.shortest_path:
            required.append("supports_shortest_path")
        if operation.pattern or operation.relationship_types:
            required.append("supports_graph_patterns")
        if operation.variable_length:
            required.append("supports_graph_traversal")
    elif isinstance(operation, SearchOperation):
        if operation.query_type:
            required.append("supports_full_text")
        if operation.highlight:
            required.append("supports_search_highlighting")
        if operation.score:
            required.append("supports_search_scoring")
        if operation.vector_search:
            required.append("supports_vector_search")
        if operation.nested_fields:
            required.append("supports_nested_documents")
    elif isinstance(operation, KeyValueOperation):
        if operation.ttl_seconds is not None:
            required.append("supports_ttl")
        if operation.pubsub_channel is not None:
            required.append("supports_pubsub")
        if operation.atomic_script:
            required.append("supports_atomic_scripts")
        if operation.structure == "stream":
            required.append("supports_streams")
    elif isinstance(operation, WideColumnOperation):
        required.append("supports_partition_keys")
        if operation.clustering_key:
            required.append("supports_clustering_keys")
    return required


def analyze_operation(operation: SemanticOperation, target_database: str) -> CapabilityVerdict:
    features: FeatureSet = get_feature_set(target_database)
    required = _required_features(operation)
    missing = [f for f in required if not features.has(f)]

    if not missing:
        return CapabilityVerdict(Verdict.SUPPORTED, "Banco-alvo declara todas as capacidades exigidas.", required, [])

    for feature in missing:
        alt = _ALTERNATIVE_IF_PRESENT.get(feature)
        if alt and features.has(alt[0]):
            return CapabilityVerdict(
                Verdict.SUGGEST_ALTERNATIVE,
                f"'{feature}' nao existe em '{target_database}', mas ha alternativa viavel.",
                required,
                missing,
                suggested_alternative=alt[1],
            )

    if any(feature in _STRUCTURAL_REQUIREMENTS for feature in missing):
        return CapabilityVerdict(
            Verdict.BLOCKED,
            f"'{target_database}' nao suporta {missing} — exigencia estrutural sem contorno possivel.",
            required,
            missing,
        )

    if any(feature in _ALWAYS_MANUAL_REVIEW for feature in missing):
        return CapabilityVerdict(
            Verdict.MANUAL_REVIEW,
            f"'{target_database}' nao suporta {missing} e nao ha alternativa automatica conhecida — "
            "decisao de modelagem/portabilidade exige revisao humana.",
            required,
            missing,
        )

    return CapabilityVerdict(
        Verdict.UNSUPPORTED,
        f"'{target_database}' nao suporta {missing} e nenhuma estrategia de contorno foi identificada.",
        required,
        missing,
    )


__all__ = ["Verdict", "CapabilityVerdict", "analyze_operation"]
