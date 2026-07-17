"""Migração de SCHEMA: pega o Schema (IR) já parseado da origem, renderiza pro destino, e aplica
(executa o DDL gerado) contra uma conexão real do destino. Separado de data_migration.py de
propósito — schema primeiro (Fase 1), dados depois (Fase 4), sempre nessa ordem."""

from __future__ import annotations

from dataclasses import dataclass, field

from ..core.parser import get_parser
from ..core.renderer import get_renderer
from ..core.sql_lex import split_statements


@dataclass
class SchemaMigrationResult:
    sql: str
    statements_executed: int
    review_required_count: int
    findings: list[str] = field(default_factory=list)


def render_target_ddl(source_sql: str, source_dialect: str, target_dialect: str) -> tuple[str, list[str]]:
    """Só a etapa de tradução (parser origem -> IR -> renderer destino) — não toca em banco nenhum.
    Separado de `apply_schema` pra permitir revisar o SQL gerado antes de rodar de verdade."""
    parser = get_parser(source_dialect)
    renderer = get_renderer(target_dialect)
    parse_result = parser.parse(source_sql)
    render_result = renderer.render_schema(parse_result.schema)

    findings = [f"parse: {f.reason}" for f in parse_result.findings]
    findings += [f"render: {f.reason}" for f in render_result.findings]
    return render_result.sql, findings


def apply_schema(target_connection, target_sql: str) -> int:
    """Executa o DDL renderizado contra uma conexão de verdade do destino (objeto com `.execute()`
    estilo sqlite3/psycopg/DBBridge compat). Devolve quantos statements rodaram. Nunca faz DROP
    nem TRUNCATE — só CREATE (o schema_migration é aditivo, igual init_db() em qualquer app real)."""
    count = 0
    for stmt in split_statements(target_sql):
        target_connection.execute(stmt)
        count += 1
    if hasattr(target_connection, "commit"):
        target_connection.commit()
    return count


def migrate_schema(
    source_sql: str, source_dialect: str, target_dialect: str, target_connection=None
) -> SchemaMigrationResult:
    """Fluxo completo: traduz e (se `target_connection` for passado) aplica. Sem conexão, só devolve
    o SQL traduzido pra revisão (dry-run implícito)."""
    target_sql, findings = render_target_ddl(source_sql, source_dialect, target_dialect)
    executed = 0
    if target_connection is not None:
        executed = apply_schema(target_connection, target_sql)
    return SchemaMigrationResult(
        sql=target_sql, statements_executed=executed, review_required_count=len(findings), findings=findings
    )
