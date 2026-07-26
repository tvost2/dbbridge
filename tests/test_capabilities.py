"""Testes da matriz comercial de capacidades — garante que a matriz cobre o catálogo REAL
(`refactor/capabilities.py::DATABASE_REGISTRY`) e que cada campo deriva mecanicamente dele, nunca
uma segunda opinião hardcoded que pode divergir do registro principal."""

from dbbridge.automation.capabilities import build_capability_matrix
from dbbridge.refactor.capabilities import DATABASE_REGISTRY, SupportLevel, get_database_capabilities


def _targets():
    return {target.name: target for target in build_capability_matrix().targets}


def test_capability_matrix_covers_the_full_registry_not_a_hardcoded_subset():
    # Regressão direta do bug corrigido nesta sessão: esta matriz já cobriu só 4 bancos hardcoded
    # enquanto o registro principal já tinha ~21 — nunca divergiu na prática só porque a lista era
    # pequena demais pra divergir. Agora deriva do MESMO registro, então tem que cobrir tudo.
    targets = _targets()
    assert set(targets) == set(DATABASE_REGISTRY)


def test_capability_matrix_marks_core_sql_as_production_ready():
    targets = _targets()

    assert targets["sqlite"].production_ready is True
    assert targets["postgres"].apply_schema is True
    assert targets["mysql"].renderer is True


def test_capability_matrix_marks_mongodb_as_simulation_ready_not_production():
    mongo = _targets()["mongodb"]

    assert mongo.blueprint is True
    assert mongo.simulation is True
    assert mongo.apply_schema is False
    assert mongo.production_ready is False
    assert mongo.status == "rewrite_supported"


def test_capability_matrix_never_claims_migration_or_production_for_partial_targets():
    # redis/oracle/sqlserver agora APARECEM na matriz (o catálogo comercial foi ampliado pra todo
    # o registro), mas continuam honestos: PARTIAL nunca vira apply_schema/data_migration/
    # production_ready — a mesma garantia que antes vinha de simplesmente não os listar.
    targets = _targets()
    for name in ("redis", "oracle", "sqlserver", "bigquery", "redshift"):
        caps = get_database_capabilities(name)
        assert caps is not None and caps.level == SupportLevel.PARTIAL
        cap = targets[name]
        assert cap.apply_schema is False
        assert cap.data_migration is False
        assert cap.production_ready is False


def test_capability_matrix_mysql_is_production_core_with_error_translation():
    """MySQL entrou pro Compatibility Mode em tempo real (compat/runtime.py::connect(), via
    pymysql) na mesma leva que ganhou tradução de erro — deixou de ser só schema/DDL."""
    mysql = _targets()["mysql"]

    assert mysql.production_ready is True
    assert mysql.apply_schema is True
    assert mysql.data_migration is True
    assert mysql.error_translation is True
    assert mysql.status == "fully_supported"
    assert mysql.commercial_tier == "commercial_core"


def test_capability_matrix_error_translation_matches_core_errors_registry():
    from dbbridge.core.errors import SUPPORTED_ERROR_TARGETS

    targets = _targets()
    for name in SUPPORTED_ERROR_TARGETS:
        assert targets[name].error_translation is True
    for name in set(targets) - set(SUPPORTED_ERROR_TARGETS):
        assert targets[name].error_translation is False


def test_commercial_tier_is_never_higher_than_the_registry_level_supports():
    # Propriedade geral de honestidade (substitui a antiga lista de exclusão fixa): nenhum target
    # pode ter `commercial_tier="commercial_core"` sem o registro principal dizer FULLY_SUPPORTED
    # com production_apply real — essa é a garantia que importa, não uma lista de nomes proibidos.
    targets = _targets()
    for name, cap in targets.items():
        caps = get_database_capabilities(name)
        assert caps is not None
        if cap.commercial_tier == "commercial_core":
            assert caps.level == SupportLevel.FULLY_SUPPORTED
            assert caps.production_apply is True
        if cap.production_ready:
            assert caps.level == SupportLevel.FULLY_SUPPORTED
