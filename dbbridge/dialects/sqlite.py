"""Dialeto SQLite: parser (DDL SQLite -> IR) e renderer (IR -> DDL SQLite).

Cobre o subconjunto de sintaxe que aplicações reais realmente geram (o mesmo padrão observado numa
base de código de produção real durante o desenvolvimento desta ferramenta: `CREATE TABLE
IF NOT EXISTS nome(col TIPO restrições, ..., PRIMARY KEY(...), FOREIGN KEY(...) REFERENCES...)`) —
não é um parser de gramática SQL completa. Qualquer coisa fora desse subconjunto vira uma
`ParseFinding`/`RenderFinding`, nunca uma adivinhação.
"""

from __future__ import annotations

import re
import sqlite3

from ..core.ir import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Schema,
    Table,
    UniqueConstraint,
    View,
)
from ..core.parser import DialectParser, ParseFinding, ParseResult, register_parser
from ..core.renderer import DialectRenderer, RenderFinding, RenderResult, register_renderer
from ..core.sql_lex import (
    parse_alter_table_add_column,
    quote_identifier_if_reserved,
    split_statements,
    split_top_level_commas,
    starts_with_ddl_keyword,
    strip_outer_parens,
)
from ..core.types import Ambiguity, CanonicalType

# ---------------------------------------------------------------------------
# Mapeamento de tipos: SQLite tem "afinidade de tipo" (nomes livres) — normaliza os nomes mais
# comuns pro vocabulário canônico. Qualquer nome não reconhecido cai em TEXT (afinidade padrão do
# SQLite pra tipo desconhecido) COM uma finding, nunca silenciosamente.
# ---------------------------------------------------------------------------
_SQLITE_TYPE_MAP = {
    "INTEGER": CanonicalType.INTEGER,
    "INT": CanonicalType.INTEGER,
    "SMALLINT": CanonicalType.SMALLINT,
    "BIGINT": CanonicalType.BIGINT,
    "REAL": CanonicalType.FLOAT,
    "FLOAT": CanonicalType.FLOAT,
    "DOUBLE": CanonicalType.FLOAT,
    "NUMERIC": CanonicalType.NUMERIC,
    "DECIMAL": CanonicalType.NUMERIC,
    "BOOLEAN": CanonicalType.BOOLEAN,
    "BOOL": CanonicalType.BOOLEAN,
    "TEXT": CanonicalType.TEXT,
    "CLOB": CanonicalType.TEXT,
    "VARCHAR": CanonicalType.VARCHAR,
    "CHAR": CanonicalType.VARCHAR,
    "DATE": CanonicalType.DATE,
    "TIME": CanonicalType.TIME,
    "DATETIME": CanonicalType.DATETIME,
    "TIMESTAMP": CanonicalType.DATETIME,
    "JSON": CanonicalType.JSON,
    "BLOB": CanonicalType.BINARY,
}

