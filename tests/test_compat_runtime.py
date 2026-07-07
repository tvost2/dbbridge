"""Testes de integração real do Compatibility Mode — SQLite<->Postgres nos dois sentidos, contra
banco de verdade. Pulados graciosamente se Postgres não estiver acessível (ver conftest.py)."""
from dbbridge.compat.runtime import Cursor, Row, connect, translate_query


def test_translate_query_placeholder_sqlite_to_postgres():
    assert translate_query("SELECT * FROM t WHERE id=?", "sqlite", "postgres") == "SELECT * FROM t WHERE id=%s"


def test_translate_query_placeholder_postgres_to_sqlite():
    assert translate_query("SELECT * FROM t WHERE id=%s", "postgres", "sqlite") == "SELECT * FROM t WHERE id=?"


def test_translate_query_same_dialect_noop():
    sql = "SELECT * FROM t WHERE id=?"
    assert translate_query(sql, "sqlite", "sqlite") == sql


def test_translate_query_last_insert_rowid_sqlite_to_postgres():
    assert translate_query("SELECT last_insert_rowid()", "sqlite", "postgres") == "SELECT lastval()"


def test_translate_query_lastval_postgres_to_sqlite():
    assert translate_query("SELECT lastval()", "postgres", "sqlite") == "SELECT last_insert_rowid()"


def test_translate_query_insert_or_ignore_sqlite_to_postgres():
    out = translate_query("INSERT OR IGNORE INTO t(a) VALUES (?)", "sqlite", "postgres")
    assert "ON CONFLICT DO NOTHING" in out
    assert "%s" in out


def test_translate_query_on_conflict_do_nothing_postgres_to_sqlite():
    out = translate_query("INSERT INTO t(a) VALUES (%s) ON CONFLICT DO NOTHING", "postgres", "sqlite")
    assert "INSERT OR IGNORE INTO" in out
    assert "?" in out
    assert "ON CONFLICT" not in out


def test_translate_query_on_conflict_do_update_not_translated():
    """DO UPDATE não tem equivalente direto em INSERT OR IGNORE — não deve inventar tradução perigosa."""
    sql = "INSERT INTO t(a) VALUES (%s) ON CONFLICT (a) DO UPDATE SET a=EXCLUDED.a"
    out = translate_query(sql, "postgres", "sqlite")
    assert "ON CONFLICT" in out  # preservado, não traduzido errado


def test_connect_to_unsupported_target_raises():
    import pytest
    with pytest.raises(NotImplementedError, match="mysql"):
        connect("sqlite", "mysql", "dsn-irrelevante")


def test_sqlite_target_roundtrip(sqlite_path):
    db = connect("sqlite", "sqlite", sqlite_path)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT)")
    db.execute("INSERT INTO t(name) VALUES (?)", ("Padaria",))
    db.commit()
    row = db.execute("SELECT * FROM t WHERE name=?", ("Padaria",)).fetchone()
    assert row["name"] == "Padaria"
    db.close()


def test_postgres_target_with_sqlite_source_syntax(pg_raw_conn, pg_dsn):
    """O caso central do Compatibility Mode: código escrito em sintaxe SQLite (`?`,
    last_insert_rowid()) roda de verdade contra Postgres."""
    db = connect(source_dialect="sqlite", target_dialect="postgres", dsn=pg_dsn)
    db.execute("CREATE TABLE t(id SERIAL PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO t(name) VALUES (?)", ("Padaria",))
    new_id = db.execute("SELECT last_insert_rowid()").fetchone()[0]
    db.commit()
    assert isinstance(new_id, int) and new_id > 0

    row = db.execute("SELECT name FROM t WHERE id=?", (new_id,)).fetchone()
    assert row["name"] == "Padaria"
    db.close()


def test_postgres_target_insert_or_ignore(pg_raw_conn, pg_dsn):
    db = connect(source_dialect="sqlite", target_dialect="postgres", dsn=pg_dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (1, "Original"))
    db.execute("INSERT OR IGNORE INTO t(id, name) VALUES (?, ?)", (1, "Duplicado"))
    db.commit()
    row = db.execute("SELECT name FROM t WHERE id=?", (1,)).fetchone()
    assert row["name"] == "Original"
    db.close()


def test_row_key_and_index_access():
    row = Row(["id", "name"], [1, "Padaria"])
    assert row["id"] == 1
    assert row[1] == "Padaria"
    assert row.keys() == ["id", "name"]
    assert list(row) == [1, "Padaria"]
    assert len(row) == 2
    assert "Padaria" in repr(row)


def test_row_missing_key_raises_keyerror():
    import pytest
    row = Row(["id"], [1])
    with pytest.raises(KeyError):
        row["nonexistent"]


def test_cursor_without_row_factory_returns_raw_rows(sqlite_path):
    import sqlite3
    raw = sqlite3.connect(sqlite_path)
    raw.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, n INTEGER)")
    raw.execute("INSERT INTO t(n) VALUES (1)")
    raw.commit()

    cur = Cursor(raw.cursor(), "sqlite", "sqlite", row_factory=None)
    cur.execute("SELECT * FROM t")
    row = cur.fetchone()
    assert row == (1, 1)  # tupla crua do sqlite3, não wrapeada em Row
    raw.close()


def test_cursor_execute_error_is_logged_and_reraised(sqlite_path, caplog):
    import pytest
    db = connect("sqlite", "sqlite", sqlite_path)
    with caplog.at_level("ERROR", logger="dbbridge"):
        with pytest.raises(Exception):
            db.execute("SELECT * FROM tabela_que_nao_existe")
    assert any("Falha ao executar SQL traduzido" in r.message for r in caplog.records)
    db.close()


def test_connection_cursor_method(sqlite_path):
    db = connect("sqlite", "sqlite", sqlite_path)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, n INTEGER)")
    db.commit()
    cur = db.cursor()
    cur.execute("INSERT INTO t(n) VALUES (?)", (5,))
    db.commit()
    row = db.execute("SELECT n FROM t").fetchone()
    assert row["n"] == 5
    db.close()


def test_connection_rollback_on_exception_in_context_manager(sqlite_path):
    import pytest
    db_outer = connect("sqlite", "sqlite", sqlite_path)
    db_outer.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, n INTEGER)")
    db_outer.commit()
    db_outer.close()

    with pytest.raises(RuntimeError):
        with connect("sqlite", "sqlite", sqlite_path) as db:
            db.execute("INSERT INTO t(n) VALUES (?)", (99,))
            raise RuntimeError("simula erro de negócio depois do INSERT")

    db_check = connect("sqlite", "sqlite", sqlite_path)
    row = db_check.execute("SELECT COUNT(*) AS c FROM t").fetchone()
    assert row["c"] == 0  # rollback desfez o INSERT
    db_check.close()


def test_postgres_target_context_manager(pg_raw_conn, pg_dsn):
    with connect("sqlite", "postgres", pg_dsn) as db:
        db.execute("CREATE TABLE t(id SERIAL PRIMARY KEY, n INTEGER)")
        db.execute("INSERT INTO t(n) VALUES (?)", (42,))
    # nova conexão pra confirmar que commitou
    db2 = connect("sqlite", "postgres", pg_dsn)
    row = db2.execute("SELECT n FROM t WHERE n=?", (42,)).fetchone()
    assert row is not None
    db2.close()
