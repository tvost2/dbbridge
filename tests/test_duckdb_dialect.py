"""Testes do dialeto DuckDB — parser e renderer."""

# Import direto do módulo (não via dbbridge.dialects, que ainda não registra duckdb lá — fora de
# escopo desta tarefa, ver capabilities.py) - garante que `register_parser("duckdb", ...)`/
# `register_renderer("duckdb", ...)` rodem antes dos testes.
import dbbridge.dialects.duckdb  # noqa: F401
from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("duckdb").parse(sql)


def _render(schema):
    return get_renderer("duckdb").render_schema(schema)


# --- Mapeamento de tipos: inteiros -------------------------------------------------------------


def test_parse_tinyint_widens_to_smallint():
    result = _parse("CREATE TABLE t(x TINYINT)")
    assert result.schema.table("t").column("x").type == CanonicalType.SMALLINT
    assert result.ok  # alargamento seguro, não é uma perda que mereça finding


def test_parse_int1_alias_for_tinyint():
    result = _parse("CREATE TABLE t(x INT1)")
    assert result.schema.table("t").column("x").type == CanonicalType.SMALLINT


def test_parse_smallint_aliases():
    result = _parse("CREATE TABLE t(a SMALLINT, b INT2, c SHORT)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.SMALLINT
    assert table.column("b").type == CanonicalType.SMALLINT
    assert table.column("c").type == CanonicalType.SMALLINT


def test_parse_integer_aliases():
    result = _parse("CREATE TABLE t(a INTEGER, b INT, c INT4, d SIGNED)")
    table = result.schema.table("t")
    for col_name in ("a", "b", "c", "d"):
        assert table.column(col_name).type == CanonicalType.INTEGER


def test_parse_bigint_aliases():
    result = _parse("CREATE TABLE t(a BIGINT, b INT8, c LONG)")
    table = result.schema.table("t")
    for col_name in ("a", "b", "c"):
        assert table.column(col_name).type == CanonicalType.BIGINT


# --- HUGEINT: inteiro de 128 bits, sem equivalente canônico -------------------------------------


def test_parse_hugeint_has_no_canonical_equivalent():
    result = _parse("CREATE TABLE t(x HUGEINT)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    finding = result.findings[0]
    assert finding.kind.value == "unsupported_type"
    assert "128 bits" in finding.reason


def test_parse_int128_alias_for_hugeint_also_unsupported():
    result = _parse("CREATE TABLE t(x INT128)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_hugeint_never_silently_collapses_into_bigint():
    # Princípio central do projeto: nunca inventar tradução. Colapsar HUGEINT em BIGINT perderia
    # precisão silenciosamente pra qualquer valor fora do intervalo de 64 bits.
    result = _parse("CREATE TABLE t(x HUGEINT)")
    assert result.schema.table("t").column("x").type != CanonicalType.BIGINT


# --- Família de inteiros SEM SINAL: sem equivalente canônico nenhum ------------------------------


def test_parse_ubigint_has_no_canonical_equivalent():
    result = _parse("CREATE TABLE t(x UBIGINT)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert "SEM SINAL" in result.findings[0].reason


def test_parse_uinteger_has_no_canonical_equivalent():
    result = _parse("CREATE TABLE t(x UINTEGER)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_utinyint_also_unsupported_even_though_range_would_fit_smallint():
    # Decisão deliberada: consistência em vez de esperteza caso a caso — mesmo UTINYINT (cujo
    # intervalo 0-255 tecnicamente caberia em SMALLINT) nunca é mapeado pro bucket com sinal.
    result = _parse("CREATE TABLE t(x UTINYINT)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


# --- Mapeamento de tipos: ponto flutuante e decimal ----------------------------------------------


def test_parse_real_and_float4_map_to_float():
    result = _parse("CREATE TABLE t(a REAL, b FLOAT4)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT


def test_parse_double_and_float8_map_to_float():
    result = _parse("CREATE TABLE t(a DOUBLE, b FLOAT8)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT


def test_parse_decimal_with_precision_and_scale():
    result = _parse("CREATE TABLE t(price DECIMAL(10,2) NOT NULL)")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 10
    assert col.scale == 2
    assert col.nullable is False


def test_parse_numeric_alias_for_decimal():
    result = _parse("CREATE TABLE t(price NUMERIC(9,3))")
    col = result.schema.table("t").column("price")
    assert col.precision == 9
    assert col.scale == 3


def test_parse_bare_decimal_without_precision_leaves_precision_none():
    # (18,3) é o default aplicado pelo ENGINE do DuckDB pra DECIMAL bare — mas como isso não está
    # escrito na DDL, a IR não inventa esse valor (mesma convenção de dialects/postgres.py).
    result = _parse("CREATE TABLE t(x DECIMAL)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision is None
    assert col.scale is None


# --- Booleano -------------------------------------------------------------------------------------


def test_parse_boolean_aliases():
    result = _parse("CREATE TABLE t(a BOOLEAN, b BOOL, c LOGICAL)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BOOLEAN
    assert table.column("b").type == CanonicalType.BOOLEAN
    assert table.column("c").type == CanonicalType.BOOLEAN


# --- Strings: VARCHAR (bounded, cosmético) vs TEXT (unbounded) -----------------------------------


def test_parse_varchar_with_length():
    result = _parse("CREATE TABLE t(name VARCHAR(100))")
    col = result.schema.table("t").column("name")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 100


def test_parse_char_and_bpchar_alias_to_varchar():
    result = _parse("CREATE TABLE t(a CHAR(1), b BPCHAR(10))")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.VARCHAR
    assert table.column("b").type == CanonicalType.VARCHAR


def test_parse_text_and_string_map_to_text_not_varchar():
    # TEXT/STRING são sinônimos EXATOS de VARCHAR no engine, mas mapeados pro bucket TEXT da IR de
    # propósito (fidelidade de round-trip — ver docstring do módulo).
    result = _parse("CREATE TABLE t(a TEXT, b STRING)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.TEXT
    assert table.column("b").type == CanonicalType.TEXT


def test_render_varchar_length_is_cosmetic_but_preserved_for_roundtrip():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=100)])])
    result = _render(schema)
    assert "VARCHAR(100)" in result.sql


# --- Data/hora -------------------------------------------------------------------------------------


def test_parse_date():
    result = _parse("CREATE TABLE t(d DATE)")
    assert result.schema.table("t").column("d").type == CanonicalType.DATE


def test_parse_time():
    result = _parse("CREATE TABLE t(t TIME)")
    assert result.schema.table("t").column("t").type == CanonicalType.TIME


def test_parse_timestamp_as_datetime():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATETIME


def test_parse_timestamptz_alias():
    result = _parse("CREATE TABLE t(created_at TIMESTAMPTZ)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.TIMESTAMP_TZ


def test_parse_timestamp_with_time_zone_multi_word():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP WITH TIME ZONE NOT NULL)")
    col = result.schema.table("t").column("created_at")
    assert col.type == CanonicalType.TIMESTAMP_TZ
    assert col.nullable is False


# --- JSON, UUID, binário ----------------------------------------------------------------------------


def test_parse_json():
    result = _parse("CREATE TABLE t(data JSON)")
    assert result.schema.table("t").column("data").type == CanonicalType.JSON


def test_parse_uuid_native_clean_mapping():
    # DuckDB tem UUID nativo de 128 bits — mapeamento direto e sem perda, diferente de Oracle/SQL
    # Server (sem UUID nativo, precisam emular com VARCHAR2(36)/UNIQUEIDENTIFIER).
    result = _parse("CREATE TABLE t(id UUID PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.type == CanonicalType.UUID
    assert col.primary_key


def test_render_uuid_native_roundtrip():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.UUID)])])
    result = _render(schema)
    assert "id UUID" in result.sql


def test_parse_blob_bytea_binary_varbinary_all_map_to_binary():
    result = _parse("CREATE TABLE t(a BLOB, b BYTEA, c BINARY, d VARBINARY)")
    table = result.schema.table("t")
    for col_name in ("a", "b", "c", "d"):
        assert table.column(col_name).type == CanonicalType.BINARY


def test_render_binary_as_blob():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("payload", CanonicalType.BINARY)])])
    result = _render(schema)
    assert "payload BLOB" in result.sql