_CREATE_TABLE_RE = re.compile(
    r"^\s*CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?[\"'`\[]?(\w+)[\"'`\]]?\s*\((.*)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_INDEX_RE = re.compile(
    r"^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+(IF\s+NOT\s+EXISTS\s+)?[\"'`\[]?(\w+)[\"'`\]]?\s+"
    r"ON\s+[\"'`\[]?(\w+)[\"'`\]]?\s*\((.*)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    r"^\s*CREATE\s+VIEW\s+(IF\s+NOT\s+EXISTS\s+)?[\"'`\[]?(\w+)[\"'`\]]?\s+AS\s+(.*)$",
    re.IGNORECASE | re.DOTALL,
)
_TYPE_WITH_ARGS_RE = re.compile(r"^(\w+)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$")


def _parse_column(item: str) -> tuple[Column | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    tokens = item.strip().split(None, 2)
    if len(tokens) < 2:
        return None, [ParseFinding(Ambiguity.UNRECOGNIZED_DDL, item, "Definição de coluna incompleta.")]
    name = tokens[0].strip("\"'`[]")
    type_str = tokens[1]
    rest = tokens[2] if len(tokens) > 2 else ""

    m = _TYPE_WITH_ARGS_RE.match(type_str)
    if m and not m.group(2) and rest:
        # tipo pode ter argumentos com espaço antes do parêntese (ex: "VARCHAR (120)") — tenta juntar
        combined = f"{type_str} {rest}".strip()
        m2 = re.match(r"^(\w+)\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\)\s*(.*)$", combined, re.IGNORECASE)
        if m2:
            type_str = f"{m2.group(1)}({m2.group(2)}{',' + m2.group(3) if m2.group(3) else ''})"
            rest = m2.group(4)

    base_match = re.match(r"^(\w+)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$", type_str)
    if not base_match:
        canonical, length, precision, scale = CanonicalType.TEXT, None, None, None
        findings.append(
            ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{type_str}' não reconhecido — assumido TEXT.")
        )
    else:
        base = base_match.group(1).upper()
        canonical = _SQLITE_TYPE_MAP.get(base)
        if canonical is None:
            canonical = CanonicalType.TEXT
            findings.append(
                ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' não mapeado — assumido TEXT.")
            )
        length = int(base_match.group(2)) if (canonical == CanonicalType.VARCHAR and base_match.group(2)) else None
        precision = int(base_match.group(2)) if (canonical == CanonicalType.NUMERIC and base_match.group(2)) else None
        scale = int(base_match.group(3)) if (canonical == CanonicalType.NUMERIC and base_match.group(3)) else None

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    auto_increment = "AUTOINCREMENT" in upper_rest
    unique = bool(re.search(r"\bUNIQUE\b", upper_rest)) and "PRIMARY KEY" not in upper_rest[: upper_rest.find("UNIQUE")]

    default = None
    default_m = re.search(r"DEFAULT\s+('(?:[^']|'')*'|\S+)", rest, re.IGNORECASE)
    if default_m:
        default = default_m.group(1)

    col = Column(
        name=name,
        type=canonical,
        nullable=nullable,
        primary_key=primary_key,
        auto_increment=auto_increment,
        unique=unique,
        default=default,
        length=length,
        precision=precision,
        scale=scale,
    )
    return col, findings


def _parse_table_body(
    body: str,
) -> tuple[list[Column], list[ForeignKey], list[UniqueConstraint], list[CheckConstraint], list[ParseFinding]]:
    columns: list[Column] = []
    fks: list[ForeignKey] = []
    uniques: list[UniqueConstraint] = []
    checks: list[CheckConstraint] = []
    findings: list[ParseFinding] = []

    for item in split_top_level_commas(body):
        stripped = item.strip()
        upper = stripped.upper()
        if starts_with_ddl_keyword(upper, "PRIMARY KEY"):
            cols_txt = strip_outer_parens(stripped[len("PRIMARY KEY") :].strip())
            col_names = [c.strip(" \"'`[]") for c in cols_txt.split(",")]
            for cname in col_names:
                col = next((c for c in columns if c.name == cname), None)
                if col:
                    col.primary_key = True
        elif starts_with_ddl_keyword(upper, "FOREIGN KEY"):
            # Ver dialects/postgres.py — mesmo conjunto fixo de ações de FK em vez de `\w+(?:\s+\w+)?`
            # genérico (bug real: capturava "CASCADE ON" por engano).
            _FK_ACTION = r"CASCADE|RESTRICT|NO\s+ACTION|SET\s+NULL|SET\s+DEFAULT"
            m = re.match(
                r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+["\'`\[]?(\w+)["\'`\]]?\s*\(([^)]*)\)'
                rf"(?:\s+ON\s+DELETE\s+({_FK_ACTION}))?(?:\s+ON\s+UPDATE\s+({_FK_ACTION}))?",
                stripped,
                re.IGNORECASE,
            )
            if m:
                cols = [c.strip(" \"'`[]") for c in m.group(1).split(",")]
                ref_cols = [c.strip(" \"'`[]") for c in m.group(3).split(",")]
                fks.append(
                    ForeignKey(
                        name=None,
                        columns=cols,
                        ref_table=m.group(2),
                        ref_columns=ref_cols,
                        on_delete=m.group(4),
                        on_update=m.group(5),
                    )
                )
            else:
                findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stripped, "FOREIGN KEY não reconhecida."))
        elif starts_with_ddl_keyword(upper, "UNIQUE"):
            cols_txt = strip_outer_parens(stripped[len("UNIQUE") :].strip())
            col_names = [c.strip(" \"'`[]") for c in cols_txt.split(",")]
            uniques.append(UniqueConstraint(name=None, columns=col_names))
        elif starts_with_ddl_keyword(upper, "CHECK"):
            expr = strip_outer_parens(stripped[len("CHECK") :].strip())
            checks.append(CheckConstraint(name=None, expression=expr))
        else:
            col, col_findings = _parse_column(stripped)
            findings.extend(col_findings)
            if col:
                columns.append(col)

    return columns, fks, uniques, checks, findings


class SQLiteParser(DialectParser):
    name = "sqlite"

    def parse(self, sql: str) -> ParseResult:
        schema = Schema()
        findings: list[ParseFinding] = []

        for stmt in split_statements(sql):
            m = _CREATE_TABLE_RE.match(stmt)
            if m:
                table_name = m.group(2)
                columns, fks, uniques, checks, body_findings = _parse_table_body(m.group(3))
                findings.extend(body_findings)
                schema.tables.append(
                    Table(
                        name=table_name,
                        columns=columns,
                        foreign_keys=fks,
                        unique_constraints=uniques,
                        check_constraints=checks,
                    )
                )
                continue

            alter_add = parse_alter_table_add_column(stmt)
            if alter_add:
                table_name, col_def = alter_add
                table = schema.table(table_name)
                if table is None:
                    findings.append(
                        ParseFinding(
                            Ambiguity.UNRECOGNIZED_DDL,
                            stmt,
                            f"ALTER TABLE referencia tabela '{table_name}' não vista ainda.",
                        )
                    )
                    continue
                col, col_findings = _parse_column(col_def)
                findings.extend(col_findings)
                if col:
                    table.columns.append(col)
                continue

            m = _CREATE_INDEX_RE.match(stmt)

            if m:
                is_unique, _, idx_name, table_name, cols_txt = m.groups()
                cols = [c.strip(" \"'`[]") for c in cols_txt.split(",")]
                table = schema.table(table_name)
                if table:
                    table.indexes.append(Index(name=idx_name, columns=cols, unique=bool(is_unique)))
                else:
                    findings.append(
                        ParseFinding(
                            Ambiguity.UNRECOGNIZED_DDL,
                            stmt,
                            f"Índice '{idx_name}' referencia tabela '{table_name}' não vista ainda.",
                        )
                    )
                continue

            m = _CREATE_VIEW_RE.match(stmt)
            if m:
                schema.views.append(View(name=m.group(2), query=m.group(3).strip()))
                continue

            if re.match(r"^\s*CREATE\s+TRIGGER", stmt, re.IGNORECASE):
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        "Corpo de TRIGGER é código procedural específico do dialeto — não convertido automaticamente.",
                    )
                )
                continue

            findings.append(
                ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement não reconhecido pelo parser SQLite.")
            )

        return ParseResult(schema=schema, findings=findings)


