"""Semantic Operation IR — representa uma operacao de persistencia (ler/escrever/atualizar/...)
de forma independente do banco, ANTES de decidir como convertê-la.

Isto e deliberadamente uma familia de 6 dataclasses SEPARADAS (`RelationalOperation`,
`DocumentOperation`, `GraphOperation`, `SearchOperation`, `KeyValueOperation`,
`WideColumnOperation`), nao uma unica estrutura universal — forcar chave-valor e grafo a
compartilhar os mesmos campos ("joins", "partition_key") seria fingir que sao a mesma coisa. Cada
uma so tem os atributos que fazem sentido semantico pra sua familia (ver `core.types.DataModel`
pras mesmas 6 familias usadas no resto do projeto).

Pipeline obrigatorio que consome isto (ver `docs/guide.md`):

    Parser especifico -> Semantic Operation IR -> Capability Analyzer -> Strategy Planner
    -> Renderer/Projector/Rewriter -> Validator

Nunca renderizar direto da saida do parser — todo mundo passa por aqui primeiro.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from enum import Enum


class OperationKind(str, Enum):
    READ = "read"
    WRITE = "write"
    UPDATE = "update"
    DELETE = "delete"
    INDEX = "index"
    TRANSACTION = "transaction"
    SCHEMA = "schema"


class _ToDictMixin:
    def to_dict(self) -> dict:
        return asdict(self)  # type: ignore[call-overload]


@dataclass
class RelationalOperation(_ToDictMixin):
    """SELECT/INSERT/UPDATE/DELETE, joins, CTEs, window functions — o vocabulario relacional."""

    kind: OperationKind
    entity: str
    filters: list[dict] = field(default_factory=list)
    projections: list[str] = field(default_factory=list)
    joins: list[dict] = field(default_factory=list)
    aggregations: list[dict] = field(default_factory=list)
    order_by: list[str] = field(default_factory=list)
    limit: int | None = None
    offset: int | None = None
    in_transaction: bool = False
    window_functions: list[dict] = field(default_factory=list)
    recursive_cte: bool = False
    upsert: bool = False


@dataclass
class DocumentOperation(_ToDictMixin):
    """find/aggregate/pipeline de banco documental — estagios de pipeline (`$lookup`, `$facet`,
    `$group`, ...) ficam em `pipeline_stages`, nunca convertidos direto (ver
    `semantic/parsers/mongo_query.py`)."""

    kind: OperationKind
    collection: str
    filters: list[dict] = field(default_factory=list)
    projections: list[str] = field(default_factory=list)
    pipeline_stages: list[dict] = field(default_factory=list)
    sort: list[str] = field(default_factory=list)
    limit: int | None = None
    skip: int | None = None
    upsert: bool = False
    in_transaction: bool = False
    change_stream: bool = False
    schema_validation: dict | None = None


@dataclass
class GraphOperation(_ToDictMixin):
    """MATCH/MERGE/CREATE/DELETE de grafo — padrao de caminho fica em `pattern` como TEXTO
    canonico (ex: `(a:User)-[:FOLLOWS]->(b:User)`), nunca reinterpretado como SQL."""

    kind: OperationKind
    pattern: str | None = None
    labels: list[str] = field(default_factory=list)
    relationship_types: list[str] = field(default_factory=list)
    properties: dict = field(default_factory=dict)
    filters: list[dict] = field(default_factory=list)
    return_fields: list[str] = field(default_factory=list)
    shortest_path: bool = False
    variable_length: bool = False
    detach_delete: bool = False


@dataclass
class SearchOperation(_ToDictMixin):
    """Query de busca textual — separado de mapping/index (ver `automation/search_target.py`
    pra projecao de mapping; isto aqui e so a OPERACAO de busca)."""

    kind: OperationKind
    index: str
    query_type: str | None = None  # "match" | "term" | "bool" | "range" | "wildcard" | ...
    filters: list[dict] = field(default_factory=list)
    aggregations: list[dict] = field(default_factory=list)
    nested_fields: list[str] = field(default_factory=list)
    highlight: bool = False
    score: bool = True
    vector_search: bool = False


@dataclass
class KeyValueOperation(_ToDictMixin):
    """Operacao chave-valor — a ESTRUTURA (`structure`) importa tanto quanto a chave, ja que
    Redis nao tem um tipo de valor unico (ver `automation/key_value_target.py`)."""

    kind: OperationKind
    key_pattern: str
    structure: str = "string"  # "string" | "hash" | "list" | "set" | "sorted_set" | "stream" | "bitmap" | "hyperloglog"
    ttl_seconds: int | None = None
    pubsub_channel: str | None = None
    atomic_script: bool = False


@dataclass
class WideColumnOperation(_ToDictMixin):
    """Operacao wide-column — partition/clustering key sao OBRIGATORIAS pra qualquer operacao
    real (ver `automation/wide_column_target.py`, que bloqueia gerar CQL sem elas)."""

    kind: OperationKind
    table: str
    partition_key: list[str] = field(default_factory=list)
    clustering_key: list[str] = field(default_factory=list)
    filters: list[dict] = field(default_factory=list)
    consistency_level: str | None = None
    ttl_seconds: int | None = None
    lightweight_transaction: bool = False
    batch: bool = False


SemanticOperation = (
    RelationalOperation | DocumentOperation | GraphOperation | SearchOperation | KeyValueOperation | WideColumnOperation
)


__all__ = [
    "OperationKind",
    "RelationalOperation",
    "DocumentOperation",
    "GraphOperation",
    "SearchOperation",
    "KeyValueOperation",
    "WideColumnOperation",
    "SemanticOperation",
]
