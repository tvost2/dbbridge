"""Orquestrador do `eject` — API publica (`EjectConfig`/`eject_project`). Cada modo (`analyze`,
`dry_run`, `apply`, `migrate`, `validate`, `finalize`) e aditivo: rodar so `analyze=True` nunca
escreve nada; `apply=True` escreve codigo mas nunca aplica schema/dados reais; `migrate=True` exige
DSNs e passa pelos gates de `safety.py`; `finalize=True` so remove o dbbridge quando TODOS os
criterios do manifesto batem.

Modo padrao (nenhuma flag marcada) equivale a `analyze=True, dry_run=True` — nunca aplica nada
sozinho, por design (mesma garantia que o resto do projeto ja da pro modo `auto`).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from ..automation.planner import StackTransitionPlan
from ..codemod.codemod import APPLIED as APPLIED_CODEMOD
from ..codemod.codemod import apply_changes as codemod_apply_changes
from ..codemod.codemod import plan_file as codemod_plan_file
from ..compat.runtime import connect as db_connect
from ..core.types import DataModel
from ..migration.data_migration import DataMigrationResult, migrate_data
from ..migration.schema_migration import SchemaMigrationResult, migrate_schema
from ..migration.validator import ValidationReport
from .confidence import ConfidenceLevel
from .equivalence import CrudEquivalenceReport, run_crud_equivalence_smoke_test, validate_relational_data_equivalence
from .executor import ExecutionSummary, apply_dependency_changes, apply_eject_patches, generate_all_patches
from .manifest import EjectManifest, read_manifest, write_json_report, write_manifest, write_text_report
from .patches import apply_patches_to_file
from .planner import EjectPlan, plan_eject
from .project_ir import build_project_ir
from .safety import GitStatus, check_migration_allowed, git_status
from .scanner import ScanOptions
from .transformations.imports import generate_remove_dbbridge_import_patches

_DBBRIDGE_VERSION = "0.2.0-eject"


@dataclass
class EjectConfig:
    project_root: str
    target: str
    style: str = "preserve-current-style"
    source_schema_sql: str | None = None
    source_dialect: str | None = None
    sample_documents: dict[str, list[dict]] | None = None
    analyze: bool = False
    dry_run: bool = False
    apply: bool = False
    migrate: bool = False
    validate: bool = False
    finalize: bool = False
    ai_conciliation: bool = False
    ai_endpoint: str | None = None
    client_token: str | None = None
    min_confidence: str = "high"
    allow_medium_confidence: bool = False
    confirm_production: bool = False
    allow_hosts: tuple[str, ...] = ()
    backup_confirmed: bool = False
    source_dsn: str | None = None
    target_dsn: str | None = None
    tables: list[str] | None = None

    def __post_init__(self):
        if not (self.analyze or self.dry_run or self.apply or self.migrate or self.validate or self.finalize):
            self.analyze = True
            self.dry_run = True


@dataclass
class EjectResult:
    project_ir_summary: dict
    plan: EjectPlan
    git_status: GitStatus
    patches_planned: list[dict] = field(default_factory=list)
    execution: ExecutionSummary | None = None
    schema_migration: SchemaMigrationResult | None = None
    data_migration: DataMigrationResult | None = None
    data_validation: ValidationReport | None = None
    crud_equivalence: CrudEquivalenceReport | None = None
    finalized: bool = False
    finalize_pending: list[str] = field(default_factory=list)
    manifest: EjectManifest | None = None

    @property
    def ok(self) -> bool:
        if not self.plan.can_apply:
            return False
        if self.manifest is not None and self.manifest.blockers:
            return False
        if self.data_validation is not None and not self.data_validation.all_ok:
            return False
        if self.crud_equivalence is not None and not self.crud_equivalence.passed:
            return False
        return True

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "project": self.project_ir_summary,
            "plan": self.plan.to_dict(),
            "git_status": self.git_status.to_dict(),
            "patches_planned": self.patches_planned,
            "execution": self.execution.to_dict() if self.execution else None,
            "schema_migration": {
                "statements_executed": self.schema_migration.statements_executed,
                "sql": self.schema_migration.sql,
            }
            if self.schema_migration
            else None,
            "data_migration": vars(self.data_migration) if self.data_migration else None,
            "data_validation": self.data_validation.to_dict() if self.data_validation else None,
            "crud_equivalence": self.crud_equivalence.to_dict() if self.crud_equivalence else None,
            "finalized": self.finalized,
            "finalize_pending": self.finalize_pending,
            "manifest": self.manifest.to_dict() if self.manifest else None,
        }


def _confidence_from_string(value: str) -> ConfidenceLevel:
    try:
        return ConfidenceLevel(value)
    except ValueError:
        return ConfidenceLevel.HIGH


def _finalize_checklist(project_root: Path, plan: EjectPlan, manifest: EjectManifest) -> list[str]:
    pending = []
    rescanned = build_project_ir(project_root, plan.target_database, options=ScanOptions())
    # Precondicao funcional: toda chamada dbbridge.connect() precisa ja ter sido reescrita por
    # --apply. O IMPORT morto e a entrada de dependencia NAO sao precondicao — sao exatamente o
    # que a acao de --finalize remove logo abaixo, depois que este checklist aprova.
    unrewritten = [c for c in rescanned.connection_sites if c.style == "dbbridge_compat"]
    if unrewritten:
        pending.append(
            f"{len(unrewritten)} chamada(s) dbbridge.connect() ainda nao foram reescritas — rode --apply antes de --finalize."
        )
    if not plan.can_apply:
        pending.append("Plano ainda tem bloqueadores semanticos abertos.")
    if manifest.patches_failed:
        pending.append(f"{manifest.patches_failed} patch(es) falharam e nao foram aplicados.")
    for check_name in ("python_compile", "ruff", "mypy", "pytest"):
        result = manifest.validations.get(check_name)
        if result is not None and result.get("ran") and not result.get("passed"):
            pending.append(f"Validacao estatica '{check_name}' nao passou.")
    if manifest.test_results is not None and not manifest.test_results.get("passed", True):
        pending.append("Equivalencia CRUD/comportamento nao passou.")
    if "migrate" in manifest.mode_history and not manifest.validations.get("data_validation", {}).get("all_ok", False):
        pending.append("Migracao de dados foi rodada mas validacao de contagem/checksum nao aprovou.")
    if not manifest.rollback_available:
        pending.append("Nenhum backup de codigo disponivel — rode --apply antes de --finalize, ou nao ha nada pra reverter se falhar.")
    return pending


def eject_project(config: EjectConfig) -> EjectResult:
    root = Path(config.project_root).resolve()
    gitstat = git_status(root)
    manifest = read_manifest(root) or EjectManifest(
        dbbridge_version=_DBBRIDGE_VERSION, project_root=str(root), target_database=config.target, style=config.style
    )
    manifest.target_database = config.target
    manifest.style = config.style

    project_ir = build_project_ir(root, config.target, options=ScanOptions())
    manifest.languages = list(project_ir.languages)
    manifest.frameworks = list(project_ir.frameworks)
    manifest.source_databases = list(project_ir.source_databases)
    manifest.files_analyzed = len({c.span.file for c in project_ir.connection_sites} | {q.file for q in project_ir.query_sites})

    plan = plan_eject(
        project_ir,
        style=config.style,
        source_schema_sql=config.source_schema_sql,
        source_dialect=config.source_dialect,
        sample_documents=config.sample_documents,
    )
    manifest.blockers = list(plan.blockers)

    if config.ai_conciliation and isinstance(plan.schema_plan, StackTransitionPlan) and plan.schema_plan.blueprint is not None:
        from ..automation.hybrid import AIValidationError, merge_plan_with_ai, request_ai_advice

        try:
            advice = request_ai_advice(plan.schema_plan, backend_url=config.ai_endpoint, client_token=config.client_token)
            conciliated = merge_plan_with_ai(plan.schema_plan, advice)
            manifest.ai_decisions_count = len(advice.decisions)
            manifest.ai_conciliation_succeeded = True
            if conciliated.conflicts:
                manifest.blockers.append("Conciliacao por IA encontrou conflito com decisao deterministica — revisao humana necessaria.")
        except (AIValidationError, OSError, ValueError):
            pass

    result = EjectResult(project_ir_summary=project_ir.to_dict(), plan=plan, git_status=gitstat)

    if config.dry_run and not config.apply:
        patches = generate_all_patches(plan)
        result.patches_planned = [p.to_dict() for p in patches]
        manifest.patches_planned = len(patches)

    if config.apply:
        min_conf = _confidence_from_string(config.min_confidence)
        summary = apply_eject_patches(plan, min_confidence=min_conf, allow_medium=config.allow_medium_confidence)
        dep_changes = apply_dependency_changes(project_ir, config.target)
        summary.dependency_changes = dep_changes

        # Placeholder de query (`?`/`%s`) reaproveita o MESMO motor de `codemod/codemod.py` que
        # `dbbridge apply` ja usa — nao reinventa, e sem isso o plano prometeria
        # `rewrite_placeholder` (decisao HIGH) sem nunca de fato aplicar.
        if config.source_dialect and plan.target_capabilities and plan.target_capabilities.family == DataModel.RELATIONAL:
            query_files = {q.file for q in project_ir.query_sites if q.query_kind != "other"}
            for query_file in query_files:
                changes = codemod_plan_file(query_file, config.source_dialect, config.target)
                if apply_changes := [c for c in changes if c.status == APPLIED_CODEMOD]:
                    ok = codemod_apply_changes(query_file, changes, query_file.parent / ".dbbridge" / "backups")
                    if ok:
                        manifest.rollback_available = True
                        if str(query_file) not in summary.files_changed:
                            summary.files_changed.append(str(query_file))
                        manifest.patches_applied += len(apply_changes)

        result.execution = summary
        result.patches_planned = [p.to_dict() for p in summary.patches_planned]
        manifest.patches_planned = len(summary.patches_planned)
        manifest.patches_applied = len(summary.patches_applied)
        manifest.patches_failed = len([p for p in summary.patches_skipped if p.status == "FAILED_SYNTAX_CHECK"])
        manifest.files_changed = sorted(set(manifest.files_changed) | set(summary.files_changed) | set(dep_changes))
        manifest.rollback_available = manifest.rollback_available or bool(summary.patches_applied) or bool(dep_changes)
        manifest.mode_history.append("apply")

    if config.migrate:
        gate = check_migration_allowed(
            config.target_dsn or "",
            confirm_production=config.confirm_production,
            allow_hosts=config.allow_hosts,
            backup_confirmed=config.backup_confirmed,
            plan_blocked=not plan.can_apply,
            target_supports_execution=bool(plan.target_capabilities and plan.target_capabilities.schema_migration),
        )
        manifest.mode_history.append("migrate")
        if not gate.allowed:
            manifest.blockers.extend(gate.reasons)
        elif config.source_schema_sql and config.source_dialect and config.target_dsn:
            target_conn = db_connect(config.source_dialect, config.target, config.target_dsn)
            schema_result = migrate_schema(
                config.source_schema_sql, config.source_dialect, config.target, target_connection=target_conn
            )
            result.schema_migration = schema_result
            if config.source_dsn and config.tables:
                source_conn = db_connect(config.source_dialect, config.source_dialect, config.source_dsn)
                data_result = migrate_data(source_conn, target_conn, config.tables)
                result.data_migration = data_result
                validation = validate_relational_data_equivalence(source_conn, target_conn, {t: None for t in config.tables})
                result.data_validation = validation
                manifest.validations["data_validation"] = {"all_ok": validation.all_ok}
                source_conn.close()
            crud_report = run_crud_equivalence_smoke_test(target_conn)
            result.crud_equivalence = crud_report
            manifest.test_results = crud_report.to_dict()
            target_conn.close()

    if config.validate:
        from .validation import run_python_static_validation

        static_report = run_python_static_validation(root, exclude_dirs=frozenset({".git", "node_modules", ".venv", "venv", "__pycache__"}))
        for check in static_report.checks:
            manifest.validations[check.tool] = {"ran": check.ran, "passed": check.passed}
        write_json_report(root, "compatibility-report.json", static_report.to_dict())
        manifest.mode_history.append("validate")

    if config.finalize:
        pending = _finalize_checklist(root, plan, manifest)
        result.finalize_pending = pending
        if not pending:
            # Varre TODO arquivo .py do projeto (nao so os `connection_sites` do scan original) —
            # depois de --apply, a chamada de conexao ja foi reescrita e deixa de aparecer como
            # `connection_sites`, mas o IMPORT morto (`from dbbridge... import connect`) continua
            # la ate finalize remove-lo agora; filtrar por connection_sites deixaria esse import
            # morto pra tras pra sempre.
            exclude_dirs = frozenset({".git", "node_modules", ".venv", "venv", "__pycache__", ".dbbridge"})
            for path in sorted(root.rglob("*.py")):
                if any(part in exclude_dirs for part in path.relative_to(root).parts):
                    continue
                try:
                    text = path.read_text(encoding="utf-8-sig")
                except (OSError, UnicodeDecodeError):
                    continue
                remove_patches = generate_remove_dbbridge_import_patches(path, text)
                if remove_patches:
                    _, applied_here = apply_patches_to_file(path, remove_patches, root / ".dbbridge" / "backups")
                    if any(p.status == "APPLIED" for p in applied_here) and str(path) not in manifest.files_changed:
                        manifest.files_changed.append(str(path))
            for dep in project_ir.dependency_sites:
                if dep.role == "dbbridge" and dep.file.name in ("requirements.txt", "requirements-dev.txt"):
                    from .dependencies import remove_package_lines
                    from .patches import backup_file

                    backup_file(dep.file, dep.file.parent / ".dbbridge" / "backups")
                    if remove_package_lines(dep.file, {"dbbridgekit", "dbbridge"}):
                        if str(dep.file) not in manifest.files_changed:
                            manifest.files_changed.append(str(dep.file))
            manifest.finalized = True
            result.finalized = True
            write_text_report(
                root,
                "eject-manifest-summary.md",
                f"# Eject finalizado\n\nBanco-alvo: {config.target}\nArquivos alterados: {len(manifest.files_changed)}\n",
            )
        manifest.mode_history.append("finalize")

    write_json_report(root, "eject-plan.json", plan.to_dict())
    write_manifest(root, manifest)
    result.manifest = manifest
    return result


__all__ = ["EjectConfig", "EjectResult", "eject_project"]
