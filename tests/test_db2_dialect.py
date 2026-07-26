"""Testes do dialeto IBM Db2 (LUW) — parser e renderer."""

# Import direto do modulo (nao via dbbridge.dialects, que so importa sqlite/postgres/mysql/oracle/
# sqlserver ate a integracao final registrar db2 la tambem — fora de escopo desta tarefa, ver
# capabilities.py) - garante que `register_parser("db2", ...)`/`register_renderer("db2", ...)`
# rodem antes dos testes.
import dbbridge.dialects.db2  # noqa: F401
from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("db2").parse(sql)


def _render(schema):
    return get_renderer("db2").render_schema(schema)


# --- Mapeamento de tipos (parse) ---------------------------------------------------------------


def test_parse_int_and_integer_synonyms():
    result = _parse("CREATE TABLE t(a INT, b INTEGER)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.INTEGER
    assert table.column("b").type == CanonicalType.INTEGER


def test_parse_smallint():
    result = _parse("CREATE TABLE t(x SMALLINT)")
    assert result.schema.table("t").column("x").type == CanonicalType.SMALLINT


def test_parse_bigint():
    result = _parse("CREATE TABLE t(x BIGINT)")
    assert result.schema.table("t").column("x").type == CanonicalType.BIGINT


def test_parse_decimal_with_precision_and_scale():
    result = _parse("CREATE TABLE t(price DECIMAL(9,3))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 9
    assert col.scale == 3


def test_parse_dec_synonym_for_decimal():
    result = _parse("CREATE TABLE t(price DEC(10,2))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 10
    assert col.scale == 2


def test_parse_numeric_with_precision_and_scale():
    result = _parse("CREATE TABLE t(price NUMERIC(8,4))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 8
    assert col.scale == 4


def test_parse_bare_decimal_no_precision_as_numeric():
    result = _parse("CREATE TABLE t(x DECIMAL)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision is None
    assert col.scale is None


def test_parse_real_float_double_double_precision_all_map_to_float():
    result = _parse("CREATE TABLE t(a REAL, b FLOAT, c DOUBLE, d DOUBLE PRECISION)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT
    assert table.column("c").type == CanonicalType.FLOAT
    assert table.column("d").type == CanonicalType.FLOAT


def test_parse_float_with_precision_arg_discarded():
    # FLOAT(n) aceita um argumento de precisao (1-24 single / 25-53 double) - descartado de proposito
    # porque CanonicalType.FLOAT e um unico bucket sem campo de precisao.
    result = _parse("CREATE TABLE t(x FLOAT(53))")
    assert result.schema.table("t").column("x").type == CanonicalType.FLOAT


def test_parse_char_and_varchar_map_to_varchar():
    result = _parse("CREATE TABLE t(a CHAR(1), b VARCHAR(100))")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.VARCHAR
    assert table.column("b").type == CanonicalType.VARCHAR
    assert table.column("b").length == 100


def test_parse_clob_as_text():
    result = _parse("CREATE TABLE t(bio CLOB)")
    assert result.schema.table("t").column("bio").type == CanonicalType.TEXT


def test_parse_date():
    result = _parse("CREATE TABLE t(d DATE)")
    assert result.schema.table("t").column("d").type == CanonicalType.DATE


def test_parse_time_native():
    # Db2 TEM tipo TIME nativo (diferente do Oracle, que nao tem nenhum) - ver docstring do modulo.
    result = _parse("CREATE TABLE t(tm TIME)")
    assert result.schema.table("t").column("tm").type == CanonicalType.TIME


def test_parse_timestamp_as_datetime():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATETIME


def test_parse_blob_as_binary():
    result = _parse("CREATE TABLE t(payload BLOB)")
    assert result.schema.table("t").column("payload").type == CanonicalType.BINARY


def test_parse_boolean():
    # Nativo so a partir do Db2 11.1.1.1 (ver docstring do modulo) - este dialeto assume 11.1+.
    result = _parse("CREATE TABLE t(active BOOLEAN)")
    assert result.schema.table("t").column("active").type == CanonicalType.BOOLEAN


def test_parse_quoted_identifier():
    result = _parse('CREATE TABLE "Users"(id INTEGER PRIMARY KEY)')
    assert result.schema.table("Users") is not None


def test_parse_unrecognized_type_falls_back_to_text_with_finding():
    result = _parse("CREATE TABLE t(x FOOBARTYPE)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_graphic_type_out_of_scope_falls_back_to_text_with_finding():
    # GRAPHIC/VARGRAPHIC (DBCS largura dupla) fora de escopo - sem equivalente na IR (ver docstring
    # do modulo) - cai no fallback generico, nunca uma adivinhacao silenciosa.
    result = _parse("CREATE TABLE t(x GRAPHIC(10))")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_vargraphic_type_out_of_scope_falls_back_to_text_with_finding():
    result = _parse("CREATE TABLE t(x VARGRAPHIC(10))")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_xml_type_out_of_scope_falls_back_to_text_with_finding():
    # XML nativo do Db2 fora de escopo desta tarefa (ver docstring do modulo).
    result = _parse("CREATE TABLE t(payload XML)")
    col = result.schema.table("t").column("payload")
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


# --- Auto-incremento (GENERATED ... AS IDENTITY) ------------------------------------------------


def test_parse_identity_always_variant_as_autoincrement():
    result = _parse("CREATE TABLE t(id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.primary_key
    assert col.auto_increment
    assert col.type == CanonicalType.INTEGER


def test_parse_identity_by_default_variant_as_autoincrement():
    result = _parse("CREATE TABLE t(id BIGINT GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.auto_increment
    assert col.type == CanonicalType.BIGINT


def test_parse_identity_default_not_corrupted_by_by_default_text():
    # "GENERATED BY DEFAULT AS IDENTITY" contem a substring "DEFAULT AS" - o parser nao pode deixar
    # isso vazar pro regex de DEFAULT como se "AS" fosse um valor default literal (mesmo bug real
    # evitado em dialects/oracle.py e dialects/postgres.py).
    result = _parse("CREATE TABLE t(id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY)")
    assert result.schema.table("t").column("id").default is None


def test_parse_non_identity_column_is_not_autoincrement():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY)")
    assert result.schema.table("t").column("id").auto_increment is False


def test_parse_identity_with_start_increment_minvalue_maxvalue_no_finding():
    result = _parse(
        "CREATE TABLE t(id INTEGER GENERATED ALWAYS AS IDENTITY "
        "(START WITH 1, INCREMENT BY 1, MINVALUE 1, MAXVALUE 1000000) PRIMARY KEY)"
    )
    col = result.schema.table("t").column("id")
    assert col.auto_increment
    assert result.ok  # sub-clausulas comuns (START WITH/INCREMENT BY/MINVALUE/MAXVALUE) sao suportadas


def test_parse_identity_with_cycle_no_finding():
    result = _parse(
        "CREATE TABLE t(id INTEGER GENERATED ALWAYS AS IDENTITY "
        "(START WITH 1, INCREMENT BY 1, MAXVALUE 10, CYCLE) PRIMARY KEY)"
    )
    assert result.ok


def test_parse_identity_with_no_cycle_no_finding():
    result = _parse(
        "CREATE TABLE t(id INTEGER GENERATED ALWAYS AS IDENTITY (START WITH 1, INCREMENT BY 1, NO CYCLE) PRIMARY KEY)"
    )
    assert result.ok


def test_parse_identity_with_cache_reports_finding_but_still_autoincrement():
    # CACHE e uma opcao especifica de ambiente pureScale/multi-particao - nao modelada na IR (ver
    # docstring do modulo). Nao bloqueia a deteccao do auto-incremento, so avisa.
    result = _parse(
        "CREATE TABLE t(id INTEGER GENERATED ALWAYS AS IDENTITY "
        "(START WITH 1, INCREMENT BY 1, CACHE 20) PRIMARY KEY)"
    )
    col = result.schema.table("t").column("id")
    assert col.auto_increment
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_identity_with_order_reports_finding_but_still_autoincrement():
    result = _parse(
        "CREATE TABLE t(id INTEGER GENERATED ALWAYS AS IDENTITY (START WITH 1, INCREMENT BY 1, ORDER) PRIMARY KEY)"
    )
    col = result.schema.table("t").column("id")
    assert col.auto_increment
    assert not result.ok


def test_parse_identity_with_no_order_reports_finding_but_still_autoincrement():
    result = _parse(
        "CREATE TABLE t(id INTEGER GENERATED BY DEFAULT AS IDENTITY (START WITH 1, INCREMENT BY 1, NO ORDER) "
        "PRIMARY KEY)"
    )
    col = result.schema.table("t").column("id")
    assert col.auto_increment
    assert not result.ok


# --- Primary key / foreign key -------------------------------------------------------------------


def test_parse_table_level_primary_key():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, PRIMARY KEY(a, b))")
    table = result.schema.table("t")
    assert set(table.primary_key_columns) == {"a", "b"}


def test_parse_foreign_key_on_delete_cascade():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        'FOREIGN KEY(site_id) REFERENCES "sites"(id) ON DELETE CASCADE)'
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.on_delete == "CASCADE"
    assert fk.on_update is None


def test_parse_foreign_key_on_delete_set_null():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE SET NULL)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_delete == "SET NULL"


def test_parse_foreign_key_on_delete_restrict():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE RESTRICT)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_delete == "RESTRICT"


def test_parse_foreign_key_on_delete_no_action():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE NO ACTION)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_delete == "NO ACTION"


def test_parse_foreign_key_on_update_restrict():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON UPDATE RESTRICT)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_update == "RESTRICT"


def test_parse_foreign_key_on_update_no_action():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON UPDATE NO ACTION)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_update == "NO ACTION"


def test_parse_foreign_key_on_delete_and_on_update_combo():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE ON UPDATE RESTRICT)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.on_delete == "CASCADE"
    assert fk.on_update == "RESTRICT"


def test_parse_foreign_key_on_update_cascade_not_valid_db2_reports_finding():
    # ON UPDATE CASCADE nao existe na gramatica Db2 (so ON DELETE aceita CASCADE) - tem que virar
    # UNRECOGNIZED_DDL, nunca ser aceito em silencio como se fosse "sem acao" (mesma tecnica de
    # ancoragem `$` usada em dialects/sqlserver.py pro caso analogo do RESTRICT).
    result = _parse(
        "CREATE TABLE t(a INTEGER PRIMARY KEY, b INTEGER, FOREIGN KEY(b) REFERENCES t(a) ON UPDATE CASCADE)"
    )
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    assert result.schema.table("t").foreign_keys == []


def test_parse_foreign_key_on_update_set_null_not_valid_db2_reports_finding():
    result = _parse(
        "CREATE TABLE t(a INTEGER PRIMARY KEY, b INTEGER, FOREIGN KEY(b) REFERENCES t(a) ON UPDATE SET NULL)"
    )
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    assert result.schema.table("t").foreign_keys == []


def test_parse_foreign_key_unrecognized_reports_finding():
    result = _parse("CREATE TABLE t(a INTEGER, FOREIGN KEY(a) SOMETHING WEIRD)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


# --- Unique / check -------------------------------------------------------------------------------


def test_parse_unique_constraint():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, UNIQUE(a, b))")
    assert result.schema.table("t").unique_constraints[0].columns == ["a", "b"]


def test_parse_check_constraint():
    result = _parse("CREATE TABLE t(price NUMERIC, CHECK(price >= 0))")
    assert "price >= 0" in result.schema.table("t").check_constraints[0].expression


# --- Índices ---------------------------------------------------------------------------------------


def test_parse_create_index():
    result = _parse(
        "CREATE TABLE t(id INTEGER PRIMARY KEY, site_id INTEGER); CREATE INDEX idx_t_site ON t(site_id)"
    )
    assert result.schema.table("t").indexes[0].name == "idx_t_site"


def test_parse_unique_index():
    result = _parse(
        "CREATE TABLE t(id INTEGER PRIMARY KEY, email VARCHAR(255)); "
        "CREATE UNIQUE INDEX idx_t_email ON t(email)"
    )
    assert result.schema.table("t").indexes[0].unique is True


def test_parse_index_on_unknown_table_reports_finding():
    result = _parse("CREATE INDEX idx_ghost ON ghost_table(x)")
    assert not result.ok


# --- Views -----------------------------------------------------------------------------------------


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


# --- IF NOT EXISTS: não suportado nativamente pelo Db2 LUW ------------------------------------------


def test_parse_create_table_if_not_exists_not_recognized():
    # Db2 LUW tradicional nao tem CREATE TABLE IF NOT EXISTS (ver docstring do modulo) - o parser nao
    # deve reconhecer essa forma como CREATE TABLE valido, tem que cair como statement nao reconhecido
    # (nunca aceitar em silencio uma sintaxe que o banco de destino nem tem).
    result = _parse("CREATE TABLE IF NOT EXISTS t(id INTEGER PRIMARY KEY)")
    assert not result.ok
    assert result.schema.table("t") is None


def test_render_never_emits_if_not_exists():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.INTEGER, primary_key=True)])])
    result = _render(schema)
    assert "IF NOT EXISTS" not in result.sql


