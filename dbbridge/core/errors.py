"""Taxonomia canônica de erros de banco — o outro lado do Compatibility Mode.

`compat/runtime.py` já traduz a SINTAXE da query (placeholder, `last_insert_rowid()`/`lastval()`,
`INSERT OR IGNORE`/`ON CONFLICT`). Sem este módulo, o Compatibility Mode ainda vazava a exceção
NATIVA do driver de destino sem tradução nenhuma — código escrito pra capturar
`sqlite3.IntegrityError` quebrava (silenciosamente, sem capturar nada) assim que o mesmo `connect()`
apontasse pra Postgres, MySQL ou MongoDB, porque cada driver tem sua própria hierarquia de exceções.

Este módulo resolve a MESMA classe de problema para exceções que `translate_query()` resolve pra
SQL: qualquer driver nativo (`sqlite3`, `psycopg`, `pymysql`, `pymongo`) é traduzido pra UMA
hierarquia comum, preservando a exceção original em `.original` (e como `__cause__`, via `raise ... from e`)
pra quem precisar do detalhe específico do driver.

    try:
        db.execute("INSERT INTO users(email) VALUES (?)", (email,))
    except dbbridge.errors.UniqueViolationError:
        ...  # funciona igual não importa se o destino é sqlite, postgres, mysql ou mongodb

Casos não reconhecidos (mensagem/código de erro que o mapeamento não sabe interpretar) nunca viram
uma categoria "adivinhada" — caem em `UnknownDatabaseError`, mesmo princípio de
"nunca inventar tradução perigosa" que rege o resto da IR.
"""

from __future__ import annotations


class DBBridgeError(Exception):
    """Base de toda exceção canônica do DBBridge. Nunca levantada diretamente — sempre uma das
    subclasses abaixo, escolhida por `translate_error()`."""

    def __init__(self, message: str, *, original: Exception | None = None, dialect: str | None = None):
        super().__init__(message)
        self.original = original
        self.dialect = dialect

    def __repr__(self) -> str:  # pragma: no cover - conveniência de debug, sem lógica pra testar
        return f"{self.__class__.__name__}({str(self)!r}, dialect={self.dialect!r})"


class IntegrityViolationError(DBBridgeError):
    """Base comum das violações de constraint — categoria mais específica quando reconhecível."""


class UniqueViolationError(IntegrityViolationError):
    """Chave única/primária duplicada (`UNIQUE`, `PRIMARY KEY`, índice único no Mongo)."""


class ForeignKeyViolationError(IntegrityViolationError):
    """Referência a uma chave estrangeira inexistente, ou linha referenciada ainda em uso."""


class NotNullViolationError(IntegrityViolationError):
    """Coluna/campo obrigatório recebeu `NULL`."""


class CheckViolationError(IntegrityViolationError):
    """Valor viola uma `CHECK constraint` (ou validador de schema equivalente no Mongo)."""


class DataError(DBBridgeError):
    """Dado em si é o problema: tipo incompatível, valor fora do intervalo, string longa demais."""


class OperationalError(DBBridgeError):
    """Falha operacional — não é sobre os DADOS enviados, é sobre a OPERAÇÃO em si."""


class DatabaseConnectionError(OperationalError):
    """Não conseguiu conectar/manter conexão com o banco (nome propositalmente diferente do
    `ConnectionError` embutido do Python, pra não sombrear o builtin)."""


class QueryTimeoutError(OperationalError):
    """A operação foi cancelada por estourar um limite de tempo (`statement_timeout`,
    `maxTimeMS`, lock wait timeout)."""


class DeadlockError(OperationalError):
    """Duas transações concorrentes se travaram mutuamente — a aplicação normalmente resolve
    tentando de novo."""


class ProgrammingError(DBBridgeError):
    """Erro do lado de quem escreveu a query/comando: sintaxe inválida, tabela/coluna/coleção
    inexistente, tipo de comando não aplicável."""


class NotSupportedError(DBBridgeError):
    """O destino não suporta o recurso pedido (ex: `RETURNING` fora do Postgres, transação
    multi-documento fora de um replica set no Mongo standalone)."""


class UnknownDatabaseError(DBBridgeError):
    """Driver nativo levantou algo que o mapeamento deste dialeto não reconhece — em vez de
    adivinhar uma categoria, preserva a exceção original em `.original` pra quem precisar."""


# Nomes canônicos que `translate_error` abaixo de fato reconhece — mantido como constante pública
# pra quem precisar SABER a cobertura sem duplicar a lista à mão (ver
# `automation/capabilities.py::target_capability`, que deriva `error_translation` disto em vez de
# reimplementar o mesmo mapeamento com um risco real de divergir).
SUPPORTED_ERROR_TARGETS = (
    "sqlite",
    "postgres",
    "mysql",
    "duckdb",
    "snowflake",
    "mongodb",
    "neo4j",
    "opensearch",
    "cassandra",
)


def translate_error(dialect: str, exc: Exception) -> DBBridgeError:
    """Ponto de entrada único: traduz uma exceção NATIVA de driver (`sqlite3.*`, `psycopg.errors.*`,
    `pymysql.err.*`, `pymongo.errors.*`) pra hierarquia canônica acima. `dialect` é o TARGET real
    (o banco que a exceção veio de verdade), não o dialeto de origem do código.

    Chamado por `compat/runtime.py::Cursor.execute()` e por `automation/mongodb.py` — os dois
    pontos onde uma exceção de driver de verdade pode escapar pro código do cliente."""
    from ..dialects import sqlite as sqlite_dialect
    from ..dialects import postgres as postgres_dialect
    from ..dialects import mysql as mysql_dialect
    from ..dialects import duckdb as duckdb_dialect
    from ..dialects import snowflake as snowflake_dialect

    normalized = dialect.lower().replace("-", "").replace("_", "")
    if normalized in ("sqlite", "sqlite3"):
        return sqlite_dialect.translate_error(exc)
    if normalized in ("postgres", "postgresql", "pg"):
        return postgres_dialect.translate_error(exc)
    if normalized in ("mysql", "mariadb"):
        return mysql_dialect.translate_error(exc)
    if normalized == "duckdb":
        return duckdb_dialect.translate_error(exc)
    if normalized == "snowflake":
        return snowflake_dialect.translate_error(exc)
    if normalized in ("mongodb", "mongo"):
        from ..automation import mongodb as mongodb_dialect

        return mongodb_dialect.translate_error(exc)
    if normalized == "neo4j":
        from ..automation import neo4j_execution

        return neo4j_execution.translate_error(exc)
    if normalized == "opensearch":
        from ..automation import opensearch_execution

        return opensearch_execution.translate_error(exc)
    if normalized == "cassandra":
        from ..automation import cassandra_execution

        return cassandra_execution.translate_error(exc)
    return UnknownDatabaseError(str(exc), original=exc, dialect=dialect)