_CANONICAL_TO_SQLITE = {
    CanonicalType.INTEGER: "INTEGER",
    CanonicalType.SMALLINT: "INTEGER",
    CanonicalType.BIGINT: "INTEGER",
    CanonicalType.FLOAT: "REAL",
    CanonicalType.NUMERIC: "NUMERIC",
    CanonicalType.BOOLEAN: "INTEGER",
    CanonicalType.TEXT: "TEXT",
    CanonicalType.VARCHAR: "VARCHAR",
    CanonicalType.DATE: "TEXT",
    CanonicalType.TIME: "TEXT",
    CanonicalType.DATETIME: "TEXT",
    CanonicalType.TIMESTAMP_TZ: "TEXT",
    CanonicalType.JSON: "TEXT",
    CanonicalType.UUID: "TEXT",
    CanonicalType.BINARY: "BLOB",
    CanonicalType.ENUM: "TEXT",
}


def _q(name: str) -> str:
    """Quota `name` com aspa dupla SE colidir com palavra reservada (ex: `key`, `read`) — sem isso,
    SQLite recusa a coluna/tabela com erro de sintaxe real (mesmo bug real achado migrando o schema
    de produção da SiteFactory, ver dialects/mysql.py)."""
    return quote_identifier_if_reserved(name, '"')


def _render_column(col: Column) -> str:
    if col.type == CanonicalType.VARCHAR and col.length:
        type_sql = f"VARCHAR({col.length})"
    elif col.type == CanonicalType.NUMERIC and col.precision:
        type_sql = f"NUMERIC({col.precision}{',' + str(col.scale) if col.scale else ''})"
    else:
        type_sql = _CANONICAL_TO_SQLITE.get(col.type, "TEXT")
    parts = [_q(col.name), type_sql]
    if col.primary_key:
        parts.append("PRIMARY KEY")
        if col.auto_increment:
            parts.append("AUTOINCREMENT")
    if not col.nullable and not col.primary_key:
        parts.append("NOT NULL")
    if col.unique and not col.primary_key:
        parts.append("UNIQUE")
    if col.default is not None:
        parts.append(f"DEFAULT {col.default}")
    if col.type == CanonicalType.ENUM and col.enum_values:
        values = ",".join(f"'{v}'" for v in col.enum_values)
        parts.append(f"CHECK({_q(col.name)} IN ({values}))")
    return " ".join(parts)


