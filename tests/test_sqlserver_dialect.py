"""Testes do dialeto SQL Server (T-SQL) — parser e renderer."""

# Import direto do modulo (nao via dbbridge.dialects, que so importa sqlite/postgres/mysql ate a
# integracao final registrar sqlserver la tambem - fora de escopo desta tarefa) - garante que
# `register_parser("sqlserver", ...)`/`register_renderer("sqlserver", ...)` rodem antes dos testes.
import dbbridge.dialects.sqlserver  # noqa: F401
from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("sqlserver").parse(sql)


def _render(schema):
    return get_renderer("sqlserver").render_schema(schema)


# --- Auto-increment (IDENTITY) -----------------------------------------------------------------


def test_parse_identity_with_seed_increment_as_autoincrement():
    result = _parse("CREATE TABLE t(id INT IDENTITY(1,1) PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.primary_key
    assert col.auto_increment
    assert col.default is None  # IDENTITY nao contem a palavra DEFAULT (diferente do Postgres)


def test_parse_identity_without_explicit_seed_as_autoincrement():
    result = _parse("CREATE TABLE t(id INT IDENTITY PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.auto_increment


def test_parse_non_identity_integer_is_not_autoincrement():
    result = _parse("CREATE TABLE t(id INT PRIMARY KEY)")
    assert result.schema.table("t").column("id").auto_increment is False


def test_render_identity_column():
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
    result = _render(schema)
    assert "id INT IDENTITY(1,1) PRIMARY KEY" in result.sql


# --- Mapeamento de tipos -------------------------------------------------------------------------


def test_parse_tinyint_maps_to_smallint_documented_limitation():
    result = _parse("CREATE TABLE t(x TINYINT)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.SMALLINT
    assert result.ok  # mapeamento deliberado e documentado, nao uma ambiguidade


def test_parse_bit_as_boolean():
    result = _parse("CREATE TABLE t(active BIT NOT NULL DEFAULT 1)")
    col = result.schema.table("t").column("active")
    assert col.type == CanonicalType.BOOLEAN
    assert col.nullable is False
    assert col.default == "1"


def test_parse_bigint():
    result = _parse("CREATE TABLE t(x BIGINT)")
    assert result.schema.table("t").column("x").type == CanonicalType.BIGINT


def test_parse_float_and_real():
    result = _parse("CREATE TABLE t(a FLOAT, b REAL)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT


def test_parse_numeric_with_precision_and_scale():
    result = _parse("CREATE TABLE t(price NUMERIC(10,2) NOT NULL DEFAULT 0)")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 10
    assert col.scale == 2
    assert col.default == "0"


def test_parse_decimal_synonym_for_numeric():
    result = _parse("CREATE TABLE t(price DECIMAL(9,3))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 9
    assert col.scale == 3


def test_parse_nvarchar_with_length():
    result = _parse("CREATE TABLE t(name NVARCHAR(100) NOT NULL)")
    col = result.schema.table("t").column("name")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 100
    assert col.nullable is False


def test_parse_varchar_and_char_and_nchar_all_map_to_varchar():
    result = _parse("CREATE TABLE t(a VARCHAR(10), b CHAR(5), c NCHAR(5))")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.VARCHAR
    assert table.column("b").type == CanonicalType.VARCHAR
    assert table.column("c").type == CanonicalType.VARCHAR


def test_parse_nvarchar_max_maps_to_text_for_clean_roundtrip():
    result = _parse("CREATE TABLE t(bio NVARCHAR(MAX))")
    col = result.schema.table("t").column("bio")
    assert col.type == CanonicalType.TEXT
    assert col.length is None


def test_parse_varchar_max_maps_to_text():
    result = _parse("CREATE TABLE t(bio VARCHAR(MAX))")
    assert result.schema.table("t").column("bio").type == CanonicalType.TEXT


def test_parse_text_and_ntext_map_to_text():
    result = _parse("CREATE TABLE t(a TEXT, b NTEXT)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.TEXT
    assert table.column("b").type == CanonicalType.TEXT


def test_parse_date_and_time():
    result = _parse("CREATE TABLE t(d DATE, tm TIME)")
    table = result.schema.table("t")
    assert table.column("d").type == CanonicalType.DATE
    assert table.column("tm").type == CanonicalType.TIME


def test_parse_datetime_and_datetime2_map_to_datetime():
    result = _parse("CREATE TABLE t(a DATETIME, b DATETIME2)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.DATETIME
    assert table.column("b").type == CanonicalType.DATETIME


def test_parse_datetimeoffset_maps_to_timestamp_tz():
    result = _parse("CREATE TABLE t(created_at DATETIMEOFFSET NOT NULL)")
    col = result.schema.table("t").column("created_at")
    assert col.type == CanonicalType.TIMESTAMP_TZ
    assert col.nullable is False


def test_parse_uniqueidentifier_as_uuid():
    result = _parse("CREATE TABLE t(id UNIQUEIDENTIFIER PRIMARY KEY)")
    assert result.schema.table("t").column("id").type == CanonicalType.UUID


def test_parse_varbinary_binary_image_map_to_binary():
    result = _parse("CREATE TABLE t(a VARBINARY(MAX), b BINARY(16), c IMAGE)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BINARY
    assert table.column("b").type == CanonicalType.BINARY
    assert table.column("c").type == CanonicalType.BINARY


def test_parse_unrecognized_type_falls_back_to_text_with_finding():
    result = _parse("CREATE TABLE t(x FOOBARTYPE)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_malformed_type_string_falls_back_to_text_with_finding():
    result = _parse("CREATE TABLE t(x GEOMETRY-Z)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_incomplete_column_definition_reports_finding():
    result = _parse("CREATE TABLE t(justonename)")
    assert not result.ok


# --- Identificadores entre colchetes --------------------------------------------------------------


def test_parse_bracketed_table_and_column_identifiers():
    result = _parse("CREATE TABLE [Users]([Id] INT PRIMARY KEY, [Email] NVARCHAR(100))")
    table = result.schema.table("Users")
    assert table is not None
    assert table.column("Id") is not None
    assert table.column("Email").length == 100


# --- Primary key / foreign key ---------------------------------------------------------------------


def test_parse_table_level_primary_key():
    result = _parse("CREATE TABLE t(a INT, b INT, PRIMARY KEY(a, b))")
    table = result.schema.table("t")
    assert set(table.primary_key_columns) == {"a", "b"}


def test_parse_foreign_key_with_on_delete_on_update():
    result = _parse(
        "CREATE TABLE bookings(id INT PRIMARY KEY, site_id INT, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE ON UPDATE SET NULL)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.on_delete == "CASCADE"
    assert fk.on_update == "SET NULL"


def test_parse_foreign_key_bracketed_ref_table():
    result = _parse(
        "CREATE TABLE bookings(id INT PRIMARY KEY, site_id INT, "
        "FOREIGN KEY([site_id]) REFERENCES [sites]([id]))"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.columns == ["site_id"]
    assert fk.ref_columns == ["id"]


def test_parse_foreign_key_restrict_not_valid_tsql_reports_finding():
    # RESTRICT nao existe na gramatica T-SQL (so CASCADE/NO ACTION/SET NULL/SET DEFAULT) -
    # tem que virar UNRECOGNIZED_DDL, nunca ser silenciosamente aceito como "sem acao".
    result = _parse(
        "CREATE TABLE t(a INT, b INT, FOREIGN KEY(b) REFERENCES t(a) ON DELETE RESTRICT)"
    )
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    # E, principalmente, NAO deve ter capturado a FK com on_delete=None (isso seria inventar
    # que RESTRICT virou "nenhuma acao", perdendo a informacao em vez de reportar).
    assert result.schema.table("t").foreign_keys == []


def test_parse_foreign_key_no_action():
    result = _parse(
        "CREATE TABLE t(a INT PRIMARY KEY, b INT, FOREIGN KEY(b) REFERENCES t(a) ON DELETE NO ACTION)"
    )
    fk = result.schema.table("t").foreign_keys[0]
    assert fk.on_delete == "NO ACTION"


def test_parse_foreign_key_unrecognized_reports_finding():
    result = _parse("CREATE TABLE t(a INT, FOREIGN KEY(a) SOMETHING WEIRD)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


# --- Unique / check ----------------------------------------------------------------------------


def test_parse_unique_constraint():
    result = _parse("CREATE TABLE t(a INT, b INT, UNIQUE(a, b))")
    assert result.schema.table("t").unique_constraints[0].columns == ["a", "b"]


def test_parse_check_constraint():
    result = _parse("CREATE TABLE t(price NUMERIC, CHECK(price >= 0))")
    assert "price >= 0" in result.schema.table("t").check_constraints[0].expression


# --- Indices --------------------------------------------------------------------------------------


def test_parse_create_index():
    result = _parse("CREATE TABLE t(id INT PRIMARY KEY, site_id INT); CREATE INDEX idx_t_site ON t(site_id)")
    assert result.schema.table("t").indexes[0].name == "idx_t_site"


def test_parse_unique_index():
    result = _parse("CREATE TABLE t(id INT PRIMARY KEY, email NVARCHAR(50)); CREATE UNIQUE INDEX idx_t_email ON t(email)")
    assert result.schema.table("t").indexes[0].unique is True


def test_parse_nonclustered_index_keyword_is_recognized_and_discarded():
    result = _parse(
        "CREATE TABLE t(id INT PRIMARY KEY, site_id INT); "
        "CREATE NONCLUSTERED INDEX idx_t_site ON t(site_id)"
    )
    assert result.ok
    assert result.schema.table("t").indexes[0].name == "idx_t_site"


def test_parse_index_on_unknown_table_reports_finding():
    result = _parse("CREATE INDEX idx_ghost ON ghost_table(x)")
    assert not result.ok


# --- Views ------------------------------------------------------------------------------------


def test_parse_view():
    result = _parse("CREATE VIEW active_users AS SELECT * FROM users WHERE active = 1")
    assert result.schema.views[0].name == "active_users"


def test_parse_create_or_alter_view():
    result = _parse("CREATE OR ALTER VIEW active_users AS SELECT * FROM users WHERE active = 1")
    assert result.schema.views[0].name == "active_users"


def test_render_view_uses_plain_create_view():
    from dbbridge.core.ir import Schema, View

    schema = Schema(views=[View(name="v", query="SELECT 1")])
    result = _render(schema)
    assert "CREATE VIEW v AS SELECT 1" in result.sql
    assert "OR ALTER" not in result.sql
    assert "OR REPLACE" not in result.sql


# --- Procedural (trigger/procedure/function) — sempre REVIEW_REQUIRED --------------------------


def test_parse_create_procedure_marked_review_required():
    result = _parse("CREATE PROCEDURE dbo.sp_test AS BEGIN SELECT 1 END")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_create_trigger_marked_review_required():
    result = _parse("CREATE TRIGGER trg_audit ON t AFTER INSERT AS BEGIN SELECT 1 END")
    assert not result.ok


def test_parse_create_function_marked_review_required():
    result = _parse("CREATE FUNCTION dbo.f() RETURNS INT AS BEGIN RETURN 1 END")
    assert not result.ok


def test_parse_unrecognized_statement_reports_finding():
    result = _parse("DBCC CHECKDB;")
    assert not result.ok


def test_render_trigger_marked_review_required():
    from dbbridge.core.ir import Schema, Trigger

    schema = Schema(triggers=[Trigger(name="trg", table="t", timing="AFTER", event="INSERT", body="...")])
    result = _render(schema)
    assert not result.ok
    assert result.findings[0].target == "trg"


# --- Renderizacao de tipos ----------------------------------------------------------------------


def test_render_text_as_nvarchar_max():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("bio", CanonicalType.TEXT)])])
    result = _render(schema)
    assert "bio NVARCHAR(MAX)" in result.sql


def test_render_binary_as_varbinary_max():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("blob", CanonicalType.BINARY)])])
    result = _render(schema)
    assert "blob VARBINARY(MAX)" in result.sql


def test_render_json_as_nvarchar_max():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("data", CanonicalType.JSON)])])
    result = _render(schema)
    assert "data NVARCHAR(MAX)" in result.sql


def test_render_boolean_as_bit():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("active", CanonicalType.BOOLEAN)])])
    result = _render(schema)
    assert "active BIT" in result.sql


