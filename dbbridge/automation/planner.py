"""Planejador semantico para transicoes de stack.

Esta camada e a fundacao para um agente/IA: ela transforma entrada SQL em um plano auditavel,
separa o que pode ser aplicado automaticamente do que precisa de revisao e tambem projeta um alvo
documental inicial para futuras migracoes SQL -> NoSQL.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.ir import DocumentCollection, Schema, SemanticNote
from ..core.parser import get_parser
from ..core.planner import translate
from ..core.renderer import available_renderers
from ..core.types import DataModel, SemanticRisk
from .blueprint import UniversalBlueprint, blueprint_from_schema
from .targets import get_target_profile, infer_data_model


@dataclass
class PlanIssue:
    risk: SemanticRisk
    target: str
    reason: str
    suggestion: str | None = None


@dataclass
class PlanStep:
    name: str
    action: str
    automated: bool
    risk: SemanticRisk = SemanticRisk.AUTO


@dataclass
class StackTransitionPlan:
    source_dialect: str
    target: str
    target_model: DataModel
    source_schema: Schema
    target_schema: Schema | None = None
    translated_sql: str = ""
    steps: list[PlanStep] = field(default_factory=list)
    issues: list[PlanIssue] = field(default_factory=list)
    blueprint: UniversalBlueprint | None = None

    @property
    def can_auto_apply(self) -> bool:
        return all(issue.risk == SemanticRisk.AUTO for issue in self.issues)

    @property
    def review_required(self) -> bool:
        return any(issue.risk == SemanticRisk.REVIEW_REQUIRED for issue in self.issues)

    @property
    def blocked(self) -> bool:
        return any(issue.risk == SemanticRisk.BLOCKED for issue in self.issues)

    def to_dict(self) -> dict:
        return {
            "source_dialect": self.source_dialect,
            "target": self.target,
            "target_model": self.target_model.value,
            "can_auto_apply": self.can_auto_apply,
            "review_required": self.review_required,
            "blocked": self.blocked,
            "translated_sql": self.translated_sql,
            "steps": [
                {"name": s.name, "action": s.action, "automated": s.automated, "risk": s.risk.value} for s in self.steps
            ],
            "issues": [
                {"risk": i.risk.value, "target": i.target, "reason": i.reason, "suggestion": i.suggestion}
                for i in self.issues
            ],
            "blueprint": self.blueprint.to_dict() if self.blueprint else None,
        }


def _parse_source(source_sql: str, source_dialect: str) -> tuple[Schema, list[PlanIssue]]:
    parse_result = get_parser(source_dialect).parse(source_sql)
    issues = [
        PlanIssue(SemanticRisk.REVIEW_REQUIRED, f.statement[:120], f.reason, "Revisar DDL antes de aplicar.")
        for f in parse_result.findings
    ]
    return parse_result.schema, issues


def _plan_relational(source_sql: str, source_dialect: str, target_dialect: str) -> StackTransitionPlan:
    if target_dialect not in available_renderers():
        schema, issues = _parse_source(source_sql, source_dialect)
        profile = get_target_profile(target_dialect)
        label = profile.name if profile else target_dialect
        issues.append(
            PlanIssue(
                SemanticRisk.BLOCKED,
                label,
                f"Target relacional '{target_dialect}' ainda nao tem renderer implementado.",
                "Adicionar modulo de dialeto com parser/renderer ou instalar plugin de dialeto.",
            )
        )
        return StackTransitionPlan(
            source_dialect,
            target_dialect,
            DataModel.RELATIONAL,
            schema,
            steps=[
                PlanStep(
                    "register_dialect",
                    f"Implementar ou instalar renderer para {target_dialect}.",
                    False,
                    SemanticRisk.BLOCKED,
                )
            ],
            issues=issues,
            blueprint=blueprint_from_schema(
                schema,
                source_dialect=source_dialect,
                target=target_dialect,
                target_model=DataModel.RELATIONAL,
                issues=issues,
            ),
        )
    result = translate(source_sql, source_dialect, target_dialect)
    issues = [
        PlanIssue(SemanticRisk.REVIEW_REQUIRED, f.statement[:120], f.reason, "Ajustar manualmente ou ensinar o parser.")
        for f in result.parse_findings
    ]
    issues.extend(
        PlanIssue(SemanticRisk.REVIEW_REQUIRED, f.target, f.reason, "Ajustar renderer ou manter artefato para revisao.")
        for f in result.render_findings
    )
    steps = [
        PlanStep("parse", f"Parsear DDL {source_dialect} para IR semantica.", True),
        PlanStep(
            "render",
            f"Renderizar IR para {target_dialect}.",
            True,
            SemanticRisk.AUTO if not issues else SemanticRisk.REVIEW_REQUIRED,
        ),
        PlanStep("validate", "Aplicar em ambiente temporario e validar contagens/checksums antes do cutover.", True),
    ]
    return StackTransitionPlan(
        source_dialect=source_dialect,
        target=target_dialect,
        target_model=DataModel.RELATIONAL,
        source_schema=result.schema,
        target_schema=result.schema,
        translated_sql=result.sql,
        steps=steps,
        issues=issues,
        blueprint=blueprint_from_schema(
            result.schema,
            source_dialect=source_dialect,
            target=target_dialect,
            target_model=DataModel.RELATIONAL,
            issues=issues,
        ),
    )


def _document_collection_for_table(schema: Schema, table_name: str) -> DocumentCollection:
    table = schema.table(table_name)
    assert table is not None
    collection = DocumentCollection(name=table.name, fields=list(table.columns), source_table=table.name)
    for fk in table.foreign_keys:
        collection.reference_fields.extend(fk.columns)
        collection.notes.append(
            SemanticNote(
                SemanticRisk.REVIEW_REQUIRED,
                table.name,
                f"Relacao {table.name}.{','.join(fk.columns)} -> {fk.ref_table} precisa de decisao documental.",
                "Escolher entre embedding, referencia por id ou duplicacao controlada.",
            )
        )
    return collection


def _plan_document(source_sql: str, source_dialect: str, target: str) -> StackTransitionPlan:
    schema, issues = _parse_source(source_sql, source_dialect)
    target_schema = Schema(data_model=DataModel.DOCUMENT)
    profile = get_target_profile(target)

    for table in schema.tables:
        target_schema.collections.append(_document_collection_for_table(schema, table.name))

    for table in schema.tables:
        for fk in table.foreign_keys:
            issues.append(
                PlanIssue(
                    SemanticRisk.REVIEW_REQUIRED,
                    table.name,
                    f"Foreign key para {fk.ref_table} nao tem equivalente unico em documento.",
                    "A IA deve propor embed/reference com base em cardinalidade, tamanho e padrao de acesso.",
                )
            )

    for view in schema.views:
        issues.append(
            PlanIssue(
                SemanticRisk.REVIEW_REQUIRED,
                view.name,
                "View SQL precisa virar consulta/materialized view/pipeline no destino documental.",
                "Mapear para pipeline de agregacao ou colecao materializada.",
            )
        )

    for trigger in schema.triggers:
        issues.append(
            PlanIssue(
                SemanticRisk.BLOCKED,
                trigger.name,
                "Trigger procedural nao pode ser migrada automaticamente para NoSQL sem semantica de evento.",
                "Converter para hook de aplicacao, change stream ou job transacional.",
            )
        )

    if profile is None or not profile.implemented:
        issues.append(
            PlanIssue(
                SemanticRisk.BLOCKED,
                target,
                f"Destino documental '{target}' ainda nao tem adaptador de execucao implementado.",
                "Adicionar adapter do banco NoSQL ou usar o plano como blueprint para revisao.",
            )
        )
    elif target == "mongodb":
        # MongoDB tem adaptador de SIMULACAO real (automation/mongodb.py::MongoSimulationExecutor,
        # com PyMongo de verdade) — REVIEW_REQUIRED (nao BLOCKED) libera o plano pra
        # auto.py::simulate_document_transition(), mas a aplicacao real em producao continua
        # bloqueada de forma INDEPENDENTE em executor.py (`target_model != RELATIONAL` sempre
        # bloqueia `execute_transition_plan(apply=True)`, nao importa este issue aqui) e em
        # capabilities.py (`apply_schema=False` pra mongodb) — dois gates de seguranca
        # separados, nao um so.
        issues.append(
            PlanIssue(
                SemanticRisk.REVIEW_REQUIRED,
                target,
                "Destino documental 'mongodb' tem adaptador de SIMULACAO real, mas apply em "
                "producao continua exigindo revisao humana e cutover controlado.",
                "Rodar simulate_document_transition() num banco temporario antes de qualquer cutover real.",
            )
        )

    steps = [
        PlanStep("parse", f"Parsear DDL {source_dialect} para IR semantica.", True),
        PlanStep(
            "project_document_model",
            f"Projetar tabelas como colecoes para {target}.",
            True,
            SemanticRisk.AUTO if not issues else SemanticRisk.REVIEW_REQUIRED,
        ),
        PlanStep(
            "choose_relationship_strategy",
            "Decidir embed/reference por relacao usando cardinalidade e padroes de acesso.",
            False,
            SemanticRisk.REVIEW_REQUIRED if issues else SemanticRisk.AUTO,
        ),
        PlanStep("validate", "Gerar migracao dry-run, comparar amostras e validar invariantes funcionais.", True),
    ]
    return StackTransitionPlan(
        source_dialect=source_dialect,
        target=target,
        target_model=DataModel.DOCUMENT,
        source_schema=schema,
        target_schema=target_schema,
        steps=steps,
        issues=issues,
        blueprint=blueprint_from_schema(
            schema, source_dialect=source_dialect, target=target, target_model=DataModel.DOCUMENT, issues=issues
        ),
    )


def _plan_nonrelational_blueprint(
    source_sql: str, source_dialect: str, target: str, model: DataModel
) -> StackTransitionPlan:
    schema, issues = _parse_source(source_sql, source_dialect)
    target_schema = Schema(data_model=model)
    for table in schema.tables:
        collection = DocumentCollection(name=table.name, fields=list(table.columns), source_table=table.name)
        if model == DataModel.KEY_VALUE:
            collection.notes.append(
                SemanticNote(
                    SemanticRisk.REVIEW_REQUIRED,
                    table.name,
                    "Tabela projetada como registros chave-valor.",
                    "Usar primary key como chave; definir serializacao e estrategia para consultas secundarias.",
                )
            )
        elif model == DataModel.GRAPH:
            collection.notes.append(
                SemanticNote(
                    SemanticRisk.REVIEW_REQUIRED,
                    table.name,
                    "Tabela projetada como label de no; foreign keys viram arestas.",
                    "Nomear arestas, direcao e propriedades antes da carga.",
                )
            )
        elif model == DataModel.WIDE_COLUMN:
            collection.notes.append(
                SemanticNote(
                    SemanticRisk.REVIEW_REQUIRED,
                    table.name,
                    "Tabela projetada como column family.",
                    "Definir partition key/clustering key a partir dos padroes de consulta.",
                )
            )
        elif model == DataModel.SEARCH:
            collection.notes.append(
                SemanticNote(
                    SemanticRisk.REVIEW_REQUIRED,
                    table.name,
                    "Tabela projetada como indice de busca.",
                    "Definir analyzers, campos full-text, filtros e estrategia de refresh.",
                )
            )
        target_schema.collections.append(collection)

    issues.append(
        PlanIssue(
            SemanticRisk.BLOCKED,
            target,
            f"Destino '{target}' ({model.value}) tem blueprint semantico, mas ainda nao tem adaptador de execucao.",
            "Adicionar adapter de escrita/leitura e validacao especifico do destino antes de migrar producao.",
        )
    )
    steps = [
        PlanStep("parse", f"Parsear DDL {source_dialect} para IR semantica.", True),
        PlanStep(
            "project_blueprint",
            f"Projetar IR para modelo {model.value} em {target}.",
            True,
            SemanticRisk.REVIEW_REQUIRED,
        ),
        PlanStep("implement_adapter", f"Implementar adaptador de execucao para {target}.", False, SemanticRisk.BLOCKED),
    ]
    return StackTransitionPlan(
        source_dialect,
        target,
        model,
        schema,
        target_schema=target_schema,
        steps=steps,
        issues=issues,
        blueprint=blueprint_from_schema(
            schema, source_dialect=source_dialect, target=target, target_model=model, issues=issues
        ),
    )


def plan_schema_transition(
    source_sql: str,
    source_dialect: str,
    target: str,
    target_model: DataModel | str = "auto",
) -> StackTransitionPlan:
    model = infer_data_model(target, target_model)
    if model == DataModel.RELATIONAL:
        return _plan_relational(source_sql, source_dialect, target)
    if model == DataModel.DOCUMENT:
        return _plan_document(source_sql, source_dialect, target)
    if model in (DataModel.KEY_VALUE, DataModel.GRAPH, DataModel.WIDE_COLUMN, DataModel.SEARCH):
        return _plan_nonrelational_blueprint(source_sql, source_dialect, target, model)
    schema, issues = _parse_source(source_sql, source_dialect)
    issues.append(
        PlanIssue(
            SemanticRisk.BLOCKED,
            target,
            f"Modelo alvo '{model.value}' ainda nao tem projetor implementado.",
            "Implementar projetor semantico especifico antes de automatizar.",
        )
    )
    return StackTransitionPlan(
        source_dialect,
        target,
        model,
        schema,
        issues=issues,
        blueprint=blueprint_from_schema(
            schema, source_dialect=source_dialect, target=target, target_model=model, issues=issues
        ),
    )
