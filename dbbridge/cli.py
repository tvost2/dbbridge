"""CLI: dbbridge scan|report|translate|patch|apply|migrate-data|validate|rollback|doctor."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import dialects  # noqa: F401 — garante que sqlite/postgres/mysql/sqlserver estão registrados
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
    parser = argparse.ArgumentParser(prog="dbbridge", description="Conversão/análise/migração entre bancos de dados via IR canônica")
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

    sub.add_parser("doctor", help="Diagnóstico rápido: dialetos disponíveis, drivers instalados")
    sub.add_parser("dialects", help="Lista os dialetos com parser/renderer disponíveis")

    args = parser.parse_args(argv)

    if args.command == "scan":
        report = scan_project(Path(args.path), args.source, args.target)
        print(render_report(f"DBBridge scan ({args.source} -> {args.target})", report, fmt="json" if args.json else "text"))

    elif args.command == "report":
        report = scan_project(Path(args.path), args.source or "sqlite", args.target or "postgres")
        text = render_report(f"DBBridge report ({args.source} -> {args.target})", report, fmt="json" if args.json else "text")
        if args.out:
            Path(args.out).write_text(text, encoding="utf-8")
            print(f"Relatório salvo em {args.out}")
        else:
            print(text)

    elif args.command == "translate":
        sql = Path(args.sql_file).read_text(encoding="utf-8")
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


if __name__ == "__main__":
    main()
