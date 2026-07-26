"""Dialeto Snowflake: parser (DDL Snowflake -> IR) e renderer (IR -> DDL Snowflake).

Mesmo escopo conservador dos outros dialetos SQL deste projeto (SQLite/Postgres/MySQL/SQL
Server/Oracle): cobre um subconjunto realista de DDL que aplicações reais geram (CREATE
TABLE/VIEW com PRIMARY KEY/FOREIGN KEY/UNIQUE/CHECK inline), não a gramática completa. Este
módulo é só parser/renderer de SCHEMA — não há driver de conexão real (snowflake-connector-
python) aqui, propositalmente fora de escopo.

=== O FATO MAIS IMPORTANTE deste módulo (verificado contra documentação oficial da Snowflake
via WebFetch em duas páginas independentes — docs.snowflake.com/en/sql-reference/constraints-
overview e .../constraints-properties — não assumido do treinamento) ===

Snowflake ACEITA e ARMAZENA `PRIMARY KEY`, `FOREIGN KEY` e `UNIQUE` na sintaxe de `CREATE TABLE`
— este módulo reconhece e re-emite essas cláusulas com fidelidade total, símbolo por símbolo,
igual a Oracle/Postgres/SQL Server — mas o MOTOR DE EXECUÇÃO de tabelas PADRÃO (não-híbridas)
NÃO AS APLICA: inserir/atualizar uma linha que viola uma dessas constraints não falha. Citação
exata da documentação oficial: "For standard Snowflake tables, these properties are provided to
facilitate migrating from other databases. They are not enforced or maintained by Snowflake."
Isso é FUNDAMENTALMENTE diferente de Oracle/SQL Server/Postgres, que aplicam essas 3 de verdade.

CHECK e NOT NULL, ao contrário — CONTRARIANDO a suposição mais comum sobre o assunto (inclusive
um artigo de terceiros encontrado durante a pesquisa que afirma o oposto, mas que a documentação
oficial contradiz) — SÃO aplicados de verdade pelo motor Snowflake em tabelas padrão. Confirmado
por duas páginas oficiais independentes: "NOT NULL and CHECK are the only types of constraints
that are enforced by Snowflake, regardless of this property." (constraints-properties) e "Check
constraints are always enforced." (constraints-overview). Resumo do que este parser reconhece:

    NOT NULL                          -> APLICADO pelo motor
    CHECK                             -> APLICADO pelo motor
    PRIMARY KEY, UNIQUE, FOREIGN KEY  -> NÃO aplicados (metadado — join elimination, compat. com
                                         ferramentas de BI/ORM, propriedade RELY opcional pro
                                         otimizador)

Isso é uma limitação REAL do banco-alvo em si — não uma ambiguidade de tradução de DDL nem um
gap deste parser/renderer (a sintaxe É traduzida corretamente) — por isso NÃO vira um
`ParseFinding`/`RenderFinding` por coluna/tabela aqui (seria ruído: toda tabela com PK teria o
mesmo aviso repetido). Pertence ao registro de capacidades do banco-alvo
(`dbbridge/refactor/capabilities.py`, fora do escopo deste módulo), documentado aqui só como
referência de por que o comportamento é este.

Exceção real: Hybrid Tables (`CREATE HYBRID TABLE`) suportam e APLICAM PRIMARY KEY/UNIQUE/
FOREIGN KEY de verdade — completamente fora de escopo aqui (nem reconhecido no parse nem gerado
no render); todo o raciocínio acima vale só para `CREATE TABLE` padrão.

=== Índices secundários: Snowflake NÃO TEM `CREATE INDEX` NENHUM na gramática ===

Diferente de Oracle/Postgres/SQL Server (todos com `CREATE INDEX` real), tabelas Snowflake
padrão não suportam índice secundário nenhum — os mecanismos reais de otimização são outros
(clustering key via `CLUSTER BY`, ou o Search Optimization Service), nenhum dos dois derivável
de um `Index` genérico da IR sem conhecimento do padrão de consulta que a IR não carrega. Por
isso, tratado como uma limitação REAL da gramática-alvo (não uma ambiguidade de tradução):
- No PARSE: `CREATE INDEX ...` nunca é reconhecido como Snowflake válido — cai no
  UNRECOGNIZED_DDL genérico, porque genuinamente não é sintaxe Snowflake (não existe um
  `_CREATE_INDEX_RE` neste módulo, de propósito).
- No RENDER: um `Table.indexes` vindo de um schema parseado de outro dialeto nunca vira um
  `CREATE INDEX` fabricado (seria SQL inválido) — em vez disso, cada índice gera um
  `RenderFinding` REVIEW_REQUIRED e é omitido da saída.

=== Triggers: Snowflake também NÃO TEM `CREATE TRIGGER` ===

Diferente de Oracle/SQL Server/Postgres, Snowflake não suporta triggers tradicionais — o
mecanismo real é Streams + Tasks (arquitetura completamente diferente, não uma tradução 1:1 de
trigger). Por isso `CREATE TRIGGER` nunca é reconhecido como sintaxe Snowflake válida no parse
(cai no UNRECOGNIZED_DDL genérico, ao contrário de Oracle/SQL Server, que reconhecem TRIGGER
como procedural-mas-válido). Um `Trigger` da IR (vindo de outro dialeto) ainda gera um
`RenderFinding` no render, com uma mensagem que deixa claro que não é só "corpo não traduzido" —
é que não há mecanismo equivalente nenhum a fabricar automaticamente.

CREATE PROCEDURE/CREATE FUNCTION (SQL/JavaScript/Python/Java/Scala) SÃO sintaxe Snowflake válida
— reconhecidos e marcados REVIEW_REQUIRED, mesmo tratamento dado a PL/SQL no Oracle e a
trigger/procedure/function no SQL Server (corpo procedural nunca traduzido).

Fora de escopo, DE PROPÓSITO (mesmo espírito conservador dos outros dialetos — cada item abaixo
é uma escolha deliberada de não modelar, não um "esquecimento"):
- `TRANSIENT`/`TEMPORARY`/`HYBRID` tables — só `CREATE TABLE` permanente padrão é reconhecido.
- `CLUSTER BY` (clustering key) — sem campo correspondente na IR (`Table` não tem "clustering
  key"), então nunca reconhecido nem gerado.
- Time Travel, Zero-Copy Cloning, Streams, Tasks — nada disso é DDL de schema no sentido restrito
  deste módulo.
- `CREATE SEQUENCE` como objeto standalone — diferente de `AUTOINCREMENT`/`IDENTITY` de coluna
  (este módulo só cobre o segundo); nenhum dialeto deste projeto implementa `Schema.sequences`
  ainda (ver `core/ir.py`), Snowflake não é exceção.
- Cláusulas de propriedade de constraint exclusivas da Snowflake (`NOT ENFORCED`, `RELY`/
  `NORELY`, `ENABLE`/`DISABLE`, `VALIDATE`/`NOVALIDATE`, `DEFERRABLE`/`INITIALLY`, `MATCH FULL|
  SIMPLE|PARTIAL`) — sem campo correspondente na IR (que já não modela nem o `DEFERRABLE` do
  Postgres), mesмo escopo conservador dado a toda constraint neste projeto.
- `VARIANT`/`OBJECT`/`ARRAY` (semiestruturado) e `GEOGRAPHY`/`GEOMETRY` (geoespacial) — sem
  equivalente canônico nenhum (`CanonicalType` não modela nem semiestruturado nem geoespacial) —
  sempre um finding `UNSUPPORTED_TYPE` explícito no parse, nunca uma adivinhação.
"""

