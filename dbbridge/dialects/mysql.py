"""Dialeto MySQL: parser (DDL MySQL -> IR) e renderer (IR -> DDL MySQL).

Mantem o mesmo escopo conservador dos dialetos SQLite/Postgres: cobre DDL comum de aplicacoes reais
e marca o que for procedural ou especifico demais como REVIEW_REQUIRED via findings.
"""

from __future__ import annotations

import re

from ..core.ir import CheckConstraint, Column, ForeignKey, Index, Schema, Table, UniqueConstraint, View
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

_MYSQL_TYPE_MAP = {
    "INT": CanonicalType.INTEGER,
    "INTEGER": CanonicalType.INTEGER,
    "MEDIUMINT": CanonicalType.INTEGER,
    "SMALLINT": CanonicalType.SMALLINT,
    "TINYINT": CanonicalType.SMALLINT,
    "BIGINT": CanonicalType.BIGINT,
    "FLOAT": CanonicalType.FLOAT,
    "DOUBLE": CanonicalType.FLOAT,
    "REAL": CanonicalType.FLOAT,
    "DECIMAL": CanonicalType.NUMERIC,
    "NUMERIC": CanonicalType.NUMERIC,
    "BOOLEAN": CanonicalType.BOOLEAN,
    "BOOL": CanonicalType.BOOLEAN,
    "TEXT": CanonicalType.TEXT,
    "TINYTEXT": CanonicalType.TEXT,
    "MEDIUMTEXT": CanonicalType.TEXT,
    "LONGTEXT": CanonicalType.TEXT,
    "VARCHAR": CanonicalType.VARCHAR,
    "CHAR": CanonicalType.VARCHAR,
    "DATE": CanonicalType.DATE,
    "TIME": CanonicalType.TIME,
    "DATETIME": CanonicalType.DATETIME,
    "TIMESTAMP": CanonicalType.TIMESTAMP_TZ,
    "JSON": CanonicalType.JSON,
    "BINARY": CanonicalType.BINARY,
    "VARBINARY": CanonicalType.BINARY,
    "BLOB": CanonicalType.BINARY,
}

_CREATE_TABLE_RE = re.compile(
    r"^\s*CREATE\s+TABLE\s+(IF\s+NOT\s+EXISTS\s+)?[`\"]?(\w+)[`\"]?\s*\((.*)\)\s*"
    r"(?:ENGINE\s*=\s*\w+)?(?:\s+DEFAULT\s+CHARSET\s*=\s*[\w\d_]+)?\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_INDEX_RE = re.compile(
    r"^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+[`\"]?(\w+)[`\"]?\s+ON\s+[`\"]?(\w+)[`\"]?\s*\((.*)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+[`\"]?(\w+)[`\"]?\s+AS\s+(.*)$",
    re.IGNORECASE | re.DOTALL,
)
_TYPE_WITH_ARGS_RE = re.compile(r"^(\w+)\s*(?:\(\s*(\d+|MAX)\s*(?:,\s*(\d+)\s*)?\))?$", re.IGNORECASE)
_ENUM_RE = re.compile(r"^ENUM\s*\((.*)\)\s*(.*)$", re.IGNORECASE | re.DOTALL)


def _strip_identifier(value: str) -> str:
    return value.strip(' "`[]')


def _parse_enum_values(raw: str) -> list[str]:
    values = []
    for item in split_top_level_commas(raw):
        item = item.strip()
        if len(item) >= 2 and item[0] == item[-1] == "'":
            values.append(item[1:-1].replace("''", "'"))
        else:
            values.append(item)
    return values


