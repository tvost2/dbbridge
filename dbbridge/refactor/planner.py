"""Planner do `eject` — decide, pra cada ponto de persistencia achado pelo scanner, qual estrategia
de transformacao usar e com que confianca, e monta o plano de SCHEMA (reaproveitando ao maximo o
que ja existe: `core.planner.translate` pra SQL->SQL, `automation.planner.plan_schema_transition`
pra SQL->qualquer-familia-NoSQL, e o novo `reverse_inference.py` pra NoSQL->SQL).

Nao inventa suporte: quando falta informacao de schema (nem DDL de origem nem amostras de
documento foram fornecidas) ou o par origem/destino nao tem estrategia automatica, o plano marca
`manual_review`/`unsupported` explicitamente em vez de fingir uma decisao.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..automation.planner import StackTransitionPlan, plan_schema_transition
from ..core.planner import TranslationResult, translate
from ..core.renderer import available_renderers
from ..core.types import DataModel
from .capabilities import DatabaseCapabilities, SupportLevel, get_database_capabilities
from .confidence import ConfidenceLevel
from .models import ProjectPersistenceIR
from .reverse_inference import ReverseInferenceReport, infer_schema_from_documents

_FAMILY_TO_MODEL_STRING = {
    DataModel.RELATIONAL: "relational",
    DataModel.DOCUMENT: "document",
    DataModel.KEY_VALUE: "key_value",
    DataModel.GRAPH: "graph",
    DataModel.WIDE_COLUMN: "wide_column",
    DataModel.SEARCH: "search",
}

_ORM_TARGET_SUPPORT = {
    "sqlalchemy_orm": {"sqlite", "postgres", "mysql"},
    "sqlalchemy_core": {"sqlite", "postgres", "mysql"},
    "django_orm": {"sqlite", "postgres", "mysql"},
    "prisma": {"sqlite", "postgres", "mysql", "mongodb"},
    "sequelize": {"sqlite", "postgres", "mysql"},
    "typeorm": {"sqlite", "postgres", "mysql"},
}


@dataclass
class EjectDecision:
    site_kind: str  # "connection" | "query" | "dependency" | "configuration" | "unsupported"
    site_index: int
    strategy: str
    confidence: ConfidenceLevel
    reason: str

    def to_dict(self) -> dict:
        return {
            "site_kind": self.site_kind,
            "site_index": self.site_index,
            "strategy": self.strategy,
            "confidence": self.confidence.value,
            "reason": self.reason,
        }


@dataclass
class EjectPlan:
    project_ir: ProjectPersistenceIR
    target_database: str
    style: str
    target_capabilities: DatabaseCapabilities | None
    schema_plan: StackTransitionPlan | TranslationResult | ReverseInferenceReport | None
    decisions: list[EjectDecision] = field(default_factory=list)
    blockers: list[str] = field(default_factory=list)

    @property
    def can_apply(self) -> bool:
        return not self.blockers

    def decisions_by_confidence(self, level: ConfidenceLevel) -> list[EjectDecision]:
        return [d for d in self.decisions if d.confidence == level]

    def to_dict(self) -> dict:
        schema_plan_dict = None
        if isinstance(self.schema_plan, StackTransitionPlan):
            schema_plan_dict = {"kind": "stack_transition_plan", **self.schema_plan.to_dict()}
        elif isinstance(self.schema_plan, TranslationResult):
            schema_plan_dict = {
                "kind": "translation_result",
                "sql": self.schema_plan.sql,
                "review_required": self.schema_plan.review_required,
            }
        elif isinstance(self.schema_plan, ReverseInferenceReport):
            schema_plan_dict = {"kind": "reverse_inference", **self.schema_plan.to_dict()}
        return {
            "target_database": self.target_database,
            "style": self.style,
            "target_capabilities": self.target_capabilities.to_dict() if self.target_capabilities else None,
            "schema_plan": schema_plan_dict,
            "decisions": [d.to_dict() for d in self.decisions],
            "blockers": list(self.blockers),
            "can_apply": self.can_apply,
        }


def _plan_schema(
    target_database: str,
    target_capabilities: DatabaseCapabilities | None,
    *,
    source_schema_sql: str | None,
    source_dialect: str | None,
    sample_documents: dict[str, list[dict]] | None,
    blockers: list[str],
):
    """A decisao de QUAL mecanismo usar depende do que foi EXPLICITAMENTE fornecido pelo chamador
    (`source_schema_sql`+`source_dialect` vs `sample_documents`), nunca do que o scanner detectou
    no codigo — o scanner sabe que "existe uma conexao dbbridge", nao qual e o DDL real por tras
    dela; so o usuario (via `--schema-file`/introspeccao) tem essa informacao."""
    if target_capabilities is None:
        blockers.append(f"Banco-alvo '{target_database}' nao esta no registro de capacidades do eject.")
        return None
    if target_capabilities.level == SupportLevel.UNSUPPORTED:
        blockers.append(
            f"Banco-alvo '{target_capabilities.name}' tem nivel 'unsupported' — sem parser/blueprint disponivel."
        )
        return None

    if source_schema_sql and source_dialect:
        if target_capabilities.family == DataModel.RELATIONAL:
            if target_capabilities.name not in available_renderers():
                blockers.append(
                    f"Banco-alvo '{target_capabilities.name}' tem nivel '{target_capabilities.level.value}' mas "
                    "nao tem renderer SQL registrado nesta versao — sem traducao de schema automatica."
                )
                return None
            return translate(source_schema_sql, source_dialect, target_capabilities.name)
        model_string = _FAMILY_TO_MODEL_STRING[target_capabilities.family]
        return plan_schema_transition(source_schema_sql, source_dialect, target_capabilities.name, model_string)

    if sample_documents:
        if target_capabilities.family == DataModel.RELATIONAL:
            return infer_schema_from_documents(sample_documents, known_collection_names=set(sample_documents))
        blockers.append(
            f"Conversao de amostras de documento pra familia '{target_capabilities.family.value}' "
            "nao tem estrategia automatica nesta versao — requer revisao manual completa do schema."
        )
        return None

    # Ausencia de schema NAO e um blocker (`analyze`/`dry-run`/rewrite de codigo funcionam sem
    # isso) — so significa que nao ha schema pra planejar ainda. `schema_plan is None` no relatorio
    # ja comunica isso; forcar isso pra dentro de `blockers` reprovaria todo `--analyze` que ainda
    # nao tem `--schema-file`/`--sample-from-uri`, o que seria um falso negativo.
    return None


def _decide_connection_strategy(conn, target_capabilities: DatabaseCapabilities | None) -> EjectDecision:
    idx = -1  # preenchido pelo chamador
    if target_capabilities is None:
        return EjectDecision("connection", idx, "unsupported", ConfidenceLevel.BLOCKED, "Banco-alvo desconhecido.")

    already_target = conn.source_database == target_capabilities.name
    if already_target and conn.style == "native_driver":
        return EjectDecision(
            "connection", idx, "no_change", ConfidenceLevel.DETERMINISTIC, "Ja usa driver nativo do banco-alvo."
        )

    if not target_capabilities.rewrite:
        return EjectDecision(
            "connection",
            idx,
            "manual_review",
            ConfidenceLevel.MANUAL,
            f"Banco-alvo '{target_capabilities.name}' ainda nao suporta rewrite automatico de conexao.",
        )

    base_confidence = ConfidenceLevel.HIGH if conn.language == "python" else ConfidenceLevel.MEDIUM
    if conn.style == "dbbridge_compat":
        return EjectDecision(
            "connection",
            idx,
            "rewrite_native_driver",
            ConfidenceLevel.DETERMINISTIC if conn.language == "python" else base_confidence,
            "Chamada dbbridge.connect() sera trocada pelo driver nativo do banco-alvo.",
        )
    return EjectDecision(
        "connection",
        idx,
        "rewrite_native_driver",
        base_confidence,
        f"Conexao nativa de '{conn.source_database or 'origem desconhecida'}' sera adaptada para '{target_capabilities.name}'.",
    )


def _decide_orm_strategy(framework: str, target_capabilities: DatabaseCapabilities | None) -> EjectDecision:
    idx = -1
    if target_capabilities is None:
        return EjectDecision("connection", idx, "unsupported", ConfidenceLevel.BLOCKED, "Banco-alvo desconhecido.")
    supported = _ORM_TARGET_SUPPORT.get(framework, set())
    if target_capabilities.name in supported:
        return EjectDecision(
            "connection",
            idx,
            "update_orm_dialect_config",
            ConfidenceLevel.HIGH,
            f"'{framework}' ja suporta '{target_capabilities.name}' — so a config de conexao muda (preserve-current-style).",
        )
    return EjectDecision(
        "connection",
        idx,
        "manual_review",
        ConfidenceLevel.MANUAL,
        f"'{framework}' nao tem suporte conhecido a '{target_capabilities.name}' nesta versao do eject.",
    )


def plan_eject(
    project_ir: ProjectPersistenceIR,
    *,
    style: str = "preserve-current-style",
    source_schema_sql: str | None = None,
    source_dialect: str | None = None,
    sample_documents: dict[str, list[dict]] | None = None,
) -> EjectPlan:
    blockers: list[str] = []
    target_capabilities = get_database_capabilities(project_ir.target_database)

    schema_plan = _plan_schema(
        project_ir.target_database,
        target_capabilities,
        source_schema_sql=source_schema_sql,
        source_dialect=source_dialect,
        sample_documents=sample_documents,
        blockers=blockers,
    )

    decisions: list[EjectDecision] = []
    for i, conn in enumerate(project_ir.connection_sites):
        if conn.style == "orm":
            frameworks_here = [f for f in project_ir.frameworks if f in _ORM_TARGET_SUPPORT]
            decision = (
                _decide_orm_strategy(frameworks_here[0], target_capabilities)
                if frameworks_here
                else _decide_connection_strategy(conn, target_capabilities)
            )
        else:
            decision = _decide_connection_strategy(conn, target_capabilities)
        decision.site_index = i
        decisions.append(decision)

    for i, query in enumerate(project_ir.query_sites):
        confidence = ConfidenceLevel.HIGH if query.parameter_style and query.query_kind != "other" else ConfidenceLevel.MEDIUM
        if query.requires_ai:
            confidence = ConfidenceLevel.LOW
        decisions.append(
            EjectDecision(
                "query",
                i,
                "rewrite_placeholder" if query.parameter_style else "manual_review",
                confidence,
                "Placeholder/sintaxe de query adaptado pro dialeto do banco-alvo."
                if query.parameter_style
                else "Query sem placeholder reconhecido — revisar manualmente.",
            )
        )

    for i, dep in enumerate(project_ir.dependency_sites):
        if dep.role == "dbbridge":
            decisions.append(
                EjectDecision(
                    "dependency",
                    i,
                    "remove_dbbridge_dependency",
                    ConfidenceLevel.DETERMINISTIC,
                    "Dependencia do dbbridge sera removida somente na etapa de finalizacao.",
                )
            )
        elif dep.role == "driver" and target_capabilities is not None:
            decisions.append(
                EjectDecision(
                    "dependency",
                    i,
                    "keep_or_replace_driver_dependency",
                    ConfidenceLevel.DETERMINISTIC,
                    f"Driver existente sera avaliado contra o driver recomendado para '{target_capabilities.name}'.",
                )
            )

    for i, _unsupported in enumerate(project_ir.unsupported_sites):
        decisions.append(
            EjectDecision(
                "unsupported",
                i,
                "unsupported",
                ConfidenceLevel.BLOCKED,
                "Banco sem parser/blueprint disponivel — fica somente no relatorio, nunca em transformacao.",
            )
        )

    return EjectPlan(
        project_ir=project_ir,
        target_database=project_ir.target_database,
        style=style,
        target_capabilities=target_capabilities,
        schema_plan=schema_plan,
        decisions=decisions,
        blockers=blockers,
    )


__all__ = ["EjectDecision", "EjectPlan", "plan_eject"]
