"""Testes do dialeto SQLite — parser (DDL SQLite -> IR) e renderer (IR -> DDL SQLite)."""

from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("sqlite").parse(sql)


def test_parse_simple_table():
    result = _parse("CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(160) NOT NULL)")
    assert result.ok
    table = result.schema.table("users")
    assert table is not None
    assert table.column("id").primary_key
    assert table.column("id").auto_increment
    assert table.column("name").type == CanonicalType.VARCHAR
    assert table.column("name").length == 160
    assert table.column("name").nullable is False


def test_parse_if_not_exists():
    result = _parse("CREATE TABLE IF NOT EXISTS t(id INTEGER)")
    assert result.schema.table("t") is not None


def test_parse_boolean_and_datetime_types():
    result = _parse("CREATE TABLE t(active BOOLEAN NOT NULL DEFAULT 1, created_at DATETIME NOT NULL)")
    table = result.schema.table("t")
    assert table.column("active").type == CanonicalType.BOOLEAN
    assert table.column("active").default == "1"
    assert table.column("created_at").type == CanonicalType.DATETIME


def test_parse_numeric_with_precision_scale():
    result = _parse("CREATE TABLE t(price NUMERIC(10,2))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 10
    assert col.scale == 2


def test_parse_foreign_key():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE)"
    )
    table = result.schema.table("bookings")
    assert len(table.foreign_keys) == 1
    fk = table.foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.ref_columns == ["id"]
    assert fk.on_delete == "CASCADE"


def test_parse_foreign_key_with_on_delete_and_on_update():
    """Regressão: regex genérica de ação de FK capturava 'CASCADE ON' (greedy demais) quando havia
    ON DELETE seguido de ON UPDATE na mesma FK — corrigido pra enumerar ações válidas explicitamente."""
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE ON UPDATE RESTRICT)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_delete == "CASCADE"
    assert fk.on_update == "RESTRICT"


def test_parse_table_level_primary_key():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, PRIMARY KEY(a, b))")
    table = result.schema.table("t")
    assert set(table.primary_key_columns) == {"a", "b"}


def test_parse_unique_constraint():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, UNIQUE(a, b))")
    table = result.schema.table("t")
    assert len(table.unique_constraints) == 1
    assert table.unique_constraints[0].columns == ["a", "b"]


def test_parse_check_constraint():
    result = _parse("CREATE TABLE t(price NUMERIC, CHECK(price >= 0))")
    table = result.schema.table("t")
    assert len(table.check_constraints) == 1
    assert "price >= 0" in table.check_constraints[0].expression


def test_parse_create_index():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY, site_id INTEGER); CREATE INDEX idx_t_site ON t(site_id)")
    table = result.schema.table("t")
    assert len(table.indexes) == 1
    assert table.indexes[0].name == "idx_t_site"
    assert table.indexes[0].unique is False


def test_parse_unique_index():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY, email TEXT); CREATE UNIQUE INDEX idx_t_email ON t(email)")
    assert result.schema.table("t").indexes[0].unique is True


def test_parse_view():
    result = _parse("CREATE VIEW active_users AS SELECT * FROM users WHERE active=1")
    assert len(result.schema.views) == 1
    assert result.schema.views[0].name == "active_users"


def test_parse_unrecognized_statement_reports_finding_not_crash():
    result = _parse("VACUUM;")
    assert not result.ok
    assert len(result.findings) == 1


def test_parse_incomplete_column_definition_reports_finding():
    result = _parse("CREATE TABLE t(justonename)")
    assert not result.ok


def test_parse_foreign_key_unrecognized_reports_finding():
    result = _parse("CREATE TABLE t(a INTEGER, FOREIGN KEY(a) SOMETHING WEIRD)")
    assert not result.ok


def test_parse_index_on_unknown_table_reports_finding():
    result = _parse("CREATE INDEX idx_ghost ON ghost_table(x)")
    assert not result.ok


def test_parse_unrecognized_type_falls_back_to_text_with_finding():
    result = _parse("CREATE TABLE t(x SOMEWEIRDTYPE)")
    table = result.schema.table("t")
    assert table.column("x").type == CanonicalType.TEXT
    assert not result.ok


def test_parse_malformed_type_string_falls_back_to_text_with_finding():
    """type_str que não bate nem com '\\w+' nem com '\\w+(args)' (aqui, um hífen no meio) não
    passa no base_match nenhuma vez — cai direto no fallback TEXT, caminho diferente do tipo
    de palavra única não mapeada (esse já é coberto por test_parse_unrecognized_type_...)."""
    result = _parse("CREATE TABLE t(x GEOMETRY-Z)")
    table = result.schema.table("t")
    assert table.column("x").type == CanonicalType.TEXT
    assert not result.ok


def test_parse_varchar_with_space_before_parens():
    result = _parse("CREATE TABLE t(name VARCHAR (120) NOT NULL)")
    col = result.schema.table("t").column("name")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 120
    assert col.nullable is False


def test_render_autoincrement():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True, auto_increment=True, nullable=False),
                ],
            )
        ]
    )
    result = get_renderer("sqlite").render_schema(schema)
    assert "INTEGER PRIMARY KEY AUTOINCREMENT" in result.sql


