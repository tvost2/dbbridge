"""Testes unitarios do adaptador MongoDB."""

from __future__ import annotations

import sys
from types import SimpleNamespace
from datetime import datetime
from decimal import Decimal

import pytest

from dbbridge.automation.mongodb import (
    MONGODB_DOCUMENT_LIMIT_BYTES,
    MongoDataTransformer,
    MongoLoadPlanner,
    MongoMaterializer,
    MongoRenderer,
    MongoSimulationExecutor,
    MongoTargetPlugin,
    MongoValidator,
    is_safe_simulation_uri,
    sanitize_mongo_uri,
    validate_temporary_database_name,
)
from dbbridge.automation.planner import plan_schema_transition


def _mongo_plan(sql=None):
    sql = sql or "CREATE TABLE orders(id INTEGER PRIMARY KEY, total NUMERIC(10,2), created_at TIMESTAMP, note TEXT)"
    plan = plan_schema_transition(sql, "sqlite", "mongodb")
    return MongoMaterializer().materialize(plan.blueprint)


class _FakeMongoCollection:
    def __init__(self):
        self.documents = []
        self.indexes = []

    def insert_many(self, documents, ordered=True):
        self.documents.extend(documents)
        return SimpleNamespace(inserted_ids=[doc.get("_id") for doc in documents])

    def create_index(self, keys, **options):
        self.indexes.append({"keys": keys, "options": options})
        return options.get("name", "idx")

    def count_documents(self, query):
        return len(self.documents)

    def find(self, query):
        return list(self.documents)


class _FakeMongoDatabase:
    def __init__(self):
        self.collections = {}
        self.create_collection_calls = []

    def create_collection(self, name, **kwargs):
        self.create_collection_calls.append({"name": name, "kwargs": kwargs})
        self.collections.setdefault(name, _FakeMongoCollection())
        return self.collections[name]

    def __getitem__(self, name):
        self.collections.setdefault(name, _FakeMongoCollection())
        return self.collections[name]


class _FakeMongoClient:
    instances: list[_FakeMongoClient] = []

    def __init__(self, uri, **kwargs):
        self.uri = uri
        self.kwargs = kwargs
        self.databases = {}
        self.drop_database_calls = []
        self.closed = False
        self.admin = SimpleNamespace(command=lambda command: {"ok": 1, "command": command})
        _FakeMongoClient.instances.append(self)

    def __getitem__(self, name):
        self.databases.setdefault(name, _FakeMongoDatabase())
        return self.databases[name]

    def drop_database(self, name):
        self.drop_database_calls.append(name)

    def close(self):
        self.closed = True


def test_mongo_target_capabilities():
    caps = MongoTargetPlugin().to_dict()
    assert caps["simulation_supported"] is True
    assert caps["executable"] is False
    assert caps["production_ready"] is False


def test_materialize_collection_and_json_schema():
    materialized = _mongo_plan()
    collection = materialized.collections[0]

    assert collection.name == "orders"
    assert collection.validators["$jsonSchema"]["bsonType"] == "object"
    assert collection.identity["source_fields"] == ["id"]


def test_render_create_collection_and_indexes():
    materialized = _mongo_plan()
    rendered = MongoRenderer().render(materialized)

    assert rendered["collections"][0]["createCollection"] == "orders"
    assert rendered["indexes"][0]["options"]["unique"] is True


def test_reference_relationship_materialization():
    materialized = _mongo_plan(
        "CREATE TABLE customers(id INTEGER PRIMARY KEY); "
        "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, "
        "FOREIGN KEY(customer_id) REFERENCES customers(id))"
    )
    orders = next(c for c in materialized.collections if c.name == "orders")

    assert orders.references[0]["target_collection"] == "customers"


def test_transform_decimal_datetime_null_and_composite_like_identity():
    materialized = _mongo_plan()
    collection = materialized.collections[0]
    row = {"id": 1, "total": Decimal("10.50"), "created_at": datetime(2024, 1, 1), "note": None}

    result = MongoDataTransformer().transform_row(collection, row)

    assert result.document["_id"] == 1
    assert result.document["total"] == {"$numberDecimal": "10.50"}
    assert isinstance(result.document["created_at"], datetime)
    assert result.document["note"] is None
    assert result.warnings


def test_blob_is_explicit_loss():
    materialized = _mongo_plan("CREATE TABLE files(id INTEGER PRIMARY KEY, data BLOB)")
    collection = materialized.collections[0]

    result = MongoDataTransformer().transform_row(collection, {"id": 1, "data": b"x"})

    assert result.losses
    assert result.document["data"] is None


