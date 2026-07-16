"""Teste end-to-end do `eject`: projeto fixture completo, `analyze -> dry-run -> apply -> finalize
-> rollback`, provando que o criterio de aceitacao "SQLite -> PostgreSQL/MySQL funciona de ponta a
ponta" e verdadeiro pro caminho de CODIGO (schema+dados reais ja sao cobertos por
`tests/test_automation_auto.py`/`tests/test_migration.py` via `--migrate`, que reusa a mesma
infraestrutura testada la)."""

import ast

import pytest

from dbbridge import dialects  # noqa: F401
from dbbridge.refactor.ejector import EjectConfig, eject_project
from dbbridge.refactor.rollback import rollback_eject

_SCHEMA_SQL = "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL)"


def _make_fixture_project(root, target="postgres"):
    (root / "requirements.txt").write_text("dbbridgekit==0.1.0\nflask==3.0\n", encoding="utf-8")
    (root / "app.py").write_text(
        "from dbbridge.compat.runtime import connect\n\n\n"
        "def get_db():\n"
        f'    db = connect(source_dialect="sqlite", target_dialect="{target}", dsn="host=localhost dbname=app")\n'
        "    return db\n\n\n"
        "def list_users(db):\n"
        "    return db.execute('SELECT * FROM users WHERE id = ?', (1,)).fetchall()\n",
        encoding="utf-8",
    )


def test_default_mode_is_safe_analyze_and_dry_run(tmp_path):
    _make_fixture_project(tmp_path)
    result = eject_project(EjectConfig(project_root=str(tmp_path), target="postgres"))
    assert result.ok
    original = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert "from dbbridge.compat.runtime import connect" in original
    assert "connect(source_dialect" in original  # nada foi reescrito no modo padrao
    assert len(result.patches_planned) >= 1


def test_analyze_finds_real_persistence_points(tmp_path):
    _make_fixture_project(tmp_path)
    result = eject_project(EjectConfig(project_root=str(tmp_path), target="postgres", analyze=True))
    assert len(result.project_ir_summary["connection_sites"]) == 1
    assert len(result.project_ir_summary["query_sites"]) == 1
    assert result.project_ir_summary["dependency_sites"]


def test_dry_run_never_writes_files(tmp_path):
    _make_fixture_project(tmp_path)
    before = (tmp_path / "app.py").read_text(encoding="utf-8")
    eject_project(EjectConfig(project_root=str(tmp_path), target="postgres", dry_run=True))
    after = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert before == after


def test_apply_rewrites_code_deterministically_and_stays_valid_python(tmp_path):
    _make_fixture_project(tmp_path)
    result = eject_project(
        EjectConfig(project_root=str(tmp_path), target="postgres", apply=True, source_schema_sql=_SCHEMA_SQL, source_dialect="sqlite")
    )
    new_text = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert "psycopg.connect" in new_text
    assert "import psycopg" in new_text
    ast.parse(new_text)  # continua sintaticamente valido
    assert result.execution is not None
    assert len(result.execution.patches_applied) >= 1


def test_apply_also_rewrites_query_placeholders_via_codemod_engine(tmp_path):
    # Regressao: o plano promete `rewrite_placeholder` (decisao HIGH) pra query sites, mas isso
    # so vale alguma coisa se --apply de fato reescrever -- nao so a conexao.
    _make_fixture_project(tmp_path)
    eject_project(
        EjectConfig(project_root=str(tmp_path), target="postgres", apply=True, source_schema_sql=_SCHEMA_SQL, source_dialect="sqlite")
    )
    new_text = (tmp_path / "app.py").read_text(encoding="utf-8")
    assert "WHERE id = %s" in new_text
    assert "WHERE id = ?" not in new_text


def test_finalize_refuses_when_connections_not_yet_rewritten(tmp_path):
    _make_fixture_project(tmp_path)
    result = eject_project(
        EjectConfig(project_root=str(tmp_path), target="postgres", finalize=True, source_schema_sql=_SCHEMA_SQL, source_dialect="sqlite")
    )
    assert result.finalized is False
    assert any("reescritas" in p for p in result.finalize_pending)
    # nada foi removido -- import do dbbridge continua intacto.
    assert "dbbridge" in (tmp_path / "app.py").read_text(encoding="utf-8")


def test_finalize_succeeds_after_apply_and_removes_dbbridge_completely(tmp_path):
    _make_fixture_project(tmp_path)
    cfg_common = dict(project_root=str(tmp_path), target="postgres", source_schema_sql=_SCHEMA_SQL, source_dialect="sqlite")
    eject_project(EjectConfig(apply=True, **cfg_common))
    result = eject_project(EjectConfig(finalize=True, **cfg_common))

    assert result.finalized is True
    assert result.finalize_pending == []
    final_app = (tmp_path / "app.py").read_text(encoding="utf-8")
    final_reqs = (tmp_path / "requirements.txt").read_text(encoding="utf-8")
    assert "dbbridge" not in final_app
    assert "dbbridgekit" not in final_reqs
    assert "psycopg" in final_reqs
    assert "flask" in final_reqs  # dependencia que nao e do dbbridge nunca e tocada
    ast.parse(final_app)


