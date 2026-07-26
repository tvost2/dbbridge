"""Dialeto SQL Server (T-SQL): parser (DDL T-SQL -> IR) e renderer (IR -> DDL T-SQL).

Mesmo escopo documentado em dialects/postgres.py: subconjunto realista de DDL que aplicacoes reais
geram (CREATE TABLE/INDEX/VIEW com PRIMARY KEY/FOREIGN KEY/UNIQUE/CHECK inline), nao uma gramatica
T-SQL completa. Este modulo e so parser/renderer de SCHEMA — nao ha driver de conexao real
(pyodbc/pymssql) aqui, propositalmente fora de escopo.

Diferencas de forma em relacao ao Postgres que valeu a pena isolar em comentario:
- Identificadores usam `[colchetes]` (a forma de quoting nativa do SQL Server) em vez de aspas
  duplas — `_strip_identifier` aceita colchetes E aspas, pra nao quebrar em DDL gerado por
  ferramentas que preferem aspas ANSI com QUOTED_IDENTIFIER ON.
- Auto-increment e `IDENTITY(1,1)` logo apos o tipo, nao `GENERATED ... AS IDENTITY` (Postgres) nem
  `AUTO_INCREMENT` (MySQL) — cada dialeto tem seu proprio idioma pra isso (ver docstring de
  dialects/mysql.py).
- T-SQL nao tem a palavra-chave `RESTRICT` pra acoes de FK (so `CASCADE`/`NO ACTION`/`SET NULL`/
  `SET DEFAULT`) — o renderer traduz `RESTRICT` (vindo de um schema parseado de outro dialeto) pra
  `NO ACTION`, o equivalente semantico exato, em vez de emitir SQL invalido.
- Sem tipo JSON nativo: colunas JSON viram `NVARCHAR(MAX)` no render, sem garantia de round-trip
  como JSON (limitacao documentada, nao adivinhacao — ver `_CANONICAL_TO_SQLSERVER`).
"""

from __future__ import annotations

import re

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
    quote_identifier_if_reserved_bracket,
    split_statements,
    split_top_level_commas,
    starts_with_ddl_keyword,
    strip_outer_parens,
)
from ..core.types import Ambiguity, CanonicalType

# Vocabulario de tipos T-SQL -> CanonicalType. Todos os tipos T-SQL relevantes sao de UMA palavra
# (diferente do Postgres, que tem "DOUBLE PRECISION"/"TIMESTAMP WITH TIME ZONE") — isso simplifica
# a deteccao de tipo aqui em relacao a dialects/postgres.py, sem precisar do passo de "multi word
# type" que aquele modulo tem.
_SQLSERVER_TYPE_MAP = {
    "INT": CanonicalType.INTEGER,
    "INTEGER": CanonicalType.INTEGER,
    "SMALLINT": CanonicalType.SMALLINT,
    # Sem TINYINT canonico (CanonicalType nao modela o intervalo 0-255 separadamente) — mapeado pra
    # SMALLINT, que cobre o mesmo intervalo de valores com folga. Perda documentada: um roundtrip
    # T-SQL -> outro dialeto -> T-SQL nao reconstroi TINYINT, vira SMALLINT (mais amplo, nunca mais
    # estreito — perda segura, nunca corrompe dado existente).
    "TINYINT": CanonicalType.SMALLINT,
    "BIGINT": CanonicalType.BIGINT,
    "BIT": CanonicalType.BOOLEAN,  # SQL Server nao tem tipo booleano nativo; BIT e o equivalente idiomatico
    "DECIMAL": CanonicalType.NUMERIC,
    "NUMERIC": CanonicalType.NUMERIC,
    "FLOAT": CanonicalType.FLOAT,
    "REAL": CanonicalType.FLOAT,
    "VARCHAR": CanonicalType.VARCHAR,
    "NVARCHAR": CanonicalType.VARCHAR,
    "CHAR": CanonicalType.VARCHAR,
    "NCHAR": CanonicalType.VARCHAR,
    "TEXT": CanonicalType.TEXT,  # legado/depreciado, mas ainda aparece em bancos antigos
    "NTEXT": CanonicalType.TEXT,  # idem
    "DATE": CanonicalType.DATE,
    "TIME": CanonicalType.TIME,
    "DATETIME": CanonicalType.DATETIME,
    "DATETIME2": CanonicalType.DATETIME,
    "DATETIMEOFFSET": CanonicalType.TIMESTAMP_TZ,
    "UNIQUEIDENTIFIER": CanonicalType.UUID,
    "VARBINARY": CanonicalType.BINARY,
    "BINARY": CanonicalType.BINARY,
    "IMAGE": CanonicalType.BINARY,  # legado/depreciado, mas ainda aparece em bancos antigos
}

