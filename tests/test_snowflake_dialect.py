"""Testes do dialeto Snowflake — parser e renderer."""

# Import direto do modulo (nao via dbbridge.dialects, que so importa sqlite/postgres/mysql/
# sqlserver/oracle ate a integracao final registrar snowflake la tambem — fora de escopo desta
# tarefa, ver capabilities.py) - garante que `register_parser("snowflake", ...)`/
# `register_renderer("snowflake", ...)` rodem antes dos testes.
import dbbridge.dialects.snowflake  # noqa: F401
from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("snowflake").parse(sql)


def _render(schema):
    return get_renderer("snowflake").render_schema(schema)


# --- NUMBER: bucketing por precisão/escala --------------------------------------------------------


def test_parse_number_precision_le5_as_smallint():
    result = _parse("CREATE TABLE t(x NUMBER(5))")
    assert result.schema.table("t").column("x").type == CanonicalType.SMALLINT


def test_parse_number_precision_le5_explicit_scale_zero_as_smallint():
    result = _parse("CREATE TABLE t(x NUMBER(5,0))")
    assert result.schema.table("t").column("x").type == CanonicalType.SMALLINT


def test_parse_number_precision_le10_as_integer():
    result = _parse("CREATE TABLE t(x NUMBER(10))")
    assert result.schema.table("t").column("x").type == CanonicalType.INTEGER


def test_parse_number_precision_gt10_as_bigint():
    result = _parse("CREATE TABLE t(x NUMBER(19))")
    assert result.schema.table("t").column("x").type == CanonicalType.BIGINT


