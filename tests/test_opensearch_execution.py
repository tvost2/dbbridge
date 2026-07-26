"""Testes de execução real contra OpenSearch — pulados graciosamente se `opensearch-py` não
estiver instalado ou o servidor não estiver acessível (ver `opensearch_raw_client` em conftest.py)."""

from __future__ import annotations

from decimal import Decimal

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.opensearch_execution import (
    OpenSearchSimulationExecutor,
    is_safe_opensearch_target,
)
from dbbridge.automation.planner import plan_schema_transition
from dbbridge.core.errors import DataError, ProgrammingError, UniqueViolationError


def _blueprint(sql):
    return plan_schema_transition(sql, "sqlite", "opensearch", target_model="search").blueprint


def test_is_safe_opensearch_target_blocks_production_looking_host_without_confirmation():
    assert is_safe_opensearch_target([{"host": "localhost", "port": 9200}]) is True
    assert is_safe_opensearch_target([{"host": "prod-cluster.internal", "port": 9200}]) is False
    assert (
        is_safe_opensearch_target([{"host": "prod-cluster.internal", "port": 9200}], confirm_production=True) is True
    )


def test_opensearch_real_server_roundtrip(opensearch_raw_client, opensearch_hosts, opensearch_auth):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL, total NUMERIC(10,2))")

    report = OpenSearchSimulationExecutor().simulate(
        bp,
        hosts=opensearch_hosts,
        http_auth=opensearch_auth,
        fixtures={"users": [{"id": 1, "name": "Alice", "total": Decimal("19.90")}]},
    )

    assert report.documents_simulated == {"users": 1}
    assert report.server_validation["executed"] is True
    assert report.server_validation["content_checksums_match"] == {"users": True}
    # Decimal nao tem tipo de ponto fixo no JSON -- documentado como perda, nunca silencioso.
    assert "Decimal convertido pra float" in report.transform_warnings["users"][0]


def test_opensearch_real_server_drops_indices_by_default(opensearch_raw_client, opensearch_hosts, opensearch_auth):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = OpenSearchSimulationExecutor().simulate(
        bp, hosts=opensearch_hosts, http_auth=opensearch_auth, fixtures={"users": [{"id": 1, "name": "A"}]}
    )

    assert report.server_validation["dropped_after"] is True
    assert opensearch_raw_client.indices.exists(index="dbbridge_sim_users") is False


def test_opensearch_real_server_keeps_index_when_requested(opensearch_raw_client, opensearch_hosts, opensearch_auth):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = OpenSearchSimulationExecutor().simulate(
        bp,
        hosts=opensearch_hosts,
        http_auth=opensearch_auth,
        fixtures={"users": [{"id": 1, "name": "Kept"}]},
        keep_simulation=True,
    )

    assert report.kept is True
    assert opensearch_raw_client.indices.exists(index="dbbridge_sim_users") is True


def test_content_checksum_detects_drift_between_intended_and_actual():
    """Prova que o checksum de conteudo (`_index_content_checksum`, usado por `simulate()` pra
    comparar o que foi indexado contra o que o servidor real devolve) pega uma divergencia real de
    campo mesmo com a mesma contagem/identidade. Teste puro, sem servidor."""
    from dbbridge.automation.opensearch_execution import _index_content_checksum

    intended = [{"id": 1, "name": "Original"}]
    actual_matching = [{"id": 1, "name": "Original"}]
    actual_drifted = [{"id": 1, "name": "Corrompido"}]

    assert _index_content_checksum(intended, ["id"]) == _index_content_checksum(actual_matching, ["id"])
    assert _index_content_checksum(intended, ["id"]) != _index_content_checksum(actual_drifted, ["id"])


def test_opensearch_real_server_duplicate_id_raises_unique_violation(opensearch_raw_client, opensearch_hosts, opensearch_auth):
    import pytest

    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    with pytest.raises(UniqueViolationError):
        OpenSearchSimulationExecutor().simulate(
            bp,
            hosts=opensearch_hosts,
            http_auth=opensearch_auth,
            fixtures={"users": [{"id": 1, "name": "A"}, {"id": 1, "name": "B"}]},
        )


def test_opensearch_real_server_type_mismatch_raises_data_error(opensearch_raw_client, opensearch_hosts, opensearch_auth):
    """Campo com tipo incompativel com o mapping real levanta `mapper_parsing_exception` --
    verificado empiricamente contra um servidor real, mapeado pra `DataError` (dado invalido, nao
    query mal escrita) por `translate_error`."""
    import pytest

    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    with pytest.raises(DataError):
        OpenSearchSimulationExecutor().simulate(
            bp,
            hosts=opensearch_hosts,
            http_auth=opensearch_auth,
            fixtures={"users": [{"id": {"not": "an integer"}, "name": "A"}]},
        )


def test_opensearch_missing_index_search_raises_programming_error():
    import opensearchpy.exceptions as os_errors

    from dbbridge.automation.opensearch_execution import translate_error

    exc = os_errors.NotFoundError(404, "index_not_found_exception", "no such index [x]")
    assert isinstance(translate_error(exc), ProgrammingError)