class SQLiteRenderer(DialectRenderer):
    name = "sqlite"

    def render_schema(self, schema: Schema) -> RenderResult:
        statements: list[str] = []
        findings: list[RenderFinding] = []

        for table in schema.tables:
            lines = [_render_column(c) for c in table.columns]
            for fk in table.foreign_keys:
                cols = ",".join(_q(c) for c in fk.columns)
                ref_cols = ",".join(_q(c) for c in fk.ref_columns)
                clause = f"FOREIGN KEY({cols}) REFERENCES {_q(fk.ref_table)}({ref_cols})"
                if fk.on_delete:
                    clause += f" ON DELETE {fk.on_delete}"
                if fk.on_update:
                    clause += f" ON UPDATE {fk.on_update}"
                lines.append(clause)
            for uq in table.unique_constraints:
                lines.append(f"UNIQUE({','.join(_q(c) for c in uq.columns)})")
            for chk in table.check_constraints:
                lines.append(f"CHECK({chk.expression})")
            statements.append(f"CREATE TABLE IF NOT EXISTS {_q(table.name)} (\n  " + ",\n  ".join(lines) + "\n)")
            for idx in table.indexes:
                kind = "UNIQUE INDEX" if idx.unique else "INDEX"
                idx_cols = ",".join(_q(c) for c in idx.columns)
                statements.append(f"CREATE {kind} IF NOT EXISTS {_q(idx.name)} ON {_q(table.name)}({idx_cols})")

        for view in schema.views:
            statements.append(f"CREATE VIEW IF NOT EXISTS {_q(view.name)} AS {view.query}")

        for trigger in schema.triggers:
            findings.append(
                RenderFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    trigger.name,
                    "Trigger não renderizado — corpo procedural é específico do dialeto de origem.",
                )
            )

        return RenderResult(sql=";\n\n".join(statements) + (";" if statements else ""), findings=findings)


register_parser("sqlite", SQLiteParser())
register_renderer("sqlite", SQLiteRenderer())


def translate_error(exc: Exception):
    """`sqlite3` só tem 6 classes de exceção (PEP-249) — bem menos granular que `psycopg.errors`
    (que tem uma classe por SQLSTATE). Pra `IntegrityError`/`OperationalError`, a mensagem em texto
    é a única forma de distinguir a causa; se o texto não bater com nenhum padrão conhecido, fica na
    categoria base (nunca inventa uma causa mais específica do que dá pra confirmar)."""
    from ..core.errors import (
        CheckViolationError,
        DatabaseConnectionError,
        DataError,
        DeadlockError,
        ForeignKeyViolationError,
        IntegrityViolationError,
        NotNullViolationError,
        NotSupportedError,
        OperationalError,
        ProgrammingError,
        UniqueViolationError,
        UnknownDatabaseError,
    )

    msg = str(exc)
    msg_lower = msg.lower()

    if isinstance(exc, sqlite3.IntegrityError):
        if "unique constraint failed" in msg_lower:
            return UniqueViolationError(msg, original=exc, dialect="sqlite")
        if "foreign key constraint failed" in msg_lower:
            return ForeignKeyViolationError(msg, original=exc, dialect="sqlite")
        if "not null constraint failed" in msg_lower:
            return NotNullViolationError(msg, original=exc, dialect="sqlite")
        if "check constraint failed" in msg_lower:
            return CheckViolationError(msg, original=exc, dialect="sqlite")
        return IntegrityViolationError(msg, original=exc, dialect="sqlite")

    if isinstance(exc, sqlite3.OperationalError):
        if "database is locked" in msg_lower or "database table is locked" in msg_lower:
            # Contenção de lock, não deadlock detectado de verdade — mas é a categoria que uma
            # aplicação já escreveria lógica de retry pra tratar, e é essa lógica que precisa
            # continuar funcionando igual se o destino virar Postgres/MySQL (que detectam deadlock
            # de verdade e usam a mesma categoria canônica).
            return DeadlockError(msg, original=exc, dialect="sqlite")
        if "unable to open database file" in msg_lower or "no such file or directory" in msg_lower:
            return DatabaseConnectionError(msg, original=exc, dialect="sqlite")
        if "no such table" in msg_lower or "no such column" in msg_lower or "syntax error" in msg_lower:
            return ProgrammingError(msg, original=exc, dialect="sqlite")
        return OperationalError(msg, original=exc, dialect="sqlite")

    if isinstance(exc, sqlite3.ProgrammingError):
        return ProgrammingError(msg, original=exc, dialect="sqlite")
    if isinstance(exc, sqlite3.NotSupportedError):
        return NotSupportedError(msg, original=exc, dialect="sqlite")
    if isinstance(exc, sqlite3.DataError):
        return DataError(msg, original=exc, dialect="sqlite")

    return UnknownDatabaseError(msg, original=exc, dialect="sqlite")
