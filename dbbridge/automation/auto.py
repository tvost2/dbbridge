"""Fluxo automatico de migracao.

Este modulo junta o que antes ficava espalhado em varios comandos: planejar, aplicar schema,
migrar dados e validar. Continua seguro por padrao: sem `target_dsn` vira dry-run; com problemas
semanticos, bloqueia antes de mexer no destino.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from ..compat.runtime import connect
from ..codemod.codemod import apply_changes, plan_file
from ..core.types import DataModel
from ..migration.data_migration import DataMigrationResult, migrate_data
from ..migration.validator import ValidationReport, validate
from .advisor import MigrationReadinessReport, OpenAIMigrationAdvisor, build_readiness_report
from .executor import TransitionExecutionResult, execute_transition_plan
from .hybrid import AIValidationError, FinalMigrationPlan, merge_plan_with_ai, request_ai_advice
from .mongodb import MongoSimulationExecutor, MongoSimulationReport
from .planner import StackTransitionPlan, plan_schema_transition


@dataclass
class AutoTransitionResult:
    plan: StackTransitionPlan
    execution: TransitionExecutionResult
    readiness: MigrationReadinessReport
    data_migration: DataMigrationResult | None = None
    validation: ValidationReport | None = None
    code_changes_planned: int = 0
    code_changes_applied: int = 0
    mongo_simulation: MongoSimulationReport | None = None
    conciliated_plan: FinalMigrationPlan | None = None

    @property
    def ok(self) -> bool:
        if not self.execution.ok:
            return False
        if not self.readiness.ready and not self.applied and self.mongo_simulation is None:
            return False
        if self.data_migration is not None and not self.data_migration.all_counts_match:
            return False
        if self.validation is not None and not self.validation.all_ok:
            return False
        if self.mongo_simulation is not None and not self.mongo_simulation.validation.get("data_valid", False):
            return False
        if self.conciliated_plan is not None and self.conciliated_plan.conflicts:
            return False
        return True

    @property
    def applied(self) -> bool:
        return self.execution.applied

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "applied": self.applied,
            "plan": self.plan.to_dict(),
            "execution": self.execution.to_dict(),
            "readiness": self.readiness.to_dict(),
            "data_migration": asdict(self.data_migration) if self.data_migration is not None else None,
            "validation": self.validation.to_dict() if self.validation is not None else None,
            "code_changes_planned": self.code_changes_planned,
            "code_changes_applied": self.code_changes_applied,
            "mongo_simulation": self.mongo_simulation.to_dict() if self.mongo_simulation is not None else None,
            "conciliated_plan": self.conciliated_plan.to_dict() if self.conciliated_plan is not None else None,
        }


def simulate_document_transition(
    plan: StackTransitionPlan,
    *,
    target_uri: str = "mongodb://localhost:27017",
    temporary_database: str = "dbbridge_simulation",
    fixtures: dict[str, list[dict]] | None = None,
    keep_simulation: bool = False,
    environment: str = "development",
    confirm_production: bool = False,
    code_path: str | Path | None = None,
) -> MongoSimulationReport:
    """Aciona o adaptador de simulação REAL do MongoDB (`MongoSimulationExecutor`, PyMongo de
    verdade) a partir de um plano já gerado por `plan_schema_transition(..., target="mongodb")`.

    Antes desta função, um plano com destino documental nunca chegava a rodar simulação nenhuma
    através do fluxo `auto` — ficava só como blueprint pra leitura. Dois gates de segurança
    independentes continuam intactos e não são contornados aqui:
    1. `plan.blocked` (ex: schema com TRIGGER) continua impedindo até a simulação.
    2. `MongoSimulationExecutor.simulate()` tem seu PRÓPRIO gate (`is_safe_simulation_uri`) que
       recusa rodar contra algo que pareça produção, a menos que `confirm_production=True` seja
       passado explicitamente — aplicação real em produção nunca acontece por acidente.
    """
    if plan.target_model != DataModel.DOCUMENT:
        raise ValueError(f"simulate_document_transition espera um plano documental, recebeu '{plan.target_model.value}'.")
    if plan.blueprint is None:
        raise ValueError("Plano sem blueprint universal — gere com plan_schema_transition antes.")
    if plan.blocked:
        raise ValueError(
            "Plano contem bloqueios semanticos (ex: TRIGGER) e nao pode ser simulado automaticamente."
        )
    return MongoSimulationExecutor().simulate(
        plan.blueprint,
        target_uri=target_uri,
        temporary_database=temporary_database,
        fixtures=fixtures,
        keep_simulation=keep_simulation,
        environment=environment,
        confirm_production=confirm_production,
        code_path=code_path,
    )


def _adapt_code(code_path: str | Path, source: str, target: str, authorize: bool) -> tuple[int, int]:
    planned = 0
    applied = 0
    root = Path(code_path)
    backup_dir = root / ".dbbridge_backups"
    for path in sorted(root.rglob("*.py")):
        if any(part in ("venv", ".venv", "__pycache__", ".dbbridge_backups") for part in path.parts):
            continue
        changes = plan_file(path, source, target)
        planned += len(changes)
        if authorize and changes:
            if apply_changes(path, changes, backup_dir):
                applied += sum(1 for c in changes if c.status == "APPLIED")
    return planned, applied


def auto_transition(
    source_sql: str,
    source_dialect: str,
    target: str,
    *,
    target_model: DataModel | str = "auto",
    source_dsn: str | None = None,
    target_dsn: str | None = None,
    tables: list[str] | None = None,
    code_path: str | Path | None = None,
    use_ai: bool = False,
    use_ai_conciliation: bool = False,
    ai_endpoint: str | None = None,
    client_token: str | None = None,
    authorize_code: bool = False,
    mongo_target_uri: str | None = None,
    mongo_temporary_database: str = "dbbridge_simulation",
    mongo_fixtures: dict[str, list[dict]] | None = None,
    mongo_keep_simulation: bool = False,
    mongo_environment: str = "development",
    mongo_confirm_production: bool = False,
) -> AutoTransitionResult:
    """Roda o maximo possivel automaticamente — pra SQL e pra NoSQL (MongoDB).

    - Sem `target_dsn`: so planeja e faz dry-run (destino relacional).
    - Com `target_dsn`: aplica schema relacional se o plano for seguro.
    - Com `source_dsn` + `tables`: migra dados relacionais e valida contagens.
    - Com `mongo_target_uri` (destino documental): roda a simulacao REAL do MongoDB
      (`simulate_document_transition`) em vez de so devolver o blueprint — nunca contra algo que
      pareca producao, a menos que `mongo_confirm_production=True` seja passado explicitamente.
    - `use_ai=True`: relatorio de prontidao simples (resumo + acoes), mesmo de sempre.
    - `use_ai_conciliation=True`: conciliacao completa por decisao (`hybrid.py`) — a IA propoe
      decisoes por entidade (embed/reference, particionamento, etc.) e qualquer CONFLITO com uma
      decisao determinística (`origin='rule'`) fica bloqueado pra revisao humana, nunca resolvido
      silenciosamente a favor da IA. Precisa de `DBBRIDGE_AI_ENDPOINT`/`DBBRIDGE_CLIENT_TOKEN` (ou
      os parametros equivalentes) — sem isso, degrada pra `conciliated_plan=None` sem quebrar o
      resto do fluxo, mesmo principio de "IA nunca falha o determinístico" do resto do modulo.
    """
    plan = plan_schema_transition(source_sql, source_dialect, target, target_model)
    readiness = build_readiness_report(plan, code_path=code_path)
    if use_ai:
        readiness = OpenAIMigrationAdvisor(backend_url=ai_endpoint, client_token=client_token).advise(readiness)

    conciliated_plan: FinalMigrationPlan | None = None
    if use_ai_conciliation and plan.blueprint is not None:
        try:
            advice = request_ai_advice(plan, code_path=code_path, backend_url=ai_endpoint, client_token=client_token)
            conciliated_plan = merge_plan_with_ai(plan, advice)
        except (AIValidationError, OSError, ValueError):
            conciliated_plan = None

    code_planned = code_applied = 0
    if code_path is not None:
        code_planned, code_applied = _adapt_code(code_path, source_dialect, target, authorize_code)
        if authorize_code:
            readiness = build_readiness_report(plan, code_path=code_path)
            if use_ai:
                readiness = OpenAIMigrationAdvisor(backend_url=ai_endpoint, client_token=client_token).advise(readiness)

    mongo_simulation: MongoSimulationReport | None = None
    if plan.target_model == DataModel.DOCUMENT and mongo_target_uri is not None and not plan.blocked:
        mongo_simulation = simulate_document_transition(
            plan,
            target_uri=mongo_target_uri,
            temporary_database=mongo_temporary_database,
            fixtures=mongo_fixtures,
            keep_simulation=mongo_keep_simulation,
            environment=mongo_environment,
            confirm_production=mongo_confirm_production,
            code_path=code_path,
        )

    target_conn = None
    source_conn = None
    try:
        if target_dsn and plan.target_model == DataModel.RELATIONAL:
            target_conn = connect(source_dialect, target, target_dsn)

        execution = execute_transition_plan(plan, target_conn, apply=target_conn is not None)

        data_result = None
        validation = None
        if execution.ok and execution.applied and source_dsn and target_dsn and tables:
            source_conn = connect(source_dialect, source_dialect, source_dsn)
            if target_conn is None:
                target_conn = connect(source_dialect, target, target_dsn)
            data_result = migrate_data(source_conn, target_conn, tables)
            validation = validate(source_conn, target_conn, {t: None for t in tables})

        return AutoTransitionResult(
            plan,
            execution,
            readiness,
            data_result,
            validation,
            code_planned,
            code_applied,
            mongo_simulation,
            conciliated_plan,
        )
    finally:
        if source_conn is not None:
            source_conn.close()
        if target_conn is not None:
            target_conn.close()
