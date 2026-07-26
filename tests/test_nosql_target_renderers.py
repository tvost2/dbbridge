"""Testes dos renderers NoSQL reais: Cypher (Neo4j), CQL (Cassandra), mapping ES/OpenSearch, e
schema-as-code Redis — cada um gera saida real e testavel a partir do mesmo `UniversalBlueprint`
que o resto do projeto ja usa (nunca uma estrutura nova so pra esses 4)."""

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.graph_target import render_graph_schema
from dbbridge.automation.key_value_target import render_key_value_schema
from dbbridge.automation.planner import plan_schema_transition
from dbbridge.automation.search_target import render_search_index_mappings
from dbbridge.automation.wide_column_target import render_wide_column_schema


def _blueprint_for(sql, target, model):
    return plan_schema_transition(sql, "sqlite", target, target_model=model).blueprint


class TestGraphTarget:
    def test_generates_uniqueness_constraint_per_primary_key(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)", "neo4j", "graph")
        r = render_graph_schema(bp)
        assert "CREATE CONSTRAINT users_id_unique" in r.cypher
        assert "User" in r.node_labels

    def test_foreign_key_becomes_typed_relationship_comment(self):
        sql = (
            "CREATE TABLE sites(id INTEGER PRIMARY KEY); "
            "CREATE TABLE users(id INTEGER PRIMARY KEY, site_id INTEGER, FOREIGN KEY(site_id) REFERENCES sites(id))"
        )
        bp = _blueprint_for(sql, "neo4j", "graph")
        r = render_graph_schema(bp)
        assert "HAS_SITE" in r.relationship_types
        assert "aresta tipada" in r.cypher

    def test_table_without_primary_key_produces_warning_not_guess(self):
        bp = _blueprint_for("CREATE TABLE logs(message TEXT)", "neo4j", "graph")
        r = render_graph_schema(bp)
        assert any("sem chave primaria" in w for w in r.warnings)
        assert "CREATE CONSTRAINT" not in r.cypher


class TestWideColumnTarget:
    def test_generates_partition_key_from_primary_key(self):
        bp = _blueprint_for("CREATE TABLE events(id INTEGER PRIMARY KEY, payload TEXT)", "cassandra", "wide_column")
        r = render_wide_column_schema(bp)
        assert "events" in r.tables_rendered
        assert "PRIMARY KEY ((id))" in r.cql

    def test_table_without_primary_key_is_blocked_not_guessed(self):
        bp = _blueprint_for("CREATE TABLE logs(message TEXT)", "cassandra", "wide_column")
        r = render_wide_column_schema(bp)
        assert "logs" in r.tables_blocked
        assert r.cql == ""

    def test_foreign_key_produces_denormalization_warning(self):
        sql = (
            "CREATE TABLE sites(id INTEGER PRIMARY KEY); "
            "CREATE TABLE users(id INTEGER PRIMARY KEY, site_id INTEGER, FOREIGN KEY(site_id) REFERENCES sites(id))"
        )
        bp = _blueprint_for(sql, "cassandra", "wide_column")
        r = render_wide_column_schema(bp)
        assert any("JOIN nativo" in w for w in r.warnings)


class TestSearchTarget:
    def test_text_field_gets_keyword_subfield_for_aggregation(self):
        bp = _blueprint_for("CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT)", "elasticsearch", "search")
        r = render_search_index_mappings(bp)
        props = r.mappings["products"]["mappings"]["properties"]
        assert props["name"]["type"] == "text"
        assert props["name"]["fields"]["keyword"]["type"] == "keyword"
        assert props["id"]["type"] == "integer"

    def test_scaled_float_gets_scaling_factor_from_real_numeric_scale(self):
        """`scaling_factor` e obrigatorio pro mapping `scaled_float` -- sem ele, a criacao do
        indice falha de verdade contra um servidor real (`mapper_parsing_exception: Field
        [scaling_factor] is required`, verificado empiricamente ao integrar
        `automation/opensearch_execution.py`). Nunca descoberto antes porque nenhum teste
        aplicava o mapping contra um servidor de verdade."""
        bp = _blueprint_for(
            "CREATE TABLE orders(id INTEGER PRIMARY KEY, total NUMERIC(10,2))", "elasticsearch", "search"
        )
        r = render_search_index_mappings(bp)
        props = r.mappings["orders"]["mappings"]["properties"]
        assert props["total"]["type"] == "scaled_float"
        assert props["total"]["scaling_factor"] == 100
        assert not any("assumindo" in w for w in r.warnings)

    def test_scaled_float_without_declared_scale_defaults_with_explicit_warning(self):
        bp = _blueprint_for("CREATE TABLE orders(id INTEGER PRIMARY KEY, total NUMERIC)", "elasticsearch", "search")
        r = render_search_index_mappings(bp)
        props = r.mappings["orders"]["mappings"]["properties"]
        assert props["total"]["type"] == "scaled_float"
        assert props["total"]["scaling_factor"] == 100
        assert any("assumindo" in w for w in r.warnings)


class TestKeyValueTarget:
    def test_session_like_entity_suggests_hash_with_ttl(self):
        bp = _blueprint_for("CREATE TABLE user_sessions(id INTEGER PRIMARY KEY, token TEXT)", "redis", "key_value")
        r = render_key_value_schema(bp)
        spec = next(k for k in r.keys if k.entity == "user_sessions")
        assert spec.structure == "hash"
        assert spec.ttl_suggested is True

    def test_ranking_like_entity_suggests_sorted_set(self):
        bp = _blueprint_for("CREATE TABLE leaderboard(id INTEGER PRIMARY KEY, score INTEGER)", "redis", "key_value")
        r = render_key_value_schema(bp)
        spec = next(k for k in r.keys if k.entity == "leaderboard")
        assert spec.structure == "sorted_set"

    def test_unrecognized_entity_falls_back_to_generic_hash_never_a_guess(self):
        bp = _blueprint_for("CREATE TABLE widgets(id INTEGER PRIMARY KEY)", "redis", "key_value")
        r = render_key_value_schema(bp)
        spec = next(k for k in r.keys if k.entity == "widgets")
        assert spec.structure == "hash"
        assert "sem heuristica" in spec.reason

    def test_output_is_always_manual_review_never_final(self):
        bp = _blueprint_for("CREATE TABLE t(id INTEGER PRIMARY KEY)", "redis", "key_value")
        r = render_key_value_schema(bp)
        assert any("manual_review" in w for w in r.warnings)
