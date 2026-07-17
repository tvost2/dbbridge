"""Adaptador JavaScript (e base pro adaptador TypeScript, ver `typescript.py`) — deteccao via regex
sobre o texto, NAO via AST completa: nao existe parser JS/TS na stdlib do Python, e adicionar uma
dependencia pesada (ex: rodar um parser via subprocess Node) fica fora de escopo desta versao. Por
isso toda deteccao aqui e propositalmente marcada com confianca mais baixa e `requires_ai=True` por
padrao — nunca finge a mesma certeza que o adaptador Python (baseado em AST de verdade) tem. Ver
`docs/guide.md` (limitacoes) e a diferenca de nivel de suporte disso pro futuro (parser real).
"""

from __future__ import annotations

import re
from pathlib import Path

from ..frameworks.base import detect_frameworks
from ..models import CodeSpan, ConfigurationReference, ConnectionReference, QueryReference
from .base import LanguageAdapter, register_language

_CONNECTION_PATTERNS = [
    (re.compile(r"new\s+Pool\s*\("), "postgres", "native_driver"),
    (re.compile(r"new\s+Client\s*\(\s*\{"), "postgres", "native_driver"),
    (re.compile(r"mysql\.createConnection\s*\("), "mysql", "native_driver"),
    (re.compile(r"mysql2?\.createPool\s*\("), "mysql", "native_driver"),
    (re.compile(r"new\s+MongoClient\s*\("), "mongodb", "native_driver"),
    (re.compile(r"mongoose\.connect\s*\("), "mongodb", "orm"),
    (re.compile(r"new\s+PrismaClient\s*\("), None, "orm"),
    (re.compile(r"new\s+Sequelize\s*\("), None, "orm"),
    (re.compile(r"new\s+DataSource\s*\("), None, "orm"),
    (re.compile(r"knex\s*\(\s*\{"), None, "query_builder"),
    (re.compile(r"new\s+Redis\s*\("), "redis", "native_driver"),
    (re.compile(r"neo4j\.driver\s*\("), "neo4j", "native_driver"),
    (re.compile(r"new\s+Client\s*\(\s*\{[^}]*node:"), "elasticsearch", "native_driver"),
]

_QUERY_PATTERN = re.compile(r"\b(SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM|CREATE\s+TABLE)\b", re.IGNORECASE)
_CONFIG_KEY_PATTERN = re.compile(
    r"\b(DATABASE_URL|DB_HOST|DB_NAME|DB_USER|DB_PASSWORD|DB_PORT|MONGO_URI|REDIS_URL|connectionString)\b"
)


def _classify(sql: str) -> str:
    upper = sql.upper()
    for kind, keyword in (
        ("select", "SELECT"),
        ("insert", "INSERT"),
        ("update", "UPDATE"),
        ("delete", "DELETE"),
        ("ddl", "CREATE"),
    ):
        if keyword in upper:
            return kind
    return "other"


class _JsFamilyAdapter(LanguageAdapter):
    def detect_frameworks(self, text: str) -> set[str]:
        # JS e TS compartilham o mesmo ecossistema de bibliotecas na pratica (Prisma/TypeORM
        # funcionam identico em .js e .ts) — deteccao e por regex sobre texto, entao nao faz
        # sentido negar um framework "typescript" so porque o arquivo e .js, ou vice-versa.
        return detect_frameworks(text, ecosystem=("javascript", "typescript"))

    def find_connection_sites(self, path: Path, text: str) -> list[ConnectionReference]:
        refs: list[ConnectionReference] = []
        lines = text.splitlines()
        for i, line in enumerate(lines, start=1):
            for pattern, db_hint, style in _CONNECTION_PATTERNS:
                if pattern.search(line):
                    refs.append(
                        ConnectionReference(
                            span=CodeSpan(path, i, i),
                            language=self.name,
                            framework=None,
                            source_database=db_hint,
                            style=style,
                            original_text=line.strip(),
                            confidence=0.55,
                            requires_ai=True,
                            blockers=("Deteccao via regex, sem AST JS/TS real — revisao humana recomendada.",),
                        )
                    )
        return refs

    def find_query_sites(self, path: Path, text: str) -> list[QueryReference]:
        refs: list[QueryReference] = []
        lines = text.splitlines()
        for i, line in enumerate(lines, start=1):
            if _QUERY_PATTERN.search(line):
                refs.append(
                    QueryReference(
                        file=path,
                        start_line=i,
                        end_line=i,
                        source_database=None,
                        query_kind=_classify(line),
                        original_text=line.strip(),
                        canonical_ir=None,
                        parameter_style=None,
                        transaction_context=None,
                        confidence=0.5,
                        requires_ai=True,
                        blockers=("Deteccao via regex, sem AST JS/TS real — revisao humana recomendada.",),
                    )
                )
        return refs

    def find_configuration_sites(self, path: Path, text: str) -> list[ConfigurationReference]:
        refs: list[ConfigurationReference] = []
        lines = text.splitlines()
        for i, line in enumerate(lines, start=1):
            match = _CONFIG_KEY_PATTERN.search(line)
            if match:
                key = match.group(1)
                contains_secret = "PASSWORD" in key.upper()
                refs.append(
                    ConfigurationReference(
                        span=CodeSpan(path, i, i),
                        key=key,
                        value_kind="credential" if contains_secret else "dsn",
                        original_text=line.strip(),
                        contains_secret=contains_secret,
                    )
                )
        return refs


class JavaScriptLanguageAdapter(_JsFamilyAdapter):
    name = "javascript"
    file_extensions = (".js", ".jsx", ".mjs", ".cjs")


register_language(JavaScriptLanguageAdapter())
