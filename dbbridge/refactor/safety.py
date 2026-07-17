"""Gates de seguranca do `eject` — nada aqui e opcional ou "ligado por padrao depois"; toda funcao
abaixo e chamada pelo `ejector.py` ANTES de qualquer escrita real (codigo ou banco). Reaproveita o
mascaramento de segredo ja existente em `automation/hybrid.py` (mesmos padroes, um so lugar de
verdade) e generaliza a deteccao de URI de producao que ja existia so pra MongoDB
(`automation/mongodb.py::is_safe_simulation_uri`) pra qualquer DSN relacional ou nao-relacional.
"""

from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from ..automation.hybrid import sanitize_text

__all__ = [
    "sanitize_text",
    "is_production_looking_dsn",
    "check_migration_allowed",
    "detect_destructive_statements",
    "git_status",
    "DESTRUCTIVE_KEYWORDS",
]

_PROD_HINTS = ("prod", "production", "primary", "main-db", "live")
_LOCAL_HINTS = ("localhost", "127.0.0.1", "::1", "0.0.0.0")


def is_production_looking_dsn(dsn: str, *, allowed_hosts: tuple[str, ...] = ()) -> bool:
    """True quando o DSN PARECE producao — nunca decide sozinho usando so o nome do banco (o
    princípio explicito do spec: substring de nome nao basta). Considera host allowlist, dica
    textual de producao E ausencia de qualquer marcador local."""
    lowered = dsn.lower()
    host_match = re.search(r"(?:host=|@|://)([a-z0-9_.\-]+)", lowered)
    host = host_match.group(1) if host_match else ""
    if host and any(host == allowed.lower() for allowed in allowed_hosts):
        return False
    if any(hint in lowered for hint in _LOCAL_HINTS):
        return False
    if any(hint in lowered for hint in _PROD_HINTS):
        return True
    # sem marcador local nenhum e host explicito que nao e localhost -> trata como producao por
    # padrao (conservador: exige --allow-host/--confirm-production em vez de assumir seguranca).
    return bool(host)


@dataclass
class MigrationGateResult:
    allowed: bool
    reasons: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {"allowed": self.allowed, "reasons": list(self.reasons)}


def check_migration_allowed(
    dsn: str,
    *,
    confirm_production: bool,
    allow_hosts: tuple[str, ...],
    backup_confirmed: bool,
    plan_blocked: bool,
    target_supports_execution: bool,
) -> MigrationGateResult:
    reasons: list[str] = []
    if plan_blocked:
        reasons.append("Plano contem bloqueadores semanticos nao resolvidos.")
    if not target_supports_execution:
        reasons.append("Banco-alvo ainda nao suporta execucao real (ver capabilities.py).")
    if is_production_looking_dsn(dsn, allowed_hosts=allow_hosts) and not confirm_production:
        reasons.append("DSN parece producao — use --confirm-production e --allow-host explicitamente.")
    if not backup_confirmed:
        reasons.append("Backup do banco de origem nao confirmado — use --backup-confirmed apos criar um.")
    return MigrationGateResult(allowed=not reasons, reasons=tuple(reasons))


DESTRUCTIVE_KEYWORDS = (
    "DROP TABLE",
    "DROP COLLECTION",
    "DROP DATABASE",
    "DROP INDEX",
    "TRUNCATE",
    "DELETE FROM",
    "ALTER TABLE .* DROP COLUMN",
)

_DESTRUCTIVE_PATTERNS = [re.compile(rf"\b{kw}\b", re.IGNORECASE) for kw in DESTRUCTIVE_KEYWORDS]


def detect_destructive_statements(text: str) -> tuple[str, ...]:
    found = []
    for pattern in _DESTRUCTIVE_PATTERNS:
        if pattern.search(text):
            found.append(pattern.pattern)
    return tuple(found)


@dataclass
class GitStatus:
    is_git_repo: bool
    is_dirty: bool
    untracked: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {"is_git_repo": self.is_git_repo, "is_dirty": self.is_dirty, "untracked": list(self.untracked)}


def git_status(project_root: str | Path) -> GitStatus:
    root = Path(project_root)
    if not (root / ".git").exists():
        return GitStatus(is_git_repo=False, is_dirty=False)
    try:
        result = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return GitStatus(is_git_repo=True, is_dirty=False)
    lines = [line for line in result.stdout.splitlines() if line.strip()]
    return GitStatus(is_git_repo=True, is_dirty=bool(lines), untracked=tuple(lines))
