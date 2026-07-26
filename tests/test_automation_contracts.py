"""Prova que os 3 executores reais existentes (`neo4j_execution.py`/`opensearch_execution.py`/
`cassandra_execution.py`) ja conformam estruturalmente aos contratos de `automation/contracts.py`
— sem precisar herdar nada, `Protocol` estrutural de proposito (ver docstring do modulo).
Se um novo `*_execution.py` for adicionado sem seguir a mesma forma, o teste equivalente pra ele
deve ser adicionado aqui tambem (nunca assumir conformidade sem checar)."""

from dbbridge.automation.cassandra_execution import (
    CassandraSimulationExecutor,
    is_safe_cassandra_target,
    translate_error as cassandra_translate_error,
)
from dbbridge.automation.contracts import ErrorTranslator, ExecutionReceipt, LiveDatabaseExecutor, SafetyGate
from dbbridge.automation.neo4j_execution import (
    Neo4jSimulationExecutor,
    is_safe_neo4j_target,
    translate_error as neo4j_translate_error,
)
from dbbridge.automation.opensearch_execution import (
    OpenSearchSimulationExecutor,
    is_safe_opensearch_target,
    translate_error as opensearch_translate_error,
)


def test_all_three_real_executors_conform_to_live_database_executor_protocol():
    assert isinstance(CassandraSimulationExecutor(), LiveDatabaseExecutor)
    assert isinstance(Neo4jSimulationExecutor(), LiveDatabaseExecutor)
    assert isinstance(OpenSearchSimulationExecutor(), LiveDatabaseExecutor)


def test_all_three_safety_gates_conform_to_safety_gate_protocol():
    assert isinstance(is_safe_cassandra_target, SafetyGate)
    assert isinstance(is_safe_neo4j_target, SafetyGate)
    assert isinstance(is_safe_opensearch_target, SafetyGate)


def test_all_three_error_translators_conform_to_error_translator_protocol():
    assert isinstance(cassandra_translate_error, ErrorTranslator)
    assert isinstance(neo4j_translate_error, ErrorTranslator)
    assert isinstance(opensearch_translate_error, ErrorTranslator)


def test_execution_receipt_serializes_every_required_field():
    receipt = ExecutionReceipt(
        operation="apply_schema",
        target="dbbridge_sim_keyspace",
        ok=True,
        duration_seconds=0.42,
        records_affected=10,
        checksum="deadbeef",
        warnings=("aviso",),
        errors=(),
        retryable=False,
        idempotent=True,
        server_version="3.11.19",
    )
    d = receipt.to_dict()
    assert d["operation"] == "apply_schema"
    assert d["ok"] is True
    assert d["records_affected"] == 10
    assert d["warnings"] == ["aviso"]
    assert d["idempotent"] is True
    assert "started_at" in d
