"""Planejamento hibrido: deterministico + IA validada."""

from __future__ import annotations

import json
import os
import re
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from .blueprint import BlueprintDecision, UniversalBlueprint
from .code_analysis import analyze_codebase
from .planner import StackTransitionPlan


class AIValidationError(ValueError):
    pass


@dataclass
class AIAdvice:
    summary: str
    ready: bool
    confidence: float
    decisions: list[BlueprintDecision] = field(default_factory=list)
    actions: list[str] = field(default_factory=list)
    semantic_losses: list[dict] = field(default_factory=list)
    risks: list[dict] = field(default_factory=list)
    unsupported_operations: list[dict] = field(default_factory=list)
    code_changes: list[dict] = field(default_factory=list)
    requires_human_review: bool = True

    def to_dict(self) -> dict:
        return {
            "summary": self.summary,
            "ready": self.ready,
            "confidence": self.confidence,
            "decisions": [d.to_dict() for d in self.decisions],
            "actions": self.actions,
            "semantic_losses": self.semantic_losses,
            "risks": self.risks,
            "unsupported_operations": self.unsupported_operations,
            "code_changes": self.code_changes,
            "requires_human_review": self.requires_human_review,
        }


@dataclass
class FinalMigrationPlan:
    deterministic_plan: dict
    validated_ai_advice: dict | None
    final_blueprint: dict
    conflicts: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "deterministic_plan": self.deterministic_plan,
            "validated_ai_advice": self.validated_ai_advice,
            "final_migration_plan": self.final_blueprint,
            "conflicts": self.conflicts,
        }


SECRET_PATTERNS = [
    re.compile(r"(?i)(password|passwd|pwd|secret|token|api[_-]?key)\s*=\s*['\"][^'\"]+['\"]"),
    re.compile(r"(?i)(postgres|mysql|mongodb)://[^\s'\"]+"),
]


STRATEGY_BY_MODEL = {
    "document": "relational_to_document",
    "key_value": "relational_to_key_value",
    "graph": "relational_to_graph",
    "wide_column": "relational_to_wide_column",
    "search": "relational_to_search",
    "relational": "relational_to_relational_complex",
}


def sanitize_text(value: str) -> str:
    out = value
    for pattern in SECRET_PATTERNS:
        out = pattern.sub("[REDACTED]", out)
    return out


def _sanitize(obj):
    if isinstance(obj, str):
        return sanitize_text(obj)
    if isinstance(obj, dict):
        return {k: _sanitize(v) for k, v in obj.items() if not str(k).lower().endswith(("password", "token", "secret"))}
    if isinstance(obj, list):
        return [_sanitize(v) for v in obj]
    return obj


def build_ai_payload(plan: StackTransitionPlan, *, code_path: str | Path | None = None) -> dict:
    blueprint = plan.blueprint.to_dict() if plan.blueprint else {}
    code_report = analyze_codebase(code_path).to_dict() if code_path else {"impacts": [], "patch_previews": []}
    requested = [d for d in blueprint.get("decisions", []) if d.get("requires_review") or d.get("confidence", 1) < 0.8]
    payload = {
        "version": "1",
        "source_target": {
            "source": plan.source_dialect,
            "target": plan.target,
            "target_model": plan.target_model.value,
        },
        "normalized_ir": {
            "entities": blueprint.get("entities", []),
            "relationships": blueprint.get("relationships", []),
        },
        "deterministic_plan": blueprint,
        "query_patterns": [
            i for i in code_report["impacts"] if i["category"] in ("inline_query", "join", "aggregation", "procedure")
        ],
        "code_context": code_report["impacts"][:50],
        "known_limitations": blueprint.get("unsupported_operations", []),
        "requested_decisions": requested,
        "strategy_handler": STRATEGY_BY_MODEL.get(plan.target_model.value, "relational_to_relational_complex"),
    }
    return _sanitize(payload)


def _decision_from_dict(data: dict) -> BlueprintDecision:
    required = {"id", "type", "source_entities", "target_entities", "decision", "reason", "origin", "confidence"}
    missing = required - set(data)
    if missing:
        raise AIValidationError(f"Decisao da IA sem campos obrigatorios: {sorted(missing)}")
    if data["origin"] not in ("ai", "rule", "user"):
        raise AIValidationError("origin invalido")
    return BlueprintDecision(
        id=str(data["id"]),
        type=str(data["type"]),
        source_entities=list(data["source_entities"]),
        target_entities=list(data["target_entities"]),
        decision=dict(data["decision"]),
        reason=str(data["reason"]),
        origin=str(data["origin"]),
        confidence=float(data["confidence"]),
        alternatives=list(data.get("alternatives") or []),
        risks=list(data.get("risks") or []),
        requires_review=bool(data.get("requires_review", True)),
    )


