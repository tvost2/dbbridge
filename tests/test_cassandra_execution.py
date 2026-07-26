"""Testes de execução real contra Cassandra — pulados graciosamente se `cassandra-driver` não
estiver instalado ou o servidor não estiver acessível (ver `cassandra_raw_session` em conftest.py)."""

from __future__ import annotations

from decimal import Decimal

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.cassandra_execution import (
    CassandraSimulationExecutor,
    is_safe_cassandra_target,
)
from dbbridge.automation.planner import plan_schema_transition
from dbbridge.core.errors import DataError


def _blueprint(sql):
    return plan_schema_transition(sql, "sqlite", "cassandra", target_model="wide_column").blueprint


def test_is_safe_cassandra_target_blocks_production_looking_host_without_confirmation():
    assert is_safe_cassandra_target(["127.0.0.1"]) is True
    assert is_safe_cassandra_target(["prod-cluster.internal"]) is False
    assert is_safe_cassandra_target(["prod-cluster.internal"], confirm_production=True) is True


def test_cassandra_real_server_roundtrip(cassandra_raw_session, cassandra_contact_points, cassandra_port):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, total NUMERIC(10,2))")

    report = CassandraSimulationExecutor().simulate(
        bp,
        contact_points=cassandra_contact_points,
        port=cassandra_port,
        fixtures={"users": [{"id": 1, "name": "Alice", "total": Decimal("19.90")}]},
    )

    assert report.rows_simulated == {"users": 1}
    assert report.server_validation["executed"] is True
    assert report.server_validation["content_checksums_match"] == {"users": True}


def test_cassandra_real_server_drops_keyspace_by_default(cassandra_raw_session, cassandra_contact_points, cassandra_port):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = CassandraSimulationExecutor().simulate(
        bp, contact_points=cassandra_contact_points, port=cassandra_port, fixtures={"users": [{"id": 1, "name": "A"}]}
    )

    assert report.server_validation["dropped_after"] is True
    rows = cassandra_raw_session.execute("SELECT keyspace_name FROM system_schema.keyspaces")
    assert report.keyspace not in [r.keyspace_name for r in rows]


def test_cassandra_real_server_keeps_keyspace_when_requested(cassandra_raw_session, cassandra_contact_points, cassandra_port):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = CassandraSimulationExecutor().simulate(
        bp,
        contact_points=cassandra_contact_points,
        port=cassandra_port,
        fixtures={"users": [{"id": 1, "name": "Kept"}]},
        keep_simulation=True,
    )

    assert report.kept is True
    count = cassandra_raw_session.execute(f"SELECT COUNT(*) AS c FROM {report.keyspace}.users").one()
    assert count.c == 1
    cassandra_raw_session.execute(f"DROP KEYSPACE {report.keyspace}")


def test_cassandra_primary_key_insert_upserts_never_raises_unique_violation(
    cassandra_raw_session, cassandra_contact_points, cassandra_port
):
    """Diferenca real e importante (verificada empiricamente): Cassandra usa semantica de UPSERT
    em INSERT -- chave primaria duplicada NAO levanta excecao, so sobrescreve. Documentado aqui
    como comportamento esperado, nunca "corrigido" como se fosse bug do DBBridge."""
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = CassandraSimulationExecutor().simulate(
        bp,
        contact_points=cassandra_contact_points,
        port=cassandra_port,
        fixtures={"users": [{"id": 1, "name": "A"}, {"id": 1, "name": "B"}]},
        keep_simulation=True,
    )

    count = cassandra_raw_session.execute(f"SELECT COUNT(*) AS c FROM {report.keyspace}.users").one()
    assert count.c == 1
    row = cassandra_raw_session.execute(f"SELECT name FROM {report.keyspace}.users WHERE id=1").one()
    assert row.name == "B"
    cassandra_raw_session.execute(f"DROP KEYSPACE {report.keyspace}")


def test_cassandra_real_server_type_mismatch_raises_data_error(cassandra_raw_session, cassandra_contact_points, cassandra_port):
    import pytest

    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, age INTEGER)")

    with pytest.raises(DataError):
        CassandraSimulationExecutor().simulate(
            bp,
            contact_points=cassandra_contact_points,
            port=cassandra_port,
            fixtures={"users": [{"id": 1, "age": "not_a_number"}]},
        )


def test_content_checksum_detects_drift_between_intended_and_actual():
    """Prova que o checksum de conteudo (`_table_content_checksum`) pega uma divergencia real de
    campo mesmo com a mesma contagem/identidade. Teste puro, sem servidor."""
    from dbbridge.automation.cassandra_execution import _table_content_checksum

    intended = [{"id": 1, "name": "Original"}]
    actual_matching = [{"id": 1, "name": "Original"}]
    actual_drifted = [{"id": 1, "name": "Corrompido"}]

    assert _table_content_checksum(intended, ["id"]) == _table_content_checksum(actual_matching, ["id"])
    assert _table_content_checksum(intended, ["id"]) != _table_content_checksum(actual_drifted, ["id"])


def test_content_checksum_decimal_scale_normalization_does_not_cause_false_mismatch():
    """Bug real encontrado ao integrar contra um Cassandra de verdade: o driver normaliza a escala
    do `Decimal` no round-trip (`Decimal('19.90')` volta como `Decimal('19.9')`, mesmo valor
    numerico) -- comparar por `float` (nao por string exata) evita um falso-positivo de
    "conteudo divergiu" quando na verdade so a escala textual mudou."""
    from dbbridge.automation.cassandra_execution import _table_content_checksum

    intended = [{"id": 1, "price": Decimal("19.90")}]
    actual = [{"id": 1, "price": Decimal("19.9")}]

    assert _table_content_checksum(intended, ["id"]) == _table_content_checksum(actual, ["id"])