def test_render_foreign_key_unique_check_and_index():
    from dbbridge.core.ir import CheckConstraint, Column, ForeignKey, Index, Schema, Table, UniqueConstraint

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_delete="CASCADE")],
                unique_constraints=[UniqueConstraint(None, ["site_id"])],
                check_constraints=[CheckConstraint(None, "site_id > 0")],
                indexes=[Index("idx_bookings_site", ["site_id"])],
            )
        ]
    )
    result = get_renderer("sqlite").render_schema(schema)
    assert "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE" in result.sql
    assert "UNIQUE(site_id)" in result.sql
    assert "CHECK(site_id > 0)" in result.sql
    assert "CREATE INDEX IF NOT EXISTS idx_bookings_site ON bookings(site_id)" in result.sql


def test_render_column_unique_and_default_and_fk_on_update():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("email", CanonicalType.TEXT, unique=True),
                    Column("status", CanonicalType.TEXT, default="'novo'"),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_update="RESTRICT")],
            )
        ]
    )
    result = get_renderer("sqlite").render_schema(schema)
    assert "email TEXT UNIQUE" in result.sql
    assert "status TEXT DEFAULT 'novo'" in result.sql
    assert "ON UPDATE RESTRICT" in result.sql


def test_render_view():
    from dbbridge.core.ir import Schema, View

    schema = Schema(views=[View(name="v", query="SELECT 1")])
    result = get_renderer("sqlite").render_schema(schema)
    assert "CREATE VIEW IF NOT EXISTS v AS SELECT 1" in result.sql


def test_render_enum_column_as_check_constraint():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"]),
                ],
            )
        ]
    )
    result = get_renderer("sqlite").render_schema(schema)
    assert "CHECK(status IN ('novo','fechado'))" in result.sql


def test_render_trigger_marked_review_required():
    from dbbridge.core.ir import Schema, Trigger

    schema = Schema(triggers=[Trigger(name="trg", table="t", timing="AFTER", event="INSERT", body="...")])
    result = get_renderer("sqlite").render_schema(schema)
    assert not result.ok
    assert result.findings[0].target == "trg"


def test_roundtrip_sqlite_to_sqlite_preserves_structure():
    original = "CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(100) NOT NULL, price NUMERIC(8,2))"
    parsed = _parse(original)
    rendered = get_renderer("sqlite").render_schema(parsed.schema)
    reparsed = _parse(rendered.sql)
    t1, t2 = parsed.schema.table("t"), reparsed.schema.table("t")
    assert t1.column("name").length == t2.column("name").length
    assert t1.column("price").precision == t2.column("price").precision
    assert t1.column("price").scale == t2.column("price").scale


def test_column_names_starting_with_constraint_keywords_are_not_misparsed():
    """Bug real encontrado migrando o schema de producao de verdade da plataforma SiteFactory
    (157 tabelas): `checked_in_at` virava `CHECKED_IN_AT` em maiusculas, que era confundido com
    inicio de uma clausula CHECK de tabela (`"CHECKED_IN_AT".startswith("CHECK")`); mesmo problema
    real pra `unique_id`/`unique_code` contra UNIQUE. Regressao usando a DDL exata da tabela real
    `academia_checkins` que disparou o bug."""
    sql = (
        "CREATE TABLE academia_checkins(\n"
        "        id INTEGER PRIMARY KEY AUTOINCREMENT, membership_id INTEGER NOT NULL, "
        "checked_in_at TEXT NOT NULL)"
    )
    result = _parse(sql)
    assert result.ok
    table = result.schema.table("academia_checkins")
    assert table is not None
    assert [c.name for c in table.columns] == ["id", "membership_id", "checked_in_at"]
    assert table.check_constraints == []

    sql2 = "CREATE TABLE t(id INTEGER PRIMARY KEY, unique_code TEXT, uniqueness_score REAL)"
    result2 = _parse(sql2)
    assert result2.ok
    table2 = result2.schema.table("t")
    assert [c.name for c in table2.columns] == ["id", "unique_code", "uniqueness_score"]
    assert table2.unique_constraints == []


def test_alter_table_add_column_appends_to_existing_table():
    """Extensao real de catalogo: ALTER TABLE ADD COLUMN (a evolucao de schema mais comum em
    qualquer app real) -- reaproveita o mesmo _parse_column ja usado dentro de CREATE TABLE."""
    result = _parse('CREATE TABLE t(id INTEGER PRIMARY KEY); ALTER TABLE t ADD COLUMN nickname TEXT;')
    assert result.ok
    table = result.schema.table("t")
    assert table is not None
    assert "nickname" in [c.name for c in table.columns]


def test_alter_table_add_constraint_is_never_misparsed_as_column():
    """Guarda contra a mesma classe de bug do keyword-boundary: ADD CONSTRAINT/PRIMARY KEY/etc NAO
    pode virar uma coluna bogus chamada 'CONSTRAINT'/'PRIMARY' -- fica como finding honesto."""
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY, other INTEGER); "
                     "ALTER TABLE t ADD CONSTRAINT ck CHECK (other > 0);")
    table = result.schema.table("t")
    assert [c.name for c in table.columns] == ["id", "other"]
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