def test_parse_number_with_nonzero_scale_as_numeric():
    result = _parse("CREATE TABLE t(price NUMBER(10,2))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 10
    assert col.scale == 2


def test_parse_number_bucketing_never_invents_precision_for_int_buckets():
    result = _parse("CREATE TABLE t(x NUMBER(10))")
    col = result.schema.table("t").column("x")
    assert col.precision is None
    assert col.scale is None


# --- Divergência-chave em relação a Oracle: default real (38,0) quando nada é especificado --------


def test_parse_bare_number_defaults_to_38_0_and_buckets_as_bigint():
    # Diferente do Oracle (onde NUMBER bare vira NUMERIC sem precisão), a Snowflake tem um default
    # DOCUMENTADO de NUMBER(38, 0) quando nada é especificado — que passa pelo MESMO bucketing e
    # cai em BIGINT (precisão 38 > 10, escala 0).
    result = _parse("CREATE TABLE t(x NUMBER)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.BIGINT
    assert col.precision is None  # bucket INT/BIGINT nunca guarda precisão, mesma convenção do Oracle


def test_parse_bare_decimal_and_numeric_default_to_38_0_as_bigint():
    result = _parse("CREATE TABLE t(a DECIMAL, b NUMERIC)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BIGINT
    assert table.column("b").type == CanonicalType.BIGINT


def test_parse_bare_int_integer_all_bucket_as_bigint_no_real_range_distinction():
    # Snowflake trata INT/INTEGER/BIGINT/SMALLINT/TINYINT/BYTEINT como sinônimos PUROS de
    # NUMBER(38,0) — sem NENHUMA diferença real de range entre eles (documentado oficialmente).
    # Preservar a palavra-chave de origem como se fosse um range genuinamente menor seria uma
    # adivinhação perigosa; por isso todos colapsam no MESMO bucket.
    result = _parse("CREATE TABLE t(a INT, b INTEGER)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BIGINT
    assert table.column("b").type == CanonicalType.BIGINT


def test_parse_bare_smallint_tinyint_byteint_also_bucket_as_bigint():
    result = _parse("CREATE TABLE t(a SMALLINT, b TINYINT, c BYTEINT)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BIGINT
    assert table.column("b").type == CanonicalType.BIGINT
    assert table.column("c").type == CanonicalType.BIGINT


def test_parse_bare_bigint_keyword_as_bigint():
    result = _parse("CREATE TABLE t(x BIGINT)")
    assert result.schema.table("t").column("x").type == CanonicalType.BIGINT


# --- Auto-incremento (AUTOINCREMENT / IDENTITY) ---------------------------------------------------


def test_parse_autoincrement_with_parens_seed_step():
    result = _parse("CREATE TABLE t(id INT AUTOINCREMENT(1,1) PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.primary_key
    assert col.auto_increment
    assert col.default is None


def test_parse_identity_synonym_with_parens_seed_step():
    result = _parse("CREATE TABLE t(id INT IDENTITY(1,1) PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.auto_increment


def test_parse_autoincrement_start_increment_form():
    result = _parse("CREATE TABLE t(id INT AUTOINCREMENT START 1 INCREMENT 1 PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.auto_increment


def test_parse_identity_start_increment_form():
    result = _parse("CREATE TABLE t(id INT IDENTITY START 100 INCREMENT 10 PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.auto_increment


def test_parse_bare_autoincrement_no_seed_step():
    result = _parse("CREATE TABLE t(id INT AUTOINCREMENT PRIMARY KEY)")
    assert result.schema.table("t").column("id").auto_increment is True


def test_parse_non_autoincrement_number_is_not_autoincrement():
    result = _parse("CREATE TABLE t(id INT PRIMARY KEY)")
    assert result.schema.table("t").column("id").auto_increment is False


# --- Mapeamento de tipos: string family -------------------------------------------------------------


def test_parse_varchar_with_length():
    result = _parse("CREATE TABLE t(name VARCHAR(100) NOT NULL)")
    col = result.schema.table("t").column("name")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 100
    assert col.nullable is False


def test_parse_string_and_text_with_length_map_to_varchar():
    result = _parse("CREATE TABLE t(a STRING(50), b TEXT(80))")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.VARCHAR
    assert table.column("a").length == 50
    assert table.column("b").type == CanonicalType.VARCHAR
    assert table.column("b").length == 80


def test_parse_varchar2_nvarchar_nvarchar2_all_map_to_varchar():
    result = _parse("CREATE TABLE t(a VARCHAR2(10), b NVARCHAR(20), c NVARCHAR2(30))")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.VARCHAR
    assert table.column("a").length == 10
    assert table.column("b").length == 20
    assert table.column("c").length == 30


def test_parse_bare_varchar_string_text_default_to_text_unbounded():
    # Sem tamanho, VARCHAR/STRING/TEXT tem default real de 16.777.216 caracteres — efetivamente
    # ilimitado — mapeado pra CanonicalType.TEXT (não VARCHAR com length=None) pro roundtrip ficar
    # estável (ver docstring do módulo).
    result = _parse("CREATE TABLE t(a VARCHAR, b STRING, c TEXT)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.TEXT
    assert table.column("b").type == CanonicalType.TEXT
    assert table.column("c").type == CanonicalType.TEXT


def test_parse_char_with_length():
    result = _parse("CREATE TABLE t(code CHAR(5))")
    col = result.schema.table("t").column("code")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 5


def test_parse_bare_char_character_nchar_default_to_length_one():
    # Ao contrário de VARCHAR/STRING/TEXT bare (ilimitado), CHAR/CHARACTER/NCHAR bare tem default
    # real e documentado de CHAR(1) — uma diferença genuína, não uma adivinhação.
    result = _parse("CREATE TABLE t(a CHAR, b CHARACTER, c NCHAR)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.VARCHAR
    assert table.column("a").length == 1
    assert table.column("b").length == 1
    assert table.column("c").length == 1


def test_parse_char_varying_and_nchar_varying_are_varchar_synonyms_not_char():
    # "CHAR VARYING"/"NCHAR VARYING" são sinônimos de VARCHAR (default ilimitado), NÃO de CHAR
    # (default 1) — apesar do nome começar com "CHAR". Quirk genuíno, fácil de errar.
    result = _parse("CREATE TABLE t(a CHAR VARYING, b NCHAR VARYING)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.TEXT
    assert table.column("b").type == CanonicalType.TEXT


def test_parse_char_varying_with_length():
    result = _parse("CREATE TABLE t(a CHAR VARYING(40))")
    col = result.schema.table("t").column("a")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 40


# --- Mapeamento de tipos: numéricos ponto-flutuante -------------------------------------------------


def test_parse_float_double_real_double_precision_all_map_to_float():
    result = _parse("CREATE TABLE t(a FLOAT, b DOUBLE, c REAL, d DOUBLE PRECISION)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT
    assert table.column("c").type == CanonicalType.FLOAT
    assert table.column("d").type == CanonicalType.FLOAT


def test_parse_float4_float8_map_to_float():
    result = _parse("CREATE TABLE t(a FLOAT4, b FLOAT8)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT


# --- Mapeamento de tipos: boolean/data/hora ----------------------------------------------------------


def test_parse_boolean_native():
    result = _parse("CREATE TABLE t(active BOOLEAN)")
    assert result.schema.table("t").column("active").type == CanonicalType.BOOLEAN


def test_parse_date():
    result = _parse("CREATE TABLE t(created_at DATE)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATE


def test_parse_time_native():
    result = _parse("CREATE TABLE t(start_time TIME)")
    assert result.schema.table("t").column("start_time").type == CanonicalType.TIME


def test_parse_time_with_precision_arg_discarded():
    result = _parse("CREATE TABLE t(start_time TIME(9))")
    assert result.schema.table("t").column("start_time").type == CanonicalType.TIME


def test_parse_bare_timestamp_defaults_to_datetime_ntz_assumption():
    # Default documentado do parâmetro de sessão TIMESTAMP_TYPE_MAPPING é TIMESTAMP_NTZ — este
    # parser assume esse default explicitamente (ver docstring do módulo).
    result = _parse("CREATE TABLE t(created_at TIMESTAMP)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATETIME


def test_parse_timestamp_ntz_explicit():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP_NTZ)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATETIME


def test_parse_timestamp_ltz_maps_to_timestamp_tz():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP_LTZ)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.TIMESTAMP_TZ


def test_parse_timestamp_tz_explicit():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP_TZ NOT NULL)")
    col = result.schema.table("t").column("created_at")
    assert col.type == CanonicalType.TIMESTAMP_TZ
    assert col.nullable is False


def test_parse_ansi_timestamp_with_time_zone_synonym():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP WITH TIME ZONE)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.TIMESTAMP_TZ


def test_parse_ansi_timestamp_without_time_zone_synonym():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP WITHOUT TIME ZONE)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATETIME


def test_parse_ansi_timestamp_with_local_time_zone_synonym():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP WITH LOCAL TIME ZONE)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.TIMESTAMP_TZ


# --- Mapeamento de tipos: binário ----------------------------------------------------------------


def test_parse_binary_and_varbinary_map_to_binary():
    result = _parse("CREATE TABLE t(a BINARY(16), b VARBINARY(100))")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BINARY
    assert table.column("b").type == CanonicalType.BINARY


# --- Semiestruturado / geoespacial: sem equivalente canônico, sempre finding ------------------------


def test_parse_variant_reports_unsupported_type_finding():
    result = _parse("CREATE TABLE t(data VARIANT)")
    col = result.schema.table("t").column("data")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)
    assert any("VARIANT" in f.reason for f in result.findings)


def test_parse_object_reports_unsupported_type_finding():
    result = _parse("CREATE TABLE t(data OBJECT)")
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_parse_array_reports_unsupported_type_finding():
    result = _parse("CREATE TABLE t(data ARRAY)")
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_parse_geography_reports_unsupported_type_finding():
    result = _parse("CREATE TABLE t(location GEOGRAPHY)")
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_parse_geometry_reports_unsupported_type_finding():
    result = _parse("CREATE TABLE t(shape GEOMETRY)")
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


# --- Identificadores / fallback / robustez ----------------------------------------------------------


def test_parse_quoted_identifier():
    result = _parse('CREATE TABLE "Users"(id INT PRIMARY KEY)')
    assert result.schema.table("Users") is not None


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


# --- CREATE TABLE: IF NOT EXISTS / OR REPLACE --------------------------------------------------------


def test_parse_create_table_if_not_exists():
    result = _parse("CREATE TABLE IF NOT EXISTS t(id INT PRIMARY KEY)")
    assert result.schema.table("t") is not None


def test_parse_create_or_replace_table():
    result = _parse("CREATE OR REPLACE TABLE t(id INT PRIMARY KEY)")
    assert result.schema.table("t") is not None


# --- Primary key / foreign key / unique / check (parseados com fidelidade total — ver docstring) ----


def test_parse_table_level_primary_key():
    result = _parse("CREATE TABLE t(a INT, b INT, PRIMARY KEY(a, b))")
    table = result.schema.table("t")
    assert set(table.primary_key_columns) == {"a", "b"}


def test_parse_foreign_key_with_on_delete_cascade():
    result = _parse(
        "CREATE TABLE bookings(id INT PRIMARY KEY, site_id INT, "
        'FOREIGN KEY(site_id) REFERENCES "sites"(id) ON DELETE CASCADE)'
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.on_delete == "CASCADE"


def test_parse_foreign_key_with_on_delete_and_on_update():
    result = _parse(
        "CREATE TABLE bookings(id INT PRIMARY KEY, site_id INT, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE ON UPDATE SET NULL)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_delete == "CASCADE"
    assert fk.on_update == "SET NULL"


def test_parse_foreign_key_restrict_action_supported():
    # Diferente de Oracle (sem RESTRICT nenhum) e igual a Postgres, a gramática Snowflake aceita
    # RESTRICT verbatim (mesmo não sendo aplicado de verdade — ver docstring do módulo).
    result = _parse("CREATE TABLE t(a INT PRIMARY KEY, b INT, FOREIGN KEY(b) REFERENCES t(a) ON DELETE RESTRICT)")
    fk = result.schema.table("t").foreign_keys[0]
    assert fk.on_delete == "RESTRICT"


def test_parse_foreign_key_unrecognized_reports_finding():
    result = _parse("CREATE TABLE t(a INT, FOREIGN KEY(a) SOMETHING WEIRD)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


def test_parse_unique_constraint():
    result = _parse("CREATE TABLE t(a INT, b INT, UNIQUE(a, b))")
    assert result.schema.table("t").unique_constraints[0].columns == ["a", "b"]


def test_parse_check_constraint():
    result = _parse("CREATE TABLE t(price NUMBER, CHECK(price >= 0))")
    assert "price >= 0" in result.schema.table("t").check_constraints[0].expression


# --- CREATE INDEX: não existe na gramática Snowflake -------------------------------------------------


def test_parse_create_index_not_recognized_as_snowflake_syntax():
    # Snowflake não tem CREATE INDEX nenhum — diferente de Oracle/Postgres/SQL Server, onde essa
    # mesma sintaxe seria reconhecida e associada à tabela. Aqui, cai em UNRECOGNIZED_DDL genérico.
    result = _parse("CREATE TABLE t(id INT PRIMARY KEY, site_id INT); CREATE INDEX idx_t_site ON t(site_id)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    assert result.schema.table("t").indexes == []


# --- Views ------------------------------------------------------------------------------------------


def test_parse_view():
    result = _parse("CREATE VIEW active_users AS SELECT * FROM users WHERE active = 1")
    assert result.schema.views[0].name == "active_users"


def test_parse_create_or_replace_view():
    result = _parse("CREATE OR REPLACE VIEW active_users AS SELECT * FROM users WHERE active = 1")
    assert result.schema.views[0].name == "active_users"


def test_render_view_uses_create_or_replace():
    from dbbridge.core.ir import Schema, View

    schema = Schema(views=[View(name="v", query="SELECT 1")])
    result = _render(schema)
    assert "CREATE OR REPLACE VIEW v AS SELECT 1" in result.sql


# --- Procedural (procedure/function) — sempre REVIEW_REQUIRED; TRIGGER não é sintaxe válida ----------


def test_parse_create_procedure_marked_review_required():
    result = _parse("CREATE OR REPLACE PROCEDURE p() RETURNS INT AS 'BEGIN RETURN 1; END;'")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_create_function_marked_review_required():
    result = _parse("CREATE OR REPLACE FUNCTION f() RETURNS INT AS 'SELECT 1'")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_create_trigger_is_not_recognized_snowflake_syntax():
    # Snowflake não tem CREATE TRIGGER nenhum (o equivalente real é Streams+Tasks) — diferente de
    # Oracle/SQL Server, onde TRIGGER é reconhecido como procedural-mas-válido (UNSUPPORTED_
    # EXPRESSION). Aqui cai no UNRECOGNIZED_DDL genérico, porque genuinamente não é sintaxe válida.
    result = _parse("CREATE TRIGGER trg_bi BEFORE INSERT ON t FOR EACH ROW BEGIN NULL; END;")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


def test_parse_unrecognized_statement_reports_finding():
    result = _parse("ALTER WAREHOUSE compute_wh SUSPEND;")
    assert not result.ok


def test_render_trigger_marked_review_required_with_distinctive_message():
    from dbbridge.core.ir import Schema, Trigger

    schema = Schema(triggers=[Trigger(name="trg", table="t", timing="AFTER", event="INSERT", body="...")])
    result = _render(schema)
    assert not result.ok
    assert result.findings[0].target == "trg"
    assert "Streams" in result.findings[0].reason or "Tasks" in result.findings[0].reason


# --- Renderização de tipos ---------------------------------------------------------------------------


def test_render_autoincrement_column_smallint():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("id", CanonicalType.SMALLINT, primary_key=True, auto_increment=True, nullable=False)],
            )
        ]
    )
    result = _render(schema)
    assert "NUMBER(5) AUTOINCREMENT PRIMARY KEY" in result.sql


def test_render_autoincrement_column_integer():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("id", CanonicalType.INTEGER, primary_key=True, auto_increment=True, nullable=False)],
            )
        ]
    )
    result = _render(schema)
    assert "NUMBER(10) AUTOINCREMENT PRIMARY KEY" in result.sql


def test_render_autoincrement_column_bigint_uses_number_38():
    from dbbridge.core.ir import Column, Schema, Table

    # Diferente de Oracle (NUMBER(19) pro BIGINT), Snowflake usa NUMBER(38) — o default real e
    # documentado da própria Snowflake pra esse mesmo dado, não uma convenção emprestada de Oracle.
    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("id", CanonicalType.BIGINT, primary_key=True, auto_increment=True, nullable=False)],
            )
        ]
    )
    result = _render(schema)
    assert "NUMBER(38) AUTOINCREMENT PRIMARY KEY" in result.sql
    assert "NUMBER(19)" not in result.sql


def test_render_varchar_with_length():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=100)])])
    result = _render(schema)
    assert "name VARCHAR(100)" in result.sql


