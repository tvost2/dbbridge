"""Validacao estatica pos-transformacao — roda as FERRAMENTAS DO PROPRIO PROJETO (nunca instala
nada globalmente; se a ferramenta nao estiver disponivel no PATH, o resultado registra isso
explicitamente em vez de fingir que passou)."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class StaticCheckResult:
    tool: str
    ran: bool
    passed: bool
    output: str = ""

    def to_dict(self) -> dict:
        return {"tool": self.tool, "ran": self.ran, "passed": self.passed, "output": self.output[-4000:]}


@dataclass
class StaticValidationReport:
    checks: list[StaticCheckResult] = field(default_factory=list)

    @property
    def all_ok(self) -> bool:
        return all(c.passed for c in self.checks if c.ran)

    def to_dict(self) -> dict:
        return {"all_ok": self.all_ok, "checks": [c.to_dict() for c in self.checks]}


def _run(tool: str, cmd: list[str], cwd: Path, timeout: int = 600) -> StaticCheckResult:
    executable = cmd[0]
    if shutil.which(executable) is None:
        return StaticCheckResult(tool, ran=False, passed=False, output=f"'{executable}' nao encontrado no PATH — pulado.")
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        return StaticCheckResult(tool, ran=True, passed=False, output=str(exc))
    return StaticCheckResult(tool, ran=True, passed=proc.returncode == 0, output=(proc.stdout or "") + (proc.stderr or ""))


def compile_check_python_files(project_root: str | Path, *, exclude_dirs: frozenset[str]) -> StaticCheckResult:
    root = Path(project_root)
    errors = []
    for path in sorted(root.rglob("*.py")):
        if any(part in exclude_dirs for part in path.relative_to(root).parts):
            continue
        try:
            ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        except SyntaxError as exc:
            errors.append(f"{path}: {exc}")
    return StaticCheckResult("python_compile", ran=True, passed=not errors, output="\n".join(errors))


def run_python_static_validation(project_root: str | Path, *, exclude_dirs: frozenset[str], run_tests: bool = True) -> StaticValidationReport:
    root = Path(project_root)
    checks = [compile_check_python_files(root, exclude_dirs=exclude_dirs)]
    if (root / "pyproject.toml").exists() or any(root.glob("ruff.toml")):
        checks.append(_run("ruff", ["ruff", "check", "."], root))
    if (root / "pyproject.toml").exists() or (root / "mypy.ini").exists():
        checks.append(_run("mypy", ["mypy", "."], root))
    if run_tests and (any(root.rglob("test_*.py")) or any(root.rglob("*_test.py"))):
        checks.append(_run("pytest", ["pytest", "-q"], root))
    return StaticValidationReport(checks)


def run_javascript_static_validation(project_root: str | Path, *, run_tests: bool = True) -> StaticValidationReport:
    root = Path(project_root)
    package_json = root / "package.json"
    if not package_json.exists():
        return StaticValidationReport([])
    checks = []
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        data = {}
    scripts = data.get("scripts", {})

    if (root / "tsconfig.json").exists():
        checks.append(_run("tsc", ["npx", "tsc", "--noEmit"], root))
    if "lint" in scripts:
        checks.append(_run("eslint", ["npm", "run", "lint", "--silent"], root))
    if run_tests and "test" in scripts:
        checks.append(_run("npm_test", ["npm", "test", "--silent"], root))
    return StaticValidationReport(checks)


__all__ = [
    "StaticCheckResult",
    "StaticValidationReport",
    "compile_check_python_files",
    "run_python_static_validation",
    "run_javascript_static_validation",
]
