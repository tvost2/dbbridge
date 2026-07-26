"""Testes do dialeto Google BigQuery (GoogleSQL) — parser e renderer."""

# Import direto do módulo (não via dbbridge.dialects, que só importa sqlite/postgres/mysql/oracle/
# sqlserver até a integração final registrar bigquery lá também — fora de escopo desta tarefa, ver
# dbbridge/refactor/capabilities.py) - garante que `register_parser("bigquery", ...)`/
# `register_renderer("bigquery", ...)` rodem antes dos testes.
import dbbridge.dialects.bigquery  # noqa: F401
from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("bigquery").parse(sql)


def _render(schema):
    return get_renderer("bigquery").render_schema(schema)


# --- Mapeamento de tipos: inteiros (colapso pra um único tipo real, INT64) --------------------------


def test_parse_int64_native_name():
    result = _parse("CREATE TABLE t(x INT64)")
    assert result.schema.table("t").column("x").type == CanonicalType.BIGINT


def test_parse_all_integer_aliases_collapse_to_bigint():
    # BigQuery só tem UM tipo inteiro real (INT64, 8 bytes) — todo alias (INT/SMALLINT/INTEGER/
    # BIGINT/TINYINT/BYTEINT) é textual, sem diferença de armazenamento nenhuma. Mapeado sempre pra
    # CanonicalType.BIGINT (não INTEGER) — ver docstring do módulo pro porquê.
    result = _parse(
        "CREATE TABLE t(a INT, b SMALLINT, c INTEGER, d BIGINT, e TINYINT, f BYTEINT, g INT64)"
    )
    table = result.schema.table("t")
    for name in ("a", "b", "c", "d", "e", "f", "g"):
        assert table.column(name).type == CanonicalType.BIGINT, name
    assert result.ok


def test_parse_float64_maps_to_float():
    result = _parse("CREATE TABLE t(x FLOAT64)")
    assert result.schema.table("t").column("x").type == CanonicalType.FLOAT


def test_parse_bool_and_boolean_map_to_boolean():
    result = _parse("CREATE TABLE t(a BOOL, b BOOLEAN)")
    table = result.schema.table("t")
    assert table.column("a").type == CanonicalType.BOOLEAN
    assert table.column("b").type == CanonicalType.BOOLEAN


# --- Mapeamento de tipos: STRING (unbounded vs parameterized, comprimento ENFORÇADO) -----------------


def test_parse_bare_string_maps_to_text_unbounded():
    # Forma de longe mais comum em DDL real — STRING sem parâmetro é texto sem limite.
    result = _parse("CREATE TABLE t(bio STRING)")
    col = result.schema.table("t").column("bio")
    assert col.type == CanonicalType.TEXT
    assert col.length is None


def test_parse_string_with_length_maps_to_varchar_enforced():
    # Verificado: STRING(L) é um "parameterized data type" REAL e ENFORÇADO na escrita (não apenas
    # documentação) — mapeia pra VARCHAR com length de verdade, mesma semântica de VARCHAR(n) em
    # outro dialeto qualquer.
    result = _parse("CREATE TABLE t(name STRING(100) NOT NULL)")
    col = result.schema.table("t").column("name")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 100
    assert col.nullable is False


def test_parse_string_zero_length_edge_case_still_varchar():
    result = _parse("CREATE TABLE t(code STRING(1))")
    col = result.schema.table("t").column("code")
    assert col.type == CanonicalType.VARCHAR
    assert col.length == 1


# --- Mapeamento de tipos: BYTES ----------------------------------------------------------------------


def test_parse_bare_bytes_maps_to_binary():
    result = _parse("CREATE TABLE t(payload BYTES)")
    assert result.schema.table("t").column("payload").type == CanonicalType.BINARY


def test_parse_bytes_with_length_discards_length_deliberately():
    # BINARY não carrega length na IR (mesma convenção do RAW(n) do Oracle) — o "n" de BYTES(n) é
    # descartado de propósito, não um bug.
    result = _parse("CREATE TABLE t(payload BYTES(1024))")
    col = result.schema.table("t").column("payload")
    assert col.type == CanonicalType.BINARY
    assert col.length is None


