"""Testes do dialeto Amazon Redshift — parser e renderer."""

# Import direto do modulo (nao via dbbridge.dialects, que so importa sqlite/postgres/mysql/
# sqlserver/oracle ate a integracao final registrar redshift la tambem -- fora de escopo desta
# tarefa, ver capabilities.py) - garante que `register_parser("redshift", ...)`/
# `register_renderer("redshift", ...)` rodem antes dos testes.
import dbbridge.dialects.redshift  # noqa: F401
from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("redshift").parse(sql)


def _render(schema):
    return get_renderer("redshift").render_schema(schema)


# --- Mapeamento de tipos numericos/booleanos --------------------------------------------------------


def test_parse_smallint_and_int2():
    result = _parse("CREATE TABLE t(a SMALLINT, b INT2)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.SMALLINT
    assert table.column("b").type == CanonicalType.SMALLINT


def test_parse_integer_int_int4():
    result = _parse("CREATE TABLE t(a INTEGER, b INT, c INT4)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.INTEGER
    assert table.column("b").type == CanonicalType.INTEGER
    assert table.column("c").type == CanonicalType.INTEGER


def test_parse_bigint_and_int8():
    result = _parse("CREATE TABLE t(a BIGINT, b INT8)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BIGINT
    assert table.column("b").type == CanonicalType.BIGINT


def test_parse_decimal_and_numeric_with_precision_scale():
    result = _parse("CREATE TABLE t(a DECIMAL(10,2), b NUMERIC(5,0))")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.NUMERIC
    assert table.column("a").precision == 10
    assert table.column("a").scale == 2
    assert table.column("b").precision == 5
    assert table.column("b").scale == 0


def test_parse_real_and_float4_map_to_float():
    result = _parse("CREATE TABLE t(a REAL, b FLOAT4)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT


def test_parse_double_precision_float8_float_map_to_float():
    # `FLOAT` sozinho e alias de DOUBLE PRECISION no Redshift, nao de REAL/FLOAT4 -- verificado na
    # tabela oficial de tipos.
    result = _parse("CREATE TABLE t(a DOUBLE PRECISION, b FLOAT8, c FLOAT)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.FLOAT
    assert table.column("b").type == CanonicalType.FLOAT
    assert table.column("c").type == CanonicalType.FLOAT
    assert result.ok


def test_parse_boolean_and_bool():
    result = _parse("CREATE TABLE t(a BOOLEAN, b BOOL)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BOOLEAN
    assert table.column("b").type == CanonicalType.BOOLEAN


# --- CHAR/VARCHAR: comprimento default REAL do Redshift (nao ilimitado!) e palavra-chave MAX ---------


def test_parse_char_family_without_length_defaults_to_1():
    # Redshift real: CHAR/CHARACTER/NCHAR sem tamanho vira CHAR(1) -- verificado na doc oficial.
    result = _parse("CREATE TABLE t(a CHAR, b CHARACTER, c NCHAR)")
    table = result.schema.table("t")
    for name in ("a", "b", "c"):
        col = table.column(name)
        assert col.type == CanonicalType.VARCHAR
        assert col.length == 1


def test_parse_char_with_explicit_length():
    result = _parse("CREATE TABLE t(code CHAR(10))")
    col = result.schema.table("t").column("code")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 10


def test_parse_char_max_keyword_maps_to_4096():
    result = _parse("CREATE TABLE t(x CHAR(MAX))")
    assert result.schema.table("t").column("x").length == 4096


def test_parse_varchar_without_length_defaults_to_256_not_unlimited():
    # A pegadinha mais facil de errar vindo do Postgres: VARCHAR nu NAO e ilimitado no Redshift.
    result = _parse("CREATE TABLE t(name VARCHAR)")
    col = result.schema.table("t").column("name")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 256


def test_parse_varchar_with_explicit_length():
    result = _parse("CREATE TABLE t(name VARCHAR(100) NOT NULL)")
    col = result.schema.table("t").column("name")
    assert col.length == 100
    assert col.nullable is False


def test_parse_varchar_max_keyword_maps_to_65535():
    result = _parse("CREATE TABLE t(x VARCHAR(MAX))")
    assert result.schema.table("t").column("x").length == 65535


def test_parse_character_varying_multi_word_preserves_explicit_length():
    # Regressao travada aqui: um tipo multi-palavra como "CHARACTER VARYING(255)" perderia o
    # comprimento se os argumentos entre parenteses ficassem perdidos em `rest` em vez de
    # recombinados em `type_str` antes do match -- ver `_split_multi_word_type`, que recombina
    # explicitamente (ao contrario da tecnica equivalente em dialects/postgres.py, que descarta os
    # args nesse cenario porque nenhum dos tipos multi-palavra dele aceita argumento).
    result = _parse("CREATE TABLE t(name CHARACTER VARYING(255) NOT NULL)")
    col = result.schema.table("t").column("name")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 255
    assert col.nullable is False


def test_parse_nvarchar_without_length_defaults_to_256():
    result = _parse("CREATE TABLE t(name NVARCHAR)")
    assert result.schema.table("t").column("name").length == 256


def test_parse_nvarchar_with_explicit_length():
    result = _parse("CREATE TABLE t(name NVARCHAR(64))")
    assert result.schema.table("t").column("name").length == 64


def test_parse_bpchar_always_becomes_char_256_ignoring_any_given_length():
    result = _parse("CREATE TABLE t(x BPCHAR(10))")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 256


def test_parse_text_maps_to_varchar_256_not_unlimited_text():
    # Redshift converte TEXT internamente pra VARCHAR(256) -- nao e ilimitado como em outros
    # dialetos. Mapeado pra VARCHAR(256), NUNCA pra CanonicalType.TEXT (que significaria "ilimitado"
    # e infla a semantica real da coluna).
    result = _parse("CREATE TABLE t(bio TEXT)")
    col = result.schema.table("t").column("bio")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 256
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


# --- Datas/horas, incluindo aliases multi-palavra e o caso TIMETZ sem equivalente na IR ---------------


def test_parse_date():
    result = _parse("CREATE TABLE t(d DATE)")
    assert result.schema.table("t").column("d").type == CanonicalType.DATE


def test_parse_time():
    result = _parse("CREATE TABLE t(x TIME)")
    assert result.schema.table("t").column("x").type == CanonicalType.TIME


def test_parse_time_without_time_zone_alias():
    result = _parse("CREATE TABLE t(x TIME WITHOUT TIME ZONE)")
    assert result.schema.table("t").column("x").type == CanonicalType.TIME
    assert result.ok


def test_parse_timestamp():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATETIME


def test_parse_timestamp_without_time_zone_alias():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP WITHOUT TIME ZONE)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.DATETIME
    assert result.ok


def test_parse_timestamptz():
    result = _parse("CREATE TABLE t(created_at TIMESTAMPTZ)")
    assert result.schema.table("t").column("created_at").type == CanonicalType.TIMESTAMP_TZ


def test_parse_timestamp_with_time_zone_alias():
    result = _parse("CREATE TABLE t(created_at TIMESTAMP WITH TIME ZONE NOT NULL)")
    col = result.schema.table("t").column("created_at")
    assert col.type == CanonicalType.TIMESTAMP_TZ
    assert col.nullable is False
    assert result.ok


def test_parse_timetz_maps_to_time_with_finding():
    # IR nao modela "hora com fuso horario" isoladamente -- so TIMESTAMP_TZ existe (pra datetime).
    result = _parse("CREATE TABLE t(x TIMETZ)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TIME
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_parse_time_with_time_zone_alias_maps_to_time_with_finding():
    result = _parse("CREATE TABLE t(x TIME WITH TIME ZONE)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TIME
    assert not result.ok


# --- Tipos fora de escopo (SUPER/GEOMETRY/GEOGRAPHY/HLLSKETCH/VARBYTE) ---------------------------------


def test_parse_super_type_produces_unsupported_type_finding():
    result = _parse("CREATE TABLE t(data SUPER)")
    col = result.schema.table("t").column("data")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)
    assert any("SUPER" in f.statement for f in result.findings)


def test_parse_geometry_and_geography_unsupported():
    result = _parse("CREATE TABLE t(a GEOMETRY, b GEOGRAPHY)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.TEXT
    assert table.column("b").type == CanonicalType.TEXT
    assert not result.ok


def test_parse_hllsketch_unsupported():
    result = _parse("CREATE TABLE t(x HLLSKETCH)")
    assert result.schema.table("t").column("x").type == CanonicalType.TEXT
    assert not result.ok


def test_parse_varbyte_unsupported_despite_being_only_real_binary_type():
    # Decisao deliberada deste modulo: VARBYTE e o UNICO tipo binario real do Redshift, mas fica
    # fora de escopo na leitura mesmo assim (ver docstring do modulo).
    result = _parse("CREATE TABLE t(x VARBYTE)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.TEXT
    assert not result.ok


def test_parse_varbinary_alias_unsupported():
    result = _parse("CREATE TABLE t(x VARBINARY)")
    assert result.schema.table("t").column("x").type == CanonicalType.TEXT
    assert not result.ok


def test_parse_binary_varying_multi_word_alias_unsupported():
    result = _parse("CREATE TABLE t(x BINARY VARYING)")
    assert result.schema.table("t").column("x").type == CanonicalType.TEXT
    assert not result.ok


# --- Identificadores, tipos nao reconhecidos e definicoes malformadas ----------------------------------


def test_parse_quoted_table_identifier():
    result = _parse('CREATE TABLE "users"(id INTEGER PRIMARY KEY)')
    assert result.schema.table("users") is not None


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


# --- IDENTITY: as duas formas reais + a forma ANSI que o Redshift NAO suporta --------------------------


def test_parse_bare_identity_with_seed_step_as_autoincrement():
    result = _parse("CREATE TABLE t(id INTEGER IDENTITY(1,1) PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.primary_key
    assert col.auto_increment
    assert col.type == CanonicalType.INTEGER


def test_parse_identity_with_custom_seed_and_step():
    result = _parse("CREATE TABLE t(id INTEGER IDENTITY(100, 5) PRIMARY KEY)")
    assert result.schema.table("t").column("id").auto_increment


def test_parse_identity_forces_not_null_even_without_explicit_clause():
    # Redshift: colunas IDENTITY sao SEMPRE NOT NULL, independente do texto da DDL dizer isso
    # explicitamente ("Default identity columns are NOT NULL. NULL can't be inserted.").
    result = _parse("CREATE TABLE t(id INTEGER IDENTITY(1,1))")
    assert result.schema.table("t").column("id").nullable is False


def test_parse_generated_by_default_as_identity_with_seed_step():
    result = _parse("CREATE TABLE t(id BIGINT GENERATED BY DEFAULT AS IDENTITY(1,1) PRIMARY KEY)")
    col = result.schema.table("t").column("id")
    assert col.auto_increment
    assert col.type == CanonicalType.BIGINT
    # guarda contra o mesmo bug real de dialects/postgres.py: "GENERATED BY DEFAULT AS IDENTITY"
    # contem a substring "DEFAULT AS", que o regex de DEFAULT nao pode capturar sozinho.
    assert col.default is None


def test_parse_generated_always_as_identity_is_not_recognized():
    # Forma ANSI que Postgres/Oracle aceitam, mas que NAO existe na gramatica do Redshift --
    # deliberadamente nao reconhecida (ver `_detect_identity`/docstring do modulo).
    result = _parse("CREATE TABLE t(id INTEGER GENERATED ALWAYS AS IDENTITY(1,1) PRIMARY KEY)")
    assert result.schema.table("t").column("id").auto_increment is False


def test_parse_non_identity_integer_is_not_autoincrement():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY)")
    assert result.schema.table("t").column("id").auto_increment is False


# --- DISTKEY/SORTKEY/DISTSTYLE/ENCODE/COLLATE: tolerados sem corromper o resto do parse ----------------


def test_parse_column_level_bare_distkey_tolerated_without_corrupting_other_columns():
    result = _parse("CREATE TABLE t(id INTEGER DISTKEY, name VARCHAR(50))")
    table = result.schema.table("t")
    assert table.column("id").type == CanonicalType.INTEGER
    assert table.column("name").type == CanonicalType.VARCHAR
    assert table.column("name").length == 50
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_column_level_bare_sortkey_tolerated_with_finding():
    result = _parse("CREATE TABLE t(id INTEGER, created_at TIMESTAMP SORTKEY)")
    table = result.schema.table("t")
    assert table.column("created_at").type == CanonicalType.DATETIME
    assert not result.ok


def test_parse_column_level_encode_tolerated_with_finding():
    result = _parse("CREATE TABLE t(id INTEGER ENCODE zstd)")
    col = result.schema.table("t").column("id")
    assert col.type == CanonicalType.INTEGER
    assert not result.ok


def test_parse_column_level_collate_tolerated_with_finding():
    result = _parse("CREATE TABLE t(name VARCHAR(50) COLLATE CASE_INSENSITIVE)")
    col = result.schema.table("t").column("name")
    assert col.length == 50
    assert not result.ok


def test_parse_table_tail_diststyle_distkey_sortkey_does_not_corrupt_columns():
    # O desafio de parsing genuino deste dialeto: as clausulas de tabela tem SEUS PROPRIOS
    # parenteses (DISTKEY(id)/SORTKEY(id, name)) depois do ')' que fecha a lista de colunas -- um
    # regex guloso ingenuo casaria o ULTIMO ')' da string (o que fecha o SORTKEY), corrompendo o
    # corpo da tabela. Este teste prova que as 3 colunas sobrevivem intactas.
    result = _parse(
        "CREATE TABLE t(id INTEGER, name VARCHAR(50), site_id INTEGER) "
        "DISTSTYLE KEY DISTKEY(id) SORTKEY(id, name)"
    )
    table = result.schema.table("t")
    assert [c.name for c in table.columns] == ["id", "name", "site_id"]
    assert table.column("name").length == 50
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_table_tail_compound_sortkey():
    result = _parse("CREATE TABLE t(id INTEGER, name VARCHAR(50)) COMPOUND SORTKEY(id, name)")
    table = result.schema.table("t")
    assert len(table.columns) == 2
    assert not result.ok


def test_parse_table_tail_interleaved_sortkey():
    result = _parse("CREATE TABLE t(id INTEGER, name VARCHAR(50)) INTERLEAVED SORTKEY(id, name)")
    table = result.schema.table("t")
    assert len(table.columns) == 2
    assert not result.ok


def test_parse_table_tail_sortkey_auto():
    result = _parse("CREATE TABLE t(id INTEGER) SORTKEY AUTO")
    assert len(result.schema.table("t").columns) == 1
    assert not result.ok


def test_parse_table_tail_backup_no():
    result = _parse("CREATE TABLE t(id INTEGER) BACKUP NO")
    assert len(result.schema.table("t").columns) == 1
    assert not result.ok


def test_parse_table_tail_encode_auto():
    result = _parse("CREATE TABLE t(id INTEGER) ENCODE AUTO")
    assert len(result.schema.table("t").columns) == 1
    assert not result.ok


def test_parse_table_tail_unrecognized_trailing_text_reports_finding_not_silently_dropped():
    result = _parse("CREATE TABLE t(id INTEGER) SOMETHING WEIRD HERE")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


def test_parse_table_without_tail_has_no_extra_findings():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY)")
    assert result.ok


def test_parse_realistic_redshift_ddl_with_identity_distkey_sortkey_tail():
    sql = (
        "CREATE TABLE IF NOT EXISTS events (\n"
        "  id INTEGER IDENTITY(1,1) PRIMARY KEY,\n"
        "  site_id INTEGER DISTKEY,\n"
        "  created_at TIMESTAMP SORTKEY,\n"
        "  payload VARCHAR(500)\n"
        ") DISTSTYLE KEY;"
    )
    result = _parse(sql)
    table = result.schema.table("events")
    assert [c.name for c in table.columns] == ["id", "site_id", "created_at", "payload"]
    assert table.column("id").auto_increment
    assert table.column("payload").length == 500
    assert not result.ok  # DISTKEY/SORTKEY/DISTSTYLE reconhecidos mas nao modelados na IR


# --- CREATE TABLE IF NOT EXISTS ------------------------------------------------------------------------


def test_parse_create_table_if_not_exists():
    result = _parse("CREATE TABLE IF NOT EXISTS t(id INTEGER PRIMARY KEY)")
    assert result.schema.table("t") is not None


# --- PRIMARY KEY / FOREIGN KEY / UNIQUE (aceitos na sintaxe, nao impostos pelo motor) ------------------


def test_parse_table_level_primary_key():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, PRIMARY KEY(a, b))")
    table = result.schema.table("t")
    assert set(table.primary_key_columns) == {"a", "b"}


def test_parse_column_level_unique():
    result = _parse("CREATE TABLE t(email VARCHAR(255) UNIQUE)")
    col = result.schema.table("t").column("email")
    assert col.unique is True
    assert col.primary_key is False


def test_parse_column_with_default_value():
    result = _parse("CREATE TABLE t(status VARCHAR(20) DEFAULT 'novo')")
    assert result.schema.table("t").column("status").default == "'novo'"


def test_parse_unique_constraint():
    result = _parse("CREATE TABLE t(a INTEGER, b INTEGER, UNIQUE(a, b))")
    assert result.schema.table("t").unique_constraints[0].columns == ["a", "b"]


def test_parse_foreign_key_without_cascade_actions():
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id))"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.ref_columns == ["id"]
    assert fk.on_delete is None
    assert fk.on_update is None


def test_parse_foreign_key_with_on_delete_clause_not_recognized_redshift_has_no_such_grammar():
    # Redshift NAO tem ON DELETE/ON UPDATE nenhum na gramatica de FOREIGN KEY -- se a DDL tiver
    # essa clausula, nao e sintaxe Redshift valida; a FK inteira falha o match (nunca uma FK
    # "sem acao" inventada por engano).
    result = _parse(
        "CREATE TABLE bookings(id INTEGER PRIMARY KEY, site_id INTEGER, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE)"
    )
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    assert result.schema.table("bookings").foreign_keys == []


def test_parse_foreign_key_unrecognized_reports_finding():
    result = _parse("CREATE TABLE t(a INTEGER, FOREIGN KEY(a) SOMETHING WEIRD)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


# --- CHECK constraint: Redshift NAO aceita em CREATE TABLE (nao so "nao imposto", genuinamente fora ----
# --- da gramatica) -------------------------------------------------------------------------------------


def test_parse_check_constraint_recognized_but_discarded():
    result = _parse("CREATE TABLE t(price NUMERIC, CHECK(price >= 0))")
    table = result.schema.table("t")
    assert table.check_constraints == []
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("CHECK" in f.reason for f in result.findings)


# --- LIKE parent_table: sem equivalente na IR, nunca vira uma coluna fantasma --------------------------


def test_parse_like_parent_table_clause_recognized_and_discarded():
    result = _parse("CREATE TABLE t(LIKE other_table)")
    table = result.schema.table("t")
    assert table.columns == []
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


# --- Indices: Redshift nao tem CREATE INDEX nenhum (motor colunar, usa DISTKEY/SORTKEY) ----------------


def test_parse_create_index_statement_not_recognized():
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY); CREATE INDEX idx_t_id ON t(id)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    assert result.schema.table("t").indexes == []


# --- Views ------------------------------------------------------------------------------------------


def test_parse_view():
    result = _parse("CREATE VIEW active_users AS SELECT * FROM users WHERE active = true")
    assert result.schema.views[0].name == "active_users"


def test_parse_create_or_replace_view():
    result = _parse("CREATE OR REPLACE VIEW active_users AS SELECT * FROM users WHERE active = true")
    assert result.schema.views[0].name == "active_users"


def test_parse_view_with_no_schema_binding_kept_verbatim_in_query():
    result = _parse("CREATE VIEW v AS SELECT * FROM public.t WITH NO SCHEMA BINDING")
    assert "WITH NO SCHEMA BINDING" in result.schema.views[0].query


def test_render_view_uses_create_or_replace():
    from dbbridge.core.ir import Schema, View

    schema = Schema(views=[View(name="v", query="SELECT 1")])
    result = _render(schema)
    assert "CREATE OR REPLACE VIEW v AS SELECT 1" in result.sql


# --- Procedural (function/procedure) e triggers (Redshift nao tem trigger nenhum) ----------------------


def test_parse_create_function_marked_review_required():
    result = _parse("CREATE FUNCTION f() RETURNS INTEGER AS $$ SELECT 1 $$ LANGUAGE sql;")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_create_or_replace_procedure_marked_review_required():
    result = _parse("CREATE OR REPLACE PROCEDURE p() AS $$ BEGIN NULL END $$ LANGUAGE plpgsql;")
    assert not result.ok


def test_parse_create_trigger_not_recognized_redshift_has_no_triggers():
    result = _parse("CREATE TRIGGER trg BEFORE INSERT ON t FOR EACH ROW EXECUTE PROCEDURE f()")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


def test_parse_unrecognized_statement_reports_finding():
    result = _parse("VACUUM t;")
    assert not result.ok


def test_render_trigger_never_emitted_redshift_has_no_triggers():
    from dbbridge.core.ir import Schema, Trigger

    schema = Schema(triggers=[Trigger(name="trg", table="t", timing="AFTER", event="INSERT", body="...")])
    result = _render(schema)
    assert not result.ok
    assert result.findings[0].target == "trg"


# --- Renderizacao: IDENTITY (incluindo o alargamento SMALLINT -> INTEGER) ------------------------------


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
    assert "INTEGER IDENTITY(1,1)" in result.sql
    assert "GENERATED" not in result.sql.upper()  # forma curta preferida, ver docstring de _render_column
    assert result.ok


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
    assert "BIGINT IDENTITY(1,1)" in result.sql
    assert result.ok


def test_render_identity_column_smallint_widened_to_integer_with_finding():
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
    assert "INTEGER IDENTITY(1,1)" in result.sql
    assert "SMALLINT IDENTITY" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)
    assert any("SMALLINT" in f.reason for f in result.findings)


# --- Renderizacao: VARCHAR/TEXT/JSON/BINARY/UUID/NUMERIC/ENUM ------------------------------------------


def test_render_varchar_with_explicit_length_no_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=100)])])
    result = _render(schema)
    assert "VARCHAR(100)" in result.sql
    assert result.ok