def validate_ai_response(raw: dict, blueprint: UniversalBlueprint, *, executable: bool) -> AIAdvice:
    required = {
        "summary",
        "ready",
        "confidence",
        "decisions",
        "actions",
        "semantic_losses",
        "risks",
        "unsupported_operations",
        "code_changes",
        "requires_human_review",
    }
    missing = required - set(raw)
    if missing:
        raise AIValidationError(f"Resposta da IA sem campos obrigatorios: {sorted(missing)}")
    if not isinstance(raw["ready"], bool) or not isinstance(raw["decisions"], list):
        raise AIValidationError("Tipos invalidos na resposta da IA")
    if raw["ready"] and not executable:
        raise AIValidationError("IA marcou ready=true para plano nao executavel")
    entities = blueprint.entity_names()
    decisions = [_decision_from_dict(d) for d in raw["decisions"]]
    for decision in decisions:
        refs = set(decision.source_entities + decision.target_entities)
        unknown = refs - entities
        if unknown:
            raise AIValidationError(f"IA mencionou entidade inexistente: {sorted(unknown)}")
    return AIAdvice(
        summary=str(raw["summary"]),
        ready=raw["ready"],
        confidence=float(raw["confidence"]),
        decisions=decisions,
        actions=list(raw["actions"]),
        semantic_losses=list(raw["semantic_losses"]),
        risks=list(raw["risks"]),
        unsupported_operations=list(raw["unsupported_operations"]),
        code_changes=list(raw["code_changes"]),
        requires_human_review=bool(raw["requires_human_review"]),
    )


def merge_plan_with_ai(plan: StackTransitionPlan, advice: AIAdvice | None) -> FinalMigrationPlan:
    blueprint = plan.blueprint.to_dict() if plan.blueprint else {}
    conflicts: list[dict] = []
    if advice:
        existing = {d["id"]: d for d in blueprint.get("decisions", [])}
        for decision in advice.decisions:
            current = existing.get(decision.id)
            if current and current.get("origin") == "rule" and current.get("decision") != decision.decision:
                conflicts.append(
                    {
                        "type": "decision_conflict",
                        "rule_decision": current,
                        "ai_decision": decision.to_dict(),
                        "resolution": "blocked",
                        "requires_human_review": True,
                    }
                )
                continue
            blueprint.setdefault("decisions", []).append(decision.to_dict())
        blueprint.setdefault("semantic_losses", []).extend(advice.semantic_losses)
        blueprint.setdefault("risks", []).extend(advice.risks)
        blueprint.setdefault("unsupported_operations", []).extend(advice.unsupported_operations)
        blueprint.setdefault("code_impacts", []).extend(advice.code_changes)
        blueprint["confidence"] = min(float(blueprint.get("confidence", 1.0)), advice.confidence)
        blueprint["requires_human_review"] = (
            bool(blueprint.get("requires_human_review")) or advice.requires_human_review or bool(conflicts)
        )
        blueprint["blocked"] = bool(blueprint.get("blocked")) or bool(conflicts)
    return FinalMigrationPlan(plan.to_dict(), advice.to_dict() if advice else None, blueprint, conflicts)


def request_ai_advice(
    plan: StackTransitionPlan,
    *,
    code_path: str | Path | None = None,
    backend_url: str | None = None,
    client_token: str | None = None,
) -> AIAdvice:
    backend_url = backend_url or os.environ.get("DBBRIDGE_AI_ENDPOINT")
    client_token = client_token or os.environ.get("DBBRIDGE_CLIENT_TOKEN")
    if not backend_url or not client_token:
        raise AIValidationError("DBBRIDGE_AI_ENDPOINT/DBBRIDGE_CLIENT_TOKEN nao configurados")
    payload = build_ai_payload(plan, code_path=code_path)
    req = urllib.request.Request(
        backend_url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {client_token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    if plan.blueprint is None:
        raise AIValidationError("Plano sem blueprint universal")
    executable = plan.can_auto_apply and not plan.blocked
    return validate_ai_response(raw, plan.blueprint, executable=executable)