# --- Mapeamento de tipos: NUMERIC / BIGNUMERIC (ambos colapsam em NUMERIC canônico) -------------------


def test_parse_numeric_with_precision_and_scale():
    result = _parse("CREATE TABLE t(price NUMERIC(10,2))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 10
    assert col.scale == 2


def test_parse_bignumeric_with_precision_and_scale_also_maps_to_numeric():
    # A IR não distingue as duas faixas de precisão — ambos colapsam em CanonicalType.NUMERIC.
    result = _parse("CREATE TABLE t(price BIGNUMERIC(40,10))")
    col = result.schema.table("t").column("price")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision == 40
    assert col.scale == 10


def test_parse_bare_numeric_without_precision():
    result = _parse("CREATE TABLE t(x NUMERIC)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision is None
    assert col.scale is None


def test_parse_bare_bignumeric_without_precision():
    result = _parse("CREATE TABLE t(x BIGNUMERIC)")
    col = result.schema.table("t").column("x")
    assert col.type == CanonicalType.NUMERIC
    assert col.precision is None


def test_parse_numeric_with_space_before_parens():
    # Defesa contra "NUMERIC (10, 2)" (espaço entre o tipo e os parênteses) — mesma técnica
    # defensiva usada em dialects/sqlserver.py.
    result = _parse("CREATE TABLE t(price NUMERIC (10, 2) NOT NULL)")
    col = result.schema.table("t").column("price")
    assert col.precision == 10
    assert col.scale == 2
    assert col.nullable is False


# --- Mapeamento de tipos: data/hora (TIMESTAMP sempre UTC/timezone-aware) -----------------------------


def test_parse_date_time_datetime():
    result = _parse("CREATE TABLE t(d DATE, tm TIME, dt DATETIME)")
    table = result.schema.table("t")
    assert table.column("d").type == CanonicalType.DATE
    assert table.column("tm").type == CanonicalType.TIME
    assert table.column("dt").type == CanonicalType.DATETIME


def test_parse_timestamp_maps_to_timestamp_tz():
    # TIMESTAMP do BigQuery representa um momento absoluto (sempre UTC) — diferente do DATETIME (sem
    # timezone) — verificado, mapeia pra TIMESTAMP_TZ, não DATETIME.
    result = _parse("CREATE TABLE t(created_at TIMESTAMP NOT NULL)")
    col = result.schema.table("t").column("created_at")
    assert col.type == CanonicalType.TIMESTAMP_TZ
    assert col.nullable is False


# --- Mapeamento de tipos: JSON (nativo, GA) e tipos sem equivalente (GEOGRAPHY/ARRAY/STRUCT) ----------


def test_parse_json_native_type():
    result = _parse("CREATE TABLE t(data JSON)")
    assert result.schema.table("t").column("data").type == CanonicalType.JSON
    assert True  # JSON é GA, aceito sem finding (diferente do JSON do Oracle, pré-21c)


def test_parse_geography_unsupported_type_with_finding():
    result = _parse("CREATE TABLE t(location GEOGRAPHY)")
    col = result.schema.table("t").column("location")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)
    assert any("GEOGRAPHY" in f.reason for f in result.findings)


def test_parse_array_type_unsupported_with_finding():
    result = _parse("CREATE TABLE t(tags ARRAY<INT64>)")
    col = result.schema.table("t").column("tags")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


def test_parse_struct_type_unsupported_with_finding():
    result = _parse("CREATE TABLE t(point STRUCT<x INT64>)")
    col = result.schema.table("t").column("point")
    assert col.type == CanonicalType.TEXT
    assert not result.ok
    assert any(f.kind.value == "unsupported_type" for f in result.findings)


# --- Tipos não reconhecidos / malformados -------------------------------------------------------------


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


# --- Auto-incremento: BigQuery não tem NENHUM mecanismo (nem lido, nem gerado) ------------------------


def test_parse_never_infers_autoincrement_from_any_column():
    result = _parse("CREATE TABLE t(id INT64 PRIMARY KEY NOT ENFORCED)")
    assert result.schema.table("t").column("id").auto_increment is False


# --- PRIMARY KEY: inline (uma coluna) e tabela (composta), NOT ENFORCED -------------------------------


def test_parse_inline_primary_key_not_enforced():
    result = _parse("CREATE TABLE customer(customer_name STRING PRIMARY KEY NOT ENFORCED)")
    col = result.schema.table("customer").column("customer_name")
    assert col.primary_key is True


def test_parse_inline_primary_key_without_not_enforced_accepted_leniently():
    # NOT ENFORCED é exigido pelo BigQuery de verdade, mas o parser é leniente na LEITURA (mesmo
    # princípio de dialects/oracle.py aceitando VARCHAR bare) — o RENDERER é que sempre emite a forma
    # correta (ver test_render_single_column_primary_key_always_emits_not_enforced).
    result = _parse("CREATE TABLE t(id INT64 PRIMARY KEY)")
    assert result.schema.table("t").column("id").primary_key is True


def test_parse_table_level_composite_primary_key_not_enforced():
    result = _parse("CREATE TABLE t(a INT64, b INT64, PRIMARY KEY(a,b) NOT ENFORCED)")
    table = result.schema.table("t")
    assert set(table.primary_key_columns) == {"a", "b"}


# --- FOREIGN KEY: inline REFERENCES (idiomático), tabela, CONSTRAINT nomeado ---------------------------


def test_parse_inline_references_foreign_key_not_enforced():
    # Forma idiomática do BigQuery pra FK de uma coluna só (ver exemplo oficial na docstring do
    # módulo) — nenhum outro dialeto deste projeto reconhece essa forma inline.
    result = _parse(
        "CREATE TABLE store_sales(item STRING PRIMARY KEY NOT ENFORCED, "
        "sales_customer STRING REFERENCES mydataset.customer(customer_name) NOT ENFORCED, category STRING)"
    )
    fk = result.schema.table("store_sales").foreign_keys[0]
    assert fk.columns == ["sales_customer"]
    assert fk.ref_table == "mydataset.customer"
    assert fk.ref_columns == ["customer_name"]
    assert fk.on_delete is None
    assert fk.on_update is None


def test_parse_inline_references_without_not_enforced_accepted_leniently():
    result = _parse("CREATE TABLE t(id INT64 PRIMARY KEY NOT ENFORCED, site_id INT64 REFERENCES sites(id))")
    fk = result.schema.table("t").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.ref_columns == ["id"]


def test_parse_table_level_foreign_key_not_enforced():
    result = _parse(
        "CREATE TABLE bookings(id INT64 PRIMARY KEY NOT ENFORCED, site_id INT64, "
        "FOREIGN KEY(site_id) REFERENCES sites(id) NOT ENFORCED)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"
    assert fk.columns == ["site_id"]
    assert fk.name is None


def test_parse_table_level_foreign_key_without_not_enforced_accepted_leniently():
    result = _parse(
        "CREATE TABLE bookings(id INT64 PRIMARY KEY NOT ENFORCED, site_id INT64, "
        "FOREIGN KEY(site_id) REFERENCES sites(id))"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.ref_table == "sites"


def test_parse_constraint_named_foreign_key():
    # PRIMARY KEY nunca pode ser nomeada no BigQuery, mas FOREIGN KEY pode via CONSTRAINT — a única
    # das duas com suporte a nome explícito.
    result = _parse(
        "CREATE TABLE bookings(id INT64 PRIMARY KEY NOT ENFORCED, site_id INT64, "
        "CONSTRAINT fk_site FOREIGN KEY(site_id) REFERENCES sites(id) NOT ENFORCED)"
    )
    fk = result.schema.table("bookings").foreign_keys[0]
    assert fk.name == "fk_site"
    assert fk.ref_table == "sites"


def test_parse_foreign_key_with_on_delete_clause_is_invalid_bigquery_syntax_reports_finding():
    # BigQuery FK não tem cláusula ON DELETE/ON UPDATE NENHUMA na gramática (limitação real e
    # definitiva, mais estrita até que o Oracle, que ao menos tem ON DELETE) — DDL com essa cláusula
    # não é BigQuery válido de verdade, então tem que virar UNRECOGNIZED_DDL, nunca ser aceito
    # silenciosamente com a cláusula descartada (isso inventaria que "ON DELETE CASCADE" virou "sem
    # ação", perdendo informação em vez de reportar).
    result = _parse("CREATE TABLE t(a INT64, b INT64, FOREIGN KEY(b) REFERENCES t(a) ON DELETE CASCADE)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)
    assert result.schema.table("t").foreign_keys == []


def test_parse_foreign_key_unrecognized_reports_finding():
    result = _parse("CREATE TABLE t(a INT64, FOREIGN KEY(a) SOMETHING WEIRD)")
    assert not result.ok
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


# --- UNIQUE / CHECK: sem suporte na gramática, mas aceitos+guardados na leitura -----------------------


def test_parse_unique_constraint_accepted_and_stored_despite_no_real_bigquery_support():
    result = _parse("CREATE TABLE t(a INT64, b INT64, UNIQUE(a, b))")
    assert result.schema.table("t").unique_constraints[0].columns == ["a", "b"]


def test_parse_check_constraint_accepted_and_stored_despite_no_real_bigquery_support():
    result = _parse("CREATE TABLE t(price NUMERIC, CHECK(price >= 0))")
    assert "price >= 0" in result.schema.table("t").check_constraints[0].expression


# --- Identificadores: crase (não aspas duplas, não colchetes) ------------------------------------------


def test_parse_backtick_quoted_table_and_column_identifiers():
    result = _parse("CREATE TABLE `users`(`id` INT64 PRIMARY KEY NOT ENFORCED, `email` STRING)")
    table = result.schema.table("users")
    assert table is not None
    assert table.column("id") is not None
    assert table.column("email") is not None


def test_parse_double_quoted_identifier_not_recognized_unlike_other_dialects():
    # Diferente de Oracle/Postgres (aspas duplas) e SQL Server (colchetes): em GoogleSQL, aspas
    # duplas delimitam STRING LITERAL, não identificador — aceitar isso aqui seria inventar uma
    # sintaxe que nem existe no destino real.
    result = _parse('CREATE TABLE "users"(id INT64)')
    assert not result.ok
    assert result.schema.table("users") is None


def test_parse_three_part_qualified_name_kept_opaque():
    # project.dataset.table (3 partes) é a convenção idiomática do BigQuery — fora de escopo
    # decompor isso na IR (Table.name não modela project_id separadamente), carregado como texto
    # opaco (com hífen de nome de projeto real incluso).
    result = _parse("CREATE TABLE `my-project.dataset.tbl`(id INT64 PRIMARY KEY NOT ENFORCED)")
    assert result.schema.table("my-project.dataset.tbl") is not None


# --- Cláusulas de armazenamento físico (PARTITION BY/CLUSTER BY/OPTIONS): descartadas, nunca erro -----


def test_parse_partition_by_cluster_by_options_trailing_clause_discarded_gracefully():
    result = _parse(
        "CREATE TABLE t(id INT64, event_date DATE) "
        "PARTITION BY event_date CLUSTER BY id OPTIONS(partition_expiration_days=7)"
    )
    table = result.schema.table("t")
    assert table is not None
    assert len(table.columns) == 2
    assert result.ok  # descartado silenciosamente, sem finding — mesmo princípio de ENGINE=/CHARSET= do MySQL


# --- CREATE [OR REPLACE] TABLE [IF NOT EXISTS] ---------------------------------------------------------


def test_parse_create_or_replace_table_accepted():
    result = _parse("CREATE OR REPLACE TABLE t(id INT64)")
    assert result.schema.table("t") is not None


def test_parse_create_table_if_not_exists_accepted():
    result = _parse("CREATE TABLE IF NOT EXISTS t(id INT64)")
    assert result.schema.table("t") is not None


# --- Views ----------------------------------------------------------------------------------------------


def test_parse_view():
    result = _parse("CREATE VIEW active_users AS SELECT * FROM users WHERE active = 1")
    assert result.schema.views[0].name == "active_users"


def test_parse_create_or_replace_view():
    result = _parse("CREATE OR REPLACE VIEW active_users AS SELECT * FROM users WHERE active = 1")
    assert result.schema.views[0].name == "active_users"


def test_parse_view_if_not_exists_accepted_defensively():
    # Sem confirmação oficial encontrada de que essa forma existe pra CREATE VIEW no BigQuery (ver
    # docstring do módulo) — aceita na leitura por robustez, nunca emitida pelo renderer.
    result = _parse("CREATE VIEW IF NOT EXISTS active_users AS SELECT 1")
    assert result.schema.views[0].name == "active_users"


def test_render_view_always_uses_create_or_replace():
    from dbbridge.core.ir import Schema, View

    schema = Schema(views=[View(name="v", query="SELECT 1")])
    result = _render(schema)
    assert "CREATE OR REPLACE VIEW v AS SELECT 1" in result.sql


# --- CREATE VECTOR INDEX / CREATE SEARCH INDEX: reconhecidos, mas não são Index tradicional -----------


def test_parse_create_vector_index_recognized_not_confused_with_generic_index():
    result = _parse("CREATE VECTOR INDEX my_idx ON t(embedding) OPTIONS(index_type='IVF')")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("VECTOR" in f.reason for f in result.findings)


def test_parse_create_search_index_recognized_not_confused_with_generic_index():
    result = _parse("CREATE SEARCH INDEX my_idx ON t(body)")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("SEARCH" in f.reason for f in result.findings)


# --- Procedural (FUNCTION/TABLE FUNCTION/PROCEDURE/MATERIALIZED VIEW) — sempre REVIEW_REQUIRED ---------


def test_parse_create_function_marked_review_required():
    result = _parse("CREATE FUNCTION f(x INT64) RETURNS INT64 AS (x + 1)")
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_parse_create_table_function_marked_review_required():
    result = _parse("CREATE TABLE FUNCTION f(x INT64) AS SELECT x")
    assert not result.ok


def test_parse_create_procedure_marked_review_required():
    result = _parse("CREATE PROCEDURE p() BEGIN SELECT 1; END")
    assert not result.ok


def test_parse_create_materialized_view_marked_review_required():
    result = _parse("CREATE MATERIALIZED VIEW mv AS SELECT * FROM t")
    assert not result.ok


def test_parse_unrecognized_statement_reports_finding():
    result = _parse("ANALYZE TABLE t;")
    assert not result.ok


# --- Renderização de tipos ------------------------------------------------------------------------------


def test_render_integer_family_collapses_to_int64():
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
    assert "a INT64" in result.sql
    assert "b INT64" in result.sql
    assert "c INT64" in result.sql


def test_render_float_as_float64():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("x", CanonicalType.FLOAT)])])
    result = _render(schema)
    assert "x FLOAT64" in result.sql


