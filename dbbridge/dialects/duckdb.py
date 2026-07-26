"""Dialeto DuckDB: parser (DDL DuckDB -> IR) e renderer (IR -> DDL DuckDB).

Mesmo escopo conservador dos outros dialetos (SQLite/Postgres/MySQL/SQL Server/Oracle): cobre um
subconjunto realista de DDL que aplicações reais geram (CREATE TABLE/INDEX/VIEW com PRIMARY
KEY/FOREIGN KEY/UNIQUE/CHECK inline), não a gramática completa. `dbbridge/dialects/postgres.py` é o
template estrutural direto — o SQL do DuckDB é deliberadamente muito compatível com Postgres (mesmo
quoting de identificador com aspas duplas, nomes de tipo muito parecidos, gramática de CREATE
TABLE/VIEW quase idêntica, e o DuckDB até aceita nativamente a sintaxe `CREATE TYPE ... AS ENUM` do
Postgres) — então `_parse_column`/`_parse_table_body` reaproveitam a mesma estrutura, com as
divergências REAIS documentadas abaixo (todas verificadas contra a documentação oficial atual do
DuckDB em duckdb.org/docs/current, não só memória de treinamento — o DuckDB evolui rápido e o
comportamento de versões antigas não pode ser assumido como ainda válido).

## Constraint enforcement — CORREÇÃO importante de uma caracterização antiga e ultrapassada

Existe uma crença comum (verdadeira em versões antigas do DuckDB) de que `FOREIGN KEY` é só
"parseado mas nunca aplicado" pelo engine. Isso NÃO é mais verdade na documentação atual verificada
(duckdb.org/docs/current/sql/constraints, citação exata): "Foreign keys define a column, or set of
columns, that refer to a primary key or unique constraint from another table. The constraint
enforces that the key exists in the other table." — ou seja, o DuckDB atual REALMENTE verifica
integridade referencial na inserção, com um índice ART criado automaticamente pra cada FK (mesmo
mecanismo usado por PRIMARY KEY/UNIQUE). Isso é corroborado por uma discussão real no GitHub
(duckdb/duckdb#6127, "Option not to enforce foreign keys?") onde usuários pedem uma forma de
DESABILITAR a aplicação de FK — pedido que só faz sentido se a aplicação já é o comportamento padrão
atual. Então, ao contrário da premissa inicial deste módulo: PRIMARY KEY, UNIQUE E FOREIGN KEY são
TODOS aplicados pelo DuckDB atual (não só PK/UNIQUE) — o que coloca o DuckDB mais alinhado com RDBMS
tradicionais nesse aspecto do que Snowflake/Redshift/BigQuery (que não aplicam NENHUM dos três).

A limitação REAL e ainda válida de FK no DuckDB não é "não aplica", é puramente de GRAMÁTICA: não
existe NENHUMA cláusula `ON DELETE`/`ON UPDATE` na sintaxe de `FOREIGN KEY` do DuckDB — nem CASCADE,
nem SET NULL, nem RESTRICT, nem NO ACTION (mais forte que a limitação equivalente do Oracle, que pelo
menos tem `ON DELETE CASCADE`/`SET NULL`, só falta o `ON UPDATE` — ver dialects/oracle.py). A forma
válida é sempre `FOREIGN KEY(...) REFERENCES tabela(...)` pura. Há também restrições documentadas
sobre FK auto-referenciada (inserção em tabela com FK que aponta pra ela mesma) — essa é uma
limitação de runtime/dado, não de sintaxe de DDL, então fica fora do escopo deste parser/renderer
(o mesmo princípio que já vale pro resto do projeto: DBBridge traduz TEXTO de DDL, não valida regras
de negócio do dado).

## Auto-incremento: sem palavra-chave nenhuma — SEQUENCE + DEFAULT nextval() é o ÚNICO mecanismo

Verificado: o DuckDB não tem `SERIAL`/`AUTO_INCREMENT` (MySQL/Postgres legado) nem
`GENERATED ... AS IDENTITY` (Postgres moderno/Oracle 12c+/SQL padrão) — `GENERATED ALWAYS AS (expr)`
existe, mas é pra COLUNA CALCULADA (generated/virtual column), um conceito totalmente diferente de
auto-incremento. O único mecanismo real e documentado é `CREATE SEQUENCE seq_name [START [WITH] n]
[INCREMENT [BY] n]` + `DEFAULT nextval('seq_name')` na coluna. Isso é genuinamente diferente de TODO
outro dialeto já implementado neste projeto (todos têm alguma forma de clausula única). Como a IR só
guarda um booleano `Column.auto_increment` (sem campo pro nome da sequence), o renderer sintetiza um
nome determinístico `{tabela}_{coluna}_seq` e emite o `CREATE SEQUENCE` correspondente ANTES do
`CREATE TABLE` que o usa (ordem exigida pelo DuckDB, a sequence tem que existir primeiro).

## Outras divergências reais verificadas

- `VARCHAR(n)`/`CHAR(n)`: o tamanho é PURAMENTE COSMÉTICO, sem nenhum efeito no engine (citação
  exata da documentação: "the maximum length n has no effect and is only provided for
  compatibility"). Isso na verdade DIFERE do Postgres de verdade (que aplica o limite de VARCHAR(n)
  na inserção) apesar da sintaxe idêntica — `length` é preservado na IR só pra fidelidade de
  round-trip textual, nunca é uma garantia de que o dado real respeita esse limite.
- `UUID`: tipo NATIVO de 128 bits (guardado internamente como HUGEINT) — mapeamento direto e sem
  perda pra `CanonicalType.UUID`, ao contrário de Oracle/SQL Server (sem UUID nativo, precisam
  emular com VARCHAR2(36)/UNIQUEIDENTIFIER-like).
- `HUGEINT`/`UHUGEINT` (inteiros de 128 bits, com e sem sinal): SEM equivalente canônico — a IR não
  vai além de `BIGINT` (64 bits). Colapsar em BIGINT seria uma perda de precisão SILENCIOSA pra
  qualquer valor fora do intervalo de 64 bits (diferente de TINYINT->SMALLINT, que é um alargamento
  seguro) — decisão deliberada: nunca colapsar, sempre `UNSUPPORTED_TYPE` (cai em TEXT).
- Família de inteiros SEM SINAL (`UTINYINT`/`USMALLINT`/`UINTEGER`/`UBIGINT`/`UHUGEINT` e todos os
  aliases `UINT8`/`16`/`32`/`64`/`128`): também sem equivalente canônico — a IR só modela buckets
  COM sinal. Nunca mapeados pro bucket homônimo (nem `UTINYINT`, cujo intervalo tecnicamente caberia
  em `SMALLINT`) — mapear a metade superior do intervalo de `UINTEGER`/`UBIGINT`/`UHUGEINT` pro
  bucket com sinal reinterpretaria esses valores como NEGATIVOS, então a escolha conservadora é
  tratar a família inteira (mesmo os que tecnicamente caberiam) como `UNSUPPORTED_TYPE`, por
  consistência em vez de esperteza caso a caso.
- `LIST`/`ARRAY` (atalho `TIPO[]`/`TIPO[n]`), `STRUCT(...)`, `MAP(...)`, `UNION(...)`: tipos
  aninhados/compostos nativos do DuckDB, sem equivalente nenhum na IR (que não modela estrutura
  aninhada) — sempre `UNSUPPORTED_TYPE`, nunca uma tentativa de achatar a estrutura interna.
- `JSON`: implementado via extensão "json" empacotada/core (in-tree), autocarregada de forma
  transparente no primeiro uso nas distribuições padrão do DuckDB — não é algo que o usuário típico
  precisa `INSTALL`/`LOAD` manualmente (diferente de extensões de terceiros). Tratado como tipo de
  primeira classe pra fins de parsing de DDL.
- `ENUM` via `CREATE TYPE nome AS ENUM (...)`: sintaxe praticamente idêntica à do Postgres. Diferente
  de dialects/postgres.py, dialects/oracle.py e dialects/sqlserver.py neste projeto (que não modelam
  `CREATE TYPE` e caem no fallback TEXT+CHECK pra enum), o DuckDB tem suporte NATIVO real e barato de
  modelar aqui — então o renderer EMITE `CREATE TYPE` de verdade (uma divergência positiva real em
  relação ao resto do projeto). Cada coluna ganha seu próprio tipo sintetizado
  `{tabela}_{coluna}_enum` — nunca deduplicado entre colunas com os mesmos valores (isso seria
  assumir que duas enumerações textualmente iguais são semanticamente o MESMO tipo, o que o projeto
  nunca faz). `CREATE TYPE ... AS ENUM (SELECT ...)` (valores dinâmicos de uma query) não pode ser
  resolvido estaticamente — vira finding, nunca um chute.
- `CREATE TABLE IF NOT EXISTS` e `CREATE OR REPLACE TABLE`: ambos suportados (verificado). `CREATE
  INDEX IF NOT EXISTS`: suportado (verificado) — mas `CREATE INDEX` NÃO suporta `OR REPLACE`
  (verificado, nunca emitido). `CREATE VIEW` suporta `OR REPLACE` (verificado) mas não
  `IF NOT EXISTS` (não encontrado na documentação) — o renderer sempre emite a forma `OR REPLACE`
  (mesma convenção de dialects/oracle.py).
- Sem `TRIGGER` NENHUM na gramática (verificado: `CREATE TRIGGER` é erro de sintaxe no DuckDB — bancos
  colunares em geral não suportam trigger) — limitação mais forte que "corpo procedural incompatível"
  (usada pros outros dialetos, que pelo menos TÊM a instrução): qualquer `schema.triggers` sempre vira
  finding aqui, nunca renderizado em forma nenhuma. `CREATE MACRO` é o análogo mais próximo de rotina
  armazenada do DuckDB — reconhecido como procedural, nunca traduzido (mesmo tratamento dado a
  trigger/function/procedure nos outros dialetos).
"""