def test_render_uuid_as_uniqueidentifier():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.UUID)])])
    result = _render(schema)
    assert "id UNIQUEIDENTIFIER" in result.sql


def test_render_datetime_as_datetime2_modern_form():
    import re as _re

    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("created_at", CanonicalType.DATETIME)])])
    result = _render(schema)
    assert "created_at DATETIME2" in result.sql
    assert not _re.search(r"DATETIME(?!2)", result.sql)  # nunca a forma legada isolada


def test_render_varchar_with_length_as_nvarchar():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=100)])])
    result = _render(schema)
    assert "name NVARCHAR(100)" in result.sql


def test_render_numeric_precision_scale():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("price", CanonicalType.NUMERIC, precision=10, scale=2)])])
    result = _render(schema)
    assert "NUMERIC(10,2)" in result.sql


def test_render_enum_column_as_check_constraint():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"])],
            )
        ]
    )
    result = _render(schema)
    assert "status NVARCHAR(MAX)" in result.sql
    assert "CHECK(status IN ('novo','fechado'))" in result.sql


# --- Foreign key rendering, incluindo traducao RESTRICT -> NO ACTION ----------------------------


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
    result = _render(schema)
    assert "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE" in result.sql
    assert "UNIQUE(site_id)" in result.sql
    assert "CHECK(site_id > 0)" in result.sql
    assert "CREATE INDEX idx_bookings_site ON bookings(site_id)" in result.sql


