"""Testes de integracao MongoDB opcionais.

Rodam apenas quando DBBRIDGE_MONGODB_URI estiver definido e PyMongo instalado.
"""

from __future__ import annotations

import os
from decimal import Decimal

import pytest

from dbbridge.automation.mongodb import MongoSimulationExecutor
from dbbridge.automation.planner import plan_schema_transition


pytestmark = [pytest.mark.integration, pytest.mark.mongodb]


def _real_mongodb_uri() -> str:
    uri = os.environ.get("DBBRIDGE_MONGODB_URI")
    if not uri:
        pytest.skip("DBBRIDGE_MONGODB_URI nao configurada")
    pytest.importorskip("pymongo")
    return uri


def test_mongodb_simulation_requires_external_service_only_when_configured():
    uri = _real_mongodb_uri()

    plan = plan_schema_transition("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)", "sqlite", "mongodb")
    report = MongoSimulationExecutor().simulate(
        plan.blueprint,
        target_uri=uri,
        temporary_database="dbbridge_simulation_integration",
        fixtures={"users": [{"id": 1, "name": "A"}]},
        require_pymongo=True,
    )

    assert report.validation["ready_for_review"] is True