from __future__ import annotations

import re

from ..core.ir import (
    CheckConstraint,
    Column,
    Enum,
    ForeignKey,
    Index,
    Schema,
    Sequence,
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

_DUCKDB_TYPE_MAP: dict[str, CanonicalType] = {
    # Inteiros de largura fixa COM sinal. TINYINT/INT1 não tem bucket canônico próprio — alarga com
    # segurança pra SMALLINT (mesma convenção documentada em dialects/sqlserver.py pro caso análogo
    # de TINYINT: perda de round-trip é só "vira um bucket mais largo", nunca corrompe dado real).
    "TINYINT": CanonicalType.SMALLINT,
    "INT1": CanonicalType.SMALLINT,
    "SMALLINT": CanonicalType.SMALLINT,
    "INT2": CanonicalType.SMALLINT,
    "INT16": CanonicalType.SMALLINT,
    "SHORT": CanonicalType.SMALLINT,
    "INTEGER": CanonicalType.INTEGER,
    "INT": CanonicalType.INTEGER,
    "INT4": CanonicalType.INTEGER,
    "INT32": CanonicalType.INTEGER,
    "SIGNED": CanonicalType.INTEGER,
    "BIGINT": CanonicalType.BIGINT,
    "INT8": CanonicalType.BIGINT,
    "INT64": CanonicalType.BIGINT,
    "LONG": CanonicalType.BIGINT,
    # HUGEINT/UHUGEINT (128 bits) e toda a família de inteiros SEM SINAL são tratados à parte em
    # `_parse_column` (ver `_HUGEINT_TYPES`/`_UNSIGNED_INT_TYPES` e docstring do módulo) — de
    # propósito NENHUM dos dois entra neste mapa: nunca colapsados num bucket com sinal, sempre
    # UNSUPPORTED_TYPE.
    "REAL": CanonicalType.FLOAT,
    "FLOAT4": CanonicalType.FLOAT,
    "FLOAT": CanonicalType.FLOAT,
    "DOUBLE": CanonicalType.FLOAT,
    "FLOAT8": CanonicalType.FLOAT,
    "DECIMAL": CanonicalType.NUMERIC,
    "NUMERIC": CanonicalType.NUMERIC,
    "BOOLEAN": CanonicalType.BOOLEAN,
    "BOOL": CanonicalType.BOOLEAN,
    "LOGICAL": CanonicalType.BOOLEAN,
    "VARCHAR": CanonicalType.VARCHAR,
    "CHAR": CanonicalType.VARCHAR,
    "BPCHAR": CanonicalType.VARCHAR,
    # TEXT/STRING são sinônimos EXATOS de VARCHAR no DuckDB (mesmo tipo interno, zero diferença) —
    # mas mapeados pro bucket TEXT (não VARCHAR) da IR de propósito, pra dar round-trip perfeito: se
    # virasse VARCHAR sem length, um "VARCHAR" puro (também sem length) reapareceria idêntico no
    # reparse, apagando a diferença entre "a DDL original dizia TEXT" e "dizia VARCHAR sem tamanho".
    # Mesma técnica já usada em dialects/sqlserver.py pra NVARCHAR(MAX) -> TEXT.
    "TEXT": CanonicalType.TEXT,
    "STRING": CanonicalType.TEXT,
    "DATE": CanonicalType.DATE,
    "TIME": CanonicalType.TIME,
    "TIMESTAMP": CanonicalType.DATETIME,
    "TIMESTAMPTZ": CanonicalType.TIMESTAMP_TZ,
    "TIMESTAMP WITH TIME ZONE": CanonicalType.TIMESTAMP_TZ,  # multi-palavra, tratado à parte abaixo
    # Implementado via extensão "json" empacotada/core, autocarregada no primeiro uso nas
    # distribuições padrão (ver docstring do módulo) — tratado como tipo de primeira classe aqui.
    "JSON": CanonicalType.JSON,
    # Nativo de 128 bits (guardado internamente como HUGEINT) — mapeamento direto e sem perda,
    # diferente de Oracle/SQL Server (sem UUID nativo, precisam emular).
    "UUID": CanonicalType.UUID,
    "BLOB": CanonicalType.BINARY,
    "BYTEA": CanonicalType.BINARY,
    "BINARY": CanonicalType.BINARY,
    "VARBINARY": CanonicalType.BINARY,
}

# Inteiros de 128 bits — sem equivalente canônico (ver docstring do módulo: nunca colapsados em
# BIGINT, que só cobre 64 bits).
_HUGEINT_TYPES = {"HUGEINT", "INT128"}
# Família de inteiros SEM SINAL — sem equivalente canônico nenhum (a IR só modela buckets com sinal).
_UNSIGNED_INT_TYPES = {
    "UTINYINT",
    "UINT8",
    "USMALLINT",
    "UINT16",
    "UINTEGER",
    "UINT32",
    "UBIGINT",
    "UINT64",
    "UHUGEINT",
    "UINT128",
}

_CREATE_TABLE_RE = re.compile(
    r'^\s*CREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+(IF\s+NOT\s+EXISTS\s+)?"?(\w+)"?\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_INDEX_RE = re.compile(
    r'^\s*CREATE\s+(UNIQUE\s+)?INDEX\s+(IF\s+NOT\s+EXISTS\s+)?"?(\w+)"?\s+'
    r'ON\s+"?(\w+)"?\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    r'^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+"?(\w+)"?\s+AS\s+(.*)$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_ENUM_TYPE_RE = re.compile(
    r'^\s*CREATE\s+TYPE\s+"?(\w+)"?\s+AS\s+ENUM\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_SEQUENCE_HEADER_RE = re.compile(
    r'^\s*CREATE\s+SEQUENCE\s+(?:IF\s+NOT\s+EXISTS\s+)?"?(\w+)"?\b',
    re.IGNORECASE,
)
_SEQ_START_RE = re.compile(r"\bSTART\s+(?:WITH\s+)?(-?\d+)", re.IGNORECASE)
_SEQ_INCREMENT_RE = re.compile(r"\bINCREMENT\s+(?:BY\s+)?(-?\d+)", re.IGNORECASE)
_TYPE_WITH_ARGS_RE = re.compile(r"^([\w\s]+?)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$")
# Único mecanismo real de auto-incremento do DuckDB (ver docstring do módulo): não há palavra-chave
# nenhuma (SERIAL/AUTO_INCREMENT/IDENTITY não existem) — só `DEFAULT nextval('seq_name')`.
_NEXTVAL_DEFAULT_RE = re.compile(r"DEFAULT\s+nextval\(\s*'([^']+)'\s*\)", re.IGNORECASE)
# Tipos aninhados/compostos nativos (STRUCT(...)/MAP(...)/UNION(...)/LIST(...)) — sem equivalente
# canônico nenhum (ver docstring do módulo).
_NESTED_TYPE_RE = re.compile(r"^(STRUCT|MAP|UNION|LIST)\s*\(", re.IGNORECASE)
# Atalho de array/list: `TIPO[]`/`TIPO[n]` (repetível pra arrays aninhados: `TIPO[][]`).
_ARRAY_SHORTHAND_RE = re.compile(r"^\w+(?:\s*\[\s*\d*\s*\])+")


def _skip_balanced_parens(text: str) -> int:
    """Devolve o índice logo após o parêntese de fechamento que casa com o primeiro `(` de `text`
    (ou `len(text)` se não achar) — usado só pra tipos aninhados (STRUCT(...)/MAP(...)/etc), que
    podem conter parênteses e vírgulas internas que não marcam o fim do tipo. Não reaproveita
    `core/sql_lex.py` porque aquele módulo resolve um problema diferente (separar por vírgula/`;`
    respeitando profundidade — não achar o fim de UM parêntese específico dentro de texto maior)."""
    depth = 0
    for i, ch in enumerate(text):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return i + 1
    return len(text)


def _parse_enum_values(raw: str) -> list[str]:
    values = []
    for item in split_top_level_commas(raw):
        item = item.strip()
        if len(item) >= 2 and item[0] == item[-1] == "'":
            values.append(item[1:-1].replace("''", "'"))
        else:
            values.append(item.strip('"'))
    return values


def _parse_column(item: str, enum_types: dict[str, list[str]]) -> tuple[Column | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    stripped_item = item.strip()
    tokens = stripped_item.split(None, 2)
    if len(tokens) < 2:
        return None, [ParseFinding(Ambiguity.UNRECOGNIZED_DDL, item, "Definição de coluna incompleta.")]
    name = tokens[0].strip('"')
    raw_after_name = stripped_item[len(tokens[0]) :].strip()

    enum_values: list[str] = []
    length = precision = scale = None

    nested_match = _NESTED_TYPE_RE.match(raw_after_name)
    array_match = _ARRAY_SHORTHAND_RE.match(raw_after_name)

    if nested_match:
        # STRUCT(a INTEGER, b VARCHAR)/MAP(VARCHAR, INTEGER)/UNION(...)/LIST(...) — tipo composto
        # nativo do DuckDB sem equivalente canônico nenhum (a IR não modela estrutura aninhada). O
        # parêntese de abertura é o último char casado pelo regex (`end()` aponta logo depois dele).
        paren_start = nested_match.end() - 1
        end = paren_start + _skip_balanced_parens(raw_after_name[paren_start:])
        type_text = raw_after_name[:end]
        rest = raw_after_name[end:].strip()
        canonical = CanonicalType.TEXT
        findings.append(
            ParseFinding(
                Ambiguity.UNSUPPORTED_TYPE,
                type_text,
                f"Tipo aninhado/composto '{nested_match.group(1).upper()}' do DuckDB não tem equivalente "
                "canônico (a IR não modela LIST/STRUCT/MAP/UNION) — assumido TEXT.",
            )
        )
    elif array_match:
        # Atalho `TIPO[]`/`TIPO[n]` — equivalente a LIST/ARRAY, mesma falta de equivalente canônico.
        type_text = array_match.group(0)
        rest = raw_after_name[len(type_text) :].strip()
        canonical = CanonicalType.TEXT
        findings.append(
            ParseFinding(
                Ambiguity.UNSUPPORTED_TYPE,
                type_text,
                f"Tipo array '{type_text}' do DuckDB (atalho TIPO[]/TIPO[n], equivalente a LIST/ARRAY) "
                "não tem equivalente canônico — assumido TEXT.",
            )
        )
    else:
        type_str = tokens[1]
        rest = tokens[2] if len(tokens) > 2 else ""

        # "TIMESTAMP WITH TIME ZONE" é o único tipo multi-palavra do DuckDB relevante aqui (mesma
        # técnica de dialects/postgres.py: tenta casar contra o mapa antes de assumir que a 2ª
        # palavra em diante já é constraint).
        combined_upper = f"{type_str} {rest}".upper()
        multi_word_type = next((t for t in _DUCKDB_TYPE_MAP if " " in t and combined_upper.startswith(t)), None)
        if multi_word_type:
            type_str = multi_word_type
            original_combined = f"{tokens[1]} {tokens[2] if len(tokens) > 2 else ''}"
            rest = original_combined[len(multi_word_type) :].strip()

        base_match = _TYPE_WITH_ARGS_RE.match(type_str.strip())
        if not base_match:
            canonical = CanonicalType.TEXT
            findings.append(
                ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{type_str}' não reconhecido — assumido TEXT.")
            )
        else:
            base = base_match.group(1).strip().upper()
            canonical_or_none = _DUCKDB_TYPE_MAP.get(base)
            if canonical_or_none is None:
                enum_vals = enum_types.get(base)
                if enum_vals is not None:
                    # Referência a um tipo enum declarado antes via CREATE TYPE ... AS ENUM neste
                    # mesmo script (ordem de declaração importa, igual SQL de verdade exigiria).
                    canonical = CanonicalType.ENUM
                    enum_values = enum_vals
                elif base in _HUGEINT_TYPES:
                    canonical = CanonicalType.TEXT
                    findings.append(
                        ParseFinding(
                            Ambiguity.UNSUPPORTED_TYPE,
                            type_str,
                            f"'{base}' é um inteiro de 128 bits — BIGINT (a IR não vai além de 64 bits) "
                            "perderia precisão silenciosamente pra qualquer valor fora do intervalo de 64 "
                            "bits; assumido TEXT em vez de arriscar truncamento silencioso.",
                        )
                    )
                elif base in _UNSIGNED_INT_TYPES:
                    canonical = CanonicalType.TEXT
                    findings.append(
                        ParseFinding(
                            Ambiguity.UNSUPPORTED_TYPE,
                            type_str,
                            f"'{base}' é um inteiro SEM SINAL do DuckDB — a IR só modela buckets com sinal; "
                            "mapear pro bucket homônimo reinterpretaria valores da metade superior do "
                            "intervalo como negativos — assumido TEXT em vez de adivinhar.",
                        )
                    )
                else:
                    canonical = CanonicalType.TEXT
                    findings.append(
                        ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' não mapeado — assumido TEXT.")
                    )
            else:
                canonical = canonical_or_none
            length = int(base_match.group(2)) if (canonical == CanonicalType.VARCHAR and base_match.group(2)) else None
            precision = (
                int(base_match.group(2)) if (canonical == CanonicalType.NUMERIC and base_match.group(2)) else None
            )
            # Nota: `DECIMAL`/`NUMERIC` sem parênteses recebe (18,3) por padrão NO ENGINE do DuckDB
            # (diferente do Postgres, onde NUMERIC bare é precisão/escala arbitrária de verdade) — mas
            # como esse (18,3) não está no TEXTO da DDL, não é gravado aqui (mesma convenção de
            # dialects/postgres.py/oracle.py: precision/scale só refletem o que a DDL disse
            # explicitamente, nunca um default implícito do engine).
            scale = int(base_match.group(3)) if (canonical == CanonicalType.NUMERIC and base_match.group(3)) else None

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    unique = (
        bool(re.search(r"\bUNIQUE\b", upper_rest))
        and "PRIMARY KEY" not in upper_rest[: upper_rest.find("UNIQUE") if "UNIQUE" in upper_rest else 0]
    )

    nextval_m = _NEXTVAL_DEFAULT_RE.search(rest)
    if nextval_m:
        auto_increment = True
        default = None
    else:
        auto_increment = False
        default_m = re.search(r"DEFAULT\s+('(?:[^']|'')*'|\S+)", rest, re.IGNORECASE)
        default = default_m.group(1) if default_m else None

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
        enum_values=enum_values,
    )
    return col, findings


def _parse_table_body(
    body: str, enum_types: dict[str, list[str]]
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
            # DuckDB não tem NENHUMA cláusula ON DELETE/ON UPDATE na gramática de FOREIGN KEY (ver
            # docstring do módulo) — só a forma nua é reconhecida, ancorada com `$` no final (mesma
            # técnica de dialects/sqlserver.py pro caso análogo de RESTRICT): qualquer "ON DELETE
            # ..."/"ON UPDATE ..." sobrando faz o match INTEIRO falhar, caindo no `else`
            # (UNRECOGNIZED_DDL) em vez de silenciosamente descartar a cláusula — essa sintaxe nem
            # seria uma DDL DuckDB válida de verdade.
            m = re.match(
                r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+"?(\w+)"?\s*\(([^)]*)\)\s*$',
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
                        on_delete=None,
                        on_update=None,
                    )
                )
            else:
                findings.append(
                    ParseFinding(
                        Ambiguity.UNRECOGNIZED_DDL,
                        stripped,
                        "FOREIGN KEY não reconhecida (DuckDB não suporta cláusula ON DELETE/ON UPDATE em FK).",
                    )
                )
        elif starts_with_ddl_keyword(upper, "UNIQUE"):
            cols_txt = strip_outer_parens(stripped[len("UNIQUE") :].strip())
            col_names = [c.strip(' "') for c in cols_txt.split(",")]
            uniques.append(UniqueConstraint(name=None, columns=col_names))
        elif starts_with_ddl_keyword(upper, "CHECK"):
            expr = strip_outer_parens(stripped[len("CHECK") :].strip())
            checks.append(CheckConstraint(name=None, expression=expr))
        else:
            col, col_findings = _parse_column(stripped, enum_types)
            findings.extend(col_findings)
            if col:
                columns.append(col)

    return columns, fks, uniques, checks, findings


class DuckDBParser(DialectParser):
    name = "duckdb"

    def parse(self, sql: str) -> ParseResult:
        schema = Schema()
        findings: list[ParseFinding] = []
        # Nome do tipo (uppercased) -> valores — alimentado por CREATE TYPE ... AS ENUM à medida que
        # aparecem, na ordem do script (mesma exigência de ordem de declaração que SQL de verdade
        # teria: o tipo tem que existir antes da CREATE TABLE que o usa).
        enum_types: dict[str, list[str]] = {}

        for stmt in split_statements(sql):
            m = _CREATE_ENUM_TYPE_RE.match(stmt)
            if m:
                type_name = m.group(1)
                values_body = m.group(2).strip()
                if re.match(r"^\s*SELECT\b", values_body, re.IGNORECASE):
                    # CREATE TYPE ... AS ENUM (SELECT ...) — valores dinâmicos de uma query, que
                    # exigiriam EXECUTAR a query pra conhecer; não pode ser resolvido estaticamente
                    # num parser de texto, então vira finding e o tipo não é registrado (uma
                    # referência posterior a ele vai cair honestamente em "tipo não mapeado", nunca
                    # fingir que foi resolvido).
                    findings.append(
                        ParseFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            stmt,
                            f"CREATE TYPE {type_name} AS ENUM (SELECT ...) — valores vindos de uma query "
                            "não podem ser resolvidos estaticamente; tipo não registrado.",
                        )
                    )
                    continue
                values = _parse_enum_values(values_body)
                schema.enums.append(Enum(name=type_name, values=values))
                enum_types[type_name.upper()] = values
                continue

            m = _CREATE_TABLE_RE.match(stmt)
            if m:
                table_name = m.group(2)
                columns, fks, uniques, checks, body_findings = _parse_table_body(m.group(3), enum_types)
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
                col, col_findings = _parse_column(col_def, enum_types)
                findings.extend(col_findings)
                if col:
                    table.columns.append(col)
                continue

            m = _CREATE_INDEX_RE.match(stmt)
            if m:
                is_unique, _, idx_name, table_name, cols_txt = m.groups()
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

            m = _CREATE_SEQUENCE_HEADER_RE.match(stmt)
            if m:
                seq_name = m.group(1)
                start_m = _SEQ_START_RE.search(stmt)
                inc_m = _SEQ_INCREMENT_RE.search(stmt)
                schema.sequences.append(
                    Sequence(
                        name=seq_name,
                        start=int(start_m.group(1)) if start_m else None,
                        increment=int(inc_m.group(1)) if inc_m else None,
                    )
                )
                continue

            if re.match(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:TABLE\s+)?MACRO\b", stmt, re.IGNORECASE):
                # CREATE MACRO é o análogo mais próximo de rotina/função do DuckDB (ver docstring do
                # módulo) — reconhecido, nunca traduzido, mesmo tratamento dado a trigger/function nos
                # outros dialetos.
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        "CREATE MACRO é procedural/específico do DuckDB — não convertido automaticamente.",
                    )
                )
                continue

            findings.append(
                ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement não reconhecido pelo parser DuckDB.")
            )

        return ParseResult(schema=schema, findings=findings)


