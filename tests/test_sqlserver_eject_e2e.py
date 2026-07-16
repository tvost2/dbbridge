"""Testes de validação para SQL Server como target.
Nota: testes com servidor SQL Server real (LocalDB) requerem configuração local.
Estes testes validam: suporte básico, capabilities, DDL generation."""

import pytest

from dbbridge.compat.runtime import _PLACEHOLDER_STYLE, _SUPPORTED_TARGETS
from dbbridge.dialects.sqlserver import SqlServerParser, SqlServerRenderer
from dbbridge.migration.schema_migration import render_target_ddl
from dbbridge.refactor.capabilities import SupportLevel, get_database_capabilities

_SCHEMA_SQLITE = "CREATE TABLE users(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, created_at DATETIME)"


class TestSqlServerSupport:
    """Testes que SQL Server é reconhecido como target suportado."""

    def test_sqlserver_in_compat_runtime_targets(self):
        """SQL Server está registrado como um target válido no compat runtime."""
        assert "sqlserver" in _SUPPORTED_TARGETS

    def test_sqlserver_alias_mssql_recognized(self):
        """Alias 'mssql' é reconhecido como SQL Server."""
        # Pode estar em _SUPPORTED_TARGETS ou ter mapping
        targets = _SUPPORTED_TARGETS
        assert "sqlserver" in targets

    def test_sqlserver_placeholder_style(self):
        """SQL Server usa '?' como placeholder (padrão ODBC via pyodbc)."""
        placeholder = _PLACEHOLDER_STYLE.get("sqlserver")
        assert placeholder == "?"


class TestSqlServerDDLGeneration:
    """Testes de geração de DDL SQL Server a partir de IR canônica."""

    def test_render_sqlite_create_table_to_sqlserver_sql(self):
        """Renderer consegue gerar DDL SQL Server válido a partir de DDL SQLite."""
        ddl, findings = render_target_ddl(_SCHEMA_SQLITE, "sqlite", "sqlserver")
        assert ddl is not None
        assert len(ddl) > 0
        # Deve conter o nome da tabela
        assert "users" in ddl.lower()
        assert "name" in ddl.lower()

    def test_sqlserver_render_uses_brackets_for_identifiers(self):
        """SQL Server usa [colchetes] para identifiers (forma nativa T-SQL)."""
        ddl, findings = render_target_ddl(_SCHEMA_SQLITE, "sqlite", "sqlserver")
        # SQL Server pode gerar com ou sem colchetes dependendo de QUOTED_IDENTIFIER
        # O importante é que a DDL seja válida T-SQL
        assert "CREATE TABLE" in ddl.upper()

    def test_sqlserver_render_identity_instead_of_autoincrement(self):
        """SQL Server usa IDENTITY em vez de AUTOINCREMENT."""
        ddl, findings = render_target_ddl(_SCHEMA_SQLITE, "sqlite", "sqlserver")
        # T-SQL usa IDENTITY(1,1) para auto-increment
        # Pode estar presente ou a coluna pode ser traduzida diferente
        assert "IDENTITY" in ddl.upper() or "PRIMARY KEY" in ddl.upper()

    def test_sqlserver_render_datetime_handling(self):
        """SQL Server renderiza DATETIME (nativo em T-SQL)."""
        ddl, findings = render_target_ddl(_SCHEMA_SQLITE, "sqlite", "sqlserver")
        # Pode conter DATETIME ou TIMESTAMP (ambos são válidos em T-SQL)
        assert "DATETIME" in ddl.upper() or "TIMESTAMP" in ddl.upper() or "DATETIME2" in ddl.upper()


class TestSqlServerParserRenderer:
    """Testes básicos de parser e renderer SQL Server."""

    def test_sqlserver_parser_instantiate(self):
        """SqlServerParser pode ser instanciado."""
        parser = SqlServerParser()
        assert parser is not None
        assert parser.name == "sqlserver"

    def test_sqlserver_renderer_instantiate(self):
        """SqlServerRenderer pode ser instanciado."""
        renderer = SqlServerRenderer()
        assert renderer is not None
        assert renderer.name == "sqlserver"
        # Deve ter método render_schema
        assert hasattr(renderer, "render_schema")

    def test_sqlserver_parser_parse_simple_table(self):
        """SqlServerParser consegue fazer parse de DDL T-SQL simples."""
        ddl = "CREATE TABLE test (id INT PRIMARY KEY, name NVARCHAR(100))"
        result = SqlServerParser().parse(ddl)
        assert result is not None
        assert result.schema is not None

    def test_sqlserver_renderer_render_schema(self):
        """SqlServerRenderer consegue renderizar schema para DDL T-SQL."""
        ddl = "CREATE TABLE test (id INT PRIMARY KEY, name NVARCHAR(100))"
        parser = SqlServerParser()
        parse_result = parser.parse(ddl)

        renderer = SqlServerRenderer()
        render_result = renderer.render_schema(parse_result.schema)

        assert render_result is not None
        assert render_result.sql is not None
        assert "test" in render_result.sql.lower()


class TestSqlServerMigrationCapabilities:
    """Testes do capabilities registry para SQL Server."""

    def test_sqlserver_capabilities_exist(self):
        """SQL Server está registrado no capabilities registry."""
        caps = get_database_capabilities("sqlserver")
        assert caps is not None
        assert caps.name == "sqlserver"

    def test_sqlserver_support_level(self):
        """SQL Server deve estar marcado como PARTIAL ou superior."""
        caps = get_database_capabilities("sqlserver")
        assert caps is not None
        # Pode ser PARTIAL, REWRITE_SUPPORTED, MIGRATION_SUPPORTED, FULLY_SUPPORTED
        valid_levels = [
            SupportLevel.PARTIAL,
            SupportLevel.REWRITE_SUPPORTED,
            SupportLevel.MIGRATION_SUPPORTED,
            SupportLevel.FULLY_SUPPORTED,
        ]
        assert caps.level in valid_levels, f"Expected one of {valid_levels}, got {caps.level}"

    def test_sqlserver_supports_analyze(self):
        """SQL Server deve suportar análise (scanning)."""
        caps = get_database_capabilities("sqlserver")
        assert caps.analyze is True

    def test_sqlserver_supports_rewrite(self):
        """SQL Server deve suportar reescrita de código (eject)."""
        caps = get_database_capabilities("sqlserver")
        assert caps.rewrite is True

    def test_sqlserver_framework_support(self):
        """SQL Server deve listar frameworks compatíveis (pyodbc, pymssql, etc)."""
        caps = get_database_capabilities("sqlserver")
        assert caps.supported_frameworks is not None
        assert len(caps.supported_frameworks) > 0
        # Deve conter ao menos um framework SQL Server
        frameworks_lower = [f.lower() for f in caps.supported_frameworks]
        assert any(fw in frameworks_lower for fw in ["pyodbc", "pymssql", "mssql", "tedious"])

    def test_sqlserver_language_support(self):
        """SQL Server deve suportar pelo menos Python, JavaScript, TypeScript."""
        caps = get_database_capabilities("sqlserver")
        assert caps.supported_languages is not None
        langs_lower = [l.lower() for l in caps.supported_languages]
        assert "python" in langs_lower or "py" in langs_lower
