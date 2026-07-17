"""Analise leve de impacto no codigo da aplicacao.

Nesta etapa so gera impactos e previews. Nao escreve arquivos.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class CodeImpact:
    file: str
    line: int
    category: str
    framework: str | None
    snippet: str
    reason: str
    requires_ai: bool = False

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class PatchPreview:
    file: str
    symbol: str
    change_type: str
    reason: str
    before: str
    after: str
    confidence: float
    requires_review: bool = True

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class CodeAnalysisReport:
    impacts: list[CodeImpact] = field(default_factory=list)
    patch_previews: list[PatchPreview] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "impacts": [i.to_dict() for i in self.impacts],
            "patch_previews": [p.to_dict() for p in self.patch_previews],
        }


FRAMEWORK_PATTERNS = {
    "sqlalchemy": re.compile(r"\b(sqlalchemy|create_engine|session\.query|declarative_base)\b", re.IGNORECASE),
    "django_orm": re.compile(r"\b(django\.db|models\.Model|objects\.filter|objects\.get)\b", re.IGNORECASE),
    "prisma": re.compile(r"\b(@prisma/client|new\s+PrismaClient|prisma\.)\b", re.IGNORECASE),
    "sequelize": re.compile(r"\b(sequelize|Sequelize|Model\.init)\b"),
    "typeorm": re.compile(r"\b(TypeORM|DataSource|EntityRepository|@Entity)\b"),
    "mongoose": re.compile(r"\b(mongoose|Schema\(|model\()\b"),
}
QUERY_PATTERNS = {
    "inline_query": re.compile(r"\b(SELECT|INSERT|UPDATE|DELETE)\b", re.IGNORECASE),
    "transaction": re.compile(r"\b(transaction|begin|commit|rollback)\b", re.IGNORECASE),
    "join": re.compile(r"\bJOIN\b", re.IGNORECASE),
    "pagination": re.compile(r"\b(LIMIT|OFFSET|skip|take)\b", re.IGNORECASE),
    "aggregation": re.compile(r"\b(COUNT|SUM|AVG|GROUP\s+BY|aggregate)\b", re.IGNORECASE),
    "procedure": re.compile(r"\b(CALL|EXEC|executeProcedure|stored procedure)\b", re.IGNORECASE),
    "migration": re.compile(r"\b(Alembic|migration|migrate|prisma migrate|sequelize-cli)\b", re.IGNORECASE),
    "config": re.compile(r"\b(DATABASE_URL|DB_HOST|DB_NAME|connectionString|url:)\b", re.IGNORECASE),
}


def _detect_framework(text: str) -> str | None:
    return next((name for name, pattern in FRAMEWORK_PATTERNS.items() if pattern.search(text)), None)


def _preview_for_line(path: Path, line_no: int, line: str, category: str) -> PatchPreview | None:
    if "?" in line and category == "inline_query":
        return PatchPreview(
            file=str(path),
            symbol=f"line:{line_no}",
            change_type="placeholder_preview",
            reason="Placeholder pode precisar mudar conforme driver de destino.",
            before=line.strip(),
            after=line.replace("?", "%s").strip(),
            confidence=0.72,
            requires_review=True,
        )
    return None


def analyze_codebase(path: str | Path) -> CodeAnalysisReport:
    root = Path(path)
    report = CodeAnalysisReport()
    for file in sorted(root.rglob("*")):
        if file.suffix.lower() not in (".py", ".js", ".ts", ".tsx"):
            continue
        if any(part in ("venv", ".venv", "node_modules", "__pycache__", ".dbbridge_backups") for part in file.parts):
            continue
        try:
            text = file.read_text(encoding="utf-8-sig")
        except UnicodeDecodeError:
            continue
        framework = _detect_framework(text)
        if framework:
            report.impacts.append(
                CodeImpact(
                    file=str(file),
                    line=1,
                    category="orm",
                    framework=framework,
                    snippet=framework,
                    reason="ORM/driver detectado; adaptacao de configuracao/modelos pode ser necessaria.",
                    requires_ai=True,
                )
            )
        for i, line in enumerate(text.splitlines(), start=1):
            for category, pattern in QUERY_PATTERNS.items():
                if pattern.search(line):
                    impact = CodeImpact(
                        file=str(file),
                        line=i,
                        category=category,
                        framework=framework,
                        snippet=line.strip()[:240],
                        reason=f"Padrao '{category}' pode depender do banco/driver de destino.",
                        requires_ai=category in {"join", "aggregation", "procedure", "config"},
                    )
                    report.impacts.append(impact)
                    preview = _preview_for_line(file, i, line, category)
                    if preview:
                        report.patch_previews.append(preview)
                    break
    return report