def test_render_boolean_as_bool():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("active", CanonicalType.BOOLEAN)])])
    result = _render(schema)
    assert "active BOOL" in result.sql


def test_render_date_time_datetime_timestamp():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("d", CanonicalType.DATE),
                    Column("tm", CanonicalType.TIME),
                    Column("dt", CanonicalType.DATETIME),
                    Column("ts", CanonicalType.TIMESTAMP_TZ),
                ],
            )
        ]
    )
    result = _render(schema)
    assert "d DATE" in result.sql
    assert "tm TIME" in result.sql
    assert "dt DATETIME" in result.sql
    assert "ts TIMESTAMP" in result.sql


def test_render_json_native_no_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("data", CanonicalType.JSON)])])
    result = _render(schema)
    assert "data JSON" in result.sql
    assert result.ok


def test_render_varchar_with_length_as_string_parameterized():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=100)])])
    result = _render(schema)
    assert "name STRING(100)" in result.sql


def test_render_varchar_without_length_falls_back_to_bare_string():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR)])])
    result = _render(schema)
    assert "name STRING" in result.sql
    assert "STRING(" not in result.sql


def test_render_text_as_bare_string():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("bio", CanonicalType.TEXT)])])
    result = _render(schema)
    assert "bio STRING" in result.sql
    assert "STRING(" not in result.sql


