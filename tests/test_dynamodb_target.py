"""Testes do renderer real de tabela DynamoDB (`dbbridge.automation.dynamodb_target`) — mesmo
estilo de `tests/test_nosql_target_renderers.py::TestKeyValueTarget`: `UniversalBlueprint` real via
`plan_schema_transition`, nunca uma estrutura de teste inventada a parte."""

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.dynamodb_target import render_dynamodb_schema
from dbbridge.automation.planner import plan_schema_transition


def _blueprint_for(sql):
    return plan_schema_transition(sql, "sqlite", "dynamodb", "key_value").blueprint


class TestDynamoDBTarget:
    def test_simple_entity_gets_partition_key_only(self):
        bp = _blueprint_for("CREATE TABLE widgets(id INTEGER PRIMARY KEY, name TEXT)")
        r = render_dynamodb_schema(bp)
        spec = next(t for t in r.tables if t.entity == "widgets")
        assert spec.partition_key == "id"
        assert spec.partition_key_value_pattern == "WIDGET#{id}"
        assert spec.sort_key is None
        assert spec.sort_key_value_pattern is None
        assert spec.global_secondary_indexes == []

    def test_composite_primary_key_suggests_sort_key_from_existing_hierarchy(self):
        sql = "CREATE TABLE order_items(order_id INTEGER, line_no INTEGER, qty INTEGER, PRIMARY KEY(order_id, line_no))"
        bp = _blueprint_for(sql)
        r = render_dynamodb_schema(bp)
        spec = next(t for t in r.tables if t.entity == "order_items")
        assert spec.partition_key == "order_id"
        assert spec.sort_key == "line_no"
        assert spec.sort_key_value_pattern == "{line_no}"
        assert "composta" in spec.reason

    def test_foreign_key_relationship_suggests_gsi(self):
        sql = (
            "CREATE TABLE customers(id INTEGER PRIMARY KEY); "
            "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, "
            "FOREIGN KEY(customer_id) REFERENCES customers(id))"
        )
        bp = _blueprint_for(sql)
        r = render_dynamodb_schema(bp)
        spec = next(t for t in r.tables if t.entity == "orders")
        assert len(spec.global_secondary_indexes) == 1
        gsi = spec.global_secondary_indexes[0]
        assert gsi.partition_key == "customer_id"
        assert gsi.source_relationship == "orders.customer_id -> customers"
        assert gsi.consistency == "eventual"
        assert "eventualmente consistente" in gsi.reason

    def test_foreign_key_gsi_prefers_date_like_field_as_sort_key(self):
        sql = (
            "CREATE TABLE customers(id INTEGER PRIMARY KEY); "
            "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, created_at TEXT, "
            "FOREIGN KEY(customer_id) REFERENCES customers(id))"
        )
        bp = _blueprint_for(sql)
        r = render_dynamodb_schema(bp)
        spec = next(t for t in r.tables if t.entity == "orders")
        gsi = spec.global_secondary_indexes[0]
        assert gsi.sort_key == "created_at"

    def test_foreign_key_matching_partition_key_does_not_duplicate_gsi(self):
        # tabela de extensao 1:1 — a FK EH a propria partition key, consultar pela partition key da
        # tabela base ja resolve "todos os filhos do pai X"; GSI adicional seria redundante.
        sql = (
            "CREATE TABLE users(id INTEGER PRIMARY KEY); "
            "CREATE TABLE profiles(user_id INTEGER PRIMARY KEY, bio TEXT, "
            "FOREIGN KEY(user_id) REFERENCES users(id))"
        )
        bp = _blueprint_for(sql)
        r = render_dynamodb_schema(bp)
        spec = next(t for t in r.tables if t.entity == "profiles")
        assert spec.global_secondary_indexes == []

    def test_entity_without_primary_key_is_blocked_not_guessed(self):
        bp = _blueprint_for("CREATE TABLE logs(message TEXT)")
        r = render_dynamodb_schema(bp)
        assert "logs" in r.tables_blocked
        assert not any(t.entity == "logs" for t in r.tables)
        assert any("sem primary key" in w and "manual_review" in w for w in r.warnings)

    def test_large_value_field_gets_400kb_item_size_warning(self):
        bp = _blueprint_for("CREATE TABLE documents(id INTEGER PRIMARY KEY, payload JSON)")
        r = render_dynamodb_schema(bp)
        spec = next(t for t in r.tables if t.entity == "documents")
        assert "400 KB" in spec.reason

    def test_output_is_always_manual_review_never_final(self):
        bp = _blueprint_for("CREATE TABLE widgets(id INTEGER PRIMARY KEY)")
        r = render_dynamodb_schema(bp)
        assert any("manual_review" in w for w in r.warnings)
        assert all(t.manual_review for t in r.tables)