from __future__ import annotations

import re

from ..core.ir import (
    CheckConstraint,
    Column,
    ForeignKey,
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

# Família NUMBER: NUMBER/DECIMAL/DEC/NUMERIC aceitam precisão/escala explícita `(p[,s])`;
# INT/INTEGER/BIGINT/SMALLINT/TINYINT/BYTEINT são "sinônimos de NUMBER, exceto que precisão e
# escala não podem ser especificadas" (documentação oficial) — sempre implicitamente NUMBER(38,0).
# Ambos os grupos passam pelo MESMO bucketing (`_bucket_number`, idêntico ao de dialects/
# oracle.py) porque, na Snowflake, TODOS eles são literalmente o mesmo tipo físico por trás dos
# panos: "the different type names exist purely for compatibility with other systems... they all
# support the full 38-digit range" — não há NENHUMA diferença real de range entre eles. Por isso
# este módulo NUNCA preserva a distinção SMALLINT/INT/BIGINT como se fosse um range genuinamente
# menor — fazer isso seria inventar uma garantia que a Snowflake não oferece (o oposto do "nunca
# adivinhar" seria fingir que existe range checking onde não há nenhum).
_NUMBER_FAMILY = {"NUMBER", "DECIMAL", "DEC", "NUMERIC", "INT", "INTEGER", "BIGINT", "SMALLINT", "TINYINT", "BYTEINT"}

# Tipos semiestruturados/geoespaciais: sem equivalente canônico nenhum (fora de escopo por
# definição do vocabulário de `CanonicalType`) — sempre finding, nunca uma adivinhação de que
# "é só um JSON" (VARIANT é estritamente mais geral que JSON: pode guardar array/object/scalar
# aninhado arbitrário, inclusive não-JSON como valores de data/binário nativos da Snowflake).
_SEMI_STRUCTURED_AND_GEO_TYPES = {"VARIANT", "OBJECT", "ARRAY", "GEOGRAPHY", "GEOMETRY"}

# Família string: todos sinônimos PUROS de VARCHAR na Snowflake (DESCRIBE TABLE normaliza todos
# pra "VARCHAR" internamente) — a única coisa que realmente varia entre eles é o comprimento
# DEFAULT quando nenhum é especificado, tratado à parte abaixo (`_CHAR_DEFAULT_LENGTH_ONE`).
_STRING_TYPES_TO_VARCHAR = {
    "VARCHAR": CanonicalType.VARCHAR,
    "VARCHAR2": CanonicalType.VARCHAR,
    "STRING": CanonicalType.VARCHAR,
    "TEXT": CanonicalType.VARCHAR,
    "NVARCHAR": CanonicalType.VARCHAR,
    "NVARCHAR2": CanonicalType.VARCHAR,
    "CHAR VARYING": CanonicalType.VARCHAR,  # multi-palavra — sinônimo de VARCHAR (default 16MB), NÃO de CHAR
    "NCHAR VARYING": CanonicalType.VARCHAR,  # idem
    "CHAR": CanonicalType.VARCHAR,
    "CHARACTER": CanonicalType.VARCHAR,
    "NCHAR": CanonicalType.VARCHAR,
}
# CHAR/CHARACTER/NCHAR (SEM "VARYING") são o único subconjunto da família string cujo default
# real, documentado, quando nenhum comprimento é escrito, é `CHAR(1)` — não "ilimitado" como todo
# o resto da família (VARCHAR/STRING/TEXT/CHAR VARYING/etc, cujo default real é 16.777.216
# caracteres). Citação oficial: "Synonymous with VARCHAR, except that if the length is not
# specified, CHAR(1) is the default." Ignorar essa diferença seria uma adivinhação SILENCIOSA
# perigosa (uma coluna `CHAR` bare guardaria só 1 caractere de verdade — bem diferente de uma
# `VARCHAR`/`STRING`/`TEXT` bare, que guarda até 16MB).
_CHAR_DEFAULT_LENGTH_ONE = {"CHAR", "CHARACTER", "NCHAR"}

_SNOWFLAKE_TYPE_MAP: dict[str, CanonicalType] = {
    **_STRING_TYPES_TO_VARCHAR,
    "FLOAT": CanonicalType.FLOAT,
    "FLOAT4": CanonicalType.FLOAT,
    "FLOAT8": CanonicalType.FLOAT,
    "DOUBLE": CanonicalType.FLOAT,
    "DOUBLE PRECISION": CanonicalType.FLOAT,  # multi-palavra
    "REAL": CanonicalType.FLOAT,
    "BOOLEAN": CanonicalType.BOOLEAN,
    "DATE": CanonicalType.DATE,
    "TIME": CanonicalType.TIME,
    "TIMESTAMP_NTZ": CanonicalType.DATETIME,
    "TIMESTAMPNTZ": CanonicalType.DATETIME,
    "TIMESTAMP WITHOUT TIME ZONE": CanonicalType.DATETIME,  # multi-palavra, sinônimo ANSI de NTZ
    "TIMESTAMP_LTZ": CanonicalType.TIMESTAMP_TZ,
    "TIMESTAMPLTZ": CanonicalType.TIMESTAMP_TZ,
    "TIMESTAMP WITH LOCAL TIME ZONE": CanonicalType.TIMESTAMP_TZ,  # multi-palavra, sinônimo ANSI de LTZ
    "TIMESTAMP_TZ": CanonicalType.TIMESTAMP_TZ,
    "TIMESTAMPTZ": CanonicalType.TIMESTAMP_TZ,
    "TIMESTAMP WITH TIME ZONE": CanonicalType.TIMESTAMP_TZ,  # multi-palavra, sinônimo ANSI de TZ
    # `TIMESTAMP` puro (sem sufixo _NTZ/_LTZ/_TZ) é controlado pelo parâmetro de sessão
    # TIMESTAMP_TYPE_MAPPING, cujo default documentado é TIMESTAMP_NTZ — assumido aqui
    # explicitamente (não adivinhado: é o comportamento padrão de uma sessão nova sem
    # `ALTER SESSION SET TIMESTAMP_TYPE_MAPPING = ...`), já que o texto do DDL sozinho não revela
    # se a sessão de origem tinha esse parâmetro alterado.
    "TIMESTAMP": CanonicalType.DATETIME,
    "BINARY": CanonicalType.BINARY,
    "VARBINARY": CanonicalType.BINARY,
}

_CREATE_TABLE_RE = re.compile(
    # `OR REPLACE` e `IF NOT EXISTS` são mutuamente exclusivos na gramática real (não dá pra usar
    # os dois juntos) — aceitos aqui de forma independente por robustez na LEITURA (não validamos
    # a exclusão mútua, mesma pragmática usada pelos outros dialetos deste projeto pra cláusulas
    # opcionais). Ver `SnowflakeRenderer` pra qual forma o RENDERER escolhe emitir.
    r'^\s*CREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?"?(\w+)"?\s*\((.*)\)\s*$',
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    r'^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?"?(\w+)"?\s+AS\s+(.*)$',
    re.IGNORECASE | re.DOTALL,
)
_TYPE_WITH_ARGS_RE = re.compile(r"^([\w\s]+?)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$")
# AUTOINCREMENT e IDENTITY são sinônimos exatos na Snowflake, com duas formas de seed/step
# equivalentes: `(<start>, <step>)` OU `START <n> INCREMENT <n>`. Nenhuma das duas contém a
# palavra "DEFAULT" em lugar nenhum — diferente do `GENERATED BY DEFAULT AS IDENTITY` do Postgres/
# Oracle, então (ao contrário daqueles dois módulos) não precisamos de guarda especial pra impedir
# que o regex de DEFAULT abaixo capture lixo de dentro da cláusula de auto-incremento.
_AUTOINCREMENT_RE = re.compile(
    r"\b(?:AUTOINCREMENT|IDENTITY)\b\s*(?:\(\s*\d+\s*,\s*\d+\s*\)|START\s+\d+\s+INCREMENT\s+\d+)?",
    re.IGNORECASE,
)
# Conjunto de ações de FK aceito pela gramática oficial (`ON [ UPDATE <ação> ] [ DELETE <ação> ]`,
# com <ação> em CASCADE|SET NULL|SET DEFAULT|RESTRICT|NO ACTION) — mesmo conjunto completo do
# Postgres. Nota: a doc oficial mostra UPDATE/DELETE aninhados sob uma ÚNICA cláusula `ON`, mas
# este módulo reconhece a forma convencional `ON DELETE <ação> ON UPDATE <ação>` (cláusulas `ON`
# separadas) — a mesma convenção usada por TODO OUTRO dialeto deste projeto e a forma que os
# próprios renderers daqui emitem; a forma aninhada oficial de cláusula única não é reconhecida
# (fora de escopo, DDL que este projeto nunca precisaria consumir na prática de tradução entre
# dialetos já suportados).
_FK_ACTION = r"CASCADE|RESTRICT|NO\s+ACTION|SET\s+NULL|SET\s+DEFAULT"


def _bucket_number(precision: int | None, scale: int | None) -> CanonicalType:
    """Bucketing conservador pros 4 buckets numéricos canônicos — IDÊNTICO ao `_bucket_number` de
    dialects/oracle.py (mesmos limites exatos, mesma razão de existir: NUMBER/NUMERIC é o único
    tipo numérico "de verdade" tanto em Oracle quanto em Snowflake, então INTEGER/SMALLINT/BIGINT/
    NUMERIC de outros dialetos colapsam nele por bucketing de precisão/escala):

    - sem precisão nenhuma                                           -> NUMERIC
    - escala presente e diferente de zero (`NUMBER(p,s)` com s != 0) -> NUMERIC
    - precisão <= 5,  escala None ou 0                               -> SMALLINT
    - 5 < precisão <= 10, escala None ou 0                           -> INTEGER
    - precisão > 10, escala None ou 0                                -> BIGINT

    Diferente de Oracle, quem chama esta função (`_parse_column` abaixo) NUNCA passa
    `precision=None` de propósito pra Snowflake — bare `NUMBER`/`DECIMAL`/`NUMERIC`/`INT`/
    `BIGINT`/etc já chegam aqui com o default real e documentado da Snowflake, (38, 0),
    pré-substituído (ver comentário em `_parse_column`). O branch "sem precisão -> NUMERIC" deste
    helper continua existindo só por reaproveitar a função idêntica à do Oracle (nunca é
    alcançado no caminho normal deste módulo, mas não há razão pra bifurcar a lógica)."""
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

    # Tipos de 2+ palavras ("DOUBLE PRECISION"/"CHAR VARYING"/"TIMESTAMP WITH TIME ZONE"/etc) —
    # mesma técnica de dialects/postgres.py e dialects/oracle.py: tenta casar contra o mapa antes
    # de assumir que a 2ª palavra em diante já é constraint.
    combined_upper = f"{type_str} {rest}".upper()
    multi_word_type = next((t for t in _SNOWFLAKE_TYPE_MAP if " " in t and combined_upper.startswith(t)), None)
    if multi_word_type:
        type_str = multi_word_type
        original_combined = f"{tokens[1]} {tokens[2] if len(tokens) > 2 else ''}"
        remainder = original_combined[len(multi_word_type) :]
        # Um comprimento pode vir GRUDADO na última palavra do tipo (ex: "CHAR VARYING(40)") —
        # precisa recolar em `type_str` ANTES do match abaixo, senão o grupo de argumentos fica
        # perdido dentro de `rest` e nunca chega no regex (bug real encontrado testando este
        # módulo: sem isto, "CHAR VARYING(40)" perdia o tamanho silenciosamente e virava TEXT sem
        # nenhum finding — mesmo bug, mesma correção, também aplicada em dialects/postgres.py pra
        # "CHARACTER VARYING(n)", a forma exata que `pg_dump` imprime pra todo VARCHAR(n)).
        args_m = re.match(r"^(\([^)]*\))", remainder)
        if args_m:
            type_str += args_m.group(1)
            rest = remainder[args_m.end() :].strip()
        else:
            rest = remainder.strip()

    base_match = _TYPE_WITH_ARGS_RE.match(type_str.strip())
    length = precision = scale = None
    if not base_match:
        canonical = CanonicalType.TEXT
        findings.append(
            ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{type_str}' não reconhecido — assumido TEXT.")
        )
    else:
        base = base_match.group(1).strip().upper()
        if base in _NUMBER_FAMILY:
            # NUMBER (e sinônimos DECIMAL/DEC/NUMERIC/INT/INTEGER/BIGINT/SMALLINT/TINYINT/
            # BYTEINT) cobrem tudo que INTEGER/SMALLINT/BIGINT/NUMERIC fazem em outros dialetos —
            # bucketing conservador por precisão/escala (`_bucket_number`, idêntico ao de Oracle).
            # A ÚNICA divergência real em relação a Oracle: aqui, quando NENHUMA precisão é
            # escrita, a Snowflake tem um default DOCUMENTADO e VERIFICADO de NUMBER(38, 0) — bem
            # diferente do NUMBER "sem default nenhum" do Oracle. Por isso alimentamos
            # `_bucket_number` com (38, 0) em vez de (None, None) nesse caso — não é uma
            # adivinhação, é o comportamento padrão real e documentado da Snowflake quando a
            # precisão/escala não é especificada (aplica-se também às palavras-chave INT/INTEGER/
            # BIGINT/SMALLINT/TINYINT/BYTEINT, que a gramática oficial proíbe de levar precisão
            # explícita — são SEMPRE NUMBER(38,0) por trás dos panos, nunca um range menor de
            # verdade, apesar do nome sugerir o contrário).
            p = int(base_match.group(2)) if base_match.group(2) else None
            s = int(base_match.group(3)) if base_match.group(3) else None
            if p is None:
                p, s = 38, 0
            canonical = _bucket_number(p, s)
            if canonical == CanonicalType.NUMERIC:
                precision, scale = p, s
        elif base in _SEMI_STRUCTURED_AND_GEO_TYPES:
            # VARIANT/OBJECT/ARRAY (semiestruturado) e GEOGRAPHY/GEOMETRY (geoespacial) — sem
            # equivalente canônico nenhum (fora do vocabulário de CanonicalType, de propósito).
            # TEXT é só um fallback pra manter o schema navegável, nunca uma alegação de que "isso
            # é texto de verdade" — o finding UNSUPPORTED_TYPE é o que importa aqui.
            canonical = CanonicalType.TEXT
            findings.append(
                ParseFinding(
                    Ambiguity.UNSUPPORTED_TYPE,
                    type_str,
                    f"Tipo '{base}' é semiestruturado/geoespacial, sem equivalente canônico — "
                    "não convertido automaticamente, requer revisão manual.",
                )
            )
        else:
            canonical = _SNOWFLAKE_TYPE_MAP.get(base)
            if canonical is None:
                canonical = CanonicalType.TEXT
                findings.append(
                    ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' não mapeado — assumido TEXT.")
                )
            elif canonical == CanonicalType.VARCHAR:
                length = int(base_match.group(2)) if base_match.group(2) else None
                if length is None:
                    if base in _CHAR_DEFAULT_LENGTH_ONE:
                        # CHAR/CHARACTER/NCHAR sem tamanho -> default real e documentado CHAR(1),
                        # NÃO "ilimitado" (ver comentário de `_CHAR_DEFAULT_LENGTH_ONE` acima).
                        length = 1
                    else:
                        # VARCHAR/STRING/TEXT/VARCHAR2/NVARCHAR/NVARCHAR2/CHAR VARYING/NCHAR
                        # VARYING sem tamanho -> default real de 16.777.216 caracteres, ou seja,
                        # efetivamente ILIMITADO pra qualquer uso prático. Mapear isso pra
                        # CanonicalType.TEXT (em vez de VARCHAR com length=None) dá um roundtrip
                        # limpo através da Snowflake — mesma técnica e mesmo raciocínio já usados
                        # em dialects/sqlserver.py pra `NVARCHAR(MAX)` (ver módulo de lá): TEXT
                        # sempre renderiza de volta como "VARCHAR" puro (ver
                        # `SnowflakeRenderer`/`_render_column`), que reparseia como TEXT de novo —
                        # em vez de virar um VARCHAR ambíguo (limitado? ilimitado?).
                        canonical = CanonicalType.TEXT
            # Demais tipos (FLOAT/BOOLEAN/DATE/TIME/TIMESTAMP*/BINARY/VARBINARY): um argumento
            # numérico entre parênteses (ex: `TIME(9)`, `TIMESTAMP_NTZ(6)`, `BINARY(16)`) é válido
            # na gramática Snowflake — representa precisão de subsegundo ou tamanho em bytes — mas
            # a IR não tem campo nenhum pra isso (`Column` só tem `length` pra VARCHAR e
            # `precision`/`scale` pra NUMERIC), então esse argumento é descartado de propósito,
            # mesma convenção que dialects/oracle.py já usa pra `RAW(n)`.

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    auto_increment = bool(_AUTOINCREMENT_RE.search(rest))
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
            col_names = [c.strip(' "') for c in cols_txt.split(",")]
            for cname in col_names:
                col = next((c for c in columns if c.name == cname), None)
                if col:
                    col.primary_key = True
        elif starts_with_ddl_keyword(upper, "FOREIGN KEY"):
            m = re.match(
                r'FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+"?(\w+)"?\s*\(([^)]*)\)'
                rf"(?:\s+ON\s+DELETE\s+({_FK_ACTION}))?(?:\s+ON\s+UPDATE\s+({_FK_ACTION}))?\s*$",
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
                        on_update=m.group(5),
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


class SnowflakeParser(DialectParser):
    name = "snowflake"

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

            m = _CREATE_VIEW_RE.match(stmt)

            if m:
                schema.views.append(View(name=m.group(1), query=m.group(2).strip()))
                continue

            # CREATE PROCEDURE/FUNCTION são sintaxe Snowflake real (SQL/JavaScript/Python/Java/
            # Scala) — reconhecidos e marcados REVIEW_REQUIRED, nunca traduzidos (corpo
            # procedural). Note a ausência deliberada de TRIGGER aqui: Snowflake não tem
            # `CREATE TRIGGER` nenhum (ver docstring do módulo) — um "CREATE TRIGGER" no input cai
            # no UNRECOGNIZED_DDL genérico abaixo, não neste branch procedural-mas-reconhecido.
            if re.match(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(PROCEDURE|FUNCTION)\b", stmt, re.IGNORECASE):
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        "Procedure/function procedural (SQL/JavaScript/Python/Java/Scala) não é "
                        "convertida automaticamente.",
                    )
                )
                continue

            # Cobre tanto DDL genuinamente desconhecido quanto `CREATE INDEX`/`CREATE TRIGGER` —
            # nenhum dos dois é sintaxe Snowflake válida (ver docstring do módulo), então cair
            # aqui é o comportamento CORRETO, não uma lacuna deste parser.
            findings.append(
                ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement não reconhecido pelo parser Snowflake.")
            )

        return ParseResult(schema=schema, findings=findings)


# Fallback de tipos canônicos -> Snowflake pros que NÃO precisam de lógica condicional (tamanho,
# precisão/escala, bucketing numérico) — os casos especiais (INTEGER/SMALLINT/BIGINT/NUMERIC,
# VARCHAR/TEXT, JSON, UUID, ENUM) são resolvidos em `_render_column` antes de cair aqui.
_CANONICAL_TO_SNOWFLAKE = {
    CanonicalType.FLOAT: "FLOAT",
    CanonicalType.BOOLEAN: "BOOLEAN",  # nativo na Snowflake (diferente de Oracle, que não tem)
    CanonicalType.DATE: "DATE",
    CanonicalType.TIME: "TIME",
    CanonicalType.DATETIME: "TIMESTAMP_NTZ",
    CanonicalType.TIMESTAMP_TZ: "TIMESTAMP_TZ",
    CanonicalType.BINARY: "VARBINARY",
}


def _numeric_base_type(col: Column) -> str:
    """NUMBER(...) apropriado pro tipo canônico numérico da coluna — mesma técnica de
    dialects/oracle.py (`_numeric_base_type` de lá), com UMA divergência deliberada: BIGINT aqui
    vira `NUMBER(38)`, não `NUMBER(19)` como em Oracle. Motivo: em Oracle, NUMBER(19) é uma
    escolha significativa (cobre o range de um BIGINT ANSI de 64 bits de verdade). Na Snowflake,
    onde SMALLINT/INT/BIGINT já são 100% idênticos por trás dos panos (ver docstring do módulo),
    NUMBER(38) é o valor mais AUTÊNTICO — é literalmente o default real que a própria Snowflake
    usaria pra esse mesmo dado (`NUMBER(38, 0)`), em vez de emprestar uma convenção de outro
    banco. NUMBER(5)/NUMBER(10) pra SMALLINT/INTEGER são mantidos nos mesmos valores do Oracle:
    continuam sendo apenas "dicas" de range na Snowflake (nunca uma garantia real), mas são
    perfeitamente válidos como sintaxe e reparseiam de volta pro mesmo bucket."""
    if col.type == CanonicalType.SMALLINT:
        return "NUMBER(5)"
    if col.type == CanonicalType.INTEGER:
        return "NUMBER(10)"
    if col.type == CanonicalType.BIGINT:
        return "NUMBER(38)"
    if col.type == CanonicalType.NUMERIC and col.precision:
        return f"NUMBER({col.precision}{',' + str(col.scale) if col.scale else ''})"
    return "NUMBER"


def _q(name: str) -> str:
    """Quota `name` com aspa dupla SE colidir com palavra reservada — sem isso, Snowflake recusa a
    coluna/tabela com erro de sintaxe real (mesmo bug real achado migrando o schema de produção da
    SiteFactory, ver dialects/mysql.py)."""
    return quote_identifier_if_reserved(name, '"')


def _render_column(col: Column) -> str:
    if col.type == CanonicalType.VARCHAR:
        type_sql = f"VARCHAR({col.length})" if col.length else "VARCHAR"
    elif col.type == CanonicalType.TEXT:
        # TEXT e "VARCHAR sem tamanho" são o MESMO tipo físico na Snowflake (STRING/TEXT/VARCHAR
        # são sinônimos puros, todos normalizados pra "VARCHAR" por `DESCRIBE TABLE`) — "VARCHAR"
        # puro é a forma mais universalmente reconhecida entre os sinônimos, escolhida aqui de
        # propósito. Ver `_parse_column`: isso reparseia de volta como TEXT (roundtrip estável).
        type_sql = "VARCHAR"
    elif col.type in (CanonicalType.INTEGER, CanonicalType.SMALLINT, CanonicalType.BIGINT, CanonicalType.NUMERIC):
        type_sql = _numeric_base_type(col)
    elif col.type == CanonicalType.JSON:
        # Sem tipo JSON nativo — VARIANT é o tipo semiestruturado idiomático da Snowflake pra
        # guardar dado JSON (amplamente documentado como a forma padrão de fazer isso). Mapeamento
        # deliberadamente ASSIMÉTRICO em relação ao parse: um JSON canônico vira VARIANT aqui, mas
        # um VARIANT encontrado no PARSE nunca vira JSON de volta (vira UNSUPPORTED_TYPE — ver
        # `_parse_column`), porque VARIANT é estritamente mais geral que JSON (pode guardar
        # qualquer estrutura semiestruturada, não só o que era originalmente JSON). Ou seja: sem
        # garantia de roundtrip como JSON reconhecido, mesma limitação documentada (não
        # adivinhação silenciosa) que dialects/sqlserver.py já assume pra `NVARCHAR(MAX)`.
        type_sql = "VARIANT"
    elif col.type == CanonicalType.UUID:
        # Sem tipo UUID nativo — mesma escolha de dialects/oracle.py: VARCHAR(36) é muito mais
        # comum/legível/portável na prática do que tentar guardar os 16 bytes crus.
        type_sql = "VARCHAR(36)"
    elif col.type == CanonicalType.ENUM:
        # Sem tipo ENUM nativo — mesma técnica de dialects/oracle.py (coluna + CHECK IN (...)),
        # dimensionado pro maior valor literal PRESENTE. Nota: diferente de Oracle/Postgres/SQL
        # Server (onde esse CHECK é só decorativo, nunca aplicado), na Snowflake esse CHECK É
        # REALMENTE APLICADO pelo motor (ver docstring do módulo) — ou seja, aqui a técnica
        # "ENUM via CHECK" funciona como uma restrição de verdade, não só documentação.
        max_len = max((len(v) for v in col.enum_values), default=1)
        type_sql = f"VARCHAR({max_len})"
    else:
        type_sql = _CANONICAL_TO_SNOWFLAKE.get(col.type, "VARCHAR")

    parts = [_q(col.name), type_sql]
    if col.auto_increment:
        # AUTOINCREMENT tem que vir logo após o tipo (antes de PRIMARY KEY/NOT NULL/etc) — mesma
        # posição exigida pelo IDENTITY do SQL Server (ver dialects/sqlserver.py), única posição
        # válida na gramática Snowflake pra essa cláusula.
        parts.append("AUTOINCREMENT")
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


class SnowflakeRenderer(DialectRenderer):
    name = "snowflake"

    def render_schema(self, schema: Schema) -> RenderResult:
        statements: list[str] = []
        findings: list[RenderFinding] = []

        for table in schema.tables:
            lines: list[str] = [_render_column(c) for c in table.columns]
            for fk in table.foreign_keys:
                # As 5 ações (CASCADE/RESTRICT/NO ACTION/SET NULL/SET DEFAULT) passam direto, sem
                # tradução nenhuma — a gramática Snowflake aceita o conjunto completo verbatim
                # (diferente de dialects/oracle.py, que só tem CASCADE/SET NULL, ou
                # dialects/sqlserver.py, que traduz RESTRICT -> NO ACTION por não ter a palavra).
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
            # `CREATE TABLE IF NOT EXISTS`, nunca `CREATE OR REPLACE TABLE`, apesar deste último
            # ser sintaxe Snowflake válida e comum: `OR REPLACE` em TABLE é uma operação
            # DESTRUTIVA de verdade (dropa e recria a tabela inteira, perdendo qualquer dado
            # existente) — bem diferente de `CREATE OR REPLACE VIEW` (visões não guardam dado, ver
            # abaixo), que é seguro. Escolher `OR REPLACE` como default de renderização de TABELA
            # seria uma escolha silenciosamente perigosa; `IF NOT EXISTS` é idempotente e nunca
            # destrói dado (mesma escolha de dialects/postgres.py).
            statements.append(f"CREATE TABLE IF NOT EXISTS {_q(table.name)} (\n  " + ",\n  ".join(lines) + "\n)")
            for idx in table.indexes:
                # Snowflake não tem `CREATE INDEX` nenhum (ver docstring do módulo) — nunca
                # fabricar essa sintaxe (seria SQL inválido). Reporta e omite, mesmo tratamento já
                # dado por dialects/oracle.py à limitação real de ON UPDATE em FK.
                findings.append(
                    RenderFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        table.name,
                        f"Índice '{idx.name}': Snowflake não suporta índice secundário em tabelas "
                        "padrão (sem CREATE INDEX na gramática) — os mecanismos reais de "
                        "otimização são clustering key (CLUSTER BY) ou Search Optimization "
                        "Service, nenhum dos dois derivável de um índice genérico sem "
                        "conhecimento do padrão de consulta; índice omitido, requer revisão manual.",
                    )
                )

        for view in schema.views:
            # CREATE OR REPLACE VIEW, mesma forma idiomática já usada em dialects/oracle.py e
            # dialects/postgres.py — seguro pra VIEW (sem dado próprio pra perder), diferente de
            # TABLE (ver comentário acima).
            statements.append(f"CREATE OR REPLACE VIEW {_q(view.name)} AS {view.query}")

        for trigger in schema.triggers:
            findings.append(
                RenderFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    trigger.name,
                    "Trigger não renderizado — Snowflake não tem mecanismo de trigger nenhum "
                    "(nem um 'placeholder com perda' aplicável): o equivalente real é uma "
                    "arquitetura Streams + Tasks, que não é uma tradução automática de um "
                    "trigger de origem, requer revisão manual completa.",
                )
            )

        return RenderResult(sql=";\n\n".join(statements) + (";" if statements else ""), findings=findings)


