"""DBBridgeKit: IR canonica para migracao segura entre SQLite, PostgreSQL, MySQL, DuckDB e outros bancos SQL."""

from . import dialects  # noqa: F401 - registra sqlite/postgres/mysql/duckdb (fully_supported) + sqlserver/oracle/db2/snowflake/bigquery/redshift (partial/migration_supported)
from .core import errors
from .compat.runtime import connect
from .core.planner import TranslationResult, translate

__version__ = "0.4.0"

__all__ = ["translate", "TranslationResult", "connect", "errors"]