# --- Tipos aninhados/compostos nativos (LIST/ARRAY/STRUCT/MAP/UNION) — sem equivalente canônico ---


def test_parse_list_array_shorthand_reports_unsupported_type():
    result = _parse("CREATE TABLE t(tags INTEGER[])")
    col = result.schema.table("t").column("tags")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_parse_fixed_size_array_shorthand_reports_unsupported_type():
    result = _parse("CREATE TABLE t(coords DOUBLE[3])")
    col = result.schema.table("t").column("coords")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_struct_type_reports_unsupported_type():
    result = _parse("CREATE TABLE t(info STRUCT(a INTEGER, b VARCHAR))")
    col = result.schema.table("t").column("info")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any("STRUCT" in f.reason for f in result.findings)


def test_parse_map_type_reports_unsupported_type():
    result = _parse("CREATE TABLE t(props MAP(VARCHAR, INTEGER))")
    col = result.schema.table("t").column("props")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any("MAP" in f.reason for f in result.findings)


def test_parse_union_type_reports_unsupported_type():
    result = _parse("CREATE TABLE t(v UNION(num INTEGER, txt VARCHAR))")
    col = result.schema.table("t").column("v")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_struct_type_preserves_trailing_not_null_constraint():
    # Depois de reconhecer o tipo aninhado (com escaneamento de parênteses balanceados), o resto da
    # definição (NOT NULL) continua sendo interpretado normalmente.
    result = _parse("CREATE TABLE t(info STRUCT(a INTEGER) NOT NULL)")
    col = result.schema.table("t").column("info")
    assert col.nullable is False