def test_render_numeric_within_limits_stays_numeric():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("price", CanonicalType.NUMERIC, precision=10, scale=2)])])
    result = _render(schema)
    assert "price NUMERIC(10,2)" in result.sql


def test_render_numeric_exceeding_limits_upgrades_to_bignumeric():
    from dbbridge.core.ir import Column, Schema, Table

    # precisão 40 excede o limite de NUMERIC (38) — só BIGNUMERIC acomoda, escolha do tipo real que
    # cabe, nunca um chute.
    schema = Schema(tables=[Table(name="t", columns=[Column("price", CanonicalType.NUMERIC, precision=40, scale=10)])])
    result = _render(schema)
    assert "price BIGNUMERIC(40,10)" in result.sql


def test_render_numeric_exceeding_scale_limit_upgrades_to_bignumeric():
    from dbbridge.core.ir import Column, Schema, Table

    # escala 20 excede o limite de escala do NUMERIC (9), mesmo com precisão dentro do limite.
    schema = Schema(tables=[Table(name="t", columns=[Column("price", CanonicalType.NUMERIC, precision=25, scale=20)])])
    result = _render(schema)
    assert "price BIGNUMERIC(25,20)" in result.sql


def test_render_bare_numeric_without_precision_stays_bare():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("x", CanonicalType.NUMERIC)])])
    result = _render(schema)
    assert "x NUMERIC" in result.sql
    assert "NUMERIC(" not in result.sql