# --- Procedural (trigger/procedure/function) — sempre REVIEW_REQUIRED ------------------------------


def test_parse_create_or_replace_trigger_marked_review_required():
    result = _parse("CREATE OR REPLACE TRIGGER trg_bi BEFORE INSERT ON t FOR EACH ROW BEGIN END")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_create_procedure_marked_review_required():
    result = _parse("CREATE PROCEDURE p() LANGUAGE SQL BEGIN END")
    assert not result.ok


def test_parse_create_function_marked_review_required():
    result = _parse("CREATE FUNCTION f() RETURNS INTEGER LANGUAGE SQL BEGIN RETURN 1 END")
    assert not result.ok


def test_parse_unrecognized_statement_reports_finding():
    result = _parse("RUNSTATS ON TABLE t;")
    assert not result.ok


def test_render_trigger_marked_review_required():
    from dbbridge.core.ir import Schema, Trigger

    schema = Schema(triggers=[Trigger(name="trg", table="t", timing="AFTER", event="INSERT", body="...")])
    result = _render(schema)
    assert not result.ok
    assert result.findings[0].target == "trg"


# --- Renderização de tipos ---------------------------------------------------------------------------


def test_render_integer_smallint_bigint():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("a", CanonicalType.SMALLINT),
                    Column("b", CanonicalType.INTEGER),
                    Column("c", CanonicalType.BIGINT),
                ],
            )
        ]
    )
    result = _render(schema)
    assert "a SMALLINT" in result.sql
    assert "b INTEGER" in result.sql
    assert "c BIGINT" in result.sql