def test_render_varchar_without_length_falls_back_to_max_with_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR)])])
    result = _render(schema)
    assert "VARCHAR(65535)" in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_render_varchar_length_over_max_is_capped_with_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=100000)])])
    result = _render(schema)
    assert "VARCHAR(65535)" in result.sql
    assert "100000" not in result.sql
    assert not result.ok


def test_render_text_as_varchar_65535_with_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("bio", CanonicalType.TEXT)])])
    result = _render(schema)
    assert "VARCHAR(65535)" in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_render_json_as_varchar_65535_with_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("data", CanonicalType.JSON)])])
    result = _render(schema)
    assert "VARCHAR(65535)" in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_render_binary_as_varbyte_with_asymmetry_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("payload", CanonicalType.BINARY)])])
    result = _render(schema)
    assert "VARBYTE" in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_render_uuid_as_varchar_36_no_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.UUID)])])
    result = _render(schema)
    assert "VARCHAR(36)" in result.sql
    assert result.ok


def test_render_numeric_precision_scale():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("price", CanonicalType.NUMERIC, precision=10, scale=2)])])
    result = _render(schema)
    assert "NUMERIC(10,2)" in result.sql


def test_render_bare_numeric_without_precision():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("x", CanonicalType.NUMERIC)])])
    result = _render(schema)
    assert "x NUMERIC" in result.sql
    assert "NUMERIC(" not in result.sql


