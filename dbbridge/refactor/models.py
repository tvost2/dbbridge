"""Modelos de referencia do `eject` — cada `*Reference` e um ponto de persistencia encontrado no
projeto do cliente pelo scanner, com informacao suficiente pra planejar, transformar e reverter.

Deliberadamente dataclasses simples (sem logica) — a logica de deteccao mora em `scanner.py`/
`detector.py`, a de decisao em `planner.py`, a de transformacao em `transformations/`.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class CodeSpan:
    file: Path
    start_line: int
    end_line: int

    def to_dict(self) -> dict:
        return {"file": str(self.file), "start_line": self.start_line, "end_line": self.end_line}


@dataclass(frozen=True)
class ConnectionReference:
    span: CodeSpan
    language: str
    framework: str | None
    source_database: str | None
    style: str  # "native_driver" | "orm" | "dbbridge_compat" | "unknown"
    original_text: str
    confidence: float
    requires_ai: bool = False
    blockers: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "span": self.span.to_dict(),
            "language": self.language,
            "framework": self.framework,
            "source_database": self.source_database,
            "style": self.style,
            "original_text": self.original_text,
            "confidence": self.confidence,
            "requires_ai": self.requires_ai,
            "blockers": list(self.blockers),
        }


@dataclass(frozen=True)
class QueryReference:
    file: Path
    start_line: int
    end_line: int
    source_database: str | None
    query_kind: str  # "select" | "insert" | "update" | "delete" | "ddl" | "aggregation" | "other"
    original_text: str
    canonical_ir: object | None
    parameter_style: str | None
    transaction_context: str | None
    confidence: float
    requires_ai: bool
    blockers: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "file": str(self.file),
            "start_line": self.start_line,
            "end_line": self.end_line,
            "source_database": self.source_database,
            "query_kind": self.query_kind,
            "original_text": self.original_text,
            "parameter_style": self.parameter_style,
            "transaction_context": self.transaction_context,
            "confidence": self.confidence,
            "requires_ai": self.requires_ai,
            "blockers": list(self.blockers),
        }


@dataclass(frozen=True)
class ModelReference:
    span: CodeSpan
    language: str
    framework: str | None
    entity_name: str
    source_database: str | None
    confidence: float
    requires_ai: bool = False
    blockers: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "span": self.span.to_dict(),
            "language": self.language,
            "framework": self.framework,
            "entity_name": self.entity_name,
            "source_database": self.source_database,
            "confidence": self.confidence,
            "requires_ai": self.requires_ai,
            "blockers": list(self.blockers),
        }


@dataclass(frozen=True)
class RepositoryReference:
    span: CodeSpan
    language: str
    framework: str | None
    class_name: str
    source_database: str | None
    confidence: float
    requires_ai: bool = False

    def to_dict(self) -> dict:
        return {
            "span": self.span.to_dict(),
            "language": self.language,
            "framework": self.framework,
            "class_name": self.class_name,
            "source_database": self.source_database,
            "confidence": self.confidence,
            "requires_ai": self.requires_ai,
        }


@dataclass(frozen=True)
class MigrationReference:
    span: CodeSpan
    framework: str | None
    description: str
    is_historical: bool = True

    def to_dict(self) -> dict:
        return {
            "span": self.span.to_dict(),
            "framework": self.framework,
            "description": self.description,
            "is_historical": self.is_historical,
        }


@dataclass(frozen=True)
class ConfigurationReference:
    span: CodeSpan
    key: str
    value_kind: str  # "dsn" | "host" | "port" | "credential" | "pool" | "other"
    original_text: str
    contains_secret: bool = False

    def to_dict(self) -> dict:
        return {
            "span": self.span.to_dict(),
            "key": self.key,
            "value_kind": self.value_kind,
            "original_text": "[REDACTED]" if self.contains_secret else self.original_text,
            "contains_secret": self.contains_secret,
        }


@dataclass(frozen=True)
class DependencyReference:
    file: Path
    manager: str  # "pip" | "poetry" | "npm" | "yarn" | "pnpm"
    package: str
    version: str | None
    role: str  # "driver" | "orm" | "dbbridge" | "other"

    def to_dict(self) -> dict:
        return {
            "file": str(self.file),
            "manager": self.manager,
            "package": self.package,
            "version": self.version,
            "role": self.role,
        }


@dataclass(frozen=True)
class TestReference:
    span: CodeSpan
    framework: str | None
    uses_fixture_database: bool

    def to_dict(self) -> dict:
        return {
            "span": self.span.to_dict(),
            "framework": self.framework,
            "uses_fixture_database": self.uses_fixture_database,
        }


@dataclass(frozen=True)
class UnsupportedReference:
    span: CodeSpan
    database: str
    reason: str

    def to_dict(self) -> dict:
        return {"span": self.span.to_dict(), "database": self.database, "reason": self.reason}


@dataclass(frozen=True)
class ProjectPersistenceIR:
    """A unidade que passa do scanner pro planner — tudo que o `eject` sabe sobre como o projeto
    persiste dados hoje, mais o destino escolhido."""

    project_root: Path
    languages: tuple[str, ...]
    frameworks: tuple[str, ...]
    source_databases: tuple[str, ...]
    target_database: str
    connection_sites: tuple[ConnectionReference, ...] = ()
    query_sites: tuple[QueryReference, ...] = ()
    model_sites: tuple[ModelReference, ...] = ()
    repository_sites: tuple[RepositoryReference, ...] = ()
    migration_sites: tuple[MigrationReference, ...] = ()
    configuration_sites: tuple[ConfigurationReference, ...] = ()
    dependency_sites: tuple[DependencyReference, ...] = ()
    test_sites: tuple[TestReference, ...] = ()
    unsupported_sites: tuple[UnsupportedReference, ...] = ()

    def to_dict(self) -> dict:
        return {
            "project_root": str(self.project_root),
            "languages": list(self.languages),
            "frameworks": list(self.frameworks),
            "source_databases": list(self.source_databases),
            "target_database": self.target_database,
            "connection_sites": [s.to_dict() for s in self.connection_sites],
            "query_sites": [s.to_dict() for s in self.query_sites],
            "model_sites": [s.to_dict() for s in self.model_sites],
            "repository_sites": [s.to_dict() for s in self.repository_sites],
            "migration_sites": [s.to_dict() for s in self.migration_sites],
            "configuration_sites": [s.to_dict() for s in self.configuration_sites],
            "dependency_sites": [s.to_dict() for s in self.dependency_sites],
            "test_sites": [s.to_dict() for s in self.test_sites],
            "unsupported_sites": [s.to_dict() for s in self.unsupported_sites],
        }

    @property
    def total_sites(self) -> int:
        return (
            len(self.connection_sites)
            + len(self.query_sites)
            + len(self.model_sites)
            + len(self.repository_sites)
            + len(self.migration_sites)
            + len(self.configuration_sites)
            + len(self.dependency_sites)
            + len(self.test_sites)
        )