def test_render_varchar_with_length():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=100)])])
    result = _render(schema)
    assert "VARCHAR(100)" in result.sql


def test_render_varchar_without_length_falls_back_to_documented_max():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR)])])
    result = _render(schema)
    # VARCHAR puro sem tamanho e erro de sintaxe no Db2 (igual ao VARCHAR2 do Oracle) - tem que cair
    # num tamanho explicito (o maximo documentado de 32672 bytes) pra continuar gerando SQL valido.
    assert "VARCHAR(32672)" in result.sql


def test_render_numeric_precision_scale():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("price", CanonicalType.NUMERIC, precision=10, scale=2)])])
    result = _render(schema)
    assert "DECIMAL(10,2)" in result.sql


def test_render_bare_numeric_without_precision_stays_bare_decimal():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("x", CanonicalType.NUMERIC)])])
    result = _render(schema)
    assert "x DECIMAL" in result.sql
    assert "DECIMAL(" not in result.sql


def test_render_boolean():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("active", CanonicalType.BOOLEAN)])])
    result = _render(schema)
    assert "active BOOLEAN" in result.sql


def test_render_text_as_clob():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("bio", CanonicalType.TEXT)])])
    result = _render(schema)
    assert "bio CLOB" in result.sql


def test_render_json_as_clob_never_native_json():
    from dbbridge.core.ir import Column, Schema, Table

    # Sem tipo JSON nativo no Db2 (guarda como CLOB texto ou BSON binario, nenhum e um "tipo coluna
    # JSON" reconhecivel) - CLOB e a forma legivel escolhida (ver docstring do modulo).
    schema = Schema(tables=[Table(name="t", columns=[Column("data", CanonicalType.JSON)])])
    result = _render(schema)
    assert "data CLOB" in result.sql