_CANONICAL_TO_DUCKDB = {
    CanonicalType.INTEGER: "INTEGER",
    CanonicalType.SMALLINT: "SMALLINT",
    CanonicalType.BIGINT: "BIGINT",
    CanonicalType.FLOAT: "DOUBLE",
    CanonicalType.NUMERIC: "DECIMAL",
    CanonicalType.BOOLEAN: "BOOLEAN",
    CanonicalType.TEXT: "TEXT",
    CanonicalType.VARCHAR: "VARCHAR",
    CanonicalType.DATE: "DATE",
    CanonicalType.TIME: "TIME",
    CanonicalType.DATETIME: "TIMESTAMP",
    CanonicalType.TIMESTAMP_TZ: "TIMESTAMPTZ",
    CanonicalType.JSON: "JSON",
    CanonicalType.UUID: "UUID",
    CanonicalType.BINARY: "BLOB",
    # CanonicalType.ENUM é tratado à parte em `_render_column` (referencia o CREATE TYPE sintetizado
    # emitido em `DuckDBRenderer.render_schema` — ver docstring do módulo) — nunca cai neste fallback.
}


def _q(name: str) -> str:
    """Quota `name` com aspa dupla SE colidir com palavra reservada — sem isso, DuckDB recusa a
    coluna/tabela com erro de sintaxe real (mesmo bug real achado migrando o schema de produção da
    SiteFactory, ver dialects/mysql.py)."""
    return quote_identifier_if_reserved(name, '"')