def test_render_varchar_without_length_as_bare_varchar():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR)])])
    result = _render(schema)
    assert "name VARCHAR" in result.sql
    assert "VARCHAR(" not in result.sql


def test_render_text_as_bare_varchar():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("bio", CanonicalType.TEXT)])])
    result = _render(schema)
    assert "bio VARCHAR" in result.sql
    assert "VARCHAR(" not in result.sql


def test_render_numeric_precision_scale():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("price", CanonicalType.NUMERIC, precision=10, scale=2)])])
    result = _render(schema)
    assert "NUMBER(10,2)" in result.sql


def test_render_bare_numeric_without_precision_stays_bare_number():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("x", CanonicalType.NUMERIC)])])
    result = _render(schema)
    assert "x NUMBER" in result.sql
    assert "NUMBER(" not in result.sql


def test_render_boolean_native():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("active", CanonicalType.BOOLEAN)])])
    result = _render(schema)
    assert "active BOOLEAN" in result.sql


def test_render_date_and_time():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[Table(name="t", columns=[Column("d", CanonicalType.DATE), Column("tm", CanonicalType.TIME)])]
    )
    result = _render(schema)
    assert "d DATE" in result.sql
    assert "tm TIME" in result.sql


def test_render_datetime_as_timestamp_ntz():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("created_at", CanonicalType.DATETIME)])])
    result = _render(schema)
    assert "created_at TIMESTAMP_NTZ" in result.sql


