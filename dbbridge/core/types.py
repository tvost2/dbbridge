"""Sistema de tipos canônico — o vocabulário comum que todo dialeto mapeia PARA (no parser) e DE
(no renderer). Isso é o que permite N dialetos se conectarem através de UM ponto central em vez de
N×N conversores diretos: cada dialeto só precisa saber conversar com o `CanonicalType`, nunca com
os outros dialetos diretamente.
"""

from __future__ import annotations

from enum import Enum


class CanonicalType(str, Enum):
    """Vocabulário de tipos que a IR entende. Deliberadamente um conjunto PEQUENO e bem definido —
    cobre o que os dialetos suportados (Fase 1: SQLite/Postgres) realmente precisam representar,
    não uma tentativa de modelar todo tipo de coluna que já existiu em algum banco."""

    INTEGER = "integer"
    SMALLINT = "smallint"
    BIGINT = "bigint"
    FLOAT = "float"
    NUMERIC = "numeric"  # precisão/escala arbitrária (DECIMAL/NUMERIC)
    BOOLEAN = "boolean"
    TEXT = "text"
    VARCHAR = "varchar"  # string de tamanho limitado (tem `length`)
    DATE = "date"
    TIME = "time"
    DATETIME = "datetime"  # sem timezone
    TIMESTAMP_TZ = "timestamp_tz"
    JSON = "json"
    UUID = "uuid"
    BINARY = "binary"  # BLOB/BYTEA
    ENUM = "enum"  # valores fixos — ver Column.enum_values


# Tipos que exigem um parâmetro extra pra renderizar direito (tamanho, precisão/escala, valores de enum).
TYPES_WITH_LENGTH = {CanonicalType.VARCHAR}
TYPES_WITH_PRECISION = {CanonicalType.NUMERIC}


class Ambiguity(str, Enum):
    """Por que uma tradução NÃO foi feita automaticamente — usado tanto pelo parser (DDL não
    reconhecido) quanto pelo scanner (padrão de código arriscado)."""

    UNRECOGNIZED_DDL = "unrecognized_ddl"
    UNSUPPORTED_TYPE = "unsupported_type"
    AMBIGUOUS_DEFAULT = "ambiguous_default"
    UNSUPPORTED_EXPRESSION = "unsupported_expression"
    MULTIPLE_STATEMENTS_IN_ONE = "multiple_statements_in_one"


class SemanticRisk(str, Enum):
    """Nivel de risco semantico de uma decisao de migracao."""

    AUTO = "auto"
    REVIEW_REQUIRED = "review_required"
    BLOCKED = "blocked"


class DataModel(str, Enum):
    """Familia de modelo de dados alvo.

    SQL continua sendo relacional; NoSQL entra como familias separadas para a IR poder planejar
    transicoes sem fingir que tabela, documento, grafo e chave-valor sao a mesma coisa.
    """

    RELATIONAL = "relational"
    DOCUMENT = "document"
    GRAPH = "graph"
    KEY_VALUE = "key_value"
    WIDE_COLUMN = "wide_column"
    SEARCH = "search"