def _render_column(col: Column, table_name: str) -> str:
    if col.type == CanonicalType.ENUM:
        # Suporte NATIVO real a enum (CREATE TYPE ... AS ENUM) — diferente de dialects/postgres.py,
        # dialects/oracle.py e dialects/sqlserver.py neste projeto, que não modelam CREATE TYPE e
        # caem no fallback TEXT+CHECK (ver docstring do módulo). O CREATE TYPE correspondente é
        # emitido em `DuckDBRenderer.render_schema`, antes do CREATE TABLE que o referencia.
        type_sql = f"{table_name}_{col.name}_enum"
    elif col.type == CanonicalType.VARCHAR and col.length:
        type_sql = f"VARCHAR({col.length})"
    elif col.type == CanonicalType.NUMERIC and col.precision:
        type_sql = f"DECIMAL({col.precision}{',' + str(col.scale) if col.scale else ''})"
    else:
        type_sql = _CANONICAL_TO_DUCKDB.get(col.type, "VARCHAR")

    parts = [_q(col.name), type_sql]
    if col.primary_key:
        parts.append("PRIMARY KEY")
    if not col.nullable and not col.primary_key:
        parts.append("NOT NULL")
    if col.unique and not col.primary_key:
        parts.append("UNIQUE")
    if col.auto_increment:
        # Único mecanismo real de auto-incremento no DuckDB (ver docstring do módulo) — sem
        # SERIAL/AUTO_INCREMENT/IDENTITY nenhum, só DEFAULT nextval(...). O nome da sequence é
        # sintetizado (a IR só guarda um booleano, sem campo de nome de sequence) e o CREATE SEQUENCE
        # correspondente é emitido antes do CREATE TABLE (ver DuckDBRenderer.render_schema).
        parts.append(f"DEFAULT nextval('{table_name}_{col.name}_seq')")
    elif col.default is not None:
        parts.append(f"DEFAULT {col.default}")
    return " ".join(parts)


