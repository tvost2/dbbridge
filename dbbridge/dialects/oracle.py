"""Dialeto Oracle Database: parser (DDL Oracle -> IR) e renderer (IR -> DDL Oracle).

Mesmo escopo conservador dos outros dialetos (SQLite/Postgres/MySQL/SQL Server): cobre um
subconjunto realista de DDL que aplicacoes reais geram (CREATE TABLE/INDEX/VIEW com PRIMARY
KEY/FOREIGN KEY/UNIQUE/CHECK inline), nao a gramatica PL/SQL completa. Este modulo e so
parser/renderer de SCHEMA — nao ha driver de conexao real (cx_Oracle/oracledb) aqui, propositalmente
fora de escopo.

Fora de escopo, DE PROPOSITO:
- Auto-incremento LEGADO pre-12c (SEQUENCE + TRIGGER simulando o que `GENERATED ... AS IDENTITY`
  faz nativamente desde o Oracle 12c) — duas DDL statements separadas, muito mais complexo que
  reconhecer uma clausula inline. So a sintaxe IDENTITY moderna (12c+) e suportada; a legada nunca
  e reconhecida na leitura nem gerada na escrita.
- Qualquer corpo de TRIGGER/PROCEDURE/FUNCTION/PACKAGE (PL/SQL procedural) — reconhecido como
  statement, nunca traduzido, sempre vira finding UNSUPPORTED_EXPRESSION (mesmo tratamento que
  dialects/postgres.py da pra CREATE FUNCTION).
- Terminador `/` de scripts SQL*Plus (usado pra executar um bloco PL/SQL do buffer) — assume-se
  statements terminados por `;` como todo outro dialeto (ver core/sql_lex.py).
- `CREATE TABLE/INDEX IF NOT EXISTS` (sintaxe nova do Oracle 23c) — pra cobrir a faixa ampla de
  instalacoes 12c-21c ainda em uso real (a maioria hoje), nem o parser aceita nem o renderer gera.

Peculiaridades REAIS do Oracle documentadas onde aparecem no codigo (nao invencao nem
overengineering — cada uma abaixo e uma limitacao ou comportamento genuino do banco):
- NUMBER e o UNICO tipo numerico "de verdade" do Oracle — INTEGER/SMALLINT/BIGINT/NUMERIC de
  outros dialetos todos colapsam nele. Ver `_bucket_number` pro bucketing exato por precisao/escala.
- Sem tipo BOOLEAN nativo em coluna de tabela (PL/SQL tem BOOLEAN, DDL de tabela nao).
- Sem tipo TIME nativo nenhum (diferente de SQL Server, que tem TIME) — ver `_render_column`.
- FK sem clausula ON UPDATE nenhuma na gramatica — ver `OracleRenderer.render_schema`.
- `VARCHAR` e reservado pra uso futuro pela Oracle — codigo real sempre usa `VARCHAR2`; o parser
  aceita `VARCHAR` na leitura por robustez, mas o renderer NUNCA emite `VARCHAR` puro.
- `DATE` do Oracle guarda tambem hora/minuto/segundo — nao e date-only como o ANSI SQL DATE.
- Sem tipo JSON nativo antes do Oracle 21c, sem tipo UUID nativo em versao nenhuma.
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
    quote_identifier_if_reserved,
    split_statements,
    split_top_level_commas,
    starts_with_ddl_keyword,
    strip_outer_parens,
)
from ..core.types import Ambiguity, CanonicalType

# Vocabulario de tipos Oracle -> CanonicalType, MENOS o `NUMBER` — que precisa de bucketing por
# precisao/escala em vez de um lookup direto (ver `_bucket_number`), entao e tratado a parte dentro
# de `_parse_column`. Todos os outros tipos aqui sao de uma palavra, exceto os dois marcados.
_ORACLE_TYPE_MAP = {
    "FLOAT": CanonicalType.FLOAT,
    "BINARY_DOUBLE": CanonicalType.FLOAT,
    "BINARY_FLOAT": CanonicalType.FLOAT,
    "VARCHAR2": CanonicalType.VARCHAR,
    # Oracle reserva a palavra `VARCHAR` pra uso futuro (documentado oficialmente) — nenhum DDL
    # Oracle real gerado por ferramenta usa isso, mas aceitamos na LEITURA por robustez (pode
    # aparecer em DDL escrito a mao ou portado de outro dialeto). O renderer nunca emite isso, so
    # `VARCHAR2` (ver `_render_column`).
    "VARCHAR": CanonicalType.VARCHAR,
    "NVARCHAR2": CanonicalType.VARCHAR,
    "CHAR": CanonicalType.VARCHAR,
    "NCHAR": CanonicalType.VARCHAR,
    "CLOB": CanonicalType.TEXT,
    "NCLOB": CanonicalType.TEXT,
    "DATE": CanonicalType.DATE,
    "TIMESTAMP": CanonicalType.DATETIME,
    "TIMESTAMP WITH TIME ZONE": CanonicalType.TIMESTAMP_TZ,  # multi-palavra, tratado a parte abaixo
    # Tipo nativo so a partir do Oracle 21c — aceito na LEITURA se aparecer (algumas instalacoes
    # recentes realmente tem colunas JSON), mas o renderer nunca o emite (ver _CANONICAL_TO_ORACLE),
    # pra nao assumir que o banco-destino e 21c+.
    "JSON": CanonicalType.JSON,
    "RAW": CanonicalType.BINARY,
    "BLOB": CanonicalType.BINARY,
    "LONG RAW": CanonicalType.BINARY,  # multi-palavra, depreciado mas ainda aparece em bancos legados
}

_CREATE_TABLE_RE = re.compile(
    # Sem "IF NOT EXISTS": essa clausula so existe em CREATE TABLE a partir do Oracle 23c — pra nao
    # assumir uma versao tao recente (ver docstring do modulo), o parser nem aceita nem o renderer
    # gera essa forma.
    r'^\s*CREATE\s+TABLE\s+"?(\w+)"?\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_INDEX_RE = re.compile(
    r'^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+"?(\w+)"?\s+ON\s+"?(\w+)"?\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    # `CREATE OR REPLACE VIEW` e a forma idiomatica Oracle (equivalente ao Postgres) — aceita tanto
    # essa quanto o `CREATE VIEW` simples na entrada; o renderer sempre emite a forma OR REPLACE.
    r'^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+"?(\w+)"?\s+AS\s+(.*)$',
    re.IGNORECASE | re.DOTALL,
)
_TYPE_WITH_ARGS_RE = re.compile(r"^([\w\s]+?)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$")
# Sintaxe ANSI `GENERATED ALWAYS/BY DEFAULT AS IDENTITY` — Oracle 12c+ suporta EXATAMENTE a mesma
# forma que o Postgres (ver dialects/postgres.py), entao o regex e reaproveitado tal e qual.
_IDENTITY_RE = re.compile(r"GENERATED\s+(?:ALWAYS|BY\s+DEFAULT)\s+AS\s+IDENTITY", re.IGNORECASE)
# Acoes de ON DELETE validas em FK no Oracle: SOMENTE CASCADE e SET NULL (nao existe RESTRICT, SET
# DEFAULT nem NO ACTION explicito na gramatica — omitir a clausula e o unico jeito de expressar
# "nenhuma acao" no Oracle). Enumerado explicitamente, nunca um `\w+` generico.
_FK_ACTION = r"CASCADE|SET\s+NULL"


def _bucket_number(precision: int | None, scale: int | None) -> CanonicalType:
    """Bucketing conservador de `NUMBER(p,s)` pros 4 buckets numericos canonicos — a parte mais
    facil de errar do dialeto Oracle, entao os limites EXATOS ficam documentados aqui:

    - sem precisao nenhuma (`NUMBER` puro)                          -> NUMERIC
    - escala presente e diferente de zero (`NUMBER(p,s)` com s != 0) -> NUMERIC
    - precisao <= 5,  escala None ou 0                               -> SMALLINT
    - 5 < precisao <= 10, escala None ou 0                           -> INTEGER
    - precisao > 10, escala None ou 0                                -> BIGINT

    Qualquer coisa que nao caia limpo nesses buckets vira NUMERIC — nunca um chute mais especifico
    (principio do projeto: DBBridge nunca inventa traducao)."""
    if precision is None:
        return CanonicalType.NUMERIC
    if scale is not None and scale != 0:
        return CanonicalType.NUMERIC
    if precision <= 5:
        return CanonicalType.SMALLINT
    if precision <= 10:
        return CanonicalType.INTEGER
    return CanonicalType.BIGINT


def _parse_column(item: str) -> tuple[Column | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    tokens = item.strip().split(None, 2)
    if len(tokens) < 2:
        return None, [ParseFinding(Ambiguity.UNRECOGNIZED_DDL, item, "Definição de coluna incompleta.")]
    name = tokens[0].strip('"')
    type_str = tokens[1]
    rest = tokens[2] if len(tokens) > 2 else ""

    # "TIMESTAMP WITH TIME ZONE"/"LONG RAW" sao tipos de 2+ palavras — mesma tecnica do
    # dialects/postgres.py: tenta casar contra o mapa antes de assumir que a 2ª palavra em diante ja
    # e constraint.
    combined_upper = f"{type_str} {rest}".upper()
    multi_word_type = next((t for t in _ORACLE_TYPE_MAP if " " in t and combined_upper.startswith(t)), None)
    if multi_word_type:
        type_str = multi_word_type
        original_combined = f"{tokens[1]} {tokens[2] if len(tokens) > 2 else ''}"
        rest = original_combined[len(multi_word_type) :].strip()

    base_match = _TYPE_WITH_ARGS_RE.match(type_str.strip())
    length = precision = scale = None
    if not base_match:
        canonical = CanonicalType.TEXT
        findings.append(
            ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{type_str}' não reconhecido — assumido TEXT.")
        )
    else:
        base = base_match.group(1).strip().upper()
        if base == "NUMBER":
            # NUMBER cobre o que INTEGER/SMALLINT/BIGINT/NUMERIC fazem em outros dialetos — bucketing
            # conservador por precisao/escala (ver `_bucket_number` pros limites exatos). Precisao/
            # escala so ficam gravadas na coluna quando o bucket final e NUMERIC (mesma convencao do
            # resto do projeto: `Column.precision/scale` sao "pra NUMERIC", nunca inventados pros
            # buckets INTEGER/SMALLINT/BIGINT, que nao carregam esse conceito na IR).
            p = int(base_match.group(2)) if base_match.group(2) else None
            s = int(base_match.group(3)) if base_match.group(3) else None
            canonical = _bucket_number(p, s)
            if canonical == CanonicalType.NUMERIC:
                precision, scale = p, s
        else:
            canonical = _ORACLE_TYPE_MAP.get(base)
            if canonical is None:
                canonical = CanonicalType.TEXT
                findings.append(
                    ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' não mapeado — assumido TEXT.")
                )
            elif canonical == CanonicalType.VARCHAR:
                length = int(base_match.group(2)) if base_match.group(2) else None
            # RAW(n)/BLOB/LONG RAW -> BINARY: o "n" de RAW(n) e descartado de proposito — a IR nao
            # tem campo de tamanho pra BINARY (TYPES_WITH_LENGTH so cobre VARCHAR), entao gravar um
            # numero ali seria inventar um campo que a IR nao modela.

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    auto_increment = bool(_IDENTITY_RE.search(rest))
    unique = (
        bool(re.search(r"\bUNIQUE\b", upper_rest))
        and "PRIMARY KEY" not in upper_rest[: upper_rest.find("UNIQUE") if "UNIQUE" in upper_rest else 0]
    )

    default = None
    if not _IDENTITY_RE.search(rest):
        # Mesmo bug real evitado em dialects/postgres.py: "GENERATED BY DEFAULT AS IDENTITY" contém a
        # substring "DEFAULT AS", que o regex de DEFAULT abaixo casaria sozinho se rodasse sem essa
        # guarda. So procura um DEFAULT de verdade se a coluna não for IDENTITY.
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
            col_names = [c.strip(' "') for c in cols_txt.split(",")]
            for cname in col_names:
                col = next((c for c in columns if c.name == cname), None)
                if col:
                    col.primary_key = True
        elif starts_with_ddl_keyword(upper, "FOREIGN KEY"):
            # Oracle so tem ON DELETE CASCADE / ON DELETE SET NULL — nenhuma outra acao, e NENHUMA
            # clausula ON UPDATE existe na gramatica (limitacao real do banco, ver docstring do
            # modulo). Por isso o regex nem tem grupo pra ON UPDATE: nao ha o que capturar, entao
            # `on_update` sai None sempre, naturalmente — nunca por omissao do parser.
            m = re.match(
                r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+"?(\w+)"?\s*\(([^)]*)\)'
                rf"(?:\s+ON\s+DELETE\s+({_FK_ACTION}))?",
                stripped,
                re.IGNORECASE,
            )
            if m:
                cols = [c.strip(' "') for c in m.group(1).split(",")]
                ref_cols = [c.strip(' "') for c in m.group(3).split(",")]
                fks.append(
                    ForeignKey(
                        name=None,
                        columns=cols,
                        ref_table=m.group(2),
                        ref_columns=ref_cols,
                        on_delete=m.group(4),
                        on_update=None,
                    )
                )
            else:
                findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stripped, "FOREIGN KEY não reconhecida."))
        elif starts_with_ddl_keyword(upper, "UNIQUE"):
            cols_txt = strip_outer_parens(stripped[len("UNIQUE") :].strip())
            col_names = [c.strip(' "') for c in cols_txt.split(",")]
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


class OracleParser(DialectParser):
    name = "oracle"

    def parse(self, sql: str) -> ParseResult:
        schema = Schema()
        findings: list[ParseFinding] = []

        for stmt in split_statements(sql):
            m = _CREATE_TABLE_RE.match(stmt)
            if m:
                table_name = m.group(1)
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
                is_unique, idx_name, table_name, cols_txt = m.groups()
                cols = [c.strip(' "') for c in cols_txt.split(",")]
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
                schema.views.append(View(name=m.group(1), query=m.group(2).strip()))
                continue

            if re.match(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(TRIGGER|PROCEDURE|FUNCTION|PACKAGE)\b", stmt, re.IGNORECASE):
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        "PL/SQL procedural (trigger/procedure/function/package) não é convertido automaticamente.",
                    )
                )
                continue

            findings.append(
                ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement não reconhecido pelo parser Oracle.")
            )

        return ParseResult(schema=schema, findings=findings)


# Fallback de tipos canonicos -> Oracle pros que NAO precisam de logica condicional (tamanho,
# precisao/escala, bucketing numerico) — esses casos especiais (INTEGER/SMALLINT/BIGINT/NUMERIC,
# VARCHAR, TIME, ENUM) sao resolvidos em `_render_column` antes de cair aqui.
_CANONICAL_TO_ORACLE = {
    CanonicalType.FLOAT: "BINARY_DOUBLE",  # forma moderna recomendada pela Oracle sobre o FLOAT legado
    # Sem BOOLEAN nativo em coluna de tabela (PL/SQL tem BOOLEAN, DDL de tabela nao) — NUMBER(1) e a
    # convencao mais comum pra emular, mas e um mapeamento COM PERDA (qualquer NUMBER(1) real vira
    # indistinguivel disso ao reparsear; por isso o parser NUNCA infere BOOLEAN a partir de
    # NUMBER(1) — isso seria adivinhar, ver `_bucket_number`/`_parse_column`).
    CanonicalType.BOOLEAN: "NUMBER(1)",
    CanonicalType.TEXT: "CLOB",
    CanonicalType.DATE: "DATE",  # Oracle DATE guarda tambem hora/minuto/segundo — nao e date-only como o ANSI SQL DATE
    CanonicalType.DATETIME: "TIMESTAMP",
    CanonicalType.TIMESTAMP_TZ: "TIMESTAMP WITH TIME ZONE",
    # Sem tipo JSON nativo antes do Oracle 21c — CLOB cobre a faixa ampla de versoes ainda em uso
    # real (limitacao documentada, nao uma adivinhacao de que o destino e 21c+).
    CanonicalType.JSON: "CLOB",
    # Sem tipo UUID nativo em versao nenhuma. RAW(16) seria a alternativa mais "nativa" (guarda os 16
    # bytes crus), mas VARCHAR2(36) e MUITO mais comum/legivel/portavel na pratica — essa e a escolha
    # deliberada aqui.
    CanonicalType.UUID: "VARCHAR2(36)",
    CanonicalType.BINARY: "BLOB",
}


def _numeric_base_type(col: Column) -> str:
    """NUMBER(...) apropriado pro tipo canonico numerico da coluna — usado tanto pra coluna comum
    quanto pra montar a base de uma coluna GENERATED ... AS IDENTITY (ver `_render_column`)."""
    if col.type == CanonicalType.SMALLINT:
        return "NUMBER(5)"
    if col.type == CanonicalType.INTEGER:
        return "NUMBER(10)"
    if col.type == CanonicalType.BIGINT:
        return "NUMBER(19)"
    if col.type == CanonicalType.NUMERIC and col.precision:
        return f"NUMBER({col.precision}{',' + str(col.scale) if col.scale else ''})"
    return "NUMBER"


def _q(name: str) -> str:
    """Quota `name` com aspa dupla SE colidir com palavra reservada — sem isso, Oracle recusa a
    coluna/tabela com erro de sintaxe real (mesmo bug real achado migrando o schema de produção da
    SiteFactory, ver dialects/mysql.py)."""
    return quote_identifier_if_reserved(name, '"')


def _render_column(col: Column) -> str:
    if col.primary_key and col.auto_increment:
        # Sintaxe ANSI GENERATED ... AS IDENTITY (Oracle 12c+) — "BY DEFAULT" (nao "ALWAYS") pra
        # manter a mesma semantica de dialects/postgres.py: permite override manual do valor na
        # insercao, equivalente ao que o SERIAL legado tambem permitia.
        type_sql = f"{_numeric_base_type(col)} GENERATED BY DEFAULT AS IDENTITY"
    elif col.type == CanonicalType.VARCHAR:
        if col.length:
            type_sql = f"VARCHAR2({col.length})"
        else:
            # Diferente de Postgres (onde VARCHAR sem tamanho e valido = ilimitado), Oracle EXIGE
            # tamanho explicito em VARCHAR2 — "VARCHAR2" puro sem parenteses e erro de sintaxe
            # (ORA-00906). Sem essa informacao na IR, cai num tamanho generoso (o maximo permitido
            # com MAX_STRING_SIZE=STANDARD, a configuracao padrao) so pra continuar gerando SQL
            # sintaticamente valido — nao e uma adivinhacao do DADO, so uma garantia de que compila.
            type_sql = "VARCHAR2(4000)"
    elif col.type in (CanonicalType.INTEGER, CanonicalType.SMALLINT, CanonicalType.BIGINT, CanonicalType.NUMERIC):
        type_sql = _numeric_base_type(col)
    elif col.type == CanonicalType.TIME:
        # Limitacao real: Oracle nao tem tipo TIME nativo (sem componente so-hora dedicado, ao
        # contrario de SQL Server, que tem TIME — ver dialects/sqlserver.py). Cai num VARCHAR2(8)
        # (formato 'HH:MI:SS'), documentado como placeholder COM PERDA, nunca uma solucao real; o
        # finding correspondente e emitido em `OracleRenderer.render_schema`, nao aqui, seguindo o
        # mesmo padrao usado pra ON UPDATE de FK (checagem inline no loop de render, nao dentro do
        # helper de coluna).
        type_sql = "VARCHAR2(8)"
    elif col.type == CanonicalType.ENUM:
        # Sem tipo ENUM nativo — mesma tecnica de dialects/postgres.py (coluna + CHECK IN (...)), mas
        # VARCHAR2 exige tamanho explicito: usa o comprimento do maior valor literal PRESENTE
        # (derivado do dado real que ja esta na IR, nao um chute arbitrario), com piso de 1.
        max_len = max((len(v) for v in col.enum_values), default=1)
        type_sql = f"VARCHAR2({max_len})"
    else:
        type_sql = _CANONICAL_TO_ORACLE.get(col.type, "CLOB")

    parts = [_q(col.name), type_sql]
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


class OracleRenderer(DialectRenderer):
    name = "oracle"

    def render_schema(self, schema: Schema) -> RenderResult:
        statements: list[str] = []
        findings: list[RenderFinding] = []

        for table in schema.tables:
            lines: list[str] = []
            for c in table.columns:
                lines.append(_render_column(c))
                if c.type == CanonicalType.TIME:
                    # Ver comentario em `_render_column`: Oracle nao tem tipo TIME nativo em versao
                    # nenhuma — o VARCHAR2(8) gerado e um placeholder com perda, nunca uma solucao de
                    # verdade, entao sempre acompanhado deste finding.
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_TYPE,
                            table.name,
                            f"Coluna '{c.name}': Oracle não tem tipo TIME nativo — renderizado como "
                            "VARCHAR2(8) (placeholder com perda, não uma solução real); requer revisão manual.",
                        )
                    )
            for fk in table.foreign_keys:
                cols = ",".join(_q(c) for c in fk.columns)
                ref_cols = ",".join(_q(c) for c in fk.ref_columns)
                clause = f"FOREIGN KEY({cols}) REFERENCES {_q(fk.ref_table)}({ref_cols})"
                if fk.on_delete:
                    clause += f" ON DELETE {fk.on_delete}"
                if fk.on_update:
                    # Limitacao real e definitiva do Oracle: FK nao tem clausula ON UPDATE NENHUMA —
                    # nao e uma lacuna do parser/renderer, e o banco mesmo que nao suporta. Nunca
                    # fabricar uma clausula que nao existe na gramatica: so avisar e omitir.
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"FK '{fk.name or cols}': Oracle não suporta ON UPDATE em foreign keys — "
                            f"ação '{fk.on_update}' omitida da FK renderizada, requer revisão manual.",
                        )
                    )
                lines.append(clause)
            for uq in table.unique_constraints:
                lines.append(f"UNIQUE({','.join(_q(c) for c in uq.columns)})")
            for chk in table.check_constraints:
                lines.append(f"CHECK({chk.expression})")
            # Sem "IF NOT EXISTS": so o Oracle 23c+ suporta essa clausula em CREATE TABLE/INDEX (ver
            # docstring do modulo) — gera DDL "puro" pra cobrir a faixa ampla de instalacoes 12c-21c.
            statements.append(f"CREATE TABLE {_q(table.name)} (\n  " + ",\n  ".join(lines) + "\n)")
            for idx in table.indexes:
                kind = "UNIQUE INDEX" if idx.unique else "INDEX"
                idx_cols = ",".join(_q(c) for c in idx.columns)
                statements.append(f"CREATE {kind} {_q(idx.name)} ON {_q(table.name)}({idx_cols})")

        for view in schema.views:
            statements.append(f"CREATE OR REPLACE VIEW {_q(view.name)} AS {view.query}")

        for trigger in schema.triggers:
            findings.append(
                RenderFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    trigger.name,
                    "Trigger não renderizado — corpo procedural é específico do dialeto de origem.",
                )
            )

        return RenderResult(sql=";\n\n".join(statements) + (";" if statements else ""), findings=findings)


register_parser("oracle", OracleParser())
register_renderer("oracle", OracleRenderer())