_CREATE_TABLE_RE = re.compile(
    # T-SQL nao tem `CREATE TABLE IF NOT EXISTS` (nao existe essa clausula na gramatica) — diferente
    # de Postgres/MySQL, entao esse grupo simplesmente nao existe aqui (nunca vamos "aceitar" uma
    # sintaxe que o dialeto de destino nem tem).
    r"^\s*CREATE\s+TABLE\s+\[?(\w+)\]?\s*\((.*)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_INDEX_RE = re.compile(
    # CLUSTERED/NONCLUSTERED e um detalhe de armazenamento fisico, sem campo correspondente na IR
    # (Index nao tem "clustered") — reconhecido e descartado, mesmo principio ja usado em
    # dialects/mysql.py pra ENGINE=/DEFAULT CHARSET= (clausula de storage, nao semantica de schema).
    r"^\s*CREATE\s+(UNIQUE\s+)?(?:CLUSTERED\s+|NONCLUSTERED\s+)?INDEX\s+\[?(\w+)\]?\s+"
    r"ON\s+\[?(\w+)\]?\s*\((.*)\)\s*$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    # Aceita tambem `CREATE OR ALTER VIEW` (T-SQL 2016 SP1+, comum em scripts de deploy idempotentes)
    # na ENTRADA do parser — mas o RENDERER sempre emite `CREATE VIEW` puro (mais portavel; ver
    # SqlServerRenderer), nunca gera `OR ALTER` nem `OR REPLACE` (este ultimo nem existe em T-SQL).
    r"^\s*CREATE\s+(?:OR\s+ALTER\s+)?VIEW\s+\[?(\w+)\]?\s+AS\s+(.*)$",
    re.IGNORECASE | re.DOTALL,
)
_TYPE_WITH_ARGS_RE = re.compile(r"^(\w+)\s*(?:\(\s*(\d+|MAX)\s*(?:,\s*(\d+)\s*)?\))?$", re.IGNORECASE)
# IDENTITY(seed,increment) - o seed/increment em si nao tem campo na IR (Column so tem o booleano
# `auto_increment`), entao so detectamos a presenca. Nota: ao contrario do `GENERATED BY DEFAULT AS
# IDENTITY` do Postgres, a sintaxe T-SQL NAO contem a palavra "DEFAULT" em lugar nenhum — entao,
# diferente de dialects/postgres.py, aqui NAO precisamos de guarda especial pra impedir que o regex
# de DEFAULT capture lixo dentro do trecho de IDENTITY (o bug que o comentario de _parse_column do
# Postgres documenta simplesmente nao pode acontecer aqui).
_IDENTITY_RE = re.compile(r"\bIDENTITY\s*(?:\(\s*\d+\s*,\s*\d+\s*\))?", re.IGNORECASE)
# Acoes de FK validas em T-SQL: CASCADE, NO ACTION, SET NULL, SET DEFAULT. Note a ausencia de
# RESTRICT — essa palavra-chave simplesmente nao existe na gramatica T-SQL (ver SqlServerRenderer
# pra traducao RESTRICT -> NO ACTION na hora de renderizar um schema vindo de outro dialeto).
_FK_ACTION = r"CASCADE|NO\s+ACTION|SET\s+NULL|SET\s+DEFAULT"


def _strip_identifier(value: str) -> str:
    return value.strip(' []"')