def _parse_column(item: str) -> tuple[Column | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    tokens = item.strip().split(None, 2)
    if len(tokens) < 2:
        return None, [ParseFinding(Ambiguity.UNRECOGNIZED_DDL, item, "Definicao de coluna incompleta.")]

    name = _strip_identifier(tokens[0])
    type_str = tokens[1]
    rest = tokens[2] if len(tokens) > 2 else ""

    enum_match = _ENUM_RE.match(f"{type_str} {rest}".strip())
    if enum_match:
        canonical = CanonicalType.ENUM
        enum_values = _parse_enum_values(enum_match.group(1))
        length = precision = scale = None
        rest = enum_match.group(2)
    else:
        if "(" in rest and ")" in rest and not type_str.endswith(")"):
            combined = f"{type_str} {rest}".strip()
            m2 = re.match(r"^(\w+)\s*\(\s*(\d+|MAX)\s*(?:,\s*(\d+)\s*)?\)\s*(.*)$", combined, re.IGNORECASE)
            if m2:
                type_str = f"{m2.group(1)}({m2.group(2)}{',' + m2.group(3) if m2.group(3) else ''})"
                rest = m2.group(4)

        base_match = _TYPE_WITH_ARGS_RE.match(type_str)
        if not base_match:
            canonical, length, precision, scale = CanonicalType.TEXT, None, None, None
            findings.append(
                ParseFinding(
                    Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{type_str}' nao reconhecido - assumido TEXT."
                )
            )
        else:
            base = base_match.group(1).upper()
            canonical = _MYSQL_TYPE_MAP.get(base)
            if canonical is None:
                canonical = CanonicalType.TEXT
                findings.append(
                    ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' nao mapeado - assumido TEXT.")
                )
            arg1 = base_match.group(2)
            length = int(arg1) if (canonical == CanonicalType.VARCHAR and arg1 and arg1.upper() != "MAX") else None
            precision = int(arg1) if (canonical == CanonicalType.NUMERIC and arg1 and arg1.upper() != "MAX") else None
            scale = int(base_match.group(3)) if (canonical == CanonicalType.NUMERIC and base_match.group(3)) else None
        enum_values = []

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    auto_increment = "AUTO_INCREMENT" in upper_rest
    unique = (
        bool(re.search(r"\bUNIQUE\b", upper_rest))
        and "PRIMARY KEY" not in upper_rest[: upper_rest.find("UNIQUE") if "UNIQUE" in upper_rest else 0]
    )
    default = None
    default_m = re.search(r"DEFAULT\s+('(?:[^']|'')*'|\S+)", rest, re.IGNORECASE)
    if default_m:
        default = default_m.group(1)

    return Column(
        name,
        canonical,
        nullable=nullable,
        primary_key=primary_key,
        auto_increment=auto_increment,
        unique=unique,
        default=default,
        length=length,
        precision=precision,
        scale=scale,
        enum_values=enum_values,
    ), findings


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
            for cname in [
                _strip_identifier(c) for c in strip_outer_parens(stripped[len("PRIMARY KEY") :].strip()).split(",")
            ]:
                col = next((c for c in columns if c.name == cname), None)
                if col:
                    col.primary_key = True
        elif starts_with_ddl_keyword(upper, "FOREIGN KEY"):
            action = r"CASCADE|RESTRICT|NO\s+ACTION|SET\s+NULL|SET\s+DEFAULT"
            m = re.match(
                r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+[`"]?(\w+)[`"]?\s*\(([^)]*)\)'
                rf"(?:\s+ON\s+DELETE\s+({action}))?(?:\s+ON\s+UPDATE\s+({action}))?",
                stripped,
                re.IGNORECASE,
            )
            if m:
                fks.append(
                    ForeignKey(
                        None,
                        [_strip_identifier(c) for c in m.group(1).split(",")],
                        m.group(2),
                        [_strip_identifier(c) for c in m.group(3).split(",")],
                        on_delete=m.group(4),
                        on_update=m.group(5),
                    )
                )
            else:
                findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stripped, "FOREIGN KEY nao reconhecida."))
        elif starts_with_ddl_keyword(upper, "UNIQUE"):
            uniques.append(
                UniqueConstraint(
                    None,
                    [_strip_identifier(c) for c in strip_outer_parens(stripped[len("UNIQUE") :].strip()).split(",")],
                )
            )
        elif starts_with_ddl_keyword(upper, "CHECK"):
            checks.append(CheckConstraint(None, strip_outer_parens(stripped[len("CHECK") :].strip())))
        else:
            col, col_findings = _parse_column(stripped)
            findings.extend(col_findings)
            if col:
                columns.append(col)
    return columns, fks, uniques, checks, findings


class MySQLParser(DialectParser):
    name = "mysql"

    def parse(self, sql: str) -> ParseResult:
        schema = Schema()
        findings: list[ParseFinding] = []
        for stmt in split_statements(sql):
            m = _CREATE_TABLE_RE.match(stmt)
            if m:
                columns, fks, uniques, checks, body_findings = _parse_table_body(m.group(3))
                findings.extend(body_findings)
                schema.tables.append(Table(m.group(2), columns, fks, uniques, checks))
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
                is_unique, idx_name, table_name, cols_txt = m.groups()
                table = schema.table(table_name)
                if table:
                    table.indexes.append(
                        Index(idx_name, [_strip_identifier(c) for c in cols_txt.split(",")], unique=bool(is_unique))
                    )
                else:
                    findings.append(
                        ParseFinding(
                            Ambiguity.UNRECOGNIZED_DDL,
                            stmt,
                            f"Indice '{idx_name}' referencia tabela '{table_name}' nao vista ainda.",
                        )
                    )
                continue
            m = _CREATE_VIEW_RE.match(stmt)
            if m:
                schema.views.append(View(m.group(1), m.group(2).strip()))
                continue
            if re.match(r"^\s*CREATE\s+(TRIGGER|PROCEDURE|FUNCTION)", stmt, re.IGNORECASE):
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        "Codigo procedural MySQL nao convertido automaticamente.",
                    )
                )
                continue
            findings.append(
                ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement nao reconhecido pelo parser MySQL.")
            )
        return ParseResult(schema, findings)