def test_render_timestamp_tz_as_timestamp_tz():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("created_at", CanonicalType.TIMESTAMP_TZ)])])
    result = _render(schema)
    assert "created_at TIMESTAMP_TZ" in result.sql


def test_render_json_as_variant():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("data", CanonicalType.JSON)])])
    result = _render(schema)
    assert "data VARIANT" in result.sql


def test_render_uuid_as_varchar_36():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.UUID)])])
    result = _render(schema)
    assert "VARCHAR(36)" in result.sql


def test_render_binary_as_varbinary():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("payload", CanonicalType.BINARY)])])
    result = _render(schema)
    assert "payload VARBINARY" in result.sql


def test_render_enum_column_as_varchar_sized_from_values_with_check():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[Table(name="t", columns=[Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"])])]
    )
    result = _render(schema)
    assert "VARCHAR(7)" in result.sql  # "fechado" tem 7 caracteres, o maior valor presente
    assert "CHECK(status IN ('novo','fechado'))" in result.sql


# --- Renderização de tabela: IF NOT EXISTS, nunca OR REPLACE (risco de perda de dado) ----------------


def test_render_table_uses_if_not_exists():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.INTEGER, primary_key=True)])])
    result = _render(schema)
    assert "CREATE TABLE IF NOT EXISTS t" in result.sql