# --- ENUM via CREATE TYPE ... AS ENUM (sintaxe quase idêntica à do Postgres) ---------------------


def test_parse_create_type_as_enum_registers_enum_in_schema():
    result = _parse("CREATE TYPE mood AS ENUM ('sad', 'ok', 'happy')")
    assert result.schema.enums[0].name == "mood"
    assert result.schema.enums[0].values == ["sad", "ok", "happy"]


def test_parse_column_referencing_declared_enum_type():
    result = _parse(
        "CREATE TYPE mood AS ENUM ('sad', 'ok', 'happy'); CREATE TABLE person(current_mood mood)"
    )
    col = result.schema.table("person").column("current_mood")
    assert col.type == CanonicalType.ENUM
    assert col.enum_values == ["sad", "ok", "happy"]
    assert result.ok  # totalmente resolvido, sem finding nenhum


def test_parse_column_referencing_undeclared_type_name_falls_back_generic():
    # Sem CREATE TYPE nenhum antes — "mood" é só um identificador desconhecido qualquer, mesmo
    # tratamento de qualquer outro tipo não mapeado (não é uma adivinhação especial de enum).
    result = _parse("CREATE TABLE person(current_mood mood)")
    col = result.schema.table("person").column("current_mood")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert "não mapeado" in result.findings[0].reason


def test_parse_create_type_as_enum_with_dynamic_select_is_unresolved():
    result = _parse("CREATE TYPE region AS ENUM (SELECT region FROM sales_data)")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert result.schema.enums == []  # nunca registrado — não dá pra resolver estaticamente


def test_parse_enum_values_with_escaped_quote():
    result = _parse("CREATE TYPE lbl AS ENUM ('don''t know', 'ok')")
    assert result.schema.enums[0].values == ["don't know", "ok"]