def test_document_growth_risk():
    materialized = _mongo_plan("CREATE TABLE files(id INTEGER PRIMARY KEY, data BLOB)")
    collection = materialized.collections[0]
    collection.estimated_document_size = MONGODB_DOCUMENT_LIMIT_BYTES
    collection.risks.append({"type": "document_growth_risk", "severity": "high", "requires_human_review": True})

    validation = MongoValidator().validate_documents(materialized, {"files": [{"_id": 1, "id": 1, "data": "x"}]})

    assert validation.performance_warnings[0]["type"] == "document_growth_risk"


def test_uri_sanitization_and_production_block():
    assert sanitize_mongo_uri("mongodb://user:password@host/db") == "mongodb://***:***@host/db"
    assert not is_safe_simulation_uri("mongodb://prod.example.com", "app", environment="development")
    assert is_safe_simulation_uri(
        "mongodb://prod.example.com",
        "dbbridge_simulation",
        environment="production",
        confirm_production=True,
    )


def test_invalid_temporary_database_name_is_rejected():
    with pytest.raises(ValueError, match="invalid characters"):
        validate_temporary_database_name("dbbridge_simulation.bad")


def test_load_plan_is_idempotent_with_checkpoints():
    plan = MongoLoadPlanner().create_plan()

    assert plan.idempotent
    assert plan.checkpointing
    assert "drop_temporary_database" in plan.rollback_strategy