def _parse_column(item: str) -> tuple[Column | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    tokens = item.strip().split(None, 2)
    if len(tokens) < 2:
        return None, [ParseFinding(Ambiguity.UNRECOGNIZED_DDL, item, "Definicao de coluna incompleta.")]

    name = _strip_identifier(tokens[0])
    type_str = tokens[1]
    rest = tokens[2] if len(tokens) > 2 else ""

    # Defesa contra espaco entre o nome do tipo e os parenteses de argumento (ex: "DECIMAL (10, 2)"
    # em vez de "DECIMAL(10,2)") — o split(None, 2) acima so separa em espacos, entao nesse caso
    # "rest" comecaria com "(10, 2) ..." em vez do tipo vir com os parenteses colados. Mesma tecnica
    # defensiva ja usada em dialects/mysql.py. Seguro mesmo com IDENTITY(1,1) em "rest" depois: o
    # regex abaixo exige que o "(" venha logo (so espaco antes), entao "INT IDENTITY(1,1)..." nunca
    # casa aqui (tem a palavra "IDENTITY" entre o tipo e o parentese, nao so espaco).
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
            ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{type_str}' nao reconhecido - assumido TEXT.")
        )
    else:
        base = base_match.group(1).upper()
        canonical = _SQLSERVER_TYPE_MAP.get(base)
        if canonical is None:
            canonical = CanonicalType.TEXT
            findings.append(
                ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' nao mapeado - assumido TEXT.")
            )
        arg1 = base_match.group(2)
        is_max = bool(arg1) and arg1.upper() == "MAX"
        if is_max and canonical == CanonicalType.VARCHAR:
            # NVARCHAR(MAX)/VARCHAR(MAX) e a forma MODERNA de guardar texto sem limite de tamanho no
            # SQL Server (substitui TEXT/NTEXT, legados) — mapear pra CanonicalType.TEXT em vez de
            # "VARCHAR sem length" da um roundtrip limpo, porque TEXT sempre renderiza de volta como
            # NVARCHAR(MAX) (ver _CANONICAL_TO_SQLSERVER): parse -> render -> reparse preserva o tipo
            # exatamente, em vez de virar um VARCHAR ambiguo (bounded? unbounded?).
            canonical = CanonicalType.TEXT
        length = int(arg1) if (canonical == CanonicalType.VARCHAR and arg1 and not is_max) else None
        precision = int(arg1) if (canonical == CanonicalType.NUMERIC and arg1 and not is_max) else None
        scale = int(base_match.group(3)) if (canonical == CanonicalType.NUMERIC and base_match.group(3)) else None

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    auto_increment = bool(_IDENTITY_RE.search(rest))
    unique = (
        bool(re.search(r"\bUNIQUE\b", upper_rest))
        and "PRIMARY KEY" not in upper_rest[: upper_rest.find("UNIQUE") if "UNIQUE" in upper_rest else 0]
    )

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
            for cname in (_strip_identifier(c) for c in cols_txt.split(",")):
                col = next((c for c in columns if c.name == cname), None)
                if col:
                    col.primary_key = True
        elif starts_with_ddl_keyword(upper, "FOREIGN KEY"):
            # Ancorado com `\s*$` no final (diferente de dialects/postgres.py, que nao ancora) -
            # bug real evitado aqui: `_FK_ACTION` de proposito NAO inclui RESTRICT (nao existe em
            # T-SQL). Sem o `$`, `re.match` aceitaria "...REFERENCES sites(id) ON DELETE RESTRICT"
            # so casando o prefixo ate `REFERENCES sites(id)` e deixando "ON DELETE RESTRICT" sobrando
            # sem consumir - resultando em on_delete=None, ou seja, a clausula seria descartada em
            # silencio em vez de reportada. Com `$`, esse caso simplesmente falha o match inteiro e
            # cai no `else` abaixo (UNRECOGNIZED_DDL) - nunca inventa que "RESTRICT" virou "sem acao".
            m = re.match(
                r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+\[?(\w+)\]?\s*\(([^)]*)\)'
                rf"(?:\s+ON\s+DELETE\s+({_FK_ACTION}))?(?:\s+ON\s+UPDATE\s+({_FK_ACTION}))?\s*$",
                stripped,
                re.IGNORECASE,
            )
            if m:
                cols = [_strip_identifier(c) for c in m.group(1).split(",")]
                ref_cols = [_strip_identifier(c) for c in m.group(3).split(",")]
                fks.append(
                    ForeignKey(
                        name=None,
                        columns=cols,
                        ref_table=_strip_identifier(m.group(2)),
                        ref_columns=ref_cols,
                        on_delete=m.group(4),
                        on_update=m.group(5),
                    )
                )
            else:
                findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stripped, "FOREIGN KEY nao reconhecida."))
        elif starts_with_ddl_keyword(upper, "UNIQUE"):
            cols_txt = strip_outer_parens(stripped[len("UNIQUE") :].strip())
            uniques.append(UniqueConstraint(name=None, columns=[_strip_identifier(c) for c in cols_txt.split(",")]))
        elif starts_with_ddl_keyword(upper, "CHECK"):
            expr = strip_outer_parens(stripped[len("CHECK") :].strip())
            checks.append(CheckConstraint(name=None, expression=expr))
        else:
            col, col_findings = _parse_column(stripped)
            findings.extend(col_findings)
            if col:
                columns.append(col)

    return columns, fks, uniques, checks, findings