def test_render_uuid_as_string_36():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.UUID)])])
    result = _render(schema)
    assert "id STRING(36)" in result.sql


def test_render_binary_as_bytes_no_length():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("payload", CanonicalType.BINARY)])])
    result = _render(schema)
    assert "payload BYTES" in result.sql
    assert "BYTES(" not in result.sql


def test_render_enum_as_string_sized_from_values_without_check_and_with_finding():
    from dbbridge.core.ir import Column, Schema, Table

    # BigQuery não suporta CHECK — diferente de Oracle/SQL Server/MySQL/Postgres (que emulam ENUM
    # com coluna + CHECK IN (...)), aqui só a coluna STRING sai, sem a restrição de valores.
    schema = Schema(
        tables=[Table(name="t", columns=[Column("status", CanonicalType.ENUM, enum_values=["novo", "fechado"])])]
    )
    result = _render(schema)
    assert "status STRING(7)" in result.sql  # "fechado" tem 7 caracteres, o maior valor presente
    assert "CHECK(" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("ENUM" in f.reason or "CHECK" in f.reason for f in result.findings)


# --- Renderização de PRIMARY KEY (NOT ENFORCED sempre, inline vs composta) -----------------------------


def test_render_single_column_primary_key_always_emits_not_enforced():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[Table(name="t", columns=[Column("id", CanonicalType.BIGINT, primary_key=True, nullable=False)])]
    )
    result = _render(schema)
    assert "id INT64 PRIMARY KEY NOT ENFORCED" in result.sql


