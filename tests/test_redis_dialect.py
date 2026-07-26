"""Testes do dialeto Redis (`dialects/redis.py`) contra um Redis DE VERDADE (DB numerado 15
isolado, ver `redis_client`/`redis_uri` em `conftest.py`) — nunca um mock, mesma disciplina do
resto do projeto (Neo4j/Cassandra/OpenSearch/MongoDB real nos outros dialetos)."""

import pytest

from dbbridge import dialects  # noqa: F401 - garante parsers/renderers registrados
from dbbridge.core.parser import get_parser
from dbbridge.core.types import Ambiguity
from dbbridge.dialects.redis import RedisSourceConnection, infer_schema_from_redis

pytestmark = pytest.mark.redis


def test_hash_keys_infer_columns_from_union_of_fields(redis_client):
    redis_client.hset("user:1", mapping={"name": "Joao", "email": "joao@x.com"})
    redis_client.hset("user:2", mapping={"name": "Maria", "email": "maria@x.com", "phone": "123"})

    schema, findings = infer_schema_from_redis(redis_client)

    user_table = schema.table("user")
    assert user_table is not None
    col_names = {c.name for c in user_table.columns}
    assert col_names == {"id", "name", "email", "phone"}
    id_col = user_table.column("id")
    assert id_col is not None and id_col.primary_key is True
    assert findings == []


def test_string_keys_infer_single_value_column(redis_client):
    redis_client.set("counter:visits", "42")
    redis_client.set("counter:signups", "7")

    schema, findings = infer_schema_from_redis(redis_client)

    table = schema.table("counter")
    assert table is not None
    assert {c.name for c in table.columns} == {"id", "value"}
    assert findings == []


def test_key_without_colon_falls_into_root_keys_table(redis_client):
    redis_client.set("standalone", "x")

    schema, _ = infer_schema_from_redis(redis_client)

    assert schema.table("_root_keys") is not None


def test_list_type_has_no_column_equivalent_and_is_reported(redis_client):
    redis_client.rpush("queue:jobs", "a", "b", "c")

    schema, findings = infer_schema_from_redis(redis_client)

    table = schema.table("queue")
    assert table is not None
    assert [c.name for c in table.columns] == ["id"]
    assert any(f.kind == Ambiguity.UNSUPPORTED_EXPRESSION for f in findings)


def test_mixed_type_prefix_is_reported_as_ambiguous(redis_client):
    redis_client.set("session:aaa", "opaque")
    redis_client.hset("session:bbb", mapping={"user_id": "1"})

    _, findings = infer_schema_from_redis(redis_client)

    assert any(f.kind == Ambiguity.AMBIGUOUS_DEFAULT for f in findings)


def test_empty_redis_produces_empty_schema_with_finding(redis_client, redis_uri):
    result = get_parser("redis").parse(redis_uri)
    assert result.schema.tables == []
    assert len(result.findings) == 1
    assert result.findings[0].kind == Ambiguity.UNRECOGNIZED_DDL


def test_unreachable_redis_reports_finding_never_raises():
    result = get_parser("redis").parse("redis://localhost:1/0")
    assert result.schema.tables == []
    assert result.findings[0].kind == Ambiguity.UNRECOGNIZED_DDL


def test_source_connection_reads_hash_rows_back(redis_client, redis_uri):
    redis_client.hset("user:1", mapping={"name": "Joao", "email": "joao@x.com"})
    redis_client.hset("user:2", mapping={"name": "Maria", "email": "maria@x.com"})

    conn = RedisSourceConnection(redis_uri)
    cur = conn.cursor()
    cur.execute("SELECT COUNT(*) FROM user")
    assert cur.fetchone() == (2,)

    cur.execute("SELECT id, name, email FROM user")
    rows = {row[0]: row for row in cur.fetchall()}
    assert rows["1"] == ("1", "Joao", "joao@x.com")
    assert rows["2"] == ("2", "Maria", "maria@x.com")
    conn.close()


def test_source_connection_select_limit0_returns_only_description(redis_client, redis_uri):
    redis_client.set("counter:visits", "42")

    conn = RedisSourceConnection(redis_uri)
    cur = conn.cursor()
    cur.execute("SELECT * FROM counter WHERE 1=0")
    assert cur.description == [("id",), ("value",)]
    assert cur.fetchall() == []
    conn.close()