def test_render_table_never_uses_or_replace():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.INTEGER, primary_key=True)])])
    result = _render(schema)
    assert "CREATE OR REPLACE TABLE" not in result.sql


# --- Foreign key rendering: as 5 ações passam direto, sem tradução -----------------------------------


def test_render_foreign_key_all_actions_passthrough_unchanged():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_delete="RESTRICT", on_update="CASCADE")],
            )
        ]
    )
    result = _render(schema)
    assert "ON DELETE RESTRICT" in result.sql
    assert "ON UPDATE CASCADE" in result.sql


# --- PK/FK/UNIQUE/CHECK: parseados/renderizados com fidelidade total, SEM finding de não-aplicação ---


def test_render_unique_check_index_and_pk_fk_produce_no_enforcement_findings():
    # O ponto central do módulo: PK/FK/UNIQUE não são aplicados de verdade pela Snowflake, mas essa
    # NÃO é uma ambiguidade de tradução (a sintaxe é válida e traduzida corretamente) — por isso
    # NENHUM finding por coluna/tabela é emitido só por causa disso. CHECK, ao contrário de PK/FK/
    # UNIQUE, é de fato aplicado — mas do ponto de vista deste módulo, ambos são tratados como DDL
    # válido e traduzido com fidelidade (a distinção de enforcement vive no capabilities registry).
    from dbbridge.core.ir import CheckConstraint, Column, ForeignKey, Schema, Table, UniqueConstraint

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
            )
        ]
    )
    result = _render(schema)
    assert "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE" in result.sql
    assert "UNIQUE(site_id)" in result.sql
    assert "CHECK(site_id > 0)" in result.sql
    assert result.ok  # nenhum finding — DDL traduzido com fidelidade total, ver docstring do módulo