def test_render_uuid_as_varchar_36():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.UUID)])])
    result = _render(schema)
    assert "VARCHAR(36)" in result.sql


def test_render_binary_as_blob():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("payload", CanonicalType.BINARY)])])
    result = _render(schema)
    assert "payload BLOB" in result.sql


def test_render_enum_column_as_varchar_sized_from_values_with_check():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[Table(name="t", columns=[Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"])])]
    )
    result = _render(schema)
    assert "VARCHAR(7)" in result.sql  # "fechado" tem 7 caracteres, o maior valor presente
    assert "CHECK(status IN ('novo','fechado'))" in result.sql


def test_render_time_native_never_needs_lossy_placeholder():
    from dbbridge.core.ir import Column, Schema, Table

    # Diferente do Oracle (sem tipo TIME nenhum, ver dialects/oracle.py), o Db2 tem TIME nativo - sem
    # placeholder com perda e sem finding nenhum associado a essa coluna.
    schema = Schema(tables=[Table(name="t", columns=[Column("start_time", CanonicalType.TIME)])])
    result = _render(schema)
    assert "start_time TIME" in result.sql
    assert result.ok


def test_render_datetime_as_timestamp():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("created_at", CanonicalType.DATETIME)])])
    result = _render(schema)
    assert "created_at TIMESTAMP" in result.sql


