"""Adaptador Python — deteccao real via `ast` (nunca regex no arquivo inteiro pra decidir SPAN de
codigo; regex so ajuda a classificar TEXTO ja isolado por um no da AST, mesmo principio de
`codemod/codemod.py` e `scanner/scanner.py`)."""

from __future__ import annotations

import ast
from pathlib import Path

from ..frameworks.base import detect_frameworks
from ..models import CodeSpan, ConfigurationReference, ConnectionReference, QueryReference
from .base import LanguageAdapter, register_language

_CONNECT_CALL_TARGETS = {
    "connect": "native_or_dbbridge",
    "create_engine": "orm",
    "MongoClient": "native_driver",
    "AsyncIOMotorClient": "native_driver",
    "Redis": "native_driver",
    "StrictRedis": "native_driver",
    "GraphDatabase": "native_driver",
}

_DB_HINT_BY_CALL = {
    "sqlite3": "sqlite",
    "psycopg2": "postgres",
    "psycopg": "postgres",
    "asyncpg": "postgres",
    "pymysql": "mysql",
    "MongoClient": "mongodb",
    "AsyncIOMotorClient": "mongodb",
    "Redis": "redis",
    "StrictRedis": "redis",
    "GraphDatabase": "neo4j",
}

_CONFIG_KEY_PATTERN = ("DATABASE_URL", "DB_HOST", "DB_NAME", "DB_USER", "DB_PASSWORD", "DB_PORT", "MONGO_URI", "REDIS_URL")


def _dotted_name(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        base = _dotted_name(node.value)
        return f"{base}.{node.attr}" if base else node.attr
    return ""


def _source_database_hint(call_text: str) -> str | None:
    for token, db in _DB_HINT_BY_CALL.items():
        if token in call_text:
            return db
    return None


class _ImportBindingVisitor(ast.NodeVisitor):
    """Primeira passada: descobre quais nomes locais se referem a simbolos de `dbbridge` — sem
    isso, `connect(...)` chamado depois de `from dbbridge.compat.runtime import connect` e
    indistinguivel de uma funcao `connect` qualquer do proprio projeto do cliente."""

    def __init__(self) -> None:
        self.dbbridge_names: set[str] = set()

    def visit_Import(self, node: ast.Import):
        for alias in node.names:
            if alias.name == "dbbridge" or alias.name.startswith("dbbridge."):
                self.dbbridge_names.add(alias.asname or alias.name.split(".")[0])
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom):
        if node.module and (node.module == "dbbridge" or node.module.startswith("dbbridge.")):
            for alias in node.names:
                self.dbbridge_names.add(alias.asname or alias.name)
        self.generic_visit(node)


class _ConnectionVisitor(ast.NodeVisitor):
    def __init__(self, path: Path, lines: list[str], dbbridge_names: set[str]):
        self.path = path
        self.lines = lines
        self.dbbridge_names = dbbridge_names
        self.connections: list[ConnectionReference] = []
        self.configs: list[ConfigurationReference] = []

    def _span_text(self, node: ast.expr | ast.stmt) -> str:
        start = node.lineno - 1
        end = getattr(node, "end_lineno", node.lineno)
        return "\n".join(self.lines[start:end])

    @staticmethod
    def _keyword_literal(node: ast.Call, keyword: str) -> str | None:
        for kw in node.keywords:
            if kw.arg == keyword and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                return kw.value.value
        return None

    def visit_Call(self, node: ast.Call):
        dotted = _dotted_name(node.func)
        leaf = dotted.rsplit(".", 1)[-1] if dotted else ""
        root = dotted.split(".", 1)[0] if dotted else ""
        if isinstance(node.func, ast.Name):
            # chamada direta (`connect(...)` ou um alias tipo `db_connect(...)`) — so e dbbridge se
            # o proprio nome foi importado de la; o LEAF-name check abaixo nao serve aqui porque um
            # `from dbbridge... import connect as db_connect` faz o nome local deixar de ser "connect".
            is_dbbridge = node.func.id in self.dbbridge_names
        else:
            # chamada via atributo (`modulo.connect(...)`) — so a RAIZ do dotted path importa;
            # o nome do atributo (`leaf`) e so o metodo/funcao, nao identifica o modulo dono.
            is_dbbridge = root in self.dbbridge_names
        if is_dbbridge or leaf in _CONNECT_CALL_TARGETS or leaf == "connect":
            text = self._span_text(node)
            style = "dbbridge_compat" if is_dbbridge else ("orm" if leaf == "create_engine" else "native_driver")
            source_db = (
                (self._keyword_literal(node, "source_dialect") if is_dbbridge else None)
                or _source_database_hint(dotted)
                or _source_database_hint(text)
            )
            confidence = 0.95 if is_dbbridge else (0.9 if leaf in _DB_HINT_BY_CALL else 0.6)
            self.connections.append(
                ConnectionReference(
                    span=CodeSpan(self.path, node.lineno, getattr(node, "end_lineno", node.lineno)),
                    language="python",
                    framework=None,
                    source_database=source_db,
                    style=style,
                    original_text=text,
                    confidence=confidence,
                    requires_ai=confidence < 0.8,
                )
            )
        self.generic_visit(node)

    def visit_Assign(self, node: ast.Assign):
        # os.environ.get("DATABASE_URL", ...) ou os.environ["DATABASE_URL"] em qualquer atribuicao.
        text = self._span_text(node)
        for key in _CONFIG_KEY_PATTERN:
            if key in text:
                contains_secret = "PASSWORD" in key or "SECRET" in key or "TOKEN" in key
                self.configs.append(
                    ConfigurationReference(
                        span=CodeSpan(self.path, node.lineno, getattr(node, "end_lineno", node.lineno)),
                        key=key,
                        value_kind="credential" if contains_secret else "dsn",
                        original_text=text.strip(),
                        contains_secret=contains_secret,
                    )
                )
                break
        self.generic_visit(node)