def test_validation_detects_missing_required():
    materialized = _mongo_plan("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    validation = MongoValidator().validate_documents(materialized, {"users": [{"_id": 1, "id": 1}]})

    assert not validation.structurally_valid
    assert validation.invalid_documents


def test_validation_detects_type_mismatch_duplicate_ids_and_reference_miss():
    materialized = _mongo_plan(
        "CREATE TABLE customers(id INTEGER PRIMARY KEY); "
        "CREATE TABLE orders(id INTEGER PRIMARY KEY, customer_id INTEGER, total NUMERIC(10,2), "
        "FOREIGN KEY(customer_id) REFERENCES customers(id))"
    )
    documents = {
        "customers": [{"_id": 1, "id": 1}],
        "orders": [
            {"_id": 10, "id": 10, "customer_id": 2, "total": {"$numberDecimal": "1.50"}},
            {"_id": 10, "id": 10, "customer_id": 1, "total": "bad"},
        ],
    }

    validation = MongoValidator().validate_documents(materialized, documents)

    assert not validation.data_valid
    assert not validation.references_valid
    assert any(item.get("error") == "duplicate_id" for item in validation.invalid_documents)
    assert any(item.get("error") == "missing_referenced_document" for item in validation.invalid_documents)
    assert any(item.get("field") == "total" and item.get("actual") == "str" for item in validation.invalid_documents)


def test_simulation_executor_in_memory_and_mongoose_preview(tmp_path):
    (tmp_path / "model.js").write_text(
        "const mongoose = require('mongoose'); const User = model('User', new Schema({}))", encoding="utf-8"
    )
    plan = plan_schema_transition("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)", "sqlite", "mongodb")
    report = MongoSimulationExecutor().simulate(
        plan.blueprint,
        target_uri="memory://",
        temporary_database="dbbridge_simulation",
        fixtures={"users": [{"id": 1, "name": "A"}]},
        code_path=tmp_path,
    )

    assert report.documents_simulated["users"] == 1
    assert report.validation["ready_for_production"] is False
    assert any(i["framework"] == "mongoose" for i in report.code_impacts)
    assert report.server_validation["mode"] == "memory"
    assert report.transform_warnings == {}


def test_simulation_requires_pymongo_extra_when_requested(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def fake_import(name, *args, **kwargs):
        if name == "pymongo":
            raise ImportError("missing")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", fake_import)
    plan = plan_schema_transition("CREATE TABLE users(id INTEGER PRIMARY KEY)", "sqlite", "mongodb")

    with pytest.raises(RuntimeError, match="dbbridgekit\\[mongodb\\]"):
        MongoSimulationExecutor().simulate(
            plan.blueprint,
            target_uri="mongodb://localhost:27017",
            temporary_database="dbbridge_simulation",
            require_pymongo=True,
        )


def test_simulation_executor_runs_real_pymongo_flow_with_fake_client(monkeypatch):
    _FakeMongoClient.instances = []
    monkeypatch.setitem(sys.modules, "pymongo", SimpleNamespace(MongoClient=_FakeMongoClient))
    plan = plan_schema_transition("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)", "sqlite", "mongodb")

    report = MongoSimulationExecutor().simulate(
        plan.blueprint,
        target_uri="mongodb://user:secret@localhost:27017",
        temporary_database="dbbridge_simulation",
        fixtures={"users": [{"id": 1, "name": "A"}]},
        require_pymongo=True,
    )

    client = _FakeMongoClient.instances[0]
    db = client.databases["dbbridge_simulation"]
    assert report.target_uri == "mongodb://***:***@localhost:27017"
    assert report.documents_simulated["users"] == 1
    assert report.server_validation["executed"] is True
    assert report.server_validation["collections_created"] == ["users"]
    assert report.server_validation["dropped_after"] is True
    assert client.drop_database_calls == ["dbbridge_simulation", "dbbridge_simulation"]
    assert client.closed is True
    assert db.create_collection_calls[0]["name"] == "users"
    assert db.collections["users"].documents[0]["_id"] == 1
    assert db.collections["users"].indexes[0]["options"]["name"] == "ux_users_identity"
    assert report.server_validation["content_checksums_match"]["users"] is True


class _FakeMongoCollectionWithDrift(_FakeMongoCollection):
    """`find()` devolve algo DIFERENTE do que foi inserido -- simula o servidor real divergir do
    que o cliente enviou (ex: bug de serializacao, campo truncado). Prova que o checksum de
    conteudo detecta isso; a contagem sozinha (`count_documents`) continuaria batendo."""

    def find(self, query):
        return [{**doc, "name": "CORROMPIDO"} for doc in self.documents]


class _FakeMongoDatabaseWithDrift(_FakeMongoDatabase):
    def create_collection(self, name, **kwargs):
        self.create_collection_calls.append({"name": name, "kwargs": kwargs})
        self.collections.setdefault(name, _FakeMongoCollectionWithDrift())
        return self.collections[name]

    def __getitem__(self, name):
        self.collections.setdefault(name, _FakeMongoCollectionWithDrift())
        return self.collections[name]


class _FakeMongoClientWithDrift(_FakeMongoClient):
    def __getitem__(self, name):
        self.databases.setdefault(name, _FakeMongoDatabaseWithDrift())
        return self.databases[name]


def test_simulation_executor_content_checksum_detects_server_side_drift(monkeypatch):
    _FakeMongoClientWithDrift.instances = []
    monkeypatch.setitem(sys.modules, "pymongo", SimpleNamespace(MongoClient=_FakeMongoClientWithDrift))
    plan = plan_schema_transition("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)", "sqlite", "mongodb")

    report = MongoSimulationExecutor().simulate(
        plan.blueprint,
        target_uri="mongodb://localhost:27017",
        temporary_database="dbbridge_simulation_drift",
        fixtures={"users": [{"id": 1, "name": "Original"}]},
        require_pymongo=True,
    )

    assert report.server_validation["executed"] is True
    assert report.documents_simulated["users"] == 1  # contagem bate...
    assert report.server_validation["content_checksums_match"]["users"] is False  # ...mas o conteudo nao


def test_simulation_executor_keeps_temporary_database_when_requested(monkeypatch):
    _FakeMongoClient.instances = []
    monkeypatch.setitem(sys.modules, "pymongo", SimpleNamespace(MongoClient=_FakeMongoClient))
    plan = plan_schema_transition("CREATE TABLE users(id INTEGER PRIMARY KEY)", "sqlite", "mongodb")

    report = MongoSimulationExecutor().simulate(
        plan.blueprint,
        target_uri="mongodb://localhost:27017",
        temporary_database="dbbridge_simulation_keep",
        fixtures={"users": [{"id": 1}]},
        keep_simulation=True,
        require_pymongo=True,
    )

    client = _FakeMongoClient.instances[0]
    assert report.kept is True
    assert client.drop_database_calls == ["dbbridge_simulation_keep"]


def test_simulation_executor_skips_server_when_local_validation_fails(monkeypatch):
    _FakeMongoClient.instances = []
    monkeypatch.setitem(sys.modules, "pymongo", SimpleNamespace(MongoClient=_FakeMongoClient))
    plan = plan_schema_transition("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL)", "sqlite", "mongodb")

    report = MongoSimulationExecutor().simulate(
        plan.blueprint,
        target_uri="mongodb://localhost:27017",
        temporary_database="dbbridge_simulation_invalid",
        fixtures={"users": [{"id": 1}]},
        require_pymongo=True,
    )

    assert report.validation["data_valid"] is False
    assert report.server_validation["executed"] is False
    assert report.server_validation["reason"] == "local_validation_failed"
    assert _FakeMongoClient.instances == []