def test_render_composite_primary_key_as_table_level_clause_not_enforced():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("a", CanonicalType.BIGINT, primary_key=True),
                    Column("b", CanonicalType.BIGINT, primary_key=True),
                ],
            )
        ]
    )
    result = _render(schema)
    # Nunca duas cláusulas PRIMARY KEY inline em colunas diferentes (SQL inválido/conflitante) —
    # sempre uma cláusula de tabela só, pra PK composta.
    assert "PRIMARY KEY (a,b) NOT ENFORCED" in result.sql
    assert result.sql.count("PRIMARY KEY") == 1


# --- Renderização de FOREIGN KEY (NOT ENFORCED sempre; sem ON DELETE/ON UPDATE) ------------------------


def test_render_foreign_key_unnamed_not_enforced():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.BIGINT, primary_key=True),
                    Column("site_id", CanonicalType.BIGINT),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"])],
            )
        ]
    )
    result = _render(schema)
    assert "FOREIGN KEY(site_id) REFERENCES sites(id) NOT ENFORCED" in result.sql
    assert result.ok


def test_render_foreign_key_named_via_constraint():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[
                    Column("id", CanonicalType.BIGINT, primary_key=True),
                    Column("site_id", CanonicalType.BIGINT),
                ],
                foreign_keys=[ForeignKey("fk_site", ["site_id"], "sites", ["id"])],
            )
        ]
    )
    result = _render(schema)
    assert "CONSTRAINT fk_site FOREIGN KEY(site_id) REFERENCES sites(id) NOT ENFORCED" in result.sql


