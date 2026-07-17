"""Contrato universal de blueprint de migracao.

O blueprint e a lingua comum entre planner deterministico, backend de IA e revisao humana. Ele
preserva os campos antigos em StackTransitionPlan, mas oferece uma saida padronizada para todos os
targets SQL/NoSQL.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.ir import Schema, Table
from ..core.types import DataModel, SemanticRisk


@dataclass
class BlueprintDecision:
    id: str
    type: str
    source_entities: list[str]
    target_entities: list[str]
    decision: dict
    reason: str
    origin: str = "rule"
    confidence: float = 1.0
    alternatives: list[dict] = field(default_factory=list)
    risks: list[str] = field(default_factory=list)
    requires_review: bool = False

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "type": self.type,
            "source_entities": self.source_entities,
            "target_entities": self.target_entities,
            "decision": self.decision,
            "reason": self.reason,
            "origin": self.origin,
            "confidence": self.confidence,
            "alternatives": self.alternatives,
            "risks": self.risks,
            "requires_review": self.requires_review,
        }


@dataclass
class UniversalBlueprint:
    source: dict
    target: dict
    strategy: str
    entities: list[dict] = field(default_factory=list)
    field_mappings: list[dict] = field(default_factory=list)
    relationships: list[dict] = field(default_factory=list)
    indexes: list[dict] = field(default_factory=list)
    partitioning: list[dict] = field(default_factory=list)
    data_transformations: list[dict] = field(default_factory=list)
    code_impacts: list[dict] = field(default_factory=list)
    decisions: list[BlueprintDecision] = field(default_factory=list)
    semantic_losses: list[dict] = field(default_factory=list)
    risks: list[dict] = field(default_factory=list)
    unsupported_operations: list[dict] = field(default_factory=list)
    confidence: float = 1.0
    requires_ai: bool = False
    requires_human_review: bool = False
    blocked: bool = False

    def entity_names(self) -> set[str]:
        return {e["name"] for e in self.entities if "name" in e}

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "target": self.target,
            "strategy": self.strategy,
            "entities": self.entities,
            "field_mappings": self.field_mappings,
            "relationships": self.relationships,
            "indexes": self.indexes,
            "partitioning": self.partitioning,
            "data_transformations": self.data_transformations,
            "code_impacts": self.code_impacts,
            "decisions": [d.to_dict() for d in self.decisions],
            "semantic_losses": self.semantic_losses,
            "risks": self.risks,
            "unsupported_operations": self.unsupported_operations,
            "confidence": self.confidence,
            "requires_ai": self.requires_ai,
            "requires_human_review": self.requires_human_review,
            "blocked": self.blocked,
        }


def _entity_for_table(table: Table, model: DataModel) -> dict:
    kind = (
        "table"
        if model == DataModel.RELATIONAL
        else {
            DataModel.DOCUMENT: "collection",
            DataModel.KEY_VALUE: "keyspace",
            DataModel.GRAPH: "node_label",
            DataModel.WIDE_COLUMN: "column_family",
            DataModel.SEARCH: "index",
        }.get(model, "entity")
    )
    return {
        "name": table.name,
        "kind": kind,
        "fields": [
            {
                "name": c.name,
                "type": c.type.value,
                "nullable": c.nullable,
                "primary_key": c.primary_key,
                "unique": c.unique,
                "precision": c.precision,
                "scale": c.scale,
            }
            for c in table.columns
        ],
    }


def blueprint_from_schema(
    schema: Schema,
    *,
    source_dialect: str,
    target: str,
    target_model: DataModel,
    issues=None,
) -> UniversalBlueprint:
    issues = issues or []
    blueprint = UniversalBlueprint(
        source={"dialect": source_dialect, "model": DataModel.RELATIONAL.value},
        target={"name": target, "model": target_model.value},
        strategy=f"relational_to_{target_model.value}"
        if target_model != DataModel.RELATIONAL
        else "relational_to_relational",
    )
    for table in schema.tables:
        blueprint.entities.append(_entity_for_table(table, target_model))
        for col in table.columns:
            blueprint.field_mappings.append(
                {
                    "source_entity": table.name,
                    "source_field": col.name,
                    "target_entity": table.name,
                    "target_field": col.name,
                    "strategy": "copy",
                    "confidence": 1.0,
                }
            )
        for fk in table.foreign_keys:
            blueprint.relationships.append(
                {
                    "source_entity": table.name,
                    "source_fields": fk.columns,
                    "target_entity": fk.ref_table,
                    "target_fields": fk.ref_columns,
                    "kind": "foreign_key",
                }
            )
            if target_model != DataModel.RELATIONAL:
                blueprint.decisions.append(
                    BlueprintDecision(
                        id=f"relationship:{table.name}:{fk.ref_table}",
                        type="relationship_modeling",
                        source_entities=[table.name, fk.ref_table],
                        target_entities=[table.name, fk.ref_table],
                        decision={"strategy": "undecided"},
                        reason="Relacao relacional pode virar embed, reference, edge ou duplicacao controlada.",
                        origin="rule",
                        confidence=0.45,
                        alternatives=[{"strategy": "embed"}, {"strategy": "reference"}],
                        risks=["Escolha errada pode degradar consulta ou consistencia."],
                        requires_review=True,
                    )
                )
        for idx in table.indexes:
            blueprint.indexes.append(
                {
                    "entity": table.name,
                    "name": idx.name,
                    "fields": idx.columns,
                    "unique": idx.unique,
                }
            )
    for issue in issues:
        item = {"target": issue.target, "risk": issue.risk.value, "reason": issue.reason}
        if issue.risk == SemanticRisk.BLOCKED:
            blueprint.unsupported_operations.append(item)
        elif issue.risk == SemanticRisk.REVIEW_REQUIRED:
            blueprint.risks.append(item)
    blueprint.blocked = any(getattr(i, "risk", None) == SemanticRisk.BLOCKED for i in issues)
    blueprint.requires_human_review = (
        blueprint.blocked or any(d.requires_review for d in blueprint.decisions) or bool(blueprint.risks)
    )
    blueprint.requires_ai = any(d.requires_review and d.confidence < 0.8 for d in blueprint.decisions) or bool(
        blueprint.semantic_losses
    )
    if blueprint.blocked:
        blueprint.confidence = 0.0
    elif blueprint.requires_human_review:
        blueprint.confidence = 0.55
    return blueprint