_CANONICAL_TO_MYSQL = {
    CanonicalType.INTEGER: "INT",
    CanonicalType.SMALLINT: "SMALLINT",
    CanonicalType.BIGINT: "BIGINT",
    CanonicalType.FLOAT: "DOUBLE",
    CanonicalType.NUMERIC: "DECIMAL",
    CanonicalType.BOOLEAN: "BOOLEAN",
    CanonicalType.TEXT: "TEXT",
    CanonicalType.VARCHAR: "VARCHAR",
    CanonicalType.DATE: "DATE",
    CanonicalType.TIME: "TIME",
    CanonicalType.DATETIME: "DATETIME",
    CanonicalType.TIMESTAMP_TZ: "TIMESTAMP",
    CanonicalType.JSON: "JSON",
    CanonicalType.UUID: "CHAR(36)",
    CanonicalType.BINARY: "BLOB",
    CanonicalType.ENUM: "TEXT",
}


def _q(name: str) -> str:
    """Quota `name` com backtick SE colidir com palavra reservada (ex: `key`, `read`) — sem isso,
    MySQL/MariaDB recusa a coluna/tabela com erro de sintaxe real (achado migrando o schema de
    producao da SiteFactory: `message_templates.key`)."""
    return quote_identifier_if_reserved(name, "`")


def _render_column(col: Column) -> str:
    if col.type == CanonicalType.VARCHAR and col.length:
        type_sql = f"VARCHAR({col.length})"
    elif col.type == CanonicalType.VARCHAR:
        # Bug real encontrado migrando um schema de producao de verdade (SiteFactory, coluna
        # `builders.name VARCHAR` vinda do SQLite, sem tamanho — SQLite aceita VARCHAR sem tamanho
        # como afinidade de tipo pura): sem este ramo, caia no `_CANONICAL_TO_MYSQL.get(...)`
        # abaixo, que devolve "VARCHAR" puro — MySQL/MariaDB EXIGE tamanho explicito em VARCHAR,
        # "VARCHAR" sozinho e erro de sintaxe (1064). TEXT e a escolha mais segura (nenhum teto
        # arbitrario que arrisque truncar dado real), mesmo principio de dialects/oracle.py
        # (VARCHAR2(4000))/dialects/db2.py (VARCHAR(32672)) pro mesmo problema.
        type_sql = "TEXT"
    elif col.type == CanonicalType.NUMERIC and col.precision:
        type_sql = f"DECIMAL({col.precision}{',' + str(col.scale) if col.scale else ''})"
    elif col.type == CanonicalType.ENUM and col.enum_values:
        type_sql = "ENUM(" + ",".join(f"'{v}'" for v in col.enum_values) + ")"
    else:
        type_sql = _CANONICAL_TO_MYSQL.get(col.type, "TEXT")
    parts = [_q(col.name), type_sql]
    if not col.nullable and not col.primary_key:
        parts.append("NOT NULL")
    if col.auto_increment:
        parts.append("AUTO_INCREMENT")
    if col.primary_key:
        parts.append("PRIMARY KEY")
    if col.unique and not col.primary_key:
        parts.append("UNIQUE")
    if col.default is not None:
        parts.append(f"DEFAULT {col.default}")
    return " ".join(parts)


class MySQLRenderer(DialectRenderer):
    name = "mysql"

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
                idx_cols = ",".join(_q(c) for c in idx.columns)
                statements.append(
                    f"CREATE {'UNIQUE ' if idx.unique else ''}INDEX {_q(idx.name)} ON {_q(table.name)}({idx_cols})"
                )
        for view in schema.views:
            statements.append(f"CREATE OR REPLACE VIEW {view.name} AS {view.query}")
        for trigger in schema.triggers:
            findings.append(
                RenderFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    trigger.name,
                    "Trigger nao renderizado - corpo procedural e especifico do dialeto de origem.",
                )
            )
        return RenderResult(";\n\n".join(statements) + (";" if statements else ""), findings)


