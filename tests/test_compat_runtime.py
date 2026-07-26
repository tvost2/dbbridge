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


def test_row_getitem_is_case_insensitive_like_native_sqlite3_row():
    """`Row` envolve o `sqlite3.Row` nativo pro alvo sqlite (ver connect()) -- sqlite3.Row é
    case-insensitive por padrão e documentado do Python, então o wrapper precisa preservar essa
    garantia. Sem isto, uma query escrita em minúscula (convenção usual) quebraria especificamente
    contra um alvo Snowflake, que devolve nome de coluna não-citada em MAIÚSCULA (identifier
    folding do próprio motor, verificado empiricamente) -- ver
    test_snowflake_target_roundtrip/test_full_schema_and_data_migration_sqlite_to_snowflake."""
    row = Row(["ID", "NAME"], [1, "Padaria"])
    assert row["id"] == 1
    assert row["ID"] == 1
    assert row["Name"] == "Padaria"


def test_row_getitem_raises_key_error_for_truly_missing_column():
    import pytest

    row = Row(["ID", "NAME"], [1, "Padaria"])
    with pytest.raises(KeyError):
        row["not_a_column"]


def test_connect_to_unsupported_target_raises():
    import pytest

    with pytest.raises(NotImplementedError, match="mongodb"):
        connect("sqlite", "mongodb", "dsn-irrelevante")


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
    """Além de logar e relançar, a exceção agora é traduzida pra hierarquia canônica
    (dbbridge.core.errors) — ver tests/test_errors.py pro mapeamento completo por dialeto."""
    import sqlite3

    import pytest

    from dbbridge.core.errors import ProgrammingError

    db = connect("sqlite", "sqlite", sqlite_path)
    with caplog.at_level("ERROR", logger="dbbridge"):
        with pytest.raises(ProgrammingError) as exc_info:
            db.execute("SELECT * FROM tabela_que_nao_existe")
    assert exc_info.value.dialect == "sqlite"
    assert isinstance(exc_info.value.original, sqlite3.OperationalError)
    assert any("Falha ao executar SQL traduzido" in r.message for r in caplog.records)
    db.close()


def test_cursor_execute_unique_violation_raises_canonical_error(sqlite_path):
    """Caso central do pedido de tradução de erro: código que capture
    `dbbridge.errors.UniqueViolationError` funciona igual não importa o destino real —
    testado aqui pra sqlite, e nos mesmos moldes em test_postgres_target_unique_violation
    (Postgres) e test_errors.py (mapeamento completo, todos os dialetos)."""
    import pytest

    from dbbridge.core.errors import UniqueViolationError

    db = connect("sqlite", "sqlite", sqlite_path)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, email TEXT UNIQUE)")
    db.execute("INSERT INTO t(email) VALUES (?)", ("a@example.com",))
    db.commit()
    with pytest.raises(UniqueViolationError) as exc_info:
        db.execute("INSERT INTO t(email) VALUES (?)", ("a@example.com",))
    assert exc_info.value.dialect == "sqlite"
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
    second = connect("sqlite", "postgres", pg_dsn)
    row = second.execute("SELECT n FROM t WHERE n=?", (42,)).fetchone()
    assert row is not None
    second.close()


def test_postgres_target_unique_violation_raises_canonical_error(pg_raw_conn, pg_dsn):
    """Mesmo teste de test_cursor_execute_unique_violation_raises_canonical_error (sqlite), contra
    Postgres de verdade — confirma que o `except UniqueViolationError` do código do cliente não
    muda ao trocar de destino, que é o objetivo inteiro do Compatibility Mode com tradução de erro."""
    import pytest

    from dbbridge.core.errors import UniqueViolationError

    db = connect("sqlite", "postgres", pg_dsn)
    db.execute("CREATE TABLE t(id SERIAL PRIMARY KEY, email TEXT UNIQUE)")
    db.execute("INSERT INTO t(email) VALUES (?)", ("a@example.com",))
    db.commit()
    with pytest.raises(UniqueViolationError) as exc_info:
        db.execute("INSERT INTO t(email) VALUES (?)", ("a@example.com",))
    assert exc_info.value.dialect == "postgres"
    db.rollback()
    db.close()


def test_mysql_target_roundtrip(mysql_raw_conn, mysql_dsn):
    """Compatibility Mode com destino MySQL de verdade — mesmo papel de test_sqlite_target_roundtrip
    e test_postgres_target_with_sqlite_source_syntax, agora cobrindo o 3º dialeto SQL. Pulado
    graciosamente se PyMySQL/MySQL não estiverem disponíveis (ver conftest.py)."""
    db = connect(source_dialect="sqlite", target_dialect="mysql", dsn=mysql_dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY AUTO_INCREMENT, name TEXT)")
    db.execute("INSERT INTO t(name) VALUES (?)", ("Padaria",))
    db.commit()
    row = db.execute("SELECT * FROM t WHERE name=?", ("Padaria",)).fetchone()
    assert row["name"] == "Padaria"
    db.close()


