"""Scanner: percorre um projeto Python procurando SQL potencialmente incompatível entre o dialeto
origem e destino escolhidos. Generaliza o scanner do PostgresModel (que só conhecia SQLite->Postgres)
pra qualquer par suportado — a diferença de risco entre `?`->`%s` (Postgres) e `?`->`?` (MySQL, sem
mudança) só faz sentido sabendo os dois lados, por isso o scanner recebe `source`/`target`.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

RISK_LOW = "LOW"
RISK_MEDIUM = "MEDIUM"
RISK_HIGH = "HIGH"

# Placeholder nativo de cada dialeto — usado pra saber se `?`/`%s`/etc precisa mudar entre origem/destino.
_PLACEHOLDER_STYLE = {
    "sqlite": "?",
    "postgres": "%s",
    "mysql": "%s",
}

_AUTOINCREMENT_KEYWORDS = {
    "sqlite": "AUTOINCREMENT",
    "postgres": "GENERATED",
    "mysql": "AUTO_INCREMENT",
}


@dataclass
class Finding:
    file: Path
    line: int
    category: str
    risk: str
    snippet: str
    suggestion: str


@dataclass
class ScanReport:
    source: str
    target: str
    findings: list[Finding] = field(default_factory=list)

    def by_risk(self, risk: str) -> list[Finding]:
        return [f for f in self.findings if f.risk == risk]

    def by_category(self) -> dict[str, list[Finding]]:
        out: dict[str, list[Finding]] = {}
        for f in self.findings:
            out.setdefault(f.category, []).append(f)
        return out

    def to_text(self) -> str:
        lines = [f"Origem: {self.source} -> Destino: {self.target}"]
        for category, items in sorted(self.by_category().items()):
            lines.append(f"\n=== {category} ({len(items)} ocorrência(s)) ===")
            for it in items:
                lines.append(f"  [{it.risk}] {it.file}:{it.line}  {it.snippet!r}")
                lines.append(f"    -> {it.suggestion}")
        lines.append(
            f"\nTotal: {len(self.findings)} achado(s), {len(self.by_risk(RISK_HIGH))} de alto risco (REVIEW_REQUIRED)."
        )
        return "\n".join(lines)

    def to_dict(self) -> dict:
        return {
            "source": self.source,
            "target": self.target,
            "total": len(self.findings),
            "by_risk": {r: len(self.by_risk(r)) for r in (RISK_LOW, RISK_MEDIUM, RISK_HIGH)},
            "findings": [
                {
                    "file": str(f.file),
                    "line": f.line,
                    "category": f.category,
                    "risk": f.risk,
                    "snippet": f.snippet,
                    "suggestion": f.suggestion,
                }
                for f in self.findings
            ],
        }


def _extract_sql_text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = []
        for v in node.values:
            if isinstance(v, ast.Constant):
                parts.append(str(v.value))
            elif isinstance(v, ast.FormattedValue):
                parts.append("{X}")
        return "".join(parts)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _extract_sql_text(node.left)
        right = _extract_sql_text(node.right)
        if left is not None and right is not None:
            return left + right
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "join":
        return "{JOIN}"
    return None


def _classify(sql: str, file: Path, line: int, source: str, target: str) -> list[Finding]:
    import re

    findings: list[Finding] = []

    src_ph = _PLACEHOLDER_STYLE.get(source, "?")
    tgt_ph = _PLACEHOLDER_STYLE.get(target, "?")
    if src_ph in sql and src_ph != tgt_ph:
        findings.append(
            Finding(
                file,
                line,
                "PLACEHOLDER",
                RISK_LOW,
                src_ph,
                f"'{src_ph}' -> '{tgt_ph}' — traduzido pelo compat runtime.",
            )
        )

    src_autoinc = _AUTOINCREMENT_KEYWORDS.get(source)
    if src_autoinc and re.search(rf"\b{src_autoinc}\b", sql, re.IGNORECASE) and "CREATE TABLE" in sql.upper():
        findings.append(
            Finding(
                file,
                line,
                "AUTOINCREMENT",
                RISK_LOW,
                src_autoinc,
                f"Sintaxe de autoincrement de {source} — traduzida automaticamente em DDL.",
            )
        )

    if re.search(r"\bINSERT\s+OR\s+IGNORE\b", sql, re.IGNORECASE):
        risk = RISK_LOW if target in ("postgres", "sqlite") else RISK_HIGH
        findings.append(
            Finding(
                file,
                line,
                "INSERT_OR_IGNORE",
                risk,
                "INSERT OR IGNORE",
                "ON CONFLICT DO NOTHING (Postgres/SQLite) — verificar equivalente pro destino.",
            )
        )

    if re.search(r"\bINSERT\s+OR\s+REPLACE\b", sql, re.IGNORECASE):
        findings.append(
            Finding(
                file,
                line,
                "INSERT_OR_REPLACE",
                RISK_HIGH,
                "INSERT OR REPLACE",
                "Precisa saber a coluna de conflito — nunca traduzido automaticamente.",
            )
        )

    if re.search(r"\bsqlite_master\b", sql, re.IGNORECASE) and target != "sqlite":
        findings.append(
            Finding(
                file,
                line,
                "SQLITE_MASTER",
                RISK_HIGH,
                "sqlite_master",
                "Sem equivalente direto fora do SQLite — trocar por catálogo do destino "
                "(information_schema no Postgres/MySQL).",
            )
        )

    if re.search(r"\bPRAGMA\s+\w+", sql, re.IGNORECASE) and target != "sqlite":
        findings.append(
            Finding(
                file,
                line,
                "PRAGMA",
                RISK_HIGH,
                "PRAGMA",
                "Comando específico do SQLite — sem equivalente direto no destino.",
            )
        )

    if (
        re.search(r"\bLIKE\b", sql, re.IGNORECASE)
        and not re.search(r"\bILIKE\b", sql, re.IGNORECASE)
        and target == "postgres"
    ):
        findings.append(
            Finding(
                file,
                line,
                "LIKE_CASE_SENSITIVITY",
                RISK_HIGH,
                "LIKE",
                "Case-sensitivity muda entre dialetos — confirmar se ILIKE é necessário.",
            )
        )

    return findings


class _ExecuteVisitor(ast.NodeVisitor):
    def __init__(self, file: Path, source: str, target: str):
        self.file = file
        self.source = source
        self.target = target
        self.findings: list[Finding] = []

    def visit_Call(self, node: ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("execute", "executemany"):
            if node.args:
                sql = _extract_sql_text(node.args[0])
                if sql is not None:
                    self.findings.extend(_classify(sql, self.file, node.lineno, self.source, self.target))
        self.generic_visit(node)


def scan_file(path: Path, source: str, target: str) -> list[Finding]:
    try:
        src = path.read_text(encoding="utf-8-sig")
        tree = ast.parse(src, filename=str(path))
    except (SyntaxError, UnicodeDecodeError) as e:
        return [Finding(path, 0, "PARSE_ERROR", RISK_HIGH, str(e), "Arquivo não pôde ser lido/parseado.")]
    visitor = _ExecuteVisitor(path, source, target)
    visitor.visit(tree)
    return visitor.findings


def scan_project(
    root: Path, source: str, target: str, exclude: Iterable[str] = ("venv", ".venv", "__pycache__", "node_modules")
) -> ScanReport:
    report = ScanReport(source=source, target=target)
    for path in sorted(Path(root).rglob("*.py")):
        if any(part in exclude for part in path.parts):
            continue
        report.findings.extend(scan_file(path, source, target))
    return report