class SqlServerParser(DialectParser):
    name = "sqlserver"

    def parse(self, sql: str) -> ParseResult:
        schema = Schema()
        findings: list[ParseFinding] = []

        for stmt in split_statements(sql):
            m = _CREATE_TABLE_RE.match(stmt)
            if m:
                table_name = _strip_identifier(m.group(1))
                columns, fks, uniques, checks, body_findings = _parse_table_body(m.group(2))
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
                is_unique, idx_name_raw, table_name_raw, cols_txt = m.groups()
                idx_name = _strip_identifier(idx_name_raw)
                table_name = _strip_identifier(table_name_raw)
                cols = [_strip_identifier(c) for c in cols_txt.split(",")]
                table = schema.table(table_name)
                if table:
                    table.indexes.append(Index(name=idx_name, columns=cols, unique=bool(is_unique)))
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
                schema.views.append(View(name=_strip_identifier(m.group(1)), query=m.group(2).strip()))
                continue

            if re.match(r"^\s*CREATE\s+(?:OR\s+ALTER\s+)?(TRIGGER|PROCEDURE|PROC|FUNCTION)\b", stmt, re.IGNORECASE):
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        "Trigger/procedure/function T-SQL e procedural - nao convertido automaticamente.",
                    )
                )
                continue

            findings.append(
                ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement nao reconhecido pelo parser SQL Server.")
            )

        return ParseResult(schema=schema, findings=findings)


_CANONICAL_TO_SQLSERVER = {
    CanonicalType.INTEGER: "INT",
    CanonicalType.SMALLINT: "SMALLINT",
    CanonicalType.BIGINT: "BIGINT",
    CanonicalType.FLOAT: "FLOAT",
    CanonicalType.NUMERIC: "NUMERIC",
    CanonicalType.BOOLEAN: "BIT",
    CanonicalType.TEXT: "NVARCHAR(MAX)",  # TEXT/NTEXT sao legados - NVARCHAR(MAX) e a forma moderna recomendada
    CanonicalType.VARCHAR: "NVARCHAR",  # sobrescrito com comprimento explicito abaixo quando col.length existir
    CanonicalType.DATE: "DATE",
    CanonicalType.TIME: "TIME",
    CanonicalType.DATETIME: "DATETIME2",  # forma moderna recomendada - DATETIME legado nunca emitido pelo renderer
    CanonicalType.TIMESTAMP_TZ: "DATETIMEOFFSET",
    # Sem tipo JSON nativo no SQL Server: NVARCHAR(MAX) e a forma idiomatica de guardar JSON (funcoes
    # como ISJSON()/JSON_VALUE() operam sobre NVARCHAR comum) - mas sem garantia de round-trip como
    # JSON reconhecido: reparsear esse NVARCHAR(MAX) de volta nao vai reconhece-lo como JSON (viraria
    # TEXT, ver _parse_column) porque a coluna, no schema T-SQL real, nao tem marcador de tipo JSON
    # nenhum pra recuperar. Limitacao documentada, nao adivinhacao silenciosa.
    CanonicalType.JSON: "NVARCHAR(MAX)",
    CanonicalType.UUID: "UNIQUEIDENTIFIER",
    CanonicalType.BINARY: "VARBINARY(MAX)",
    CanonicalType.ENUM: "NVARCHAR(MAX)",  # sem enum nativo - mesma estrategia de dialects/postgres.py (coluna + CHECK)
}


def _render_fk_action(action: str | None) -> str | None:
    if action is None:
        return None
    normalized = " ".join(action.split()).upper()
    if normalized == "RESTRICT":
        # T-SQL nao tem a palavra-chave RESTRICT (padrao SQL/ANSI, usada por Postgres/MySQL) - NO
        # ACTION e o equivalente semantico exato (bloqueia a operacao se existir linha filha
        # referenciando), entao traduzimos aqui em vez de emitir "ON DELETE RESTRICT"/"ON UPDATE
        # RESTRICT", que e erro de sintaxe em SQL Server.
        return "NO ACTION"
    return normalized


def _q(name: str) -> str:
    """Quota `name` com colchetes SE colidir com palavra reservada — sem isso, SQL Server recusa a
    coluna/tabela com erro de sintaxe real (mesmo bug real achado migrando o schema de produção da
    SiteFactory, ver dialects/mysql.py)."""
    return quote_identifier_if_reserved_bracket(name)