def test_render_restrict_translates_to_no_action_on_delete():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    # Schema pode ter vindo de um dialeto que suporta RESTRICT (Postgres/MySQL) - o renderer T-SQL
    # tem que traduzir pra NO ACTION, ja que RESTRICT nao e sintaxe valida em SQL Server.
    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_delete="RESTRICT")],
            )
        ]
    )
    result = _render(schema)
    assert "ON DELETE NO ACTION" in result.sql
    assert "RESTRICT" not in result.sql


def test_render_restrict_translates_to_no_action_on_update():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_update="RESTRICT")],
            )
        ]
    )
    result = _render(schema)
    assert "ON UPDATE NO ACTION" in result.sql
    assert "RESTRICT" not in result.sql


def test_render_cascade_action_passthrough_unchanged():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_update="CASCADE")],
            )
        ]
    )
    result = _render(schema)
    assert "ON UPDATE CASCADE" in result.sql


# --- Round-trip -----------------------------------------------------------------------------------


def test_roundtrip_sqlserver_to_sqlserver_preserves_structure():
    original = "CREATE TABLE t(id INT IDENTITY(1,1) PRIMARY KEY, price NUMERIC(9,3) NOT NULL, name NVARCHAR(80))"
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    t1, t2 = parsed.schema.table("t"), reparsed.schema.table("t")
    assert t1.column("id").auto_increment == t2.column("id").auto_increment
    assert t1.column("price").precision == t2.column("price").precision
    assert t1.column("price").scale == t2.column("price").scale
    assert t1.column("name").length == t2.column("name").length
    assert t1.column("name").type == t2.column("name").type