class DuckDBRenderer(DialectRenderer):
    name = "duckdb"

    def render_schema(self, schema: Schema) -> RenderResult:
        statements: list[str] = []
        findings: list[RenderFinding] = []

        # Sequences declaradas explicitamente no schema (não necessariamente ligadas a uma coluna
        # auto-incremento) — renderizadas na ordem em que aparecem, símetro ao parser (que registra
        # qualquer CREATE SEQUENCE de nível superior em schema.sequences).
        for seq in schema.sequences:
            clause = f"CREATE SEQUENCE {seq.name}"
            if seq.start is not None:
                clause += f" START WITH {seq.start}"
            if seq.increment is not None:
                clause += f" INCREMENT BY {seq.increment}"
            statements.append(clause)

        for table in schema.tables:
            pre_statements: list[str] = []
            lines: list[str] = []
            for c in table.columns:
                if c.type == CanonicalType.ENUM and c.enum_values:
                    values = ",".join(f"'{v}'" for v in c.enum_values)
                    pre_statements.append(f"CREATE TYPE {table.name}_{c.name}_enum AS ENUM ({values})")
                if c.auto_increment:
                    pre_statements.append(f"CREATE SEQUENCE {table.name}_{c.name}_seq")
                lines.append(_render_column(c, table.name))
            for fk in table.foreign_keys:
                cols = ",".join(_q(c) for c in fk.columns)
                ref_cols = ",".join(_q(c) for c in fk.ref_columns)
                lines.append(f"FOREIGN KEY({cols}) REFERENCES {_q(fk.ref_table)}({ref_cols})")
                if fk.on_delete:
                    # Limitação real e definitiva do DuckDB: a gramática de FK não tem NENHUMA
                    # cláusula ON DELETE (nem CASCADE, nem SET NULL, nem RESTRICT/NO ACTION) — nunca
                    # fabricar uma cláusula que não existe: só avisar e omitir (ver docstring do
                    # módulo).
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"FK '{fk.name or cols}': DuckDB não tem NENHUMA cláusula ON DELETE na gramática "
                            f"de FOREIGN KEY — ação '{fk.on_delete}' omitida da FK renderizada, requer "
                            "revisão manual.",
                        )
                    )
                if fk.on_update:
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"FK '{fk.name or cols}': DuckDB não tem NENHUMA cláusula ON UPDATE na gramática "
                            f"de FOREIGN KEY — ação '{fk.on_update}' omitida da FK renderizada, requer "
                            "revisão manual.",
                        )
                    )
            for uq in table.unique_constraints:
                lines.append(f"UNIQUE({','.join(_q(c) for c in uq.columns)})")
            for chk in table.check_constraints:
                lines.append(f"CHECK({chk.expression})")

            statements.extend(pre_statements)
            statements.append(f"CREATE TABLE IF NOT EXISTS {_q(table.name)} (\n  " + ",\n  ".join(lines) + "\n)")
            for idx in table.indexes:
                kind = "UNIQUE INDEX" if idx.unique else "INDEX"
                idx_cols = ",".join(_q(c) for c in idx.columns)
                statements.append(f"CREATE {kind} IF NOT EXISTS {_q(idx.name)} ON {_q(table.name)}({idx_cols})")

        for view in schema.views:
            # CREATE VIEW suporta OR REPLACE mas não IF NOT EXISTS (verificado — ver docstring do
            # módulo); sempre emite a forma OR REPLACE, mesma convenção de dialects/oracle.py.
            statements.append(f"CREATE OR REPLACE VIEW {_q(view.name)} AS {view.query}")

        for trigger in schema.triggers:
            # DuckDB não tem TRIGGER na gramática (CREATE TRIGGER nem existe como statement —
            # verificado, ver docstring do módulo) — limitação mais forte que "corpo procedural
            # incompatível" usada nos outros dialetos (que pelo menos TÊM a instrução).
            findings.append(
                RenderFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    trigger.name,
                    "DuckDB não tem TRIGGER na gramática (CREATE TRIGGER nem existe como statement) — "
                    "trigger não renderizado em nenhuma forma.",
                )
            )

        return RenderResult(sql=";\n\n".join(statements) + (";" if statements else ""), findings=findings)