register_parser("mysql", MySQLParser())
register_renderer("mysql", MySQLRenderer())

# Códigos de erro nativos do MySQL (`exc.args[0]`, quando a exceção veio de resposta do servidor) —
# nomes oficiais do MySQL entre parênteses, pra quem for conferir contra a documentação.
_MYSQL_ERRNO_UNIQUE = {1062, 1169}  # ER_DUP_ENTRY, ER_DUP_UNIQUE
_MYSQL_ERRNO_FOREIGN_KEY = {1451, 1452, 1216, 1217}  # ER_ROW_IS_REFERENCED_2, ER_NO_REFERENCED_ROW_2 (+ variantes antigas)
_MYSQL_ERRNO_NOT_NULL = {1048}  # ER_BAD_NULL_ERROR
_MYSQL_ERRNO_CHECK = {3819}  # ER_CHECK_CONSTRAINT_VIOLATED (MySQL 8.0.16+)
_MYSQL_ERRNO_DEADLOCK = {1213}  # ER_LOCK_DEADLOCK
_MYSQL_ERRNO_LOCK_TIMEOUT = {1205}  # ER_LOCK_WAIT_TIMEOUT
_MYSQL_ERRNO_PROGRAMMING = {1146, 1054, 1064}  # ER_NO_SUCH_TABLE, ER_BAD_FIELD_ERROR, ER_PARSE_ERROR
_MYSQL_ERRNO_CONNECTION = {2003, 2006, 2013}  # CR_CONNECTION_ERROR, CR_SERVER_GONE_ERROR, CR_SERVER_LOST


def translate_error(exc: Exception):
    """PyMySQL levanta `(errno, mensagem)` em `.args` pra erros vindos do servidor — o errno é a
    forma confiável de identificar a causa (mensagem em si pode variar por idioma/versão do
    servidor). Import de `pymysql` é tardio e protegido: se não estiver instalado (extra opcional
    `dbbridgekit[mysql]`), a exceção não poderia ter vindo de lá em primeiro lugar — o guard é só
    defensivo, mesmo padrão já usado em `automation/mongodb.py` pro pymongo."""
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
        QueryTimeoutError,
        UniqueViolationError,
        UnknownDatabaseError,
    )

    try:
        import pymysql.err as myerr
    except ImportError:
        return UnknownDatabaseError(str(exc), original=exc, dialect="mysql")

    msg = str(exc)
    errno = exc.args[0] if exc.args and isinstance(exc.args[0], int) else None

    if isinstance(exc, myerr.IntegrityError):
        if errno in _MYSQL_ERRNO_UNIQUE:
            return UniqueViolationError(msg, original=exc, dialect="mysql")
        if errno in _MYSQL_ERRNO_FOREIGN_KEY:
            return ForeignKeyViolationError(msg, original=exc, dialect="mysql")
        if errno in _MYSQL_ERRNO_NOT_NULL:
            return NotNullViolationError(msg, original=exc, dialect="mysql")
        if errno in _MYSQL_ERRNO_CHECK:
            return CheckViolationError(msg, original=exc, dialect="mysql")
        return IntegrityViolationError(msg, original=exc, dialect="mysql")

    if isinstance(exc, myerr.OperationalError):
        if errno in _MYSQL_ERRNO_DEADLOCK:
            return DeadlockError(msg, original=exc, dialect="mysql")
        if errno in _MYSQL_ERRNO_LOCK_TIMEOUT:
            return QueryTimeoutError(msg, original=exc, dialect="mysql")
        if errno in _MYSQL_ERRNO_CONNECTION:
            return DatabaseConnectionError(msg, original=exc, dialect="mysql")
        if errno in _MYSQL_ERRNO_PROGRAMMING:
            return ProgrammingError(msg, original=exc, dialect="mysql")
        return OperationalError(msg, original=exc, dialect="mysql")

    if isinstance(exc, myerr.ProgrammingError):
        return ProgrammingError(msg, original=exc, dialect="mysql")
    if isinstance(exc, myerr.NotSupportedError):
        return NotSupportedError(msg, original=exc, dialect="mysql")
    if isinstance(exc, myerr.DataError):
        return DataError(msg, original=exc, dialect="mysql")
    if isinstance(exc, myerr.InterfaceError):
        return DatabaseConnectionError(msg, original=exc, dialect="mysql")

    return UnknownDatabaseError(msg, original=exc, dialect="mysql")