def test_mysql_target_unique_violation_raises_canonical_error(mysql_raw_conn, mysql_dsn):
    import pytest

    from dbbridge.core.errors import UniqueViolationError

    db = connect("sqlite", "mysql", mysql_dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY AUTO_INCREMENT, email VARCHAR(255) UNIQUE)")
    db.execute("INSERT INTO t(email) VALUES (?)", ("a@example.com",))
    db.commit()
    with pytest.raises(UniqueViolationError) as exc_info:
        db.execute("INSERT INTO t(email) VALUES (?)", ("a@example.com",))
    assert exc_info.value.dialect == "mysql"
    db.rollback()
    db.close()


def test_duckdb_target_roundtrip(tmp_path):
    """Compatibility Mode com destino DuckDB de verdade — DuckDB é embutido (sem servidor de rede),
    então, ao contrário de Postgres/MySQL, este teste nunca precisa de skip condicional: só exige
    `pip install dbbridgekit[duckdb]`, verificado via `pytest.importorskip`."""
    import pytest

    pytest.importorskip("duckdb")

    dsn = str(tmp_path / "test.duckdb")
    db = connect(source_dialect="sqlite", target_dialect="duckdb", dsn=dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (1, "Padaria"))
    db.commit()
    # DuckDB nao tem row-factory nativo (ver compat/runtime.py::connect) -- acesso posicional, nao
    # `row["name"]` como os outros 3 destinos.
    row = db.execute("SELECT * FROM t WHERE name=?", ("Padaria",)).fetchone()
    assert row[1] == "Padaria"
    db.close()


def test_duckdb_target_rollback_really_undoes_uncommitted_write(tmp_path):
    """Regressao pra um bug real encontrado empiricamente: `duckdb.DuckDBPyConnection.cursor()`
    devolve uma conexao/contexto de transacao PROPRIO (diferente de sqlite3/psycopg/pymysql, onde
    `.cursor()` e' leve e compartilha a transacao da conexao) — a implementacao original de
    `connect()` criava um cursor novo a cada `execute()` (via `Connection._new_cursor()`), entao
    cada statement rodava fora do `raw.begin()` feito na conexao, e `rollback()` virava um no-op
    silencioso (o INSERT nao commitado sobrevivia ao rollback). Corrigido com
    `cursor_factory=lambda conn: conn` (a propria conexao aceita `.execute()`/`.fetchone()` como um
    cursor). Teste escrito depois de reproduzir o bug com um script direto contra duckdb-python
    real (nao suposto)."""
    import pytest

    pytest.importorskip("duckdb")

    dsn = str(tmp_path / "test.duckdb")
    db = connect(source_dialect="sqlite", target_dialect="duckdb", dsn=dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT)")
    db.commit()
    db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (1, "committed"))
    db.commit()
    db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (2, "should_be_rolled_back"))
    db.rollback()
    rows = db.execute("SELECT id FROM t ORDER BY id").fetchall()
    assert [r[0] for r in rows] == [1], f"rollback nao desfez o INSERT nao commitado: {rows}"
    # Confirma que a conexao continua utilizavel normalmente depois do rollback (after_transaction_end).
    db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (2, "committed2"))
    db.commit()
    rows = db.execute("SELECT id FROM t ORDER BY id").fetchall()
    assert [r[0] for r in rows] == [1, 2]
    db.close()


def test_duckdb_target_unique_violation_raises_canonical_error(tmp_path):
    import pytest

    pytest.importorskip("duckdb")

    from dbbridge.core.errors import UniqueViolationError

    dsn = str(tmp_path / "test.duckdb")
    db = connect("sqlite", "duckdb", dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, email TEXT UNIQUE)")
    db.execute("INSERT INTO t(id, email) VALUES (?, ?)", (1, "a@example.com"))
    db.commit()
    with pytest.raises(UniqueViolationError) as exc_info:
        db.execute("INSERT INTO t(id, email) VALUES (?, ?)", (2, "a@example.com"))
    assert exc_info.value.dialect == "duckdb"
    db.rollback()
    db.close()


def test_duckdb_target_not_null_violation_raises_canonical_error(tmp_path):
    import pytest

    pytest.importorskip("duckdb")

    from dbbridge.core.errors import NotNullViolationError

    dsn = str(tmp_path / "test.duckdb")
    db = connect("sqlite", "duckdb", dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    with pytest.raises(NotNullViolationError) as exc_info:
        db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (1, None))
    assert exc_info.value.dialect == "duckdb"
    db.close()