def test_render_enum_column_uses_native_create_type_not_check_constraint():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[Table(name="t", columns=[Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"])])]
    )
    result = _render(schema)
    assert "CREATE TYPE t_status_enum AS ENUM ('novo','fechado')" in result.sql
    assert "status t_status_enum" in result.sql
    assert "CHECK" not in result.sql  # diferente de postgres/oracle/sqlserver — suporte nativo real


def test_render_enum_create_type_statement_comes_before_create_table():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[Table(name="t", columns=[Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"])])]
    )
    result = _render(schema)
    assert result.sql.index("CREATE TYPE t_status_enum") < result.sql.index("CREATE TABLE IF NOT EXISTS t")


def test_render_enum_columns_never_deduped_across_tables():
    # Cada coluna ganha seu próprio tipo sintetizado — nunca assume que dois enums com os mesmos
    # valores são semanticamente o mesmo tipo.
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(name="a", columns=[Column("status", CanonicalType.ENUM, enum_values=["x", "y"])]),
            Table(name="b", columns=[Column("status", CanonicalType.ENUM, enum_values=["x", "y"])]),
        ]
    )
    result = _render(schema)
    assert "CREATE TYPE a_status_enum AS ENUM ('x','y')" in result.sql
    assert "CREATE TYPE b_status_enum AS ENUM ('x','y')" in result.sql


def test_roundtrip_enum_column_preserves_values():
    original = "CREATE TYPE mood AS ENUM ('sad', 'ok', 'happy'); CREATE TABLE person(current_mood mood)"
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    col1 = parsed.schema.table("person").column("current_mood")
    col2 = reparsed.schema.table("person").column("current_mood")
    assert col1.type == col2.type == CanonicalType.ENUM
    assert col1.enum_values == col2.enum_values


# --- Auto-incremento: SEM palavra-chave — CREATE SEQUENCE + DEFAULT nextval() é o único mecanismo ---


def test_parse_default_nextval_marks_autoincrement():
    result = _parse(
        "CREATE SEQUENCE id_sequence START 1; "
        "CREATE TABLE t(id INTEGER PRIMARY KEY DEFAULT nextval('id_sequence'), s VARCHAR)"
    )
    col = result.schema.table("t").column("id")
    assert col.auto_increment is True
    assert col.default is None  # não vira "DEFAULT nextval(...)" literal, mesma convenção da IDENTITY


def test_parse_column_without_nextval_default_is_not_autoincrement():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY DEFAULT 0)")
    col = result.schema.table("t").column("id")
    assert col.auto_increment is False
    assert col.default == "0"


def test_parse_create_sequence_with_start_and_increment():
    result = _parse("CREATE SEQUENCE serial START WITH 1 INCREMENT BY 2")
    seq = result.schema.sequences[0]
    assert seq.name == "serial"
    assert seq.start == 1
    assert seq.increment == 2


def test_parse_create_sequence_bare_has_no_start_or_increment():
    result = _parse("CREATE SEQUENCE serial")
    seq = result.schema.sequences[0]
    assert seq.name == "serial"
    assert seq.start is None
    assert seq.increment is None


def test_render_autoincrement_column_emits_create_sequence_before_table():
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
    assert "CREATE SEQUENCE t_id_seq" in result.sql
    assert "DEFAULT nextval('t_id_seq')" in result.sql
    assert result.sql.index("CREATE SEQUENCE t_id_seq") < result.sql.index("CREATE TABLE IF NOT EXISTS t")
    assert "SERIAL" not in result.sql.upper()
    assert "IDENTITY" not in result.sql.upper()


def test_render_explicit_schema_sequence_independent_of_columns():
    from dbbridge.core.ir import Schema, Sequence

    schema = Schema(sequences=[Sequence(name="my_seq", start=5, increment=1)])
    result = _render(schema)
    assert "CREATE SEQUENCE my_seq START WITH 5 INCREMENT BY 1" in result.sql


def test_roundtrip_autoincrement_column_preserves_flag():
    original = "CREATE TABLE t(id INTEGER PRIMARY KEY DEFAULT nextval('t_id_seq'), name VARCHAR(50))"
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    t1, t2 = parsed.schema.table("t"), reparsed.schema.table("t")
    assert t1.column("id").auto_increment == t2.column("id").auto_increment is True


# --- Constraint enforcement: PRIMARY KEY / UNIQUE / FOREIGN KEY são TODOS aplicados pelo DuckDB ---
# (correção de uma caracterização antiga e ultrapassada — ver docstring do módulo). A limitação
# real e ainda válida de FK é a AUSÊNCIA TOTAL de cláusula ON DELETE/ON UPDATE na gramática.


def test_parse_bare_foreign_key_is_fully_supported_no_finding():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        'FOREIGN KEY(site_id) REFERENCES "sites"(id))'
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.on_delete is None
    assert fk.on_update is None
    assert result.ok  # FK simples é 100% suportada e aplicada — nenhum finding necessário


def test_parse_foreign_key_with_on_delete_clause_in_source_is_unrecognized():
    # DuckDB não tem NENHUMA cláusula ON DELETE na gramática de FK — um "ON DELETE CASCADE" no texto
    # de origem não seria DDL DuckDB válida de verdade, então o parser recusa reconhecer em vez de
    # silenciosamente descartar a cláusula.
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE)"
    )
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    assert result.schema.table("bookings").foreign_keys == []