def test_render_timestamp_tz_lossy_fallback_emits_finding():
    from dbbridge.core.ir import Column, Schema, Table

    # Db2 LUW nao tem TIMESTAMP WITH TIME ZONE (so Db2 for z/OS tem, ver docstring do modulo) - cai
    # num TIMESTAMP comum, perdendo o offset, sempre com finding.
    schema = Schema(tables=[Table(name="t", columns=[Column("created_at", CanonicalType.TIMESTAMP_TZ)])])
    result = _render(schema)
    assert "created_at TIMESTAMP" in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)
    assert any("TIMESTAMP WITH TIME ZONE" in f.reason for f in result.findings)


def test_render_float_as_double():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("ratio", CanonicalType.FLOAT)])])
    result = _render(schema)
    assert "ratio DOUBLE" in result.sql


# --- Renderização de identidade (auto-incremento) -----------------------------------------------------


def test_render_identity_column_integer():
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
    assert "INTEGER GENERATED BY DEFAULT AS IDENTITY" in result.sql


def test_render_identity_column_bigint():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("id", CanonicalType.BIGINT, primary_key=True, auto_increment=True, nullable=False)],
            )
        ]
    )
    result = _render(schema)
    assert "BIGINT GENERATED BY DEFAULT AS IDENTITY" in result.sql