class _QueryVisitor(ast.NodeVisitor):
    _KIND_KEYWORDS = (
        ("select", "SELECT"),
        ("insert", "INSERT"),
        ("update", "UPDATE"),
        ("delete", "DELETE"),
        ("ddl", "CREATE"),
        ("aggregation", "GROUP BY"),
    )

    def __init__(self, path: Path):
        self.path = path
        self.queries: list[QueryReference] = []

    def _classify(self, sql: str) -> str:
        upper = sql.upper()
        for kind, keyword in self._KIND_KEYWORDS:
            if keyword in upper:
                return kind
        return "other"

    def visit_Call(self, node: ast.Call):
        if isinstance(node.func, ast.Attribute) and node.func.attr in ("execute", "executemany"):
            if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                sql = node.args[0].value
                param_style = "?" if "?" in sql else ("%s" if "%s" in sql else None)
                self.queries.append(
                    QueryReference(
                        file=self.path,
                        start_line=node.lineno,
                        end_line=getattr(node, "end_lineno", node.lineno),
                        source_database=None,
                        query_kind=self._classify(sql),
                        original_text=sql,
                        canonical_ir=None,
                        parameter_style=param_style,
                        transaction_context=None,
                        confidence=0.95,
                        requires_ai=False,
                    )
                )
        self.generic_visit(node)


class PythonLanguageAdapter(LanguageAdapter):
    name = "python"
    file_extensions = (".py",)

    def detect_frameworks(self, text: str) -> set[str]:
        return detect_frameworks(text, ecosystem="python")

    def find_connection_sites(self, path: Path, text: str) -> list[ConnectionReference]:
        tree = self._safe_parse(text, path)
        if tree is None:
            return []
        lines = text.splitlines()
        visitor = _ConnectionVisitor(path, lines, self._dbbridge_names(tree))
        visitor.visit(tree)
        return visitor.connections

    def find_query_sites(self, path: Path, text: str) -> list[QueryReference]:
        tree = self._safe_parse(text, path)
        if tree is None:
            return []
        visitor = _QueryVisitor(path)
        visitor.visit(tree)
        return visitor.queries

    def find_configuration_sites(self, path: Path, text: str) -> list[ConfigurationReference]:
        tree = self._safe_parse(text, path)
        if tree is None:
            return []
        lines = text.splitlines()
        visitor = _ConnectionVisitor(path, lines, self._dbbridge_names(tree))
        visitor.visit(tree)
        return visitor.configs

    @staticmethod
    def _safe_parse(text: str, path: Path) -> ast.AST | None:
        try:
            return ast.parse(text, filename=str(path))
        except SyntaxError:
            return None

    @staticmethod
    def _dbbridge_names(tree: ast.AST) -> set[str]:
        binding_visitor = _ImportBindingVisitor()
        binding_visitor.visit(tree)
        return binding_visitor.dbbridge_names


register_language(PythonLanguageAdapter())