def test_render_basic_foreign_key_no_finding():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"])],
            )
        ]
    )
    result = _render(schema)
    assert "FOREIGN KEY(site_id) REFERENCES sites(id)" in result.sql
    assert result.ok


def test_render_foreign_key_on_delete_action_unsupported_emits_finding_and_omits_clause():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_delete="CASCADE")],
            )
        ]
    )
    result = _render(schema)
    assert "ON DELETE" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("ON DELETE" in f.reason for f in result.findings)


def test_render_foreign_key_on_update_action_unsupported_emits_finding_and_omits_clause():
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
    assert "ON UPDATE" not in result.sql
    assert not result.ok
    assert any("ON UPDATE" in f.reason for f in result.findings)


def test_parse_table_level_primary_key_enforced():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, PRIMARY KEY(a, b))")
    table = result.schema.table("t")
    assert set(table.primary_key_columns) == {"a", "b"}


def test_parse_unique_constraint_enforced():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, UNIQUE(a, b))")
    assert result.schema.table("t").unique_constraints[0].columns == ["a", "b"]


def test_parse_check_constraint():
    result = _parse("CREATE TABLE t(price NUMERIC, CHECK(price >= 0))")
    assert "price >= 0" in result.schema.table("t").check_constraints[0].expression


def test_render_unique_and_check_constraints():
    from dbbridge.core.ir import CheckConstraint, Column, Schema, Table, UniqueConstraint

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[Column("id", CanonicalType.INTEGER, primary_key=True), Column("site_id", CanonicalType.INTEGER)],
                unique_constraints=[UniqueConstraint(None, ["site_id"])],
                check_constraints=[CheckConstraint(None, "site_id > 0")],
            )
        ]
    )
    result = _render(schema)
    assert "UNIQUE(site_id)" in result.sql
    assert "CHECK(site_id > 0)" in result.sql


# --- Índices: CREATE INDEX pra aceleração de query, mesmo sem enforcement tipo RDBMS tradicional ---


def test_parse_create_index():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY, site_id INTEGER); CREATE INDEX idx_t_site ON t(site_id)")
    assert result.schema.table("t").indexes[0].name == "idx_t_site"


def test_parse_unique_index():
    result = _parse(
        "CREATE TABLE t(id INTEGER PRIMARY KEY, email VARCHAR(255)); "
        "CREATE UNIQUE INDEX idx_t_email ON t(email)"
    )
    assert result.schema.table("t").indexes[0].unique is True


def test_parse_create_index_if_not_exists():
    result = _parse(
        "CREATE TABLE t(id INTEGER PRIMARY KEY, site_id INTEGER); "
        "CREATE INDEX IF NOT EXISTS idx_t_site ON t(site_id)"
    )
    assert result.schema.table("t").indexes[0].name == "idx_t_site"


def test_parse_index_on_unknown_table_reports_finding():
    result = _parse("CREATE INDEX idx_ghost ON ghost_table(x)")
    assert not result.ok


def test_render_index_uses_if_not_exists():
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
    assert "CREATE INDEX IF NOT EXISTS idx_bookings_site ON bookings(site_id)" in result.sql


