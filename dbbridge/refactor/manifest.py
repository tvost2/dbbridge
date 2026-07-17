"""Manifesto e relatorios do `eject` — tudo grava em `<projeto>/.dbbridge/`, nunca fora do projeto
do cliente. Cada rodada (`analyze`/`dry-run`/`apply`/`migrate`/`validate`/`finalize`) atualiza o
mesmo manifesto, entao `.dbbridge/eject-manifest.json` sempre reflete o estado mais recente
conhecido — e o que `rollback.py` e `--finalize` leem pra decidir se e seguro prosseguir.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

MANIFEST_DIRNAME = ".dbbridge"
_SUBDIRS = ("patches", "backups", "rollback", "generated-migrations", "data-reconciliation", "logs")


def manifest_root(project_root: str | Path) -> Path:
    return Path(project_root) / MANIFEST_DIRNAME


def ensure_manifest_layout(project_root: str | Path) -> Path:
    root = manifest_root(project_root)
    root.mkdir(parents=True, exist_ok=True)
    for sub in _SUBDIRS:
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


@dataclass
class EjectManifest:
    dbbridge_version: str
    project_root: str
    source_databases: list[str] = field(default_factory=list)
    target_database: str = ""
    style: str = "preserve-current-style"
    languages: list[str] = field(default_factory=list)
    frameworks: list[str] = field(default_factory=list)
    mode_history: list[str] = field(default_factory=list)
    files_analyzed: int = 0
    files_changed: list[str] = field(default_factory=list)
    patches_planned: int = 0
    patches_applied: int = 0
    patches_failed: int = 0
    migrations_generated: list[str] = field(default_factory=list)
    validations: dict = field(default_factory=dict)
    test_results: dict | None = None
    risks: list[str] = field(default_factory=list)
    ai_decisions_count: int = 0
    # Diferente de `ai_decisions_count` (que pode ser 0 tanto quando a IA nunca rodou quanto
    # quando ela rodou e concordou 100% com o plano deterministico, sem nada a acrescentar) --
    # este campo distingue os dois casos, necessario pra quem cobra/mede uso de IA por chamada
    # de verdade (ver dbbridge/server/services/analyze.py) nunca cobrar por uma chamada que nunca
    # aconteceu.
    ai_conciliation_succeeded: bool = False
    blockers: list[str] = field(default_factory=list)
    rollback_available: bool = False
    finalized: bool = False
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    def to_dict(self) -> dict:
        return dict(vars(self))

    @classmethod
    def from_dict(cls, data: dict) -> EjectManifest:
        return cls(**{k: v for k, v in data.items() if k in cls.__dataclass_fields__})


def write_manifest(project_root: str | Path, manifest: EjectManifest) -> Path:
    root = ensure_manifest_layout(project_root)
    manifest.updated_at = datetime.now(timezone.utc).isoformat()
    path = root / "eject-manifest.json"
    path.write_text(json.dumps(manifest.to_dict(), indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def read_manifest(project_root: str | Path) -> EjectManifest | None:
    path = manifest_root(project_root) / "eject-manifest.json"
    if not path.exists():
        return None
    return EjectManifest.from_dict(json.loads(path.read_text(encoding="utf-8")))


def write_json_report(project_root: str | Path, filename: str, data: dict) -> Path:
    root = ensure_manifest_layout(project_root)
    path = root / filename
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return path


def write_text_report(project_root: str | Path, filename: str, text: str) -> Path:
    root = ensure_manifest_layout(project_root)
    path = root / filename
    path.write_text(text, encoding="utf-8")
    return path


def append_ai_decision(project_root: str | Path, decision: dict) -> None:
    root = ensure_manifest_layout(project_root)
    path = root / "ai-decisions.jsonl"
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(decision, ensure_ascii=False) + "\n")


__all__ = [
    "MANIFEST_DIRNAME",
    "EjectManifest",
    "manifest_root",
    "ensure_manifest_layout",
    "write_manifest",
    "read_manifest",
    "write_json_report",
    "write_text_report",
    "append_ai_decision",
]