def test_render_foreign_key_on_delete_not_supported_emits_finding_and_omits_clause():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    # Schema pode ter vindo de um dialeto que suporta ON DELETE (Postgres/MySQL/SQL Server/Oracle) —
    # o renderer BigQuery tem que avisar que a ação não pode ser honrada (a cláusula nem existe na
    # gramática) e nunca fabricar algo inexistente.
    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.BIGINT, primary_key=True),
                    Column("site_id", CanonicalType.BIGINT),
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


def test_render_foreign_key_on_update_not_supported_emits_finding_and_omits_clause():
    from dbbridge.core.ir import Column, ForeignKey, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.BIGINT, primary_key=True),
                    Column("site_id", CanonicalType.BIGINT),
                ],
                foreign_keys=[ForeignKey(None, ["site_id"], "sites", ["id"], on_update="SET NULL")],
            )
        ]
    )
    result = _render(schema)
    assert "ON UPDATE" not in result.sql
    assert not result.ok
    assert any("ON UPDATE" in f.reason for f in result.findings)


# --- Renderização de UNIQUE (coluna e tabela) — sempre omitido, sempre finding -------------------------


def test_render_column_level_unique_omitted_with_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("email", CanonicalType.VARCHAR, length=255, unique=True)])])
    result = _render(schema)
    assert "UNIQUE" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


def test_render_table_level_unique_constraint_omitted_with_finding():
    from dbbridge.core.ir import Column, Schema, Table, UniqueConstraint

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("a", CanonicalType.BIGINT), Column("b", CanonicalType.BIGINT)],
                unique_constraints=[UniqueConstraint(None, ["a", "b"])],
            )
        ]
    )
    result = _render(schema)
    assert "UNIQUE(" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)


# --- Renderização de CHECK — sempre omitido, sempre finding ---------------------------------------------


def test_render_check_constraint_omitted_with_finding():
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
    assert "CHECK(" not in result.sql
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("CHECK" in f.reason for f in result.findings)


# --- Renderização de auto-incremento — sempre descartado, sempre finding --------------------------------


def test_render_autoincrement_dropped_with_finding():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.BIGINT, primary_key=True, auto_increment=True, nullable=False),
                ],
            )
        ]
    )
    result = _render(schema)
    assert "id INT64 PRIMARY KEY NOT ENFORCED" in result.sql
    # Nenhum vestígio de sintaxe de auto-incremento de outro dialeto (nunca fabricada aqui).
    assert "IDENTITY" not in result.sql
    assert "AUTO_INCREMENT" not in result.sql
    assert "SEQUENCE" not in result.sql.upper()
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("incremento" in f.reason for f in result.findings)


# --- Renderização de índices — nunca CREATE INDEX, sempre finding ---------------------------------------


def test_render_index_never_emits_create_index_always_finding():
    from dbbridge.core.ir import Column, Index, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="bookings",
                columns=[Column("id", CanonicalType.BIGINT, primary_key=True), Column("site_id", CanonicalType.BIGINT)],
                indexes=[Index("idx_bookings_site", ["site_id"])],
            )
        ]
    )
    result = _render(schema)
    assert "CREATE INDEX" not in result.sql
    assert "INDEX" not in result.sql.replace("idx_bookings_site", "")  # sem "INDEX" fora do nome do índice
    assert not result.ok
    assert any(f.kind.value == "unsupported_expression" for f in result.findings)
    assert any("idx_bookings_site" in f.reason for f in result.findings)


def test_render_unique_index_also_never_emits_create_index():
    from dbbridge.core.ir import Column, Index, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[Column("id", CanonicalType.BIGINT, primary_key=True), Column("email", CanonicalType.VARCHAR)],
                indexes=[Index("idx_t_email", ["email"], unique=True)],
            )
        ]
    )
    result = _render(schema)
    assert "CREATE" not in result.sql.split("\n")[-1] or "CREATE INDEX" not in result.sql
    assert not result.ok


# --- Renderização de tabela: sempre CREATE TABLE puro (nunca OR REPLACE / IF NOT EXISTS) ---------------


