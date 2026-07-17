"""DBBridgeKit: IR canonica para migracao segura entre SQLite, PostgreSQL, MySQL e MongoDB."""

from . import dialects  # noqa: F401 - registra sqlite/postgres/mysql (fully_supported) + sqlserver/oracle/db2/snowflake/bigquery/redshift/duckdb (partial)
from .core import errors
from .compat.runtime import connect
from .core.planner import TranslationResult, translate

__version__ = "0.1.0"

__all__ = ["translate", "TranslationResult", "connect", "errors"]