def test_render_identity_never_emits_always_variant():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("id", CanonicalType.INTEGER, primary_key=True, auto_increment=True)],
            )
        ]
    )
    result = _render(schema)
    assert "GENERATED BY DEFAULT AS IDENTITY" in result.sql
    assert "GENERATED ALWAYS AS IDENTITY" not in result.sql


# --- Foreign key rendering, incluindo a limitação parcial de ON UPDATE --------------------------------


def test_render_foreign_key_on_delete_cascade():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_delete="CASCADE")],
            )
        ]
    )
    result = _render(schema)
    assert "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE" in result.sql
    assert result.ok


def test_render_foreign_key_on_delete_set_null_passthrough():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_delete="SET NULL")],
            )
        ]
    )
    result = _render(schema)
    assert "ON DELETE SET NULL" in result.sql
    assert result.ok


def test_render_foreign_key_on_update_restrict_passthrough():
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
    assert "ON UPDATE RESTRICT" in result.sql
    assert result.ok


def test_render_foreign_key_on_update_no_action_passthrough():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_update="NO ACTION")],
            )
        ]
    )
    result = _render(schema)
    assert "ON UPDATE NO ACTION" in result.sql
    assert result.ok


def test_render_foreign_key_on_update_cascade_not_supported_emits_finding_and_omits_clause():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    # Schema pode ter vindo de um dialeto que suporta ON UPDATE CASCADE (Postgres/MySQL/SQL Server) -
    # o renderer Db2 tem que avisar que essa acao especifica nao pode ser honrada em ON UPDATE
    # (limitacao real e definitiva do banco: so RESTRICT/NO ACTION valem ali) e nunca fabricar uma
    # clausula invalida.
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
    assert "ON UPDATE" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("ON UPDATE" in f.reason for f in result.findings)


def test_render_foreign_key_on_update_set_null_not_supported_emits_finding_and_omits_clause():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_update="SET NULL")],
            )
        ]
    )
    result = _render(schema)
    assert "ON UPDATE" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_render_unique_check_and_index():
    from dbbridge.core.ir import CheckConstraint, Column, Index, Schema, Table, UniqueConstraint

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                unique_constraints=[UniqueConstraint(None, ["site_id"])],
                check_constraints=[CheckConstraint(None, "site_id > 0")],
                indexes=[Index("idx_bookings_site", ["site_id"])],
            )
        ]
    )
    result = _render(schema)
    assert "UNIQUE(site_id)" in result.sql
    assert "CHECK(site_id > 0)" in result.sql
    assert "CREATE INDEX idx_bookings_site ON bookings(site_id)" in result.sql


# --- Round-trip -----------------------------------------------------------------------------------


def test_roundtrip_db2_to_db2_preserves_structure():
    original = (
        "CREATE TABLE t(id INTEGER GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY, "
        "price DECIMAL(9,3) NOT NULL, name VARCHAR(80))"
    )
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


def test_roundtrip_time_native_stable_across_render_reparse():
    # Diferente do Oracle (onde TIME nunca sobrevive ao roundtrip, vira VARCHAR2(8)), o TIME do Db2
    # e nativo dos dois lados - deve sobreviver ao ciclo completo sem virar outro tipo.
    original = "CREATE TABLE t(start_time TIME)"
    parsed = _parse(original)
    reparsed = _parse(_render(parsed.schema).sql)
    assert parsed.schema.table("t").column("start_time").type == CanonicalType.TIME
    assert reparsed.schema.table("t").column("start_time").type == CanonicalType.TIME


def test_roundtrip_foreign_key_on_delete_cascade_stable():
    original = "CREATE TABLE t(a INTEGER PRIMARY KEY, b INTEGER, FOREIGN KEY(b) REFERENCES t(a) ON DELETE CASCADE)"
    parsed = _parse(original)
    reparsed = _parse(_render(parsed.schema).sql)
    assert parsed.schema.table("t").foreign_keys[0].on_delete == "CASCADE"
    assert reparsed.schema.table("t").foreign_keys[0].on_delete == "CASCADE"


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
