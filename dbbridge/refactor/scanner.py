"""Scanner do `eject` — percorre um projeto e monta o `ProjectPersistenceIR` (ver `models.py`).
Generaliza `scanner/scanner.py` (que so procura SQL incompativel entre 2 dialetos SQL) pra
qualquer linguagem/framework/banco conhecido pelo registro de `frameworks/`/`capabilities.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from . import languages  # noqa: F401 - garante que python/javascript/typescript estao registrados
from .capabilities import get_database_capabilities, normalize_database_name
from .dependencies import scan_dependency_files
from .languages.base import language_for_file
from .models import (
    ConfigurationReference,
    ConnectionReference,
    MigrationReference,
    ProjectPersistenceIR,
    QueryReference,
    TestReference,
    UnsupportedReference,
)

DEFAULT_EXCLUDE_DIRS = frozenset(
    {
        ".git",
        "node_modules",
        ".venv",
        "venv",
        "env",
        "dist",
        "build",
        "__pycache__",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        ".dbbridge_backups",
        ".dbbridge",
    }
)

_MIGRATION_DIR_HINTS = ("migrations", "alembic", "prisma")
_TEST_FILE_HINTS = ("test_", "_test", ".test.", ".spec.")
_TEST_FIXTURE_HINTS = ("fixture", "conftest", "testcontainer", ":memory:", "sqlite3.connect(\":memory:\")", "mock")


@dataclass
class ScanOptions:
    exclude_dirs: frozenset[str] = DEFAULT_EXCLUDE_DIRS
    follow_external_symlinks: bool = False


@dataclass
class _Accumulator:
    languages: set[str] = field(default_factory=set)
    frameworks: set[str] = field(default_factory=set)
    source_databases: set[str] = field(default_factory=set)
    connection_sites: list[ConnectionReference] = field(default_factory=list)
    query_sites: list[QueryReference] = field(default_factory=list)
    configuration_sites: list[ConfigurationReference] = field(default_factory=list)
    test_sites: list[TestReference] = field(default_factory=list)
    unsupported_sites: list[UnsupportedReference] = field(default_factory=list)
    migration_sites: list[MigrationReference] = field(default_factory=list)


def _is_excluded(path: Path, project_root: Path, exclude_dirs: frozenset[str]) -> bool:
    return any(part in exclude_dirs for part in path.relative_to(project_root).parts)


def _is_external_symlink(path: Path, project_root: Path) -> bool:
    if not path.is_symlink():
        return False
    try:
        target = path.resolve()
    except OSError:
        return True
    try:
        target.relative_to(project_root.resolve())
        return False
    except ValueError:
        return True


def _is_test_file(path: Path) -> bool:
    name = path.name.lower()
    return any(hint in name for hint in _TEST_FILE_HINTS) or "tests" in path.parts or "test" in path.parts


def _is_migration_file(path: Path) -> bool:
    return any(part.lower() in _MIGRATION_DIR_HINTS for part in path.parts)


def _record_unsupported(acc: _Accumulator, path: Path, database_hint: str | None) -> None:
    if not database_hint:
        return
    caps = get_database_capabilities(database_hint)
    if caps is None:
        return
    from .capabilities import SupportLevel

    if caps.level in (SupportLevel.UNSUPPORTED, SupportLevel.ANALYZE_ONLY):
        from .models import CodeSpan

        acc.unsupported_sites.append(
            UnsupportedReference(
                span=CodeSpan(path, 1, 1),
                database=caps.name,
                reason=f"Banco '{caps.name}' tem nivel de suporte '{caps.level.value}' — "
                f"deteccao apenas, sem parser/blueprint/rewrite automatico.",
            )
        )


def scan_project(project_root: str | Path, target_database: str, *, options: ScanOptions | None = None) -> ProjectPersistenceIR:
    root = Path(project_root).resolve()
    options = options or ScanOptions()
    acc = _Accumulator()

    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        if _is_excluded(path, root, options.exclude_dirs):
            continue
        if not options.follow_external_symlinks and _is_external_symlink(path, root):
            continue

        adapter = language_for_file(path)
        if adapter is None:
            continue
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (UnicodeDecodeError, OSError):
            continue

        acc.languages.add(adapter.name)
        frameworks = adapter.detect_frameworks(text)
        acc.frameworks |= frameworks

        connections = adapter.find_connection_sites(path, text)
        acc.connection_sites.extend(connections)
        for conn in connections:
            if conn.source_database:
                normalized = normalize_database_name(conn.source_database)
                acc.source_databases.add(normalized)
                _record_unsupported(acc, path, normalized)

        acc.query_sites.extend(adapter.find_query_sites(path, text))
        acc.configuration_sites.extend(adapter.find_configuration_sites(path, text))

        if _is_test_file(path):
            lowered = text.lower()
            uses_fixture = any(hint in lowered for hint in _TEST_FIXTURE_HINTS)
            acc.test_sites.append(TestReference(span=_whole_file_span(path, text), framework=None, uses_fixture_database=uses_fixture))
        elif _is_migration_file(path):
            acc.migration_sites.append(
                MigrationReference(span=_whole_file_span(path, text), framework=None, description=f"Migration: {path.name}")
            )

    dependency_sites = scan_dependency_files(root, options.exclude_dirs)

    return ProjectPersistenceIR(
        project_root=root,
        languages=tuple(sorted(acc.languages)),
        frameworks=tuple(sorted(acc.frameworks)),
        source_databases=tuple(sorted(acc.source_databases)),
        target_database=normalize_database_name(target_database),
        connection_sites=tuple(acc.connection_sites),
        query_sites=tuple(acc.query_sites),
        model_sites=(),
        repository_sites=(),
        migration_sites=tuple(acc.migration_sites),
        configuration_sites=tuple(acc.configuration_sites),
        dependency_sites=tuple(dependency_sites),
        test_sites=tuple(acc.test_sites),
        unsupported_sites=tuple(acc.unsupported_sites),
    )


def _whole_file_span(path: Path, text: str):
    from .models import CodeSpan

    total_lines = max(1, len(text.splitlines()))
    return CodeSpan(path, 1, total_lines)


__all__ = ["ScanOptions", "DEFAULT_EXCLUDE_DIRS", "scan_project"]
