"""Fixtures compartilhadas. Testes puros (IR, sql_lex, dialetos, scanner, codemod) não precisam de
banco nenhum. Testes de integração (compat/runtime, migration) usam `pg_conn`/`sqlite_conn` —
pulados graciosamente se Postgres não estiver acessível."""
import os

import pytest


def _pg_dsn() -> str:
    dsn = os.environ.get("DBBRIDGE_TEST_DSN")
    if dsn:
        return dsn
    password = os.environ.get("DBBRIDGE_TEST_PASSWORD", "")
    pw_part = f" password={password}" if password else ""
    return f"host=localhost dbname=dbbridge_test user=site_factory_app{pw_part}"


@pytest.fixture()
def pg_dsn():
    return _pg_dsn()


@pytest.fixture()
def pg_raw_conn():
    """Conexão psycopg CRUA (não wrapper compat) — usada quando o teste precisa limpar tabelas
    antes de rodar, ou testar o compat.runtime.connect() de fora."""
    try:
        import psycopg
    except ImportError:
        pytest.skip("psycopg não instalado")
    try:
        conn = psycopg.connect(_pg_dsn())
    except Exception as e:
        pytest.skip(f"Postgres não acessível: {e}")
        return
    tables = [r[0] for r in conn.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema='public'").fetchall()]
    for t in tables:
        conn.execute(f"DROP TABLE IF EXISTS {t} CASCADE")
    conn.commit()
    yield conn
    conn.close()


@pytest.fixture()
def sqlite_path(tmp_path):
    return str(tmp_path / "test.db")
