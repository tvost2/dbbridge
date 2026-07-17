"""Dashboard de comparação multi-banco — compara um banco de ORIGEM contra N candidatos de
QUALQUER família (relacional, documento, grafo, chave-valor, wide-column, busca), usando o
`FeatureSet` real já verificado contra a documentação oficial de cada banco em
`semantic/capabilities.py` (o mesmo registro que alimenta o `capability_analyzer.py`).

Isto é DELIBERADAMENTE um mecanismo diferente de `refactor/recommend.py`: aquele traduz um schema
DE VERDADE contra dialetos SQL e mede perda real de tradução; este compara CAPACIDADES declaradas
(o banco em si suporta transação/JSON/busca vetorial/etc — não depende de nenhum schema
específico), o que é o único jeito honesto de comparar um alvo relacional contra um documental/
grafo (não faz sentido "traduzir" um schema relacional pra Neo4j e medir % convertido do mesmo
jeito que entre dois SQLs).

Princípio inegociável: NUNCA inventa um dado não verificado. Se um banco não tem entrada em
`FEATURE_SETS`, o relatório diz isso explicitamente (`has_verified_capability_data=False`) — nunca
finge que "não suporta nada" (que seria uma alegação factual falsa, diferente de "não verificamos
ainda"). Performance esperada tampouco é inventada: nenhuma medição real acontece aqui (ver
`benchmark.py`, se/quando existir, pra medições reais de tempo/memória do PRÓPRIO DBBridge — nunca
do banco-alvo em si, que este projeto não tem como medir sem uma instância real rodando).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.types import DataModel
from .capabilities import get_database_capabilities
from ..semantic.capabilities import FEATURE_SETS, FeatureSet, get_feature_set

# Rótulo em português pra cada flag do FeatureSet que faz sentido comparar lado a lado (mapeamento
# direto e honesto pros termos do pedido original: Constraints -> supports_schema_validation é a
# aproximação mais real disponível pra NoSQL, já que "constraint" no sentido de PK/FK/CHECK só
# existe de verdade pro lado relacional — ver `refactor/capabilities.py`/`docs/compatibility-matrix.md`
# pras nuances reais de enforcement por dialeto SQL, fora do escopo deste comparador).
FEATURE_LABELS: dict[str, str] = {
    "supports_transactions": "Transações",
    "supports_multi_document_transactions": "Transações multi-documento/multi-linha",
    "supports_json_documents": "JSON",
    "supports_vector_search": "Busca vetorial",
    "supports_full_text": "Full-text",
    "supports_ttl": "TTL",
    "supports_streams": "Streams",
    "supports_change_streams": "Change streams (CDC)",
    "supports_graph_traversal": "Travessia de grafo",
    "supports_secondary_indexes": "Índices secundários",
    "supports_schema_validation": "Validação de schema (aprox. de constraints)",
    "supports_geospatial": "Geoespacial",
    "supports_partition_keys": "Partition key",
    "supports_clustering_keys": "Clustering key",
}

_PERFORMANCE_NOTE = (
    "DBBridge não executa nenhuma medição real de performance contra o banco-alvo (exigiria uma "
    "instância real rodando, fora do escopo deste comparador) — nunca inferido a partir de "
    "capacidades declaradas. Trate esta tabela como compatibilidade FUNCIONAL, não desempenho."
)


@dataclass
class FeatureComparison:
    feature: str
    label: str
    source_supports: bool
    target_supports: bool
    status: str  # "preserved" | "lost" | "gained" | "both_unsupported"

    def to_dict(self) -> dict:
        return {
            "feature": self.feature,
            "label": self.label,
            "source_supports": self.source_supports,
            "target_supports": self.target_supports,
            "status": self.status,
        }


@dataclass
class TargetComparison:
    target: str
    family: str | None
    support_level: str | None
    has_verified_capability_data: bool
    features: list[FeatureComparison] = field(default_factory=list)
    preserved: list[str] = field(default_factory=list)
    lost: list[str] = field(default_factory=list)
    gained: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    performance_note: str = _PERFORMANCE_NOTE

    def to_dict(self) -> dict:
        return {
            "target": self.target,
            "family": self.family,
            "support_level": self.support_level,
            "has_verified_capability_data": self.has_verified_capability_data,
            "features": [f.to_dict() for f in self.features],
            "preserved": self.preserved,
            "lost": self.lost,
            "gained": self.gained,
            "notes": self.notes,
            "performance_note": self.performance_note,
        }


@dataclass
class ComparisonReport:
    source: str
    source_family: str | None
    source_has_verified_capability_data: bool
    targets: list[TargetComparison] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "source_family": self.source_family,
            "source_has_verified_capability_data": self.source_has_verified_capability_data,
            "targets": [t.to_dict() for t in self.targets],
        }


def _family_of(name: str) -> DataModel | None:
    caps = get_database_capabilities(name)
    return caps.family if caps is not None else None


def _support_level_of(name: str) -> str | None:
    caps = get_database_capabilities(name)
    return caps.level.value if caps is not None else None


def _compare_one(source: str, source_features: FeatureSet, target: str) -> TargetComparison:
    has_data = target in FEATURE_SETS
    target_features = get_feature_set(target)  # FeatureSet() (tudo False) se `target` for desconhecido

    comparisons: list[FeatureComparison] = []
    preserved: list[str] = []
    lost: list[str] = []
    gained: list[str] = []

    for flag, label in FEATURE_LABELS.items():
        src_val = bool(getattr(source_features, flag))
        tgt_val = bool(getattr(target_features, flag))
        if src_val and tgt_val:
            status = "preserved"
            preserved.append(label)
        elif src_val and not tgt_val:
            status = "lost"
            lost.append(label)
        elif not src_val and tgt_val:
            status = "gained"
            gained.append(label)
        else:
            status = "both_unsupported"
        comparisons.append(
            FeatureComparison(feature=flag, label=label, source_supports=src_val, target_supports=tgt_val, status=status)
        )

    notes = list(target_features.notes) if has_data else [
        f"'{target}' não tem entrada verificada em semantic/capabilities.py — nenhuma capacidade "
        "confirmada nesta versão (nunca assumido como 'sem suporte a nada', apenas 'não verificado')."
    ]

    target_family = _family_of(target)
    return TargetComparison(
        target=target,
        family=target_family.value if target_family else None,
        support_level=_support_level_of(target),
        has_verified_capability_data=has_data,
        features=comparisons,
        preserved=preserved,
        lost=lost,
        gained=gained,
        notes=notes,
    )


def compare_targets(source: str, targets: list[str]) -> ComparisonReport:
    """Compara `source` contra cada nome em `targets` (qualquer família — relacional, documento,
    grafo, chave-valor, wide-column, busca) usando capacidades REAIS já verificadas, nunca uma
    tradução de schema (ver docstring do módulo pra por que isso é deliberado)."""
    source_features = get_feature_set(source)
    source_family = _family_of(source)
    return ComparisonReport(
        source=source,
        source_family=source_family.value if source_family else None,
        source_has_verified_capability_data=source in FEATURE_SETS,
        targets=[_compare_one(source, source_features, t) for t in targets if t != source],
    )


__all__ = ["FeatureComparison", "TargetComparison", "ComparisonReport", "FEATURE_LABELS", "compare_targets"]