def test_duckdb_target_foreign_key_violation_raises_canonical_error(tmp_path):
    import pytest

    pytest.importorskip("duckdb")

    from dbbridge.core.errors import ForeignKeyViolationError

    dsn = str(tmp_path / "test.duckdb")
    db = connect("sqlite", "duckdb", dsn)
    db.execute("CREATE TABLE parent(id INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE child(id INTEGER PRIMARY KEY, parent_id INTEGER REFERENCES parent(id))")
    with pytest.raises(ForeignKeyViolationError) as exc_info:
        db.execute("INSERT INTO child(id, parent_id) VALUES (?, ?)", (1, 999))
    assert exc_info.value.dialect == "duckdb"
    db.close()


def test_duckdb_target_syntax_error_raises_programming_error(tmp_path):
    import pytest

    pytest.importorskip("duckdb")

    from dbbridge.core.errors import ProgrammingError

    dsn = str(tmp_path / "test.duckdb")
    db = connect("sqlite", "duckdb", dsn)
    with pytest.raises(ProgrammingError) as exc_info:
        db.execute("SELEC * FORM not_a_real_table")
    assert exc_info.value.dialect == "duckdb"
    db.close()


def test_snowflake_target_roundtrip(snowflake_raw_conn, snowflake_dsn):
    """Compatibility Mode com destino Snowflake de verdade — pulado graciosamente se a conta não
    estiver acessível (ver conftest.py). DictCursor real devolve `.keys()` (ao contrário do
    DuckDB), mas em MAIÚSCULA (Snowflake normaliza identificador não-citado, mesmo comportamento
    do próprio engine, ver compat/runtime.py::connect)."""
    db = connect(source_dialect="sqlite", target_dialect="snowflake", dsn=snowflake_dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT)")
    db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (1, "Padaria"))
    db.commit()
    row = db.execute("SELECT * FROM t WHERE name=?", ("Padaria",)).fetchone()
    assert row["NAME"] == "Padaria"
    db.close()


def test_snowflake_target_rollback_actually_rolls_back(snowflake_raw_conn, snowflake_dsn):
    """Bug real encontrado e corrigido (ver compat/runtime.py::connect): snowflake-connector-python
    roda em autocommit por padrão -- sem `raw.autocommit(False)`, `.rollback()` seria um no-op
    SILENCIOSO (nunca levanta exceção, diferente do DuckDB) e o INSERT já commitado permaneceria
    commitado. Este teste prova que o rollback funciona de verdade."""
    db = connect("sqlite", "snowflake", snowflake_dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, name TEXT)")
    db.commit()
    db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (1, "não deveria persistir"))
    db.rollback()
    row = db.execute("SELECT COUNT(*) AS c FROM t").fetchone()
    assert row["C"] == 0
    db.close()


def test_snowflake_target_not_null_violation_raises_canonical_error(snowflake_raw_conn, snowflake_dsn):
    import pytest

    from dbbridge.core.errors import NotNullViolationError

    db = connect("sqlite", "snowflake", snowflake_dsn)
    db.execute("CREATE TABLE t(id INTEGER, name TEXT NOT NULL)")
    db.commit()
    with pytest.raises(NotNullViolationError) as exc_info:
        db.execute("INSERT INTO t(id, name) VALUES (?, ?)", (1, None))
        db.commit()
    assert exc_info.value.dialect == "snowflake"
    db.rollback()
    db.close()


def test_snowflake_target_does_not_enforce_unique_or_primary_key(snowflake_raw_conn, snowflake_dsn):
    """Limitação REAL do banco (verificada empiricamente contra uma conta de verdade, não suposta,
    já documentada em docs/compatibility-matrix.md): Snowflake aceita a sintaxe PRIMARY KEY/UNIQUE
    mas não enforça nada disso no nível do engine -- inserir uma PK duplicada NÃO levanta exceção
    nenhuma. Este teste existe pra nunca deixar essa expectativa (nem o oposto: alguém "corrigir"
    isso achando que é um bug do DBBridge) regredir silenciosamente sem ser notado."""
    db = connect("sqlite", "snowflake", snowflake_dsn)
    db.execute("CREATE TABLE t(id INTEGER PRIMARY KEY, email TEXT UNIQUE)")
    db.execute("INSERT INTO t(id, email) VALUES (?, ?)", (1, "a@example.com"))
    db.commit()
    # Nem PK nem UNIQUE duplicados levantam exceção -- confirmando a não-enforcement real.
    db.execute("INSERT INTO t(id, email) VALUES (?, ?)", (1, "a@example.com"))
    db.commit()
    row = db.execute("SELECT COUNT(*) AS c FROM t WHERE id=?", (1,)).fetchone()
    assert row["C"] == 2
    db.close()


def test_snowflake_target_syntax_error_raises_programming_error(snowflake_raw_conn, snowflake_dsn):
    import pytest

    from dbbridge.core.errors import ProgrammingError

    db = connect("sqlite", "snowflake", snowflake_dsn)
    with pytest.raises(ProgrammingError) as exc_info:
        db.execute("SELEC * FORM not_a_real_table")
    assert exc_info.value.dialect == "snowflake"
    db.rollback()
    db.close()