register_parser("duckdb", DuckDBParser())
register_renderer("duckdb", DuckDBRenderer())


def translate_error(exc: Exception):
    """`duckdb-python` agrupa toda violação de constraint (PK/UNIQUE/NOT NULL/FK/CHECK) numa
    ÚNICA classe (`duckdb.ConstraintException`) — bem menos granular que `psycopg.errors`, parecido
    com `sqlite3.IntegrityError`. A mensagem de texto é a única forma de distinguir a causa exata
    (verificado empiricamente, cada uma abaixo com a frase EXATA que o driver produz — nunca
    inventada); se o texto não bater com nenhum padrão conhecido, fica na categoria base
    `IntegrityViolationError`/`OperationalError`, nunca uma causa mais específica do que dá pra
    confirmar."""
    from ..core.errors import (
        CheckViolationError,
        DataError,
        ForeignKeyViolationError,
        IntegrityViolationError,
        NotNullViolationError,
        OperationalError,
        ProgrammingError,
        UniqueViolationError,
        UnknownDatabaseError,
    )

    try:
        import duckdb as duckdb_driver
    except ImportError:
        duckdb_driver = None

    msg = str(exc)
    msg_lower = msg.lower()
    cls_name = type(exc).__name__

    if duckdb_driver is not None and isinstance(exc, duckdb_driver.ConstraintException):
        # "duplicate key ... violates primary key constraint" E "... violates unique constraint"
        # usam a MESMA frase "duplicate key" -- a categoria canônica não distingue PK de UNIQUE
        # (mesmo tratamento de sqlite/postgres/mysql, ver core/errors.py::UniqueViolationError).
        if "duplicate key" in msg_lower:
            return UniqueViolationError(msg, original=exc, dialect="duckdb")
        if "foreign key constraint" in msg_lower:
            return ForeignKeyViolationError(msg, original=exc, dialect="duckdb")
        if "not null constraint failed" in msg_lower:
            return NotNullViolationError(msg, original=exc, dialect="duckdb")
        if "check constraint failed" in msg_lower:
            return CheckViolationError(msg, original=exc, dialect="duckdb")
        return IntegrityViolationError(msg, original=exc, dialect="duckdb")

    if duckdb_driver is not None and isinstance(exc, duckdb_driver.ConversionException):
        return DataError(msg, original=exc, dialect="duckdb")

    if duckdb_driver is not None and isinstance(exc, (duckdb_driver.CatalogException, duckdb_driver.ParserException, duckdb_driver.BinderException)):
        return ProgrammingError(msg, original=exc, dialect="duckdb")

    if duckdb_driver is not None and isinstance(exc, duckdb_driver.IOException):
        return OperationalError(msg, original=exc, dialect="duckdb")

    # Fallback por nome de classe (nunca por adivinhação de mensagem) pra quando `duckdb` não pôde
    # ser importado aqui (não deveria acontecer em uso real, já que só se chega em translate_error
    # depois de uma exceção REAL do driver ter sido levantada — defensivo, não o caminho esperado).
    if cls_name in ("ConstraintException",):
        return IntegrityViolationError(msg, original=exc, dialect="duckdb")
    if cls_name in ("CatalogException", "ParserException", "BinderException"):
        return ProgrammingError(msg, original=exc, dialect="duckdb")

    return UnknownDatabaseError(msg, original=exc, dialect="duckdb")