# --- Índices: Snowflake não tem CREATE INDEX — omitido do render, com finding explicando por quê -----


def test_render_index_omitted_with_finding_no_create_index_emitted():
    from dbbridge.core.ir import Column, Index, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[Column("id", CanonicalType.INTEGER, primary_key=True), Column("site_id", CanonicalType.INTEGER)],
                indexes=[Index("idx_bookings_site", ["site_id"])],
            )
        ]
    )
    result = _render(schema)
    assert "CREATE INDEX" not in result.sql.upper()
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("idx_bookings_site" in f.reason for f in result.findings)


# --- Round-trip ---------------------------------------------------------------------------------------


def test_roundtrip_snowflake_to_snowflake_preserves_structure():
    original = "CREATE TABLE t(id INT AUTOINCREMENT(1,1) PRIMARY KEY, price NUMBER(9,3) NOT NULL, name VARCHAR(80))"
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    t1, t2 = parsed.schema.table("t"), reparsed.schema.table("t")
    assert t1.column("id").auto_increment == t2.column("id").auto_increment
    assert t1.column("id").type == t2.column("id").type
    assert t1.column("price").precision == t2.column("price").precision
    assert t1.column("price").scale == t2.column("price").scale
    assert t1.column("name").length == t2.column("name").length
    assert t1.column("name").type == t2.column("name").type


def test_roundtrip_number_bucketing_stable_across_render_reparse():
    original = "CREATE TABLE t(a NUMBER(5), b NUMBER(38), c NUMBER(10,2))"
    parsed = _parse(original)
    reparsed = _parse(_render(parsed.schema).sql)
    table1, table2 = parsed.schema.table("t"), reparsed.schema.table("t")
    assert table1.column("a").type == table2.column("a").type == CanonicalType.SMALLINT
    assert table1.column("b").type == table2.column("b").type == CanonicalType.BIGINT
    assert table1.column("c").type == table2.column("c").type == CanonicalType.NUMERIC
    assert table1.column("c").precision == table2.column("c").precision == 10
    assert table1.column("c").scale == table2.column("c").scale == 2


def test_roundtrip_text_stable_through_bare_varchar():
    original = "CREATE TABLE t(bio TEXT)"
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    assert parsed.schema.table("t").column("bio").type == CanonicalType.TEXT
    assert reparsed.schema.table("t").column("bio").type == CanonicalType.TEXT
    assert "VARCHAR" in rendered.sql
    assert "VARCHAR(" not in rendered.sql


def test_roundtrip_varchar_with_length_stable():
    original = "CREATE TABLE t(name VARCHAR(42))"
    parsed = _parse(original)
    reparsed = _parse(_render(parsed.schema).sql)
    assert parsed.schema.table("t").column("name").length == reparsed.schema.table("t").column("name").length == 42
    assert parsed.schema.table("t").column("name").type == reparsed.schema.table("t").column("name").type == CanonicalType.VARCHAR


def test_alter_table_add_column_appends_to_existing_table():
    """Extensao real de catalogo: ALTER TABLE ADD COLUMN (a evolucao de schema mais comum em
    qualquer app real) -- reaproveita o mesmo _parse_column ja usado dentro de CREATE TABLE."""
    result = _parse('CREATE TABLE t(id INTEGER PRIMARY KEY); ALTER TABLE t ADD COLUMN nickname VARCHAR(50);')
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
