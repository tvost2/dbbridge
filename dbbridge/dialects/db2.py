"""Dialeto IBM Db2 (LUW — Linux/Unix/Windows, não Db2 for z/OS nem Db2 for i): parser (DDL Db2 ->
IR) e renderer (IR -> DDL Db2).

Mesmo escopo conservador dos outros dialetos (SQLite/Postgres/MySQL/SQL Server/Oracle): cobre um
subconjunto realista de DDL que aplicacoes reais geram (CREATE TABLE/INDEX/VIEW com PRIMARY
KEY/FOREIGN KEY/UNIQUE/CHECK inline), nao a gramatica Db2 completa (nao ha PL/SQL-equivalente
SQL PL/pureXML aqui). Este modulo e so parser/renderer de SCHEMA — nao ha driver de conexao real
(ibm_db) aqui, propositalmente fora de escopo.

Fora de escopo, DE PROPOSITO:
- `GRAPHIC`/`VARGRAPHIC`/`DBCLOB` (tipos DBCS de largura dupla, sem equivalente no vocabulario
  canonico pequeno da IR) e `XML` nativo (Db2 tem um tipo XML de verdade, mas fora do escopo desta
  tarefa) — nenhum dos dois é mapeado explicitamente; caem no fallback genérico "tipo não mapeado"
  (mesmo tratamento que qualquer tipo desconhecido de outro dialeto), nunca uma adivinhação.
- Qualquer corpo de TRIGGER/PROCEDURE/FUNCTION (SQL PL procedural) — reconhecido como statement,
  nunca traduzido, sempre vira finding UNSUPPORTED_EXPRESSION (mesmo tratamento que
  dialects/oracle.py dá pra PL/SQL).
- `CREATE TABLE/INDEX IF NOT EXISTS` — Db2 LUW tradicional NÃO tem essa cláusula na gramática (o
  workaround real é checar o catálogo do sistema antes e usar EXECUTE IMMEDIATE, duas instruções
  separadas, não uma cláusula inline); nem o parser aceita nem o renderer gera essa forma.
- Terminador `@`/`GO`/comando `db2 -td` de scripts CLP — assume-se statements terminados por `;`
  como todo outro dialeto (ver core/sql_lex.py).

Peculiaridades REAIS do Db2 LUW documentadas onde aparecem no código (verificadas via pesquisa —
nunca inventadas, cada uma abaixo é uma limitação ou comportamento genuíno do banco):
- FK `ON UPDATE` só aceita `RESTRICT`/`NO ACTION` — **nunca** `CASCADE`/`SET NULL` (esses dois só
  são válidos em `ON DELETE`, que aceita as 4 ações). Diferente da lacuna TOTAL do Oracle (sem
  cláusula ON UPDATE nenhuma) e diferente do SQL Server (sem `RESTRICT`, mas com `CASCADE`/`SET
  NULL` liberados em ambas): o Db2 tem uma lacuna PARCIAL, só no ON UPDATE. Ver `_render_fk_on_update`.
- Sem tipo `TIMESTAMP WITH TIME ZONE` — isso existe em Db2 for z/OS, mas NÃO em Db2 LUW (confirmado
  via documentação IBM). `CanonicalType.TIMESTAMP_TZ` cai num `TIMESTAMP` comum no render, perdendo
  o offset — placeholder com perda, nunca uma solução real, sempre com finding.
- `VARCHAR` exige tamanho explícito (igual ao `VARCHAR2` do Oracle) — `VARCHAR` puro sem parênteses
  é erro de sintaxe. Sem tamanho na IR, cai no teto documentado de 32672 bytes (o máximo permitido
  pro tipo VARCHAR em Db2 LUW), só pra continuar gerando SQL sintaticamente válido.
- TEM tipo `TIME` nativo (diferente do Oracle, que não tem nenhum) — sem placeholder com perda
  nenhum necessário aqui.
- Sem tipo JSON nativo — Db2 guarda JSON como texto (CLOB) ou como BSON binário via
  JSON2BSON/BSON2JSON; nenhuma das duas é um "tipo coluna JSON" reconhecível depois. Escolhido CLOB
  (forma legível, mesma escolha de dialects/oracle.py pro fallback pré-21c), documentado como perda
  de round-trip (mesmo tratamento do JSON em dialects/sqlserver.py).
- `BOOLEAN` só é tipo nativo de coluna a partir do Db2 11.1.1.1 — este dialeto assume uma instalação
  11.1+ (mesma convenção de dialects/oracle.py assumir Oracle 12c+ pra `GENERATED ... AS IDENTITY`).
- `GENERATED { ALWAYS | BY DEFAULT } AS IDENTITY` com as sub-cláusulas `START WITH`/`INCREMENT
  BY`/`MINVALUE`/`MAXVALUE`/`CYCLE`/`NO CYCLE` é reconhecido (nenhuma delas tem campo próprio na IR
  — `Column` só tem o booleano `auto_increment`, mesma convenção de dialects/oracle.py e
  dialects/sqlserver.py pro seed/increment). As sub-cláusulas `CACHE`/`NO CACHE`/`ORDER`/`NO ORDER`
  (específicas de ambiente pureScale/multi-partição) são reconhecidas mas reportadas como finding —
  não bloqueiam a detecção de auto-incremento, só avisam que aquele detalhe não sobrevive à IR.
- `CREATE OR REPLACE VIEW` é suportado nativamente (diferente do SQL Server, que não tem essa
  forma) — o parser aceita `CREATE VIEW`/`CREATE OR REPLACE VIEW` na entrada, o renderer sempre
  emite a forma `OR REPLACE` (mesma convenção de dialects/oracle.py).
- Identificadores usam aspas duplas `"identificador"` (quoting ANSI padrão) — sem case-sensitive
  por padrão (identificador não citado é normalizado pra UPPERCASE); citado, preserva o case exato.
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

# Vocabulario de tipos Db2 LUW -> CanonicalType. "DOUBLE PRECISION" e o unico de 2 palavras (mesma
# tecnica de dialects/oracle.py e dialects/postgres.py pra tipo multi-palavra) — todos os outros sao
# de uma palavra so.
_DB2_TYPE_MAP = {
    "INT": CanonicalType.INTEGER,
    "INTEGER": CanonicalType.INTEGER,
    "SMALLINT": CanonicalType.SMALLINT,
    "BIGINT": CanonicalType.BIGINT,
    "DECIMAL": CanonicalType.NUMERIC,
    "DEC": CanonicalType.NUMERIC,  # sinonimo documentado de DECIMAL
    "NUMERIC": CanonicalType.NUMERIC,
    # REAL = precisao simples, DOUBLE/FLOAT/DOUBLE PRECISION = precisao dupla — todos colapsam no
    # unico bucket CanonicalType.FLOAT (a IR nao modela precisao de ponto flutuante separadamente;
    # mesma convencao de dialects/oracle.py colapsando BINARY_DOUBLE/BINARY_FLOAT). FLOAT(n) tambem
    # aceita um argumento de precisao numerica (1-24 = single, 25-53 = double) — descartado de
    # proposito pelo mesmo motivo.
    "REAL": CanonicalType.FLOAT,
    "FLOAT": CanonicalType.FLOAT,
    "DOUBLE": CanonicalType.FLOAT,
    "DOUBLE PRECISION": CanonicalType.FLOAT,
    "BOOLEAN": CanonicalType.BOOLEAN,  # nativo so a partir do Db2 11.1.1.1 (ver docstring do modulo)
    "CHAR": CanonicalType.VARCHAR,
    "VARCHAR": CanonicalType.VARCHAR,
    "CLOB": CanonicalType.TEXT,
    "DATE": CanonicalType.DATE,
    "TIME": CanonicalType.TIME,  # tipo nativo real — diferente do Oracle, que nao tem TIME nenhum
    "TIMESTAMP": CanonicalType.DATETIME,
    "BLOB": CanonicalType.BINARY,
    # GRAPHIC/VARGRAPHIC (DBCS largura dupla) e XML nativo: fora de escopo de proposito (ver
    # docstring do modulo) — nao aparecem aqui, entao caem no fallback generico de "tipo nao
    # mapeado" em `_parse_column` (UNSUPPORTED_TYPE, nunca uma adivinhacao silenciosa).
}

_CREATE_TABLE_RE = re.compile(
    # Sem "IF NOT EXISTS": Db2 LUW tradicional nao tem essa clausula em CREATE TABLE (ver docstring
    # do modulo) — nem aceita na leitura nem gera na escrita.
    r'^\s*CREATE\s+TABLE\s+"?(\w+)"?\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_INDEX_RE = re.compile(
    r'^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+"?(\w+)"?\s+ON\s+"?(\w+)"?\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    # `CREATE OR REPLACE VIEW` e suportado nativamente pelo Db2 LUW — aceita tanto essa forma quanto
    # o `CREATE VIEW` simples na entrada; o renderer sempre emite a forma OR REPLACE.
    r'^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+"?(\w+)"?\s+AS\s+(.*)$',
    re.IGNORECASE | re.DOTALL,
)
_TYPE_WITH_ARGS_RE = re.compile(r"^([\w\s]+?)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$")
# GENERATED {ALWAYS|BY DEFAULT} AS IDENTITY, com sub-clausulas opcionais entre parenteses (START
# WITH/INCREMENT BY/MINVALUE/MAXVALUE/CACHE/NO CACHE/CYCLE/NO CYCLE/ORDER/NO ORDER — nenhuma tem
# parenteses aninhados na gramatica real, entao `[^()]*` e suficiente). O grupo capturado (se
# presente) e inspecionado depois em `_parse_column` pra detectar CACHE/ORDER (exoticos, ver
# docstring do modulo) sem bloquear a deteccao do auto-incremento em si.
_IDENTITY_RE = re.compile(r"GENERATED\s+(?:ALWAYS|BY\s+DEFAULT)\s+AS\s+IDENTITY(?:\s*\(([^()]*)\))?", re.IGNORECASE)
# Acoes de ON DELETE validas no Db2: as 4 formas padrao (CASCADE, SET NULL, RESTRICT, NO ACTION).
_FK_ACTION_DELETE = r"CASCADE|SET\s+NULL|RESTRICT|NO\s+ACTION"
# Acoes de ON UPDATE validas no Db2: SOMENTE RESTRICT e NO ACTION — CASCADE/SET NULL nao existem na
# gramatica pra ON UPDATE (limitacao real e definitiva do banco, ver docstring do modulo). Enumerado
# explicitamente (nunca um `\w+` generico) pra que "ON UPDATE CASCADE" simplesmente NAO CASE aqui.
_FK_ACTION_UPDATE = r"RESTRICT|NO\s+ACTION"


def _strip_identifier(value: str) -> str:
    return value.strip(' "')


def _parse_column(item: str) -> tuple[Column | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    tokens = item.strip().split(None, 2)
    if len(tokens) < 2:
        return None, [ParseFinding(Ambiguity.UNRECOGNIZED_DDL, item, "Definição de coluna incompleta.")]
    name = _strip_identifier(tokens[0])
    type_str = tokens[1]
    rest = tokens[2] if len(tokens) > 2 else ""

    # "DOUBLE PRECISION" e tipo de 2 palavras — mesma tecnica de dialects/oracle.py: tenta casar
    # contra o mapa antes de assumir que a 2a palavra em diante ja e constraint.
    combined_upper = f"{type_str} {rest}".upper()
    multi_word_type = next((t for t in _DB2_TYPE_MAP if " " in t and combined_upper.startswith(t)), None)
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
        canonical = _DB2_TYPE_MAP.get(base)
        if canonical is None:
            # Cobre GRAPHIC/VARGRAPHIC/XML (fora de escopo, ver docstring do modulo) e qualquer outro
            # tipo genuinamente nao reconhecido — mesmo fallback conservador de todo dialeto do
            # projeto: nunca adivinhar um tipo mais especifico, sempre TEXT + finding.
            canonical = CanonicalType.TEXT
            findings.append(
                ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' não mapeado — assumido TEXT.")
            )
        elif canonical == CanonicalType.VARCHAR:
            length = int(base_match.group(2)) if base_match.group(2) else None
        elif canonical == CanonicalType.NUMERIC:
            precision = int(base_match.group(2)) if base_match.group(2) else None
            scale = int(base_match.group(3)) if base_match.group(3) else None
        # REAL/FLOAT/DOUBLE: o "n" opcional de FLOAT(n) e descartado de proposito (ver comentario no
        # _DB2_TYPE_MAP) — CanonicalType.FLOAT nao carrega precisao.

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    identity_m = _IDENTITY_RE.search(rest)
    auto_increment = bool(identity_m)
    if identity_m and identity_m.group(1):
        opts_upper = identity_m.group(1).upper()
        if re.search(r"\bCACHE\b", opts_upper) or re.search(r"\bORDER\b", opts_upper):
            # CACHE/NO CACHE/ORDER/NO ORDER sao opcoes de ambiente pureScale/multi-particao (ver
            # docstring do modulo) — nenhum campo na IR representa isso. Nao bloqueia a coluna (o
            # auto_increment em si ja foi detectado acima), so avisa que o detalhe nao sobrevive.
            findings.append(
                ParseFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    item,
                    "Coluna identity com opção CACHE/ORDER (específica de ambiente pureScale/"
                    "multi-partição) — não modelada na IR; auto-incremento detectado normalmente, "
                    "mas essa opção é descartada.",
                )
            )
    unique = (
        bool(re.search(r"\bUNIQUE\b", upper_rest))
        and "PRIMARY KEY" not in upper_rest[: upper_rest.find("UNIQUE") if "UNIQUE" in upper_rest else 0]
    )

    default = None
    if not identity_m:
        # Mesmo bug real evitado em dialects/oracle.py e dialects/postgres.py: "GENERATED BY DEFAULT
        # AS IDENTITY" contem a substring "DEFAULT AS", que o regex de DEFAULT abaixo casaria
        # sozinho se rodasse sem essa guarda. So procura um DEFAULT de verdade se a coluna nao for
        # identity.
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
            # Ancorado com `\s*$` no final (mesma tecnica de dialects/sqlserver.py) — `_FK_ACTION_UPDATE`
            # de proposito NAO inclui CASCADE/SET NULL (nao existem em ON UPDATE no Db2, ver docstring
            # do modulo). Sem o `$`, "ON UPDATE CASCADE" faria o regex casar so ate REFERENCES t(c),
            # deixando "ON UPDATE CASCADE" sobrando sem consumir — resultando em on_update=None em
            # silencio, quando na verdade a acao original (CASCADE) foi perdida. Com `$`, esse caso
            # falha o match inteiro e cai no `else` (UNRECOGNIZED_DDL) — nunca inventa "sem acao".
            m = re.match(
                r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+"?(\w+)"?\s*\(([^)]*)\)'
                rf"(?:\s+ON\s+DELETE\s+({_FK_ACTION_DELETE}))?"
                rf"(?:\s+ON\s+UPDATE\s+({_FK_ACTION_UPDATE}))?\s*$",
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
                findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stripped, "FOREIGN KEY não reconhecida."))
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


class Db2Parser(DialectParser):
    name = "db2"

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
                            f"Índice '{idx_name}' referencia tabela '{table_name}' não vista ainda.",
                        )
                    )
                continue

            m = _CREATE_VIEW_RE.match(stmt)
            if m:
                schema.views.append(View(name=_strip_identifier(m.group(1)), query=m.group(2).strip()))
                continue

            if re.match(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(TRIGGER|PROCEDURE|FUNCTION)\b", stmt, re.IGNORECASE):
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        "SQL PL procedural (trigger/procedure/function) não é convertido automaticamente.",
                    )
                )
                continue

            findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement não reconhecido pelo parser Db2."))

        return ParseResult(schema=schema, findings=findings)


# Fallback de tipos canonicos -> Db2 pros que NAO precisam de logica condicional (tamanho,
# precisao/escala) — os casos especiais (VARCHAR, NUMERIC, ENUM) sao resolvidos em `_render_column`
# antes de cair aqui.
_CANONICAL_TO_DB2 = {
    CanonicalType.INTEGER: "INTEGER",
    CanonicalType.SMALLINT: "SMALLINT",
    CanonicalType.BIGINT: "BIGINT",
    CanonicalType.FLOAT: "DOUBLE",  # forma recomendada pra portabilidade (sinonimo de FLOAT/DOUBLE PRECISION)
    CanonicalType.BOOLEAN: "BOOLEAN",  # nativo so a partir do Db2 11.1.1.1 (ver docstring do modulo)
    CanonicalType.TEXT: "CLOB",
    CanonicalType.DATE: "DATE",
    CanonicalType.TIME: "TIME",  # tipo nativo real — sem placeholder com perda (diferente do Oracle)
    CanonicalType.DATETIME: "TIMESTAMP",
    # Sem tipo TIMESTAMP WITH TIME ZONE em Db2 LUW (existe em Db2 for z/OS, mas nao aqui — confirmado
    # via documentacao IBM) — cai num TIMESTAMP comum, perdendo o offset. Placeholder com perda,
    # nunca uma solucao real; o finding correspondente e emitido em `Db2Renderer.render_schema`.
    CanonicalType.TIMESTAMP_TZ: "TIMESTAMP",
    # Sem tipo JSON nativo — Db2 guarda JSON como texto (CLOB) ou BSON binario via
    # JSON2BSON/BSON2JSON, nenhum dos dois e um "tipo coluna JSON" reconhecivel depois. CLOB e a
    # forma legivel, mesma escolha de dialects/oracle.py pro fallback pre-21c.
    CanonicalType.JSON: "CLOB",
    # Sem tipo UUID nativo. VARCHAR(36) (forma de texto legivel) e mais portavel/legivel que a
    # alternativa binaria "CHAR(16) FOR BIT DATA" — mesma escolha deliberada de dialects/oracle.py.
    CanonicalType.UUID: "VARCHAR(36)",
    CanonicalType.BINARY: "BLOB",
}


def _q(name: str) -> str:
    """Quota `name` com aspa dupla SE colidir com palavra reservada — sem isso, Db2 recusa a
    coluna/tabela com erro de sintaxe real (mesmo bug real achado migrando o schema de produção da
    SiteFactory, ver dialects/mysql.py)."""
    return quote_identifier_if_reserved(name, '"')


def _render_column(col: Column) -> str:
    if col.type == CanonicalType.VARCHAR:
        if col.length:
            type_sql = f"VARCHAR({col.length})"
        else:
            # VARCHAR puro sem tamanho e erro de sintaxe no Db2 (exige tamanho explicito, igual ao
            # VARCHAR2 do Oracle) — sem essa informacao na IR, cai no teto documentado de 32672 bytes
            # (o maximo permitido pro tipo VARCHAR em Db2 LUW), so pra continuar gerando SQL
            # sintaticamente valido — nao e uma adivinhacao do DADO, so uma garantia de que compila.
            type_sql = "VARCHAR(32672)"
    elif col.type == CanonicalType.NUMERIC:
        if col.precision:
            type_sql = f"DECIMAL({col.precision}{',' + str(col.scale) if col.scale else ''})"
        else:
            # DECIMAL puro e sintaxe valida no Db2 (default implicito DECIMAL(5,0) — diferente do
            # NUMBER bare do Oracle, que significa "precisao ilimitada"; aqui e so um default
            # estreito). Mesma convencao ja adotada em dialects/mysql.py (DECIMAL bare tambem cai no
            # default do MySQL sem finding): a IR nao distingue "sem precisao informada" de "quis o
            # default do dialeto", entao nao ha o que reportar aqui alem do proprio comentario.
            type_sql = "DECIMAL"
    elif col.type == CanonicalType.ENUM:
        # Sem tipo ENUM nativo — mesma tecnica de dialects/oracle.py (coluna + CHECK IN (...)):
        # VARCHAR exige tamanho explicito, usa o comprimento do maior valor literal PRESENTE.
        max_len = max((len(v) for v in col.enum_values), default=1)
        type_sql = f"VARCHAR({max_len})"
    else:
        type_sql = _CANONICAL_TO_DB2.get(col.type, "CLOB")

    if col.primary_key and col.auto_increment:
        # "BY DEFAULT" (nao "ALWAYS") pra manter a mesma semantica de dialects/oracle.py e
        # dialects/postgres.py: permite override manual do valor na insercao.
        type_sql += " GENERATED BY DEFAULT AS IDENTITY"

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


def _render_fk_on_update(action: str | None) -> tuple[str | None, str | None]:
    """Devolve (clausula_pronta_ou_None, motivo_do_finding_ou_None). ON UPDATE no Db2 só aceita
    RESTRICT/NO ACTION — CASCADE/SET NULL simplesmente não existem nessa cláusula (só em ON DELETE,
    ver `_FK_ACTION_UPDATE`). Nunca fabricar uma cláusula que a gramática não tem: quando a ação
    pedida não é honrável, a cláusula inteira é omitida e o motivo é reportado pra quem chamar."""
    if action is None:
        return None, None
    normalized = " ".join(action.split()).upper()
    if normalized in ("RESTRICT", "NO ACTION"):
        return normalized, None
    return None, normalized


class Db2Renderer(DialectRenderer):
    name = "db2"

    def render_schema(self, schema: Schema) -> RenderResult:
        statements: list[str] = []
        findings: list[RenderFinding] = []

        for table in schema.tables:
            lines: list[str] = []
            for c in table.columns:
                lines.append(_render_column(c))
                if c.type == CanonicalType.TIMESTAMP_TZ:
                    # Ver comentario em _CANONICAL_TO_DB2: Db2 LUW nao tem TIMESTAMP WITH TIME ZONE
                    # (so Db2 for z/OS tem) — o TIMESTAMP comum gerado perde o offset, placeholder com
                    # perda, nunca uma solucao real.
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_TYPE,
                            table.name,
                            f"Coluna '{c.name}': Db2 LUW não tem tipo TIMESTAMP WITH TIME ZONE — "
                            "renderizado como TIMESTAMP comum (perde o offset de fuso horário, não é "
                            "uma solução real); requer revisão manual.",
                        )
                    )
            for fk in table.foreign_keys:
                cols = ",".join(_q(c) for c in fk.columns)
                ref_cols = ",".join(_q(c) for c in fk.ref_columns)
                clause = f"FOREIGN KEY({cols}) REFERENCES {_q(fk.ref_table)}({ref_cols})"
                if fk.on_delete:
                    # Db2 aceita as 4 acoes em ON DELETE (CASCADE/SET NULL/RESTRICT/NO ACTION) —
                    # passagem direta, sem traducao nenhuma necessaria.
                    clause += f" ON DELETE {fk.on_delete}"
                rendered_on_update, unsupported_reason = _render_fk_on_update(fk.on_update)
                if rendered_on_update:
                    clause += f" ON UPDATE {rendered_on_update}"
                elif unsupported_reason:
                    # Limitacao real e definitiva do Db2: ON UPDATE so aceita RESTRICT/NO ACTION —
                    # nunca fabricar "ON UPDATE CASCADE"/"ON UPDATE SET NULL", que e erro de sintaxe.
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"FK '{fk.name or cols}': Db2 não suporta ON UPDATE {unsupported_reason} — "
                            "só RESTRICT/NO ACTION são válidos nessa cláusula (CASCADE/SET NULL só "
                            "valem em ON DELETE); ação omitida da FK renderizada, requer revisão manual.",
                        )
                    )
                lines.append(clause)
            for uq in table.unique_constraints:
                lines.append(f"UNIQUE({','.join(_q(c) for c in uq.columns)})")
            for chk in table.check_constraints:
                lines.append(f"CHECK({chk.expression})")
            # Sem "IF NOT EXISTS": Db2 LUW tradicional nao tem essa clausula em CREATE TABLE (ver
            # docstring do modulo) — gera DDL "puro".
            statements.append(f"CREATE TABLE {_q(table.name)} (\n  " + ",\n  ".join(lines) + "\n)")
            for idx in table.indexes:
                kind = "UNIQUE INDEX" if idx.unique else "INDEX"
                idx_cols = ",".join(_q(c) for c in idx.columns)
                statements.append(f"CREATE {kind} {_q(idx.name)} ON {_q(table.name)}({idx_cols})")

        for view in schema.views:
            # CREATE OR REPLACE VIEW e suportado nativamente pelo Db2 LUW — mesma forma idempotente
            # emitida por dialects/oracle.py.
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


register_parser("db2", Db2Parser())
register_renderer("db2", Db2Renderer())
