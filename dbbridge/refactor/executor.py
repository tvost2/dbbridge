"""Executor do `eject` — pega as `EjectDecision` do planner, gera os `Patch` correspondentes
(`transformations/`) e aplica so os que passam no gate de confianca (`confidence.py`). Mecanico de
proposito: nao decide ESTRATEGIA (isso e `planner.py`), so decide SE aplica e aplica com seguranca
via `patches.py` (backup automatico, reversao se o resultado nao for Python valido).
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from .confidence import ConfidenceLevel, can_auto_apply
from .dependencies import RECOMMENDED_DRIVER, add_dependency_to_requirements
from .models import ProjectPersistenceIR
from .patches import APPLIED, Patch, apply_patches_to_file, backup_file
from .planner import EjectDecision, EjectPlan
from .transformations.connections import generate_connection_patch
from .transformations.imports import generate_add_native_import_patch


@dataclass
class ExecutionSummary:
    patches_planned: list[Patch] = field(default_factory=list)
    patches_applied: list[Patch] = field(default_factory=list)
    patches_skipped: list[Patch] = field(default_factory=list)
    files_changed: list[str] = field(default_factory=list)
    dependency_changes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "patches_planned": [p.to_dict() for p in self.patches_planned],
            "patches_applied": [p.to_dict() for p in self.patches_applied],
            "patches_skipped": [p.to_dict() for p in self.patches_skipped],
            "files_changed": self.files_changed,
            "dependency_changes": self.dependency_changes,
        }


def _connection_patches(plan: EjectPlan) -> list[tuple[Patch, EjectDecision]]:
    """Gera TODOS os patches de conexao candidatos, sem filtrar por confianca — quem decide se
    aplica e `apply_eject_patches`/o gate de `--min-confidence`."""
    out = []
    for decision in plan.decisions:
        if decision.site_kind != "connection" or decision.strategy != "rewrite_native_driver":
            continue
        conn = plan.project_ir.connection_sites[decision.site_index]
        patch = generate_connection_patch(conn, target_database=plan.target_database, confidence=decision.confidence)
        if patch is not None:
            out.append((patch, decision))
    return out


def generate_all_patches(plan: EjectPlan) -> list[Patch]:
    """So GERA (nunca escreve) — usado pelo modo `--dry-run` e como preview do que `--apply` faria."""
    patches = [p for p, _ in _connection_patches(plan)]

    languages_by_file: dict[Path, str] = {}
    for conn in plan.project_ir.connection_sites:
        languages_by_file.setdefault(conn.span.file, conn.language)
    for file, language in languages_by_file.items():
        try:
            text = file.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError):
            continue
        import_patch = generate_add_native_import_patch(file, text, target_database=plan.target_database, language=language)
        if import_patch is not None:
            patches.append(import_patch)
    return patches


def apply_eject_patches(
    plan: EjectPlan, *, min_confidence: ConfidenceLevel = ConfidenceLevel.HIGH, allow_medium: bool = False
) -> ExecutionSummary:
    summary = ExecutionSummary()
    connection_patches = _connection_patches(plan)

    by_file: dict[Path, list[Patch]] = defaultdict(list)
    language_by_file: dict[Path, str] = {}
    for patch, decision in connection_patches:
        summary.patches_planned.append(patch)
        if can_auto_apply(decision.confidence, min_confidence=min_confidence, allow_medium=allow_medium):
            by_file[patch.file].append(patch)
            language_by_file.setdefault(patch.file, plan.project_ir.connection_sites[decision.site_index].language)

    for file, applicable in by_file.items():
        text = file.read_text(encoding="utf-8-sig")
        import_patch = generate_add_native_import_patch(
            file, text, target_database=plan.target_database, language=language_by_file[file]
        )
        if import_patch is not None:
            summary.patches_planned.append(import_patch)
            applicable.append(import_patch)

    for file, file_patches in by_file.items():
        backup_dir = file.parent / ".dbbridge" / "backups"
        ok, results = apply_patches_to_file(file, file_patches, backup_dir)
        applied_here = [p for p in results if p.status == APPLIED]
        summary.patches_applied.extend(applied_here)
        summary.patches_skipped.extend(p for p in results if p.status != APPLIED)
        if applied_here:
            summary.files_changed.append(str(file))
        if not ok:
            # apply_patches_to_file ja reverteu o arquivo pro estado original quando isso acontece.
            summary.files_changed = [f for f in summary.files_changed if f != str(file)]

    return summary


def apply_dependency_changes(
    project_ir: ProjectPersistenceIR, target_database: str, *, language: str = "python"
) -> list[str]:
    """So ADICIONA o driver recomendado do banco-alvo (deterministico, seguro) — REMOVER a
    dependencia do dbbridge acontece somente em `--finalize` (ver `ejector.py`), nunca aqui. Faz
    backup do arquivo ANTES de escrever (mesmo mecanismo de `patches.py::backup_file`), senao essa
    mudanca ficaria irreversivel — `rollback.py` nao teria como desfaze-la."""
    changed: list[str] = []
    recommended = RECOMMENDED_DRIVER.get((language, target_database))
    if recommended is None:
        return changed
    for dep in project_ir.dependency_sites:
        if dep.file.name in ("requirements.txt", "requirements-dev.txt") and dep.role == "dbbridge":
            backup_file(dep.file, dep.file.parent / ".dbbridge" / "backups")
            if add_dependency_to_requirements(dep.file, recommended):
                changed.append(str(dep.file))
    return changed


__all__ = ["ExecutionSummary", "generate_all_patches", "apply_eject_patches", "apply_dependency_changes"]