# --- CREATE TABLE: IF NOT EXISTS e OR REPLACE (ambos suportados pelo DuckDB) ---------------------


def test_parse_create_table_if_not_exists():
    result = _parse("CREATE TABLE IF NOT EXISTS t(id INTEGER PRIMARY KEY)")
    assert result.schema.table("t") is not None


def test_parse_create_or_replace_table():
    result = _parse("CREATE OR REPLACE TABLE t(id INTEGER PRIMARY KEY)")
    assert result.schema.table("t") is not None


def test_parse_quoted_identifier():
    result = _parse('CREATE TABLE "users"(id INTEGER PRIMARY KEY)')
    assert result.schema.table("users") is not None


def test_render_create_table_uses_if_not_exists():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.INTEGER, primary_key=True)])])
    result = _render(schema)
    assert "CREATE TABLE IF NOT EXISTS t" in result.sql


# --- Views: CREATE OR REPLACE VIEW é suportado, IF NOT EXISTS não -------------------------------


def test_parse_view():
    result = _parse("CREATE VIEW active_users AS SELECT * FROM users WHERE active = true")
    assert result.schema.views[0].name == "active_users"


def test_parse_create_or_replace_view():
    result = _parse("CREATE OR REPLACE VIEW active_users AS SELECT * FROM users WHERE active = true")
    assert result.schema.views[0].name == "active_users"


def test_render_view_always_uses_create_or_replace():
    from dbbridge.core.ir import Schema, View

    schema = Schema(views=[View(name="v", query="SELECT 1")])
    result = _render(schema)
    assert "CREATE OR REPLACE VIEW v AS SELECT 1" in result.sql


# --- Sem TRIGGER na gramática; CREATE MACRO é o análogo procedural mais próximo -------------------


def test_render_trigger_always_marked_review_required():
    from dbbridge.core.ir import Schema, Trigger

    schema = Schema(triggers=[Trigger(name="trg", table="t", timing="AFTER", event="INSERT", body="...")])
    result = _render(schema)
    assert not result.ok
    assert result.findings[0].target == "trg"
    assert "TRIGGER" in result.findings[0].reason.upper()


def test_parse_create_macro_marked_review_required():
    result = _parse("CREATE MACRO add(a, b) AS a + b")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_create_or_replace_macro_marked_review_required():
    result = _parse("CREATE OR REPLACE MACRO add(a, b) AS a + b")
    assert not result.ok


def test_parse_unrecognized_statement_reports_finding():
    result = _parse("PRAGMA database_list;")
    assert not result.ok


# --- Tipos não reconhecidos / definições malformadas ---------------------------------------------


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


# --- Round-trip completo -------------------------------------------------------------------------


def test_roundtrip_duckdb_to_duckdb_preserves_structure():
    original = (
        "CREATE TABLE t(id INTEGER PRIMARY KEY, price DECIMAL(9,3) NOT NULL, name VARCHAR(80), "
        "site_id INTEGER, FOREIGN KEY(site_id) REFERENCES sites(id), UNIQUE(name), CHECK(price >= 0))"
    )
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    t1, t2 = parsed.schema.table("t"), reparsed.schema.table("t")
    assert t1.column("id").type == t2.column("id").type
    assert t1.column("price").precision == t2.column("price").precision
    assert t1.column("price").scale == t2.column("price").scale
    assert t1.column("name").length == t2.column("name").length
    assert t1.foreign_keys[0].ref_table == t2.foreign_keys[0].ref_table
    assert t1.unique_constraints[0].columns == t2.unique_constraints[0].columns
    assert t1.check_constraints[0].expression == t2.check_constraints[0].expression


def test_alter_table_add_column_appends_to_existing_table():
    """Extensao real de catalogo: ALTER TABLE ADD COLUMN (a evolucao de schema mais comum em
    qualquer app real) -- reaproveita o mesmo _parse_column ja usado dentro de CREATE TABLE."""
    result = _parse('CREATE TABLE t(id INTEGER PRIMARY KEY); ALTER TABLE t ADD COLUMN nickname VARCHAR;')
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
