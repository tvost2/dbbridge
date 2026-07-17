"""Executor seguro de planos de transicao.

O executor e deliberadamente chato: dry-run e o padrao, planos com revisao nao passam sem override
explicito, e destinos nao relacionais ficam bloqueados ate haver adaptador real. Isso e a parte que
permite plugar IA sem deixar ela quebrar producao por excesso de confianca.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.types import DataModel, SemanticRisk
from ..migration.schema_migration import apply_schema
from .planner import StackTransitionPlan


@dataclass
class ExecutionEvent:
    step: str
    status: str
    message: str
    risk: SemanticRisk = SemanticRisk.AUTO


@dataclass
class TransitionExecutionResult:
    plan: StackTransitionPlan
    dry_run: bool
    applied: bool = False
    statements_executed: int = 0
    events: list[ExecutionEvent] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not any(e.status == "blocked" for e in self.events)

    def to_dict(self) -> dict:
        return {
            "dry_run": self.dry_run,
            "applied": self.applied,
            "statements_executed": self.statements_executed,
            "ok": self.ok,
            "plan": self.plan.to_dict(),
            "events": [
                {"step": e.step, "status": e.status, "message": e.message, "risk": e.risk.value} for e in self.events
            ],
        }


def _block(result: TransitionExecutionResult, step: str, message: str) -> TransitionExecutionResult:
    result.events.append(ExecutionEvent(step, "blocked", message, SemanticRisk.BLOCKED))
    return result


def execute_transition_plan(
    plan: StackTransitionPlan,
    target_connection=None,
    *,
    apply: bool = False,
    allow_review_required: bool = False,
) -> TransitionExecutionResult:
    """Executa ou simula um plano de transicao.

    - `apply=False`: gera apenas dry-run auditavel.
    - `apply=True`: so aplica DDL relacional, com conexao, sem bloqueios e sem revisao pendente.
    - `allow_review_required=True`: permite aplicar planos revisados manualmente, mas nunca desbloqueia
      riscos `BLOCKED`.
    """
    result = TransitionExecutionResult(plan=plan, dry_run=not apply)

    result.events.append(ExecutionEvent("preflight", "ok", "Plano carregado e preflight iniciado."))

    if plan.blocked:
        return _block(
            result, "preflight", "Plano contem bloqueios semanticos e nao pode ser executado automaticamente."
        )

    if plan.review_required and not allow_review_required:
        return _block(
            result, "approval", "Plano exige revisao humana; use allow_review_required apenas depois de revisar."
        )

    if plan.target_model != DataModel.RELATIONAL:
        return _block(
            result, "adapter", f"Execucao para modelo '{plan.target_model.value}' ainda exige adaptador de destino."
        )

    if not plan.translated_sql.strip():
        return _block(result, "render", "Plano relacional nao tem SQL renderizado para aplicar.")

    result.events.append(ExecutionEvent("render", "ok", "SQL de destino disponivel no plano."))

    if not apply:
        result.events.append(
            ExecutionEvent("dry_run", "ok", "Nenhuma alteracao aplicada; plano pronto para revisao/validacao.")
        )
        return result

    if target_connection is None:
        return _block(result, "connection", "Aplicacao real exige target_connection explicita.")

    count = apply_schema(target_connection, plan.translated_sql)
    result.statements_executed = count
    result.applied = True
    result.events.append(ExecutionEvent("apply_schema", "ok", f"{count} statement(s) DDL aplicado(s)."))
    result.events.append(
        ExecutionEvent("validate", "pending", "Execute migracao de dados e validacao antes do cutover.")
    )
    return result