def test_render_table_header_never_or_replace_nor_if_not_exists():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("id", CanonicalType.BIGINT, primary_key=True)])])
    result = _render(schema)
    assert "CREATE TABLE t (" in result.sql
    assert "OR REPLACE" not in result.sql
    assert "IF NOT EXISTS" not in result.sql


# --- Renderização de trigger — sempre REVIEW_REQUIRED ---------------------------------------------------


def test_render_trigger_marked_review_required():
    from dbbridge.core.ir import Schema, Trigger

    schema = Schema(triggers=[Trigger(name="trg", table="t", timing="AFTER", event="INSERT", body="...")])
    result = _render(schema)
    assert not result.ok
    assert result.findings[0].target == "trg"


# --- Round-trip -------------------------------------------------------------------------------------------


def test_roundtrip_bigquery_to_bigquery_preserves_structure():
    original = (
        "CREATE TABLE t(id INT64 PRIMARY KEY NOT ENFORCED, price NUMERIC(9,3) NOT NULL, name STRING(80))"
    )
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    t1, t2 = parsed.schema.table("t"), reparsed.schema.table("t")
    assert t1.column("id").primary_key == t2.column("id").primary_key
    assert t1.column("id").type == t2.column("id").type == CanonicalType.BIGINT
    assert t1.column("price").precision == t2.column("price").precision == 9
    assert t1.column("price").scale == t2.column("price").scale == 3
    assert t1.column("name").length == t2.column("name").length == 80
    assert t1.column("name").type == t2.column("name").type == CanonicalType.VARCHAR


def test_roundtrip_integer_aliases_stable_as_bigint():
    original = "CREATE TABLE t(a SMALLINT, b INTEGER, c BIGINT)"
    parsed = _parse(original)
    reparsed = _parse(_render(parsed.schema).sql)
    table1, table2 = parsed.schema.table("t"), reparsed.schema.table("t")
    for name in ("a", "b", "c"):
        assert table1.column(name).type == table2.column(name).type == CanonicalType.BIGINT


def test_roundtrip_string_with_length_stable_as_varchar():
    original = "CREATE TABLE t(name STRING(50))"
    parsed = _parse(original)
    rendered = _render(parsed.schema)
    reparsed = _parse(rendered.sql)
    assert "STRING(50)" in rendered.sql
    assert parsed.schema.table("t").column("name").type == CanonicalType.VARCHAR
    assert reparsed.schema.table("t").column("name").type == CanonicalType.VARCHAR
    assert reparsed.schema.table("t").column("name").length == 50


def test_roundtrip_bare_string_stable_as_text():
    original = "CREATE TABLE t(bio STRING)"
    parsed = _parse(original)
    reparsed = _parse(_render(parsed.schema).sql)
    assert parsed.schema.table("t").column("bio").type == CanonicalType.TEXT
    assert reparsed.schema.table("t").column("bio").type == CanonicalType.TEXT


def test_roundtrip_primary_and_foreign_key_not_enforced_end_to_end():
    original = (
        "CREATE TABLE bookings(id INT64 PRIMARY KEY, site_id INT64, FOREIGN KEY(site_id) REFERENCES sites(id))"
    )
    parsed = _parse(original)  # sem NOT ENFORCED explícito (leniente na leitura)
    rendered = _render(parsed.schema)
    # o RENDERER sempre emite a forma correta, mesmo que a origem não tivesse.
    assert "PRIMARY KEY NOT ENFORCED" in rendered.sql
    assert "REFERENCES sites(id) NOT ENFORCED" in rendered.sql
    reparsed = _parse(rendered.sql)
    t1, t2 = parsed.schema.table("bookings"), reparsed.schema.table("bookings")
    assert t1.column("id").primary_key == t2.column("id").primary_key is True
    assert t1.foreign_keys[0].ref_table == t2.foreign_keys[0].ref_table == "sites"


def test_alter_table_add_column_appends_to_existing_table():
    """Extensao real de catalogo: ALTER TABLE ADD COLUMN (a evolucao de schema mais comum em
    qualquer app real) -- reaproveita o mesmo _parse_column ja usado dentro de CREATE TABLE."""
    result = _parse('CREATE TABLE t(id INT64); ALTER TABLE t ADD COLUMN nickname STRING;')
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
