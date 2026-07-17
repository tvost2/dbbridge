"""IR (Intermediate Representation) canônica — o modelo comum que todo dialeto converge PRA (parser)
e converge DE (renderer). Nenhuma classe aqui sabe nada sobre SQLite/Postgres/MySQL especificamente;
esse é o ponto inteiro da arquitetura (ver core/parser.py e core/renderer.py pros pontos de extensão).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .types import CanonicalType, DataModel, SemanticRisk


@dataclass
class SemanticNote:
    risk: SemanticRisk
    target: str
    message: str
    suggestion: str | None = None


@dataclass
class PhysicalOption:
    key: str
    value: str
    dialect: str | None = None


@dataclass
class Column:
    name: str
    type: CanonicalType
    nullable: bool = True
    primary_key: bool = False
    auto_increment: bool = False
    unique: bool = False
    default: str | None = None  # texto do literal/expressão de default, já em forma canônica
    length: int | None = None  # pra VARCHAR
    precision: int | None = None  # pra NUMERIC (dígitos totais)
    scale: int | None = None  # pra NUMERIC (dígitos após a vírgula)
    enum_values: list[str] = field(default_factory=list)  # pra CanonicalType.ENUM
    comment: str | None = None


@dataclass
class ForeignKey:
    name: str | None
    columns: list[str]
    ref_table: str
    ref_columns: list[str]
    on_delete: str | None = None  # 'CASCADE' | 'SET NULL' | 'RESTRICT' | None
    on_update: str | None = None


@dataclass
class UniqueConstraint:
    name: str | None
    columns: list[str]


@dataclass
class CheckConstraint:
    name: str | None
    expression: str  # expressão booleana em forma canônica simples (ex: "price >= 0")


@dataclass
class Index:
    name: str
    columns: list[str]
    unique: bool = False
    expression: str | None = None
    predicate: str | None = None


@dataclass
class Table:
    name: str
    columns: list[Column] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    unique_constraints: list[UniqueConstraint] = field(default_factory=list)
    check_constraints: list[CheckConstraint] = field(default_factory=list)
    indexes: list[Index] = field(default_factory=list)
    namespace: str | None = None
    physical_options: list[PhysicalOption] = field(default_factory=list)
    notes: list[SemanticNote] = field(default_factory=list)

    def column(self, name: str) -> Column | None:
        return next((c for c in self.columns if c.name == name), None)

    @property
    def primary_key_columns(self) -> list[str]:
        return [c.name for c in self.columns if c.primary_key]


@dataclass
class View:
    name: str
    query: str  # texto do SELECT em forma canônica simples (sem tradução de sintaxe do dialeto origem)


@dataclass
class Trigger:
    name: str
    table: str
    timing: str  # 'BEFORE' | 'AFTER' | 'INSTEAD OF'
    event: str  # 'INSERT' | 'UPDATE' | 'DELETE'
    body: str  # corpo bruto — trigger é o caso mais dialect-specific, quase sempre REVIEW_REQUIRED


@dataclass
class Enum:
    name: str
    values: list[str]


@dataclass
class Routine:
    name: str
    kind: str  # FUNCTION | PROCEDURE
    body: str
    dialect: str | None = None


@dataclass
class Sequence:
    name: str
    start: int | None = None
    increment: int | None = None


@dataclass
class DocumentCollection:
    name: str
    fields: list[Column] = field(default_factory=list)
    source_table: str | None = None
    embedded_collections: list[str] = field(default_factory=list)
    reference_fields: list[str] = field(default_factory=list)
    notes: list[SemanticNote] = field(default_factory=list)


@dataclass
class Schema:
    """Container de tudo que um dialeto consegue extrair de um schema — a unidade que passa pela
    pipeline parser -> IR -> renderer inteira de uma vez."""

    tables: list[Table] = field(default_factory=list)
    views: list[View] = field(default_factory=list)
    triggers: list[Trigger] = field(default_factory=list)
    enums: list[Enum] = field(default_factory=list)
    routines: list[Routine] = field(default_factory=list)
    sequences: list[Sequence] = field(default_factory=list)
    collections: list[DocumentCollection] = field(default_factory=list)
    data_model: DataModel = DataModel.RELATIONAL
    notes: list[SemanticNote] = field(default_factory=list)

    def table(self, name: str) -> Table | None:
        return next((t for t in self.tables if t.name == name), None)

    def collection(self, name: str) -> DocumentCollection | None:
        return next((c for c in self.collections if c.name == name), None)
