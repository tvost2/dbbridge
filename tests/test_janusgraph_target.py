"""Testes do renderer real de schema JanusGraph: gera Gremlin de verdade (Management System API) a
partir do mesmo `UniversalBlueprint` que `graph_target.py` (Neo4j) ja usa -- mesmo estilo de teste
de `TestGraphTarget` em `test_nosql_target_renderers.py` (ver `_blueprint_for`)."""

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.janusgraph_target import render_janusgraph_schema
from dbbridge.automation.planner import plan_schema_transition


def _blueprint_for(sql, target, model):
    return plan_schema_transition(sql, "sqlite", target, target_model=model).blueprint


class TestVertexAndPropertySchema:
    def test_generates_vertex_label_property_keys_and_unique_composite_index(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)", "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert "User" in r.vertex_labels
        assert "makeVertexLabel('User')" in r.gremlin
        assert "id" in r.property_keys and "name" in r.property_keys
        assert "makePropertyKey('id').dataType(Integer.class)" in r.gremlin
        assert "makePropertyKey('name').dataType(String.class)" in r.gremlin
        assert "buildIndex('users_id_composite', Vertex.class).addKey(id).unique().buildCompositeIndex();" in r.gremlin

    def test_table_without_primary_key_produces_warning_not_guess(self):
        bp = _blueprint_for("CREATE TABLE logs(message TEXT)", "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert any("sem chave primaria" in w for w in r.warnings)
        assert "buildCompositeIndex" not in r.gremlin

    def test_output_opens_management_and_commits(self):
        bp = _blueprint_for("CREATE TABLE users(id INTEGER PRIMARY KEY)", "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert r.gremlin.startswith("mgmt = graph.openManagement();")
        assert r.gremlin.strip().endswith("mgmt.commit();")


class TestForeignKeyBecomesEdgeLabel:
    def test_foreign_key_becomes_edge_label_with_many_to_one_multiplicity(self):
        sql = (
            "CREATE TABLE sites(id INTEGER PRIMARY KEY); "
            "CREATE TABLE users(id INTEGER PRIMARY KEY, site_id INTEGER, FOREIGN KEY(site_id) REFERENCES sites(id))"
        )
        bp = _blueprint_for(sql, "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert "HAS_SITE" in r.edge_labels
        assert "makeEdgeLabel('HAS_SITE').multiplicity(MANY2ONE).make();" in r.gremlin
        assert "addE('HAS_SITE')" in r.gremlin  # comentario sobre carga de dados, nao DDL de aresta


class TestGlobalPropertyKeyConflict:
    def test_conflicting_type_for_same_property_name_across_entities_is_flagged_not_overwritten(self):
        sql = "CREATE TABLE a(id INTEGER PRIMARY KEY, code TEXT); CREATE TABLE b(id INTEGER PRIMARY KEY, code INTEGER)"
        bp = _blueprint_for(sql, "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert r.gremlin.count("makePropertyKey('code')") == 1
        assert any("GLOBAIS" in w or "globais" in w.lower() for w in r.warnings)


class TestTypeMappingHonesty:
    def test_arbitrary_precision_numeric_falls_back_to_object_with_warning(self):
        bp = _blueprint_for("CREATE TABLE prices(id INTEGER PRIMARY KEY, amount NUMERIC)", "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert "makePropertyKey('amount').dataType(Object.class)" in r.gremlin
        assert any("BigDecimal" in w for w in r.warnings)

    def test_uuid_maps_natively(self):
        # UUID nao e um tipo reconhecido pelo dialeto sqlite (sem keyword UUID no SQLite real) --
        # usa postgres como origem aqui especificamente pra exercitar CanonicalType.UUID de verdade.
        plan = plan_schema_transition(
            "CREATE TABLE t(id INTEGER PRIMARY KEY, ext_id UUID)", "postgres", "janusgraph", target_model="graph"
        )
        r = render_janusgraph_schema(plan.blueprint)
        assert "makePropertyKey('ext_id').dataType(UUID.class)" in r.gremlin


class TestMixedIndexNeverAssumed:
    def test_secondary_index_becomes_composite_index_never_mixed_index(self):
        sql = "CREATE TABLE products(id INTEGER PRIMARY KEY, name TEXT); CREATE INDEX idx_products_name ON products(name)"
        bp = _blueprint_for(sql, "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert "buildMixedIndex" not in r.gremlin
        assert "buildCompositeIndex" in r.gremlin
        assert any("backend" in w.lower() and "Elasticsearch" in w for w in r.warnings)

    def test_no_warning_about_index_backend_when_no_index_generated_at_all(self):
        bp = _blueprint_for("CREATE TABLE logs(message TEXT)", "janusgraph", "graph")
        r = render_janusgraph_schema(bp)
        assert not any("backend" in w.lower() for w in r.warnings)