def test_roundtrip_nvarchar_max_preserves_as_text():
    original = "CREATE TABLE t(bio NVARCHAR(MAX))"
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    assert parsed.schema.table("t").column("bio").type == CanonicalType.TEXT
    assert reparsed.schema.table("t").column("bio").type == CanonicalType.TEXT
    assert "NVARCHAR(MAX)" in rendered.sql


def test_render_varchar_without_length_falls_back_to_nvarchar_max_not_bare_nvarchar():
    """Bug real encontrado migrando um schema de producao de verdade (SiteFactory, 157 tabelas):
    uma coluna VARCHAR sem tamanho vinda do SQLite (afinidade de tipo pura, sem tamanho) virava
    "NVARCHAR" puro no SQL Server — que exige tamanho explicito ou MAX em CREATE TABLE, "NVARCHAR"
    sozinho e erro de sintaxe. NVARCHAR(MAX) e' o tipo genuinamente ilimitado do proprio motor
    (sem teto arbitrario que trunque dado real), mesmo principio ja usado em
    dialects/oracle.py/dialects/db2.py pro mesmo problema."""
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=None)])])
    result = _render(schema)
    assert "NVARCHAR(MAX)" in result.sql
    assert "NVARCHAR\n" not in result.sql
    assert not any(line.strip().endswith("NVARCHAR") for line in result.sql.splitlines())


def test_alter_table_add_column_appends_to_existing_table():
    """Extensao real de catalogo: ALTER TABLE ADD COLUMN (a evolucao de schema mais comum em
    qualquer app real) -- reaproveita o mesmo _parse_column ja usado dentro de CREATE TABLE."""
    result = _parse('CREATE TABLE t(id INT PRIMARY KEY); ALTER TABLE t ADD nickname NVARCHAR(50);')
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


def test_render_quotes_reserved_word_column_with_brackets():
    """Mesmo bug real da SiteFactory (ver test_mysql_dialect.py) — SQL Server usa colchetes, nao
    aspas/backtick, pro mesmo quoting defensivo de identificador reservado."""
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("key", CanonicalType.VARCHAR, length=60, nullable=False),
                    Column("name", CanonicalType.VARCHAR, length=50),
                ],
            )
        ]
    )
    result = _render(schema)
    assert "[key] NVARCHAR(60)" in result.sql
    assert "name NVARCHAR(50)" in result.sql
    reparsed = _parse(result.sql)
    assert reparsed.ok
    assert [c.name for c in reparsed.schema.table("t").columns] == ["id", "key", "name"]