register_parser("snowflake", SnowflakeParser())
register_renderer("snowflake", SnowflakeRenderer())


def translate_error(exc: Exception):
    """`snowflake-connector-python` tem uma hierarquia DB-API real e mais granular que
    `duckdb`/`sqlite3` (`IntegrityError`/`ProgrammingError`/`DataError`/`OperationalError` são
    classes SEPARADAS, não uma única classe de constraint) — mapeado principalmente por
    `isinstance`, com o texto da mensagem só pra sub-categorizar dentro de `IntegrityError`.

    Verificado empiricamente contra uma conta Snowflake real (não suposto): Snowflake **não
    enforça** `PRIMARY KEY`/`UNIQUE`/`FOREIGN KEY` no nível do engine (confirmado: inserir uma
    chave primária duplicada não levanta exceção nenhuma — já documentado em
    `docs/compatibility-matrix.md`) — então `UniqueViolationError`/`ForeignKeyViolationError`
    nunca são alcançáveis na prática por este driver, e não são mapeados aqui (mapear message
    text pra uma categoria que o banco não consegue violar seria inventar uma garantia que não
    existe). `NOT NULL` **é** enforçado de verdade (confirmado: insert com `NULL` numa coluna
    `NOT NULL` levanta `IntegrityError` com "non-nullable column" na mensagem) — esse caso mapeia
    pra `NotNullViolationError`; qualquer outro `IntegrityError` fica na categoria base
    `IntegrityViolationError`, nunca uma causa mais específica do que dá pra confirmar.
    """
    from ..core.errors import (
        DataError,
        IntegrityViolationError,
        NotNullViolationError,
        OperationalError,
        ProgrammingError,
        UnknownDatabaseError,
    )

    try:
        from snowflake.connector import errors as sf_errors
    except ImportError:
        sf_errors = None

    msg = str(exc)

    if sf_errors is not None and isinstance(exc, sf_errors.IntegrityError):
        if "non-nullable column" in msg.lower():
            return NotNullViolationError(msg, original=exc, dialect="snowflake")
        return IntegrityViolationError(msg, original=exc, dialect="snowflake")

    if sf_errors is not None and isinstance(exc, sf_errors.ProgrammingError):
        return ProgrammingError(msg, original=exc, dialect="snowflake")

    if sf_errors is not None and isinstance(exc, sf_errors.DataError):
        return DataError(msg, original=exc, dialect="snowflake")

    if sf_errors is not None and isinstance(exc, sf_errors.OperationalError):
        return OperationalError(msg, original=exc, dialect="snowflake")

    return UnknownDatabaseError(msg, original=exc, dialect="snowflake")