def _render_column(col: Column) -> str:
    if col.type == CanonicalType.VARCHAR and col.length:
        type_sql = f"NVARCHAR({col.length})"
    elif col.type == CanonicalType.VARCHAR:
        # Bug real encontrado migrando um schema de producao de verdade (SiteFactory, coluna
        # `builders.name VARCHAR` vinda do SQLite, sem tamanho — SQLite aceita VARCHAR sem tamanho
        # como afinidade de tipo pura): sem este ramo, `_CANONICAL_TO_SQLSERVER.get(...)` abaixo
        # devolve o "NVARCHAR" puro do mapa (a chave EXISTE, entao o default do `.get()` nunca
        # entra em jogo) — SQL Server exige tamanho explicito ou MAX em CREATE TABLE, "NVARCHAR"
        # sozinho e erro de sintaxe. NVARCHAR(MAX) e o tipo genuinamente ilimitado do proprio motor
        # (nenhum teto arbitrario que arrisque truncar dado real) — mesmo principio de
        # dialects/oracle.py/dialects/db2.py pro mesmo problema.
        type_sql = "NVARCHAR(MAX)"
    elif col.type == CanonicalType.NUMERIC and col.precision:
        type_sql = f"NUMERIC({col.precision}{',' + str(col.scale) if col.scale else ''})"
    else:
        type_sql = _CANONICAL_TO_SQLSERVER.get(col.type, "NVARCHAR(MAX)")

    parts = [_q(col.name), type_sql]
    if col.auto_increment:
        # IDENTITY tem que vir logo apos o tipo (antes de PRIMARY KEY/NOT NULL/etc) - e a unica
        # posicao valida na gramatica T-SQL, diferente do Postgres onde GENERATED ... AS IDENTITY
        # tambem fica logo apos o tipo mas por convencao de estilo, nao por exigencia de sintaxe.
        parts.append("IDENTITY(1,1)")
    if col.primary_key:
        parts.append("PRIMARY KEY")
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


class SqlServerRenderer(DialectRenderer):
    name = "sqlserver"

    def render_schema(self, schema: Schema) -> RenderResult:
        statements: list[str] = []
        findings: list[RenderFinding] = []

        for table in schema.tables:
            lines = [_render_column(c) for c in table.columns]
            for fk in table.foreign_keys:
                cols = ",".join(_q(c) for c in fk.columns)
                ref_cols = ",".join(_q(c) for c in fk.ref_columns)
                clause = f"FOREIGN KEY({cols}) REFERENCES {_q(fk.ref_table)}({ref_cols})"
                on_delete = _render_fk_action(fk.on_delete)
                on_update = _render_fk_action(fk.on_update)
                if on_delete:
                    clause += f" ON DELETE {on_delete}"
                if on_update:
                    clause += f" ON UPDATE {on_update}"
                lines.append(clause)
            for uq in table.unique_constraints:
                lines.append(f"UNIQUE({','.join(_q(c) for c in uq.columns)})")
            for chk in table.check_constraints:
                lines.append(f"CHECK({chk.expression})")
            # Sem "IF NOT EXISTS": T-SQL nao tem essa clausula pra CREATE TABLE (diferente de
            # Postgres/MySQL) - emitir isso seria SQL invalido, nao uma conveniencia portavel.
            statements.append(f"CREATE TABLE {_q(table.name)} (\n  " + ",\n  ".join(lines) + "\n)")
            for idx in table.indexes:
                kind = "UNIQUE INDEX" if idx.unique else "INDEX"
                idx_cols = ",".join(_q(c) for c in idx.columns)
                statements.append(f"CREATE {kind} {_q(idx.name)} ON {_q(table.name)}({idx_cols})")

        for view in schema.views:
            # CREATE VIEW puro, nao "CREATE OR ALTER VIEW" (valido desde 2016 SP1+, mas menos
            # portavel/mais recente) nem "CREATE OR REPLACE VIEW" (nao existe em T-SQL - isso e
            # sintaxe Postgres/MySQL, emitir aqui seria erro de sintaxe).
            statements.append(f"CREATE VIEW {_q(view.name)} AS {view.query}")

        for trigger in schema.triggers:
            findings.append(
                RenderFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    trigger.name,
                    "Trigger nao renderizado - corpo procedural e especifico do dialeto de origem.",
                )
            )

        return RenderResult(sql=";\n\n".join(statements) + (";" if statements else ""), findings=findings)


register_parser("sqlserver", SqlServerParser())
register_renderer("sqlserver", SqlServerRenderer())
