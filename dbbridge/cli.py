"""CLI: dbbridge auto|scan|report|translate|plan|execute-plan|patch|apply|migrate-data|validate|rollback|doctor."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import dialects  # noqa: F401 - garante que todos os 10 dialetos SQL estao registrados
from .codemod.codemod import apply_changes, plan_file
from .core.parser import available_parsers
from .core.planner import translate as translate_ir
from .core.renderer import available_renderers
from .migration.rollback import rollback_code_changes
from .reports.report import render_report
from .scanner.scanner import scan_project


def _add_common(p: argparse.ArgumentParser):
    p.add_argument("--from", dest="source", required=True, choices=available_parsers(), help="Dialeto de origem")
    p.add_argument("--to", dest="target", required=True, choices=available_renderers(), help="Dialeto de destino")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="dbbridge", description="Conversão/análise/migração entre bancos de dados via IR canônica"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_scan = sub.add_parser("scan", help="Varre um projeto Python procurando SQL incompatível entre os dois dialetos")
    _add_common(p_scan)
    p_scan.add_argument("path")
    p_scan.add_argument("--json", action="store_true")

    p_report = sub.add_parser("report", help="Gera relatório do último scan (texto ou JSON)")
    p_report.add_argument("path")
    p_report.add_argument("--from", dest="source", choices=available_parsers())
    p_report.add_argument("--to", dest="target", choices=available_renderers())
    p_report.add_argument("--json", action="store_true")
    p_report.add_argument("--out", default=None)

    p_translate = sub.add_parser("translate", help="Traduz um arquivo .sql (schema DDL) de um dialeto pro outro")
    _add_common(p_translate)
    p_translate.add_argument("sql_file")
    p_translate.add_argument("--out", default=None)

    p_plan = sub.add_parser("plan", help="Gera plano semantico de transicao de stack a partir de um schema SQL")
    p_plan.add_argument("--from", dest="source", required=True, choices=available_parsers(), help="Dialeto de origem")
    p_plan.add_argument("--to", dest="target", required=True, help="Dialeto ou stack de destino")
    model_choices = ["auto", "relational", "document", "graph", "key_value", "wide_column", "search"]
    p_plan.add_argument("--target-model", choices=model_choices, default="auto")
    p_plan.add_argument("sql_file")
    p_plan.add_argument("--code-path", default=None)
    p_plan.add_argument("--ai", action="store_true")
    p_plan.add_argument("--ai-endpoint", default=None)
    p_plan.add_argument("--client-token", default=None)
    p_plan.add_argument("--output", default=None)
    p_plan.add_argument("--json", action="store_true")

    p_advise = sub.add_parser("advise", help="Enriquece um plano salvo com IA validada sem executar migracao")
    p_advise.add_argument("--plan", required=True)
    p_advise.add_argument("--ai-endpoint", default=None)
    p_advise.add_argument("--client-token", default=None)
    p_advise.add_argument("--output", default=None)
    p_advise.add_argument("--json", action="store_true")

    p_simulate = sub.add_parser("simulate", help="Simula um plano MongoDB em banco temporario ou em memoria")
    p_simulate.add_argument("--from", dest="source", required=True, choices=available_parsers())
    p_simulate.add_argument("--to", dest="target", required=True)
    p_simulate.add_argument("--plan", required=True)
    p_simulate.add_argument("--target-uri", default="mongodb://localhost:27017")
    p_simulate.add_argument("--temporary-database", required=True)
    p_simulate.add_argument("--environment", default="development")
    p_simulate.add_argument("--confirm-production", action="store_true")
    p_simulate.add_argument("--keep-simulation", action="store_true")
    p_simulate.add_argument("--code-path", default=None)
    p_simulate.add_argument("--json", action="store_true")
    p_simulate.add_argument("--out", default=None)

    p_execute_plan = sub.add_parser(
        "execute-plan", help="Executa dry-run seguro ou aplica schema de um plano semantico"
    )
    p_execute_plan.add_argument(
        "--from", dest="source", required=True, choices=available_parsers(), help="Dialeto de origem"
    )
    p_execute_plan.add_argument("--to", dest="target", required=True, help="Dialeto ou stack de destino")
    p_execute_plan.add_argument("--target-model", choices=model_choices, default="auto")
    p_execute_plan.add_argument("sql_file")
    p_execute_plan.add_argument("--apply-schema", action="store_true", help="Aplica DDL no destino; sem isso e dry-run")
    p_execute_plan.add_argument("--target-dsn", default=None, help="DSN/caminho do destino para --apply-schema")
    p_execute_plan.add_argument("--allow-review-required", action="store_true")
    p_execute_plan.add_argument("--json", action="store_true")

    p_auto = sub.add_parser(
        "auto", help="Planeja, aplica schema, migra dados e valida no maximo possivel automaticamente"
    )
    p_auto.add_argument("--from", dest="source", required=True, choices=available_parsers(), help="Dialeto de origem")
    p_auto.add_argument("--to", dest="target", required=True, help="Dialeto ou stack de destino")
    p_auto.add_argument("--target-model", choices=model_choices, default="auto")
    p_auto.add_argument("sql_file")
    p_auto.add_argument("--source-dsn", default=None, help="DSN/caminho da origem para migrar dados")
    p_auto.add_argument("--target-dsn", default=None, help="DSN/caminho do destino; se omitido, faz dry-run")
    p_auto.add_argument("--tables", nargs="+", default=None, help="Tabelas para migrar/validar dados")
    p_auto.add_argument("--code-path", default=None, help="Projeto Python para analisar/adaptar chamadas SQL")
    p_auto.add_argument("--ai", action="store_true", help="Usa OpenAI para sugerir resolucao dos conflitos detectados")
    p_auto.add_argument(
        "--ai-conciliation",
        action="store_true",
        help="Concilia decisoes por entidade com IA (embed/reference, particionamento); conflito com regra "
        "deterministica fica bloqueado para revisao, nunca resolvido sozinho",
    )
    p_auto.add_argument("--ai-endpoint", default=None, help="Endpoint do seu backend de IA (recomendado para clientes)")
    p_auto.add_argument("--client-token", default=None, help="Token proprio do cliente para chamar seu backend")
    p_auto.add_argument("--authorize-code", action="store_true", help="Autoriza aplicar codemods seguros no codigo")
    p_auto.add_argument(
        "--mongo-target-uri",
        default=None,
        help="Se --to mongodb: roda simulacao real (PyMongo) nessa URI em vez de so gerar o blueprint",
    )
    p_auto.add_argument("--mongo-temporary-database", default="dbbridge_simulation")
    p_auto.add_argument("--mongo-environment", default="development")
    p_auto.add_argument("--mongo-confirm-production", action="store_true")
    p_auto.add_argument("--mongo-keep-simulation", action="store_true")
    p_auto.add_argument("--json", action="store_true")

    p_patch = sub.add_parser("patch", help="Gera o plano de mudanças de código SEM escrever nada (dry-run)")
    _add_common(p_patch)
    p_patch.add_argument("path")

    p_apply = sub.add_parser("apply", help="Aplica as mudanças de código seguras (com backup automático)")
    _add_common(p_apply)
    p_apply.add_argument("path")

    p_migrate = sub.add_parser("migrate-data", help="Copia dados entre uma conexão origem e uma destino")
    _add_common(p_migrate)
    p_migrate.add_argument("--source-dsn", required=True)
    p_migrate.add_argument("--target-dsn", required=True)
    p_migrate.add_argument("--tables", nargs="+", required=True)

    p_validate = sub.add_parser("validate", help="Valida contagens/checksums entre origem e destino após migrate-data")
    _add_common(p_validate)
    p_validate.add_argument("--source-dsn", required=True)
    p_validate.add_argument("--target-dsn", required=True)
    p_validate.add_argument("--tables", nargs="+", required=True)

    p_rollback = sub.add_parser("rollback", help="Restaura arquivos de código a partir do backup mais recente")
    p_rollback.add_argument("path")

    p_targets = sub.add_parser("targets", help="Lista bancos suportados, simulaveis e bloqueados")
    p_targets.add_argument("--json", action="store_true")
    p_billing = sub.add_parser("billing-plan", help="Gera plano comercial do DBBridgeKit Auto")
    p_billing.add_argument("--json", action="store_true")

    sub.add_parser("doctor", help="Diagnóstico rápido: dialetos disponíveis, drivers instalados")
    sub.add_parser("dialects", help="Lista os dialetos com parser/renderer disponíveis")

    for eject_name in ("eject", "refactor"):
        p_eject = sub.add_parser(
            eject_name,
            help="Converte definitivamente um projeto pra usar so o banco-alvo, sem DBBridge em runtime depois",
        )
        p_eject.add_argument("path")
        p_eject.add_argument("--target", required=True, help="Banco-alvo (ver `dbbridge targets`/registro do eject)")
        p_eject.add_argument(
            "--style",
            choices=["native-driver", "orm", "repository", "preserve-current-style"],
            default="preserve-current-style",
        )
        p_eject.add_argument("--schema-file", default=None, help="Arquivo .sql com o DDL de origem, se a origem for SQL")
        p_eject.add_argument("--source-dialect", choices=available_parsers(), default=None)
        p_eject.add_argument("--analyze", action="store_true")
        p_eject.add_argument("--dry-run", action="store_true")
        p_eject.add_argument("--apply", action="store_true")
        p_eject.add_argument("--migrate", action="store_true")
        p_eject.add_argument("--validate", action="store_true")
        p_eject.add_argument("--finalize", action="store_true")
        p_eject.add_argument("--rollback", action="store_true", help="Reverte a ultima rodada de --apply/--finalize")
        p_eject.add_argument("--ai-conciliation", action="store_true")
        p_eject.add_argument("--ai-endpoint", default=None)
        p_eject.add_argument("--client-token", default=None)
        p_eject.add_argument(
            "--min-confidence",
            choices=["deterministic", "high", "medium", "low", "manual", "blocked"],
            default="high",
        )
        p_eject.add_argument("--allow-medium-confidence", action="store_true")
        p_eject.add_argument("--confirm-production", action="store_true")
        p_eject.add_argument("--allow-host", action="append", default=[], dest="allow_hosts")
        p_eject.add_argument("--backup-confirmed", action="store_true")
        p_eject.add_argument("--source-dsn", default=None)
        p_eject.add_argument("--target-dsn", default=None)
        p_eject.add_argument("--tables", nargs="+", default=None)
        p_eject.add_argument("--report-format", choices=["json", "markdown", "text"], default="text")
        p_eject.add_argument("--output", default=None, help="Diretorio pra relatorios (default: <path>/.dbbridge)")

    args = parser.parse_args(argv)

    if args.command == "scan":
        report = scan_project(Path(args.path), args.source, args.target)
        print(
            render_report(
                f"DBBridge scan ({args.source} -> {args.target})", report, fmt="json" if args.json else "text"
            )
        )

    elif args.command == "report":
        report = scan_project(Path(args.path), args.source or "sqlite", args.target or "postgres")
        text = render_report(
            f"DBBridge report ({args.source} -> {args.target})", report, fmt="json" if args.json else "text"
        )
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"Relatório salvo em {args.out}")
        else:
            print(text)

    elif args.command == "translate":
        sql = Path(args.sql_file).read_text(encoding="utf-8-sig")
        result = translate_ir(sql, args.source, args.target)
        if args.out:
            Path(args.out).write_text(result.sql, encoding="utf-8")
            print(f"SQL traduzido salvo em {args.out}")
        else:
            print(result.sql)
        if result.review_required:
            print("\n--- REVIEW_REQUIRED ---", file=sys.stderr)
            for f in result.parse_findings:
                print(f"  [parse] {f.statement[:80]!r}: {f.reason}", file=sys.stderr)
            # Nenhum parser atual produz Trigger/View no IR que gere RenderFinding (CREATE TRIGGER já
            # vira ParseFinding antes de chegar aqui) — mantido para dialetos futuros que possam parsear
            # esses casos com sucesso e só falhar na hora de renderizar pro destino.
            for f in result.render_findings:
                print(f"  [render] {f.target}: {f.reason}", file=sys.stderr)

    elif args.command == "plan":
        from .automation.hybrid import merge_plan_with_ai, request_ai_advice
        from .automation.planner import plan_schema_transition

        sql = Path(args.sql_file).read_text(encoding="utf-8-sig")
        plan = plan_schema_transition(sql, args.source, args.target, args.target_model)
        payload = plan
        if args.ai:
            advice = request_ai_advice(
                plan, code_path=args.code_path, backend_url=args.ai_endpoint, client_token=args.client_token
            )
            payload = merge_plan_with_ai(plan, advice)
        text = render_report(
            f"DBBridge plan ({args.source} -> {args.target})",
            payload,
            fmt="json" if (args.json or args.output) else "text",
        )
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            print(text)

    elif args.command == "advise":
        import json
        from .automation.blueprint import UniversalBlueprint
        from .automation.hybrid import merge_plan_with_ai, request_ai_advice
        from .automation.planner import StackTransitionPlan

        raw = json.loads(Path(args.plan).read_text(encoding="utf-8"))
        data = raw.get("data", raw)
        det = data.get("deterministic_plan", data)
        # advise trabalha sobre planos gerados por `plan --output`; reconstroi o minimo necessario.
        plan = StackTransitionPlan(
            source_dialect=det["source_dialect"],
            target=det["target"],
            target_model=__import__("dbbridge.core.types", fromlist=["DataModel"]).DataModel(det["target_model"]),
            source_schema=__import__("dbbridge.core.ir", fromlist=["Schema"]).Schema(),
            translated_sql=det.get("translated_sql", ""),
        )
        bp = det.get("blueprint") or data.get("final_migration_plan")
        if bp:
            plan.blueprint = UniversalBlueprint(
                source=bp["source"],
                target=bp["target"],
                strategy=bp["strategy"],
                entities=bp.get("entities", []),
                field_mappings=bp.get("field_mappings", []),
                relationships=bp.get("relationships", []),
                indexes=bp.get("indexes", []),
                partitioning=bp.get("partitioning", []),
                data_transformations=bp.get("data_transformations", []),
                code_impacts=bp.get("code_impacts", []),
                semantic_losses=bp.get("semantic_losses", []),
                risks=bp.get("risks", []),
                unsupported_operations=bp.get("unsupported_operations", []),
                confidence=bp.get("confidence", 0.0),
                requires_ai=bp.get("requires_ai", False),
                requires_human_review=bp.get("requires_human_review", False),
                blocked=bp.get("blocked", False),
            )
        advice = request_ai_advice(plan, backend_url=args.ai_endpoint, client_token=args.client_token)
        final = merge_plan_with_ai(plan, advice)
        text = render_report("DBBridge advise", final, fmt="json" if (args.json or args.output) else "text")
        if args.output:
            Path(args.output).write_text(text, encoding="utf-8")
        else:
            print(text)

    elif args.command == "simulate":
        if args.target != "mongodb":
            parser.error("simulate currently supports --to mongodb")
        from .automation.mongodb import MongoSimulationExecutor, load_blueprint_from_plan_file

        blueprint = load_blueprint_from_plan_file(args.plan)
        report = MongoSimulationExecutor().simulate(
            blueprint,
            target_uri=args.target_uri,
            temporary_database=args.temporary_database,
            keep_simulation=args.keep_simulation,
            environment=args.environment,
            confirm_production=args.confirm_production,
            code_path=args.code_path,
            require_pymongo=args.target_uri != "memory://",
        )
        text = render_report("DBBridge MongoDB simulation", report, fmt="json" if args.json else "text")
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
        else:
            print(text)

    elif args.command == "targets":
        from .automation.capabilities import build_capability_matrix

        matrix = build_capability_matrix()
        print(render_report("DBBridge target capabilities", matrix, fmt="json" if args.json else "text"))

    elif args.command == "billing-plan":
        from .automation.billing import build_auto_mode_billing_plan

        plan = build_auto_mode_billing_plan()
        print(render_report("DBBridgeKit Auto billing plan", plan, fmt="json" if args.json else "text"))

    elif args.command == "execute-plan":
        from .automation.executor import execute_transition_plan
        from .automation.planner import plan_schema_transition

        sql = Path(args.sql_file).read_text(encoding="utf-8-sig")
        plan = plan_schema_transition(sql, args.source, args.target, args.target_model)
        target_conn = None
        if args.apply_schema:
            if not args.target_dsn:
                parser.error("--target-dsn e obrigatorio com --apply-schema")
            from .compat.runtime import connect as db_connect

            target_conn = db_connect(args.source, args.target, args.target_dsn)
        result = execute_transition_plan(
            plan,
            target_conn,
            apply=args.apply_schema,
            allow_review_required=args.allow_review_required,
        )
        print(
            render_report(
                f"DBBridge execute-plan ({args.source} -> {args.target})", result, fmt="json" if args.json else "text"
            )
        )
        if target_conn is not None:
            target_conn.close()
        if not result.ok:
            sys.exit(1)

    elif args.command == "auto":
        from .automation.auto import auto_transition

        sql = Path(args.sql_file).read_text(encoding="utf-8-sig")
        result = auto_transition(
            sql,
            args.source,
            args.target,
            target_model=args.target_model,
            source_dsn=args.source_dsn,
            target_dsn=args.target_dsn,
            tables=args.tables,
            code_path=args.code_path,
            use_ai=args.ai,
            use_ai_conciliation=args.ai_conciliation,
            ai_endpoint=args.ai_endpoint,
            client_token=args.client_token,
            authorize_code=args.authorize_code,
            mongo_target_uri=args.mongo_target_uri,
            mongo_temporary_database=args.mongo_temporary_database,
            mongo_environment=args.mongo_environment,
            mongo_confirm_production=args.mongo_confirm_production,
            mongo_keep_simulation=args.mongo_keep_simulation,
        )
        print(
            render_report(
                f"DBBridge auto ({args.source} -> {args.target})", result, fmt="json" if args.json else "text"
            )
        )
        if not result.ok:
            sys.exit(1)

    elif args.command == "patch":
        total = 0
        for path in sorted(Path(args.path).rglob("*.py")):
            if any(part in ("venv", ".venv", "__pycache__") for part in path.parts):
                continue
            changes = plan_file(path, args.source, args.target)
            if changes:
                print(f"\n{path}:")
                for c in changes:
                    print(f"  [{c.status}] linha {c.line}: {c.reason}")
                total += len(changes)
        print(f"\nTotal planejado: {total} mudança(s). Nada foi escrito — rode 'apply' pra gravar.")

    elif args.command == "apply":
        applied_total = 0
        touched = []
        backup_dir = Path(args.path) / ".dbbridge_backups"
        for path in sorted(Path(args.path).rglob("*.py")):
            if any(part in ("venv", ".venv", "__pycache__", ".dbbridge_backups") for part in path.parts):
                continue
            changes = plan_file(path, args.source, args.target)
            if not changes:
                continue
            ok = apply_changes(path, changes, backup_dir)
            if ok:
                n = sum(1 for c in changes if c.status == "APPLIED")
                if n:
                    applied_total += n
                    touched.append(path)
        print(f"{applied_total} mudança(s) aplicada(s) em {len(touched)} arquivo(s).")

    elif args.command == "migrate-data":
        from .compat.runtime import connect as db_connect
        from .migration.data_migration import migrate_data

        source_conn = db_connect(args.source, args.source, args.source_dsn)
        target_conn = db_connect(args.source, args.target, args.target_dsn)
        result = migrate_data(source_conn, target_conn, args.tables)
        print(render_report(f"DBBridge migrate-data ({args.source} -> {args.target})", result))
        if not result.all_counts_match:
            sys.exit(1)

    elif args.command == "validate":
        from .compat.runtime import connect as db_connect
        from .migration.validator import validate

        source_conn = db_connect(args.source, args.source, args.source_dsn)
        target_conn = db_connect(args.source, args.target, args.target_dsn)
        report = validate(source_conn, target_conn, {t: None for t in args.tables})
        print(render_report(f"DBBridge validate ({args.source} -> {args.target})", report))
        if not report.all_ok:
            sys.exit(1)

    elif args.command == "rollback":
        n = rollback_code_changes(Path(args.path))
        print(f"{n} arquivo(s) restaurado(s) a partir do backup.")

    elif args.command == "doctor":
        print("Dialetos com parser:", available_parsers())
        print("Dialetos com renderer:", available_renderers())
        try:
            import psycopg  # noqa: F401

            print("psycopg (Postgres driver): instalado")
        except ImportError:
            print("psycopg (Postgres driver): NÃO instalado")
        import sqlite3  # noqa: F401

        print("sqlite3 (stdlib): disponível")

    elif args.command == "dialects":
        print("Parsers disponíveis:", available_parsers())
        print("Renderers disponíveis:", available_renderers())

    elif args.command in ("eject", "refactor"):
        from .refactor.ejector import EjectConfig, eject_project
        from .refactor.rollback import rollback_eject

        if args.rollback:
            result = rollback_eject(args.path)
            print(
                render_report(
                    "DBBridge eject rollback", result, fmt="json" if args.report_format == "json" else "text"
                )
            )
        else:
            schema_sql = Path(args.schema_file).read_text(encoding="utf-8-sig") if args.schema_file else None
            config = EjectConfig(
                project_root=args.path,
                target=args.target,
                style=args.style,
                source_schema_sql=schema_sql,
                source_dialect=args.source_dialect,
                analyze=args.analyze,
                dry_run=args.dry_run,
                apply=args.apply,
                migrate=args.migrate,
                validate=args.validate,
                finalize=args.finalize,
                ai_conciliation=args.ai_conciliation,
                ai_endpoint=args.ai_endpoint,
                client_token=args.client_token,
                min_confidence=args.min_confidence,
                allow_medium_confidence=args.allow_medium_confidence,
                confirm_production=args.confirm_production,
                allow_hosts=tuple(args.allow_hosts),
                backup_confirmed=args.backup_confirmed,
                source_dsn=args.source_dsn,
                target_dsn=args.target_dsn,
                tables=args.tables,
            )
            result = eject_project(config)
            print(
                render_report(
                    f"DBBridge eject ({args.path} -> {args.target})",
                    result,
                    fmt="json" if args.report_format == "json" else "text",
                )
            )
            if not result.ok:
                sys.exit(1)


if __name__ == "__main__":
    main()