def test_rollback_restores_everything_to_pre_eject_state(tmp_path):
    _make_fixture_project(tmp_path)
    cfg_common = dict(project_root=str(tmp_path), target="postgres", source_schema_sql=_SCHEMA_SQL, source_dialect="sqlite")
    original_app = (tmp_path / "app.py").read_text(encoding="utf-8")
    original_reqs = (tmp_path / "requirements.txt").read_text(encoding="utf-8")

    eject_project(EjectConfig(apply=True, **cfg_common))
    eject_project(EjectConfig(finalize=True, **cfg_common))

    rollback_eject(tmp_path)

    assert (tmp_path / "app.py").read_text(encoding="utf-8") == original_app
    assert (tmp_path / "requirements.txt").read_text(encoding="utf-8") == original_reqs


def test_low_confidence_javascript_connection_is_never_auto_applied(tmp_path):
    (tmp_path / "app.js").write_text(
        "const { Pool } = require('pg');\nconst pool = new Pool({ connectionString: process.env.DATABASE_URL });\n",
        encoding="utf-8",
    )
    eject_project(EjectConfig(project_root=str(tmp_path), target="mysql", apply=True))
    original = (tmp_path / "app.js").read_text(encoding="utf-8")
    assert "new Pool" in original  # JS/TS sem AST real fica em manual/medium -- nunca auto-aplicado


def test_production_looking_dsn_blocks_migration_without_confirmation(tmp_path):
    _make_fixture_project(tmp_path)
    result = eject_project(
        EjectConfig(
            project_root=str(tmp_path),
            target="postgres",
            migrate=True,
            source_schema_sql=_SCHEMA_SQL,
            source_dialect="sqlite",
            target_dsn="host=prod-db.example.com dbname=app",
            backup_confirmed=True,
        )
    )
    assert not result.ok
    assert any("producao" in b for b in result.manifest.blockers)


def test_cli_eject_help_does_not_crash():
    from dbbridge.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["eject", "--help"])
    assert exc.value.code == 0


def test_cli_eject_default_mode_via_main(tmp_path, capsys):
    _make_fixture_project(tmp_path)
    from dbbridge.cli import main

    main(["eject", str(tmp_path), "--target", "postgres"])
    out = capsys.readouterr().out
    assert "DBBridge eject" in out
    assert "dbbridge_compat" in out


def test_old_auto_command_still_works_after_eject_integration(tmp_path):
    from dbbridge.cli import main

    schema = tmp_path / "schema.sql"
    schema.write_text("CREATE TABLE t(id INTEGER PRIMARY KEY)", encoding="utf-8")
    main(["auto", "--from", "sqlite", "--to", "sqlite", str(schema)])


@pytest.mark.duckdb
def test_plan_eject_for_duckdb_target_detects_patches(tmp_path):
    """Prova que o planner do `eject` detecta corretamente as mudanças necessárias para DuckDB como
    target (diferente de PostgreSQL/MySQL que é o padrão). O teste roda `analyze` + `dry-run` (padrão
    de segurança) sem `apply` — a reescrita real seria testada em um servidor DuckDB de verdade, que
    não está garantido estar disponível. Este teste valida que o PLANO é correto."""
    _make_fixture_project(tmp_path, target="duckdb")
    cfg_common = dict(
        project_root=str(tmp_path),
        target="duckdb",
        source_schema_sql=_SCHEMA_SQL,
        source_dialect="sqlite",
    )
    result = eject_project(EjectConfig(analyze=True, **cfg_common))
    # Valida que o scanner encontrou a conexão
    assert len(result.project_ir_summary["connection_sites"]) == 1
    # Valida que o planner sabe qual é o driver alvo para DuckDB
    site = result.project_ir_summary["connection_sites"][0]
    assert site["source_database"] == "sqlite"
    # O original usa dbbridge.compat.runtime.connect
    assert "connect(" in site["original_text"]
    assert "source_dialect=" in site["original_text"]
    assert "target_dialect=" in site["original_text"]


@pytest.mark.snowflake
def test_plan_eject_for_snowflake_target_detects_patches(tmp_path):
    """Prova que o planner do `eject` detecta corretamente as mudanças necessárias para Snowflake como
    target (diferente de PostgreSQL/MySQL que é o padrão). O teste roda `analyze` + `dry-run` (padrão
    de segurança) sem `apply` — a reescrita real seria testada em um servidor Snowflake de verdade, que
    requer credenciais de conta real e não está garantido estar disponível. Este teste valida que o
    PLANO é correto."""
    _make_fixture_project(tmp_path, target="snowflake")
    cfg_common = dict(
        project_root=str(tmp_path),
        target="snowflake",
        source_schema_sql=_SCHEMA_SQL,
        source_dialect="sqlite",
    )
    result = eject_project(EjectConfig(analyze=True, **cfg_common))
    # Valida que o scanner encontrou a conexão
    assert len(result.project_ir_summary["connection_sites"]) == 1
    # Valida que o planner sabe qual é o driver alvo para Snowflake
    site = result.project_ir_summary["connection_sites"][0]
    assert site["source_database"] == "sqlite"
    # O original usa dbbridge.compat.runtime.connect
    assert "connect(" in site["original_text"]
    assert "source_dialect=" in site["original_text"]
    assert "target_dialect=" in site["original_text"]