def test_render_enum_as_varchar_without_check_redshift_has_no_check_support():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[Table(name="t", columns=[Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"])])]
    )
    result = _render(schema)
    assert "VARCHAR(7)" in result.sql  # "fechado" tem 7 caracteres, o maior valor presente
    assert "CHECK" not in result.sql.upper()
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_render_column_unique_and_default():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("email", CanonicalType.VARCHAR, length=255, unique=True),
                    Column("status", CanonicalType.VARCHAR, length=20, default="'novo'"),
                ],
            )
        ]
    )
    result = _render(schema)
    assert "email VARCHAR(255) UNIQUE" in result.sql
    assert "status VARCHAR(20) DEFAULT 'novo'" in result.sql
    assert result.ok


# --- Renderizacao: FOREIGN KEY (sem ON DELETE/ON UPDATE na gramatica) ----------------------------------


def test_render_foreign_key_without_cascade_actions_is_ok():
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


def test_render_foreign_key_with_cascade_actions_omitted_with_finding():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                foreign_keys=[
                    ForeignKey(None, ["site_id"], "sites", ["id"], on_delete="CASCADE", on_update="RESTRICT")
                ],
            )
        ]
    )
    result = _render(schema)
    assert "FOREIGN KEY(site_id) REFERENCES sites(id)" in result.sql
    assert "ON DELETE" not in result.sql
    assert "ON UPDATE" not in result.sql
    assert not result.ok
    kinds = [f.kind.value for f in result.findings]
    assert kinds.count("unsupported_expression") >= 2  # uma pra ON DELETE, uma pra ON UPDATE


