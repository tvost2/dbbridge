"""Testes de execução real contra Neo4j — pulados graciosamente se o driver `neo4j` não estiver
instalado ou o servidor não estiver acessível (ver `neo4j_raw_driver` em conftest.py)."""

from __future__ import annotations

from decimal import Decimal

from dbbridge import dialects  # noqa: F401
from dbbridge.automation.neo4j_execution import (
    Neo4jSimulationExecutor,
    is_safe_neo4j_target,
)
from dbbridge.automation.planner import plan_schema_transition
from dbbridge.core.errors import DataError, ProgrammingError, UniqueViolationError


def _blueprint(sql):
    return plan_schema_transition(sql, "sqlite", "neo4j", target_model="graph").blueprint


def test_is_safe_neo4j_target_blocks_production_looking_uri_without_confirmation():
    assert is_safe_neo4j_target("bolt://localhost:7687") is True
    assert is_safe_neo4j_target("bolt://prod-cluster.internal:7687") is False
    assert is_safe_neo4j_target("bolt://prod-cluster.internal:7687", confirm_production=True) is True


def test_neo4j_real_server_roundtrip_with_relationship(neo4j_raw_driver, neo4j_uri, neo4j_auth):
    sql = (
        "CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT NOT NULL); "
        "CREATE TABLE orders(id INTEGER PRIMARY KEY, user_id INTEGER, total NUMERIC(10,2), "
        "FOREIGN KEY(user_id) REFERENCES users(id))"
    )
    bp = _blueprint(sql)

    report = Neo4jSimulationExecutor().simulate(
        bp,
        target_uri=neo4j_uri,
        auth=neo4j_auth,
        fixtures={
            "users": [{"id": 1, "name": "Alice"}],
            "orders": [{"id": 100, "user_id": 1, "total": Decimal("19.90")}],
        },
    )

    assert report.nodes_simulated == {"users": 1, "orders": 1}
    assert report.relationships_simulated == 1
    assert report.server_validation["executed"] is True
    assert report.server_validation["content_checksums_match"] == {"users": True, "orders": True}
    # Decimal nao tem tipo nativo no Neo4j -- documentado como perda, nunca silencioso.
    assert "Decimal convertido pra float" in report.transform_warnings["orders"][0]


def test_neo4j_real_server_drops_nodes_and_constraints_by_default(neo4j_raw_driver, neo4j_uri, neo4j_auth):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = Neo4jSimulationExecutor().simulate(
        bp, target_uri=neo4j_uri, auth=neo4j_auth, fixtures={"users": [{"id": 1, "name": "A"}]}
    )

    assert report.server_validation["dropped_after"] is True
    with neo4j_raw_driver.session(database="neo4j") as session:
        count = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
        assert count == 0
        constraints = list(session.run("SHOW CONSTRAINTS"))
        assert constraints == []


def test_neo4j_real_server_keeps_nodes_when_requested(neo4j_raw_driver, neo4j_uri, neo4j_auth):
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = Neo4jSimulationExecutor().simulate(
        bp,
        target_uri=neo4j_uri,
        auth=neo4j_auth,
        fixtures={"users": [{"id": 1, "name": "Kept"}]},
        keep_simulation=True,
    )

    assert report.kept is True
    with neo4j_raw_driver.session(database="neo4j") as session:
        count = session.run("MATCH (n) RETURN count(n) AS c").single()["c"]
        assert count == 1


def test_content_checksum_detects_drift_between_intended_and_actual():
    """Prova que o checksum de conteudo (`_collection_content_checksum`, usado por `simulate()`
    pra comparar o que foi escrito contra o que o servidor real devolve) pega uma divergencia real
    de campo mesmo com a mesma contagem/identidade -- o tipo de bug (serializacao/campo truncado)
    que uma contagem sozinha nao pegaria. Teste puro, sem servidor -- mesma funcao usada de
    verdade dentro do `simulate()` contra o Neo4j real."""
    from dbbridge.automation.neo4j_execution import _collection_content_checksum

    intended = [{"id": 1, "name": "Original"}]
    actual_matching = [{"id": 1, "name": "Original"}]
    actual_drifted = [{"id": 1, "name": "Corrompido"}]

    assert _collection_content_checksum(intended, ["id"]) == _collection_content_checksum(actual_matching, ["id"])
    assert _collection_content_checksum(intended, ["id"]) != _collection_content_checksum(actual_drifted, ["id"])


def test_neo4j_real_server_unique_constraint_violation_raises_canonical_error(neo4j_raw_driver, neo4j_uri, neo4j_auth):
    import pytest

    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    with pytest.raises(UniqueViolationError):
        Neo4jSimulationExecutor().simulate(
            bp,
            target_uri=neo4j_uri,
            auth=neo4j_auth,
            fixtures={"users": [{"id": 1, "name": "A"}, {"id": 1, "name": "B"}]},
        )


def test_neo4j_real_server_nested_dict_property_is_serialized_not_silently_dropped(
    neo4j_raw_driver, neo4j_uri, neo4j_auth
):
    """Neo4j so aceita tipo primitivo/array de primitivo como propriedade (verificado
    empiricamente) -- um valor de dicionario aninhado tem que virar JSON explicito, nunca ser
    descartado silenciosamente nem quebrar com excecao nao traduzida."""
    bp = _blueprint("CREATE TABLE users(id INTEGER PRIMARY KEY, name TEXT)")

    report = Neo4jSimulationExecutor().simulate(
        bp,
        target_uri=neo4j_uri,
        auth=neo4j_auth,
        fixtures={"users": [{"id": 1, "name": {"first": "A", "last": "B"}}]},
    )

    assert "serializado como JSON" in report.transform_warnings["users"][0]
    assert report.server_validation["content_checksums_match"]["users"] is True


def test_neo4j_real_server_syntax_error_raises_programming_error(neo4j_raw_driver, neo4j_uri, neo4j_auth):
    import neo4j as neo4j_driver

    driver = neo4j_driver.GraphDatabase.driver(neo4j_uri, auth=neo4j_auth)
    try:
        with driver.session(database="neo4j") as session:
            try:
                session.run("CREAT (n:X) RETURN n").consume()
                raise AssertionError("expected a syntax error")
            except neo4j_driver.exceptions.CypherSyntaxError as exc:
                from dbbridge.automation.neo4j_execution import translate_error

                translated = translate_error(exc)
                assert isinstance(translated, ProgrammingError)
    finally:
        driver.close()


def test_neo4j_type_error_translates_to_data_error():
    """CypherTypeError (ex: mapa aninhado direto sem coercao) e sobre o DADO, nao a query --
    categoria diferente de erro de sintaxe, verificado empiricamente (ver docstring do modulo)."""
    import neo4j as neo4j_driver

    from dbbridge.automation.neo4j_execution import translate_error

    exc = neo4j_driver.exceptions.CypherTypeError("Property values can only be of primitive types")
    assert isinstance(translate_error(exc), DataError)
