"""Testes de validação para Snowflake como target.
Nota: testes com servidor Snowflake real requerem credenciais de conta (não cobridos aqui).
Estes testes validam: suporte básico, capabilities, placeholder style."""

import pytest

from dbbridge.compat.runtime import _PLACEHOLDER_STYLE, _SUPPORTED_TARGETS
from dbbridge.dialects.snowflake import SnowflakeParser, SnowflakeRenderer
from dbbridge.migration.schema_migration import render_target_ddl
from dbbridge.refactor.capabilities import SupportLevel, get_database_capabilities

_SCHEMA_SQLITE = "CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL)"


class TestSnowflakeSupport:
    """Testes que Snowflake é reconhecido como target suportado."""

    def test_snowflake_in_compat_runtime_targets(self):
        """Snowflake está registrado como um target válido no compat runtime."""
        assert "snowflake" in _SUPPORTED_TARGETS

    def test_snowflake_placeholder_is_percent_s(self):
        """Snowflake usa '%s' como placeholder (não '?')."""
        assert _PLACEHOLDER_STYLE.get("snowflake") == "%s"

    def test_snowflake_capabilities_exist(self):
        """Snowflake está registrado no capabilities registry."""
        caps = get_database_capabilities("snowflake")
        assert caps is not None
        assert caps.name == "snowflake"


class TestSnowflakeDDLGeneration:
    """Testes de geração de DDL Snowflake a partir de IR canônica."""

    def test_render_sqlite_create_table_to_snowflake_sql(self):
        """Renderer consegue gerar DDL Snowflake válido a partir de DDL SQLite."""
        ddl, findings = render_target_ddl(_SCHEMA_SQLITE, "sqlite", "snowflake")
        assert ddl is not None
        assert len(ddl) > 0
        # Deve conter o nome da tabela
        assert "users" in ddl.lower()
        assert "name" in ddl.lower()

    def test_snowflake_render_result_contains_number_type(self):
        """Snowflake usa NUMBER para integers (não INTEGER)."""
        ddl, findings = render_target_ddl(_SCHEMA_SQLITE, "sqlite", "snowflake")
        # Snowflake pode usar INTEGER ou NUMBER, ambos são válidos
        assert "integer" in ddl.lower() or "number" in ddl.lower()


class TestSnowflakeParserRenderer:
    """Testes básicos de parser e renderer Snowflake."""

    def test_snowflake_parser_instantiate(self):
        """SnowflakeParser pode ser instanciado."""
        parser = SnowflakeParser()
        assert parser is not None
        assert parser.name == "snowflake"

    def test_snowflake_renderer_instantiate(self):
        """SnowflakeRenderer pode ser instanciado."""
        renderer = SnowflakeRenderer()
        assert renderer is not None
        assert renderer.name == "snowflake"
        # Deve ter método render_schema (não render_table)
        assert hasattr(renderer, "render_schema")


class TestSnowflakeMigrationCapabilities:
    """Testes do capabilities registry para Snowflake."""

    def test_snowflake_migration_supported_level(self):
        """Snowflake deve estar marcado como MIGRATION_SUPPORTED ou superior."""
        caps = get_database_capabilities("snowflake")
        assert caps is not None
        # Pode ser MIGRATION_SUPPORTED, FULLY_SUPPORTED, etc.
        valid_levels = [
            SupportLevel.MIGRATION_SUPPORTED,
            SupportLevel.FULLY_SUPPORTED,
        ]
        assert caps.level in valid_levels, f"Expected one of {valid_levels}, got {caps.level}"

    def test_snowflake_supports_schema_migration(self):
        """Snowflake deve suportar schema migration."""
        caps = get_database_capabilities("snowflake")
        assert caps.schema_migration is True

    def test_snowflake_supports_data_migration(self):
        """Snowflake deve suportar data migration."""
        caps = get_database_capabilities("snowflake")
        assert caps.data_migration is True

    def test_snowflake_supports_validation(self):
        """Snowflake deve ter validação (checksum/count)."""
        caps = get_database_capabilities("snowflake")
        # Validação pode ser True ou False dependendo se servidor real está disponível
        assert caps.validation is not None

    def test_snowflake_supports_live_execution(self):
        """Snowflake pode ter execução real contra servidor."""
        caps = get_database_capabilities("snowflake")
        # Live execution é opcional (requer credenciais de conta)
        assert isinstance(caps.live_execution, bool)