def test_render_unique_constraint():
    from dbbridge.core.ir import Column, Schema, Table, UniqueConstraint

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("email", CanonicalType.VARCHAR, length=255),
                ],
                unique_constraints=[UniqueConstraint(None, ["email"])],
            )
        ]
    )
    result = _render(schema)
    assert "UNIQUE(email)" in result.sql


# --- Renderizacao: CHECK (nunca emitido, Redshift nao suporta) e indices (idem, sugere DISTKEY/SORTKEY) -


def test_render_check_constraint_never_emitted():
    from dbbridge.core.ir import CheckConstraint, Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("price", CanonicalType.NUMERIC, precision=10, scale=2)],
                check_constraints=[CheckConstraint(None, "price >= 0")],
            )
        ]
    )
    result = _render(schema)
    assert "CHECK" not in result.sql.upper()
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("CHECK" in f.reason for f in result.findings)


def test_render_index_never_emitted_suggests_distkey_sortkey_instead():
    from dbbridge.core.ir import Column, Index, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("site_id", CanonicalType.INTEGER),
                ],
                indexes=[Index("idx_bookings_site", ["site_id"])],
            )
        ]
    )
    result = _render(schema)
    assert "CREATE INDEX" not in result.sql.upper()
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("DISTKEY" in f.reason or "SORTKEY" in f.reason for f in result.findings)


# --- CREATE TABLE IF NOT EXISTS no render ---------------------------------------------------------------


def test_render_emits_create_table_if_not_exists():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.INTEGER, primary_key=True)])])
    result = _render(schema)
    assert "CREATE TABLE IF NOT EXISTS t" in result.sql


# --- Round-trip -----------------------------------------------------------------------------------------


def test_roundtrip_redshift_to_redshift_preserves_structure():
    original = (
        "CREATE TABLE t(id INTEGER IDENTITY(1,1) PRIMARY KEY, "
        "price NUMERIC(9,3) NOT NULL, name VARCHAR(80))"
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


def test_roundtrip_character_varying_length_stable_across_render_reparse():
    original = "CREATE TABLE t(name CHARACTER VARYING(255) NOT NULL)"
    parsed = _parse(original)
    reparsed = _parse(_render(parsed.schema).sql)
    assert parsed.schema.table("t").column("name").length == 255
    assert reparsed.schema.table("t").column("name").length == 255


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
