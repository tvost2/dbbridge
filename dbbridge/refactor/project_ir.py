"""Ponto de entrada pra montar o `ProjectPersistenceIR` — fina camada sobre `scanner.py::scan_project`
(mantido como nome/arquivo separado por clareza de intencao: "scanner" acha os pontos, "project_ir"
e a unidade que atravessa o resto do pipeline do `eject`, mesmo papel que `core/ir.py::Schema` tem
pro pipeline SQL)."""

from __future__ import annotations

from pathlib import Path

from .models import ProjectPersistenceIR
from .scanner import ScanOptions, scan_project


def build_project_ir(
    project_root: str | Path, target_database: str, *, options: ScanOptions | None = None
) -> ProjectPersistenceIR:
    return scan_project(project_root, target_database, options=options)


__all__ = ["build_project_ir"]
