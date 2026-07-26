"""Dialeto Google BigQuery (GoogleSQL): parser (DDL BigQuery -> IR) e renderer (IR -> DDL BigQuery).

BigQuery é estruturalmente diferente dos outros dialetos deste projeto (Oracle/SQL Server/Postgres/
MySQL/SQLite): é um data warehouse colunar/analítico, não um RDBMS transacional. Isso significa que
várias peças normais de DDL relacional simplesmente NÃO EXISTEM na gramática real do BigQuery — a
regra do projeto continua a mesma (nunca inventar/fabricar sintaxe pra cobrir a lacuna): cada gap
abaixo vira uma `RenderFinding`/`ParseFinding` explícita, nunca um chute silencioso.

Peculiaridades e limitações REAIS do BigQuery verificadas contra a documentação oficial do Google
Cloud (jul/2026) e documentadas onde aparecem no código:

- **PRIMARY KEY / FOREIGN KEY existem, mas são SEMPRE "NOT ENFORCED"** — recurso relativamente
  recente (metadados não-enforçados, usados só pra otimização de JOIN e compatibilidade com
  ferramentas de BI; o próprio usuário é responsável por garantir que os dados respeitam a
  constraint). A cláusula `NOT ENFORCED` é exigida pela documentação oficial em todo exemplo
  (`PRIMARY KEY (col) NOT ENFORCED`, `FOREIGN KEY (col) REFERENCES t(col) NOT ENFORCED`) — não existe
  `ENFORCED` como alternativa válida. O parser aqui é LENIENTE na leitura (aceita com ou sem `NOT
  ENFORCED` explícito, mesmo princípio de robustez de dialects/oracle.py aceitando `VARCHAR` bare),
  mas o renderer SEMPRE emite `NOT ENFORCED` explicitamente (única forma real/válida de destino).
  Limitações adicionais documentadas (não validadas ativamente pelo parser/renderer, só citadas):
  PRIMARY KEY não pode ser nomeada; FOREIGN KEY pode via `CONSTRAINT nome FOREIGN KEY(...)`; PK não
  pode passar de 16 colunas; FK não pode referenciar a própria tabela; máx. 64 FKs por tabela.
- **Sem constraint UNIQUE na gramática, em versão nenhuma** — diferente de CHECK (que também não
  existe, ver abaixo), isso nem chegou a ser cogitado nas releases de PK/FK: os únicos quatro tipos
  de constraint que o BigQuery reconhece são NOT NULL (enforçada de verdade), PRIMARY KEY, FOREIGN
  KEY (as duas últimas sempre NOT ENFORCED) — UNIQUE não é um deles. Igual ao CHECK: aceito na
  LEITURA por robustez/defensividade (pode vir de um schema portado de outro dialeto), armazenado
  normalmente na IR, mas o renderer NUNCA emite `UNIQUE(...)` — sempre finding, nunca fabricado.
- **Sem CHECK constraint na gramática, em versão nenhuma** — mesmo tratamento do UNIQUE: aceito e
  guardado na leitura, nunca renderizado (finding em vez de cláusula inventada). Isso também afeta a
  estratégia de ENUM (ver abaixo): outros dialetos deste projeto emulam ENUM com "coluna + CHECK IN
  (...)" — no BigQuery só a coluna sai (STRING dimensionada pelo maior valor), a restrição de valores
  em si não pode ser expressa, e isso é reportado via finding dedicado por coluna ENUM.
- **Sem NENHUM mecanismo de auto-incremento/identity/sequence** — nem `SERIAL` (Postgres), nem
  `AUTO_INCREMENT` (MySQL), nem `IDENTITY` (SQL Server), nem `GENERATED ... AS IDENTITY` (Oracle
  12c+/Postgres). Soluções reais de mercado (`GENERATE_UUID()` como default, `ROW_NUMBER()` em
  pipeline de carga) são responsabilidade da APLICAÇÃO, fora de escopo de DDL — se uma coluna chega
  com `auto_increment=True` (de um schema parseado de outro dialeto), o renderer descarta o
  comportamento e emite finding, nunca fabrica uma sintaxe que não existe.
- **Sem índice secundário tradicional — sem `CREATE INDEX` na gramática, em NENHUMA forma.** O motor
  é colunar; a forma real de otimizar layout físico é `PARTITION BY`/`CLUSTER BY` no `CREATE TABLE` —
  estruturalmente diferente do conceito `Index` da IR (hint de layout físico de armazenamento, não
  "acelera lookup por igualdade numa lista de colunas" da mesma forma que um índice B-tree
  tradicional) — por isso NENHUM campo desses é modelado aqui, fora de escopo deliberado. Existem
  também `CREATE VECTOR INDEX` (busca por similaridade vetorial/ANN) e `CREATE SEARCH INDEX` (busca
  full-text) — construtos DDL reais, mas especializados para funções `VECTOR_SEARCH()`/`SEARCH()`,
  não um índice secundário genérico; o parser reconhece essas duas formas (pra não confundir com
  statement genuinamente desconhecido) mas nunca os traduz pra `Index` da IR — sempre finding. Ao
  RENDERIZAR um `Schema` que tem `Table.indexes` preenchido (vindo de outro dialeto) pra bigquery, o
  índice é sempre omitido com finding — nunca vira `CREATE INDEX` (seria SQL inválido no destino).
- **Identificadores usam CRASE (`` ` ``), não aspas duplas nem colchetes.** Diferente de todo outro
  dialeto SQL deste projeto: em GoogleSQL, aspas duplas delimitam LITERAL DE STRING, não identificador
  — aceitar `"nome"` como identificador aqui seria inventar uma sintaxe que nem existe no destino (ao
  contrário de Oracle/Postgres/SQL Server, que aceitam aspas/colchetes defensivamente). Por isso
  `_strip_identifier` só remove crase, nunca aspas.
- **Nomenclatura `project.dataset.table` (3 partes) é a convenção idiomática do BigQuery**, diferente
  do `schema.table` (2 partes) do resto do projeto — FORA DE ESCOPO decompor isso: a IR (`Table.name`)
  não modela `project_id` separadamente, então o nome é carregado como texto opaco (com pontos e
  eventuais hífens de nome de projeto), sem decomposição. Simplificação deliberada, documentada aqui,
  não uma omissão silenciosa.
- **`STRING`/`BYTES` com comprimento — "parameterized data types"**: verificado que, ao contrário do
  que se poderia supor por analogia com outros colunares, `STRING(L)`/`BYTES(L)` NÃO são apenas
  documentação — desde que o BigQuery lançou "parameterized data types" (recurso GA, aplicável a
  colunas de tabela e variáveis de script), o comprimento declarado É de fato validado na escrita
  (`OUT_OF_RANGE` se o valor exceder `L`). Por isso `STRING(L)` mapeia pra `CanonicalType.VARCHAR` com
  `length=L` (constraint real, mesma semântica de VARCHAR(n) em outro dialeto) — só o `STRING` SEM
  parâmetro (a forma de longe mais comum em DDL real) mapeia pra `CanonicalType.TEXT` (sem limite).
  `BYTES(L)` mapeia pra `CanonicalType.BINARY`, mas o `L` é descartado de propósito — a IR não modela
  comprimento pra BINARY (`TYPES_WITH_LENGTH` só cobre VARCHAR), mesma convenção do RAW(n) do Oracle.
- **`INT64` é o ÚNICO tipo inteiro de verdade** — `INT`/`SMALLINT`/`INTEGER`/`BIGINT`/`TINYINT`/
  `BYTEINT` são todos ALIASES textuais de `INT64` (8 bytes, com ou sem o alias, o tipo físico
  armazenado é sempre o mesmo, sem bucketing por faixa como o `NUMBER(p)` do Oracle). Mapeado sempre
  pra `CanonicalType.BIGINT` (não `INTEGER`) — escolha deliberada: `BIGINT` é o tipo canônico de 8
  bytes/64 bits em todo outro dialeto deste projeto, o que casa exatamente com o que `INT64` realmente
  é (armazenamento e faixa de valores idênticos); mapear pra `INTEGER` sugeriria uma faixa de 32 bits
  que o BigQuery nunca teve. Ao renderizar de volta, QUALQUER tipo inteiro canônico (INTEGER/SMALLINT/
  BIGINT) colapsa em `INT64` — perda documentada e seguramente unidirecional (nunca estreita um valor
  existente), mesmo princípio do bucketing NUMBER do Oracle.
- **`NUMERIC`/`BIGNUMERIC`**: ambos mapeiam pra `CanonicalType.NUMERIC` (a IR não distingue as duas
  faixas de precisão). Limites verificados: `NUMERIC` vai até 38 dígitos de precisão/9 de escala;
  `BIGNUMERIC` até ~76-77 dígitos de precisão/38 de escala (faixa maior, usada pra cálculos que
  excedem `NUMERIC`). Ao renderizar, a precisão/escala presentes na coluna decidem qual dos dois tipos
  concretos emitir (`NUMERIC(p,s)` se couber nos limites de `NUMERIC`, senão `BIGNUMERIC(p,s)`) — não
  é um chute, é escolher o tipo real que efetivamente acomoda os parâmetros dados, mesmo princípio do
  `_numeric_base_type` do Oracle.
- **`TIMESTAMP` é SEMPRE UTC/timezone-aware** (momento absoluto no tempo, independente de fuso) —
  mapeado pra `CanonicalType.TIMESTAMP_TZ`. `DATETIME` (sem timezone, "sempre hora local") mapeia pra
  `CanonicalType.DATETIME`, igual a todo outro dialeto.
- **`JSON` é tipo nativo estável (GA)** — mapeado pra `CanonicalType.JSON` sem ressalva (diferente de
  Oracle, que só ganhou JSON nativo no 21c e por isso nunca EMITE JSON no render — aqui, por ser GA
  faz tempo, o renderer emite `JSON` normalmente).
- **`STRUCT<...>`/`ARRAY<...>`/`GEOGRAPHY`: sem equivalente canônico nenhum** — tipos compostos/
  aninhados (STRUCT/ARRAY) e tipo geoespacial (GEOGRAPHY) não têm representação na IR relacional
  simples (`CanonicalType`). Reconhecidos explicitamente (não confundidos com "tipo desconhecido"),
  sempre finding UNSUPPORTED_TYPE com fallback TEXT, nunca traduzidos. Limitação de parsing conhecida
  e documentada: o divisor de itens de coluna compartilhado (`split_top_level_commas`, ver
  core/sql_lex.py) só rastreia parênteses/aspas, NÃO ângulos (`<`/`>`) — um `STRUCT<x INT64, y
  STRING>` com vírgula TOP-LEVEL dentro dos `<...>` pode ser dividido no lugar errado. Como
  STRUCT/ARRAY já são inteiramente fora de escopo (nunca "suportados" de verdade), isso é uma
  limitação de parsing documentada, não uma corrupção silenciosa de algo que deveria funcionar.
- **`CREATE [OR REPLACE] TABLE [IF NOT EXISTS]`** — ambos aceitos na LEITURA (nunca simultâneos, mas
  o parser não valida essa exclusão mútua — quem gera SQL inválido recebe erro do BigQuery de
  verdade, não deste parser). O RENDERER sempre emite `CREATE TABLE` puro: nunca `OR REPLACE`
  (destrutivo por padrão — dropar dados de tabela existente nunca deveria ser o comportamento
  automático) nem `IF NOT EXISTS` (mesma escolha de "forma mais simples/portável" de dialects/
  oracle.py e dialects/sqlserver.py).
- **`CREATE [OR REPLACE] VIEW`** — `OR REPLACE` confirmado suportado; `IF NOT EXISTS` pra view NÃO
  foi encontrado confirmado na documentação oficial consultada (só documentado pra TABLE) — aceito
  na leitura por robustez/defensividade (não corrompe nada, só reconhece e descarta a cláusula), mas
  documentado aqui como INCERTO, nunca apresentado como fato verificado. O RENDERER sempre emite
  `CREATE OR REPLACE VIEW` (idiomático e comum em pipelines analíticos — redefinir view é seguro,
  diferente de `OR REPLACE TABLE`, que apaga dados).
- **`PARTITION BY`/`CLUSTER BY`/`OPTIONS(...)` finais no `CREATE TABLE`** — detalhe de armazenamento
  físico sem campo correspondente na IR (mesmo princípio já usado em dialects/mysql.py pra
  `ENGINE=`/`DEFAULT CHARSET=` e dialects/sqlserver.py pra `CLUSTERED`/`NONCLUSTERED`): reconhecido e
  descartado silenciosamente na leitura (ver `_split_table_body_and_trailer`), nunca gerado na
  escrita. Diferente dos outros dois casos (uma palavra-chave sem parênteses), aqui foi preciso um
  scanner de profundidade de parênteses de verdade (não regex guloso) porque o conteúdo descartado
  pode ter parênteses próprios (`OPTIONS(...)`) DEPOIS do `)` de fechamento da lista de colunas — um
  `(.*)\\)\\s*$` guloso simples (usado pelos outros dialetos) cortaria no parêntese errado.
- **Procedural (`CREATE FUNCTION`/`CREATE TABLE FUNCTION`/`CREATE PROCEDURE`/`CREATE MATERIALIZED
  VIEW`)**: mesmo tratamento REVIEW_REQUIRED de trigger/procedure/function em todo outro dialeto —
  reconhecido, nunca traduzido, sempre finding UNSUPPORTED_EXPRESSION. Trigger de tabela tradicional
  nem existe no BigQuery (não há o que reconhecer nessa categoria especificamente).

Fora de escopo, DE PROPÓSITO (mesmo espírito conservador do resto do projeto):
- Gramática completa de `STRUCT`/`ARRAY` aninhados, funções de tabela, scripting (`DECLARE`/`LOOP`/
  `BEGIN...END`), `CREATE SCHEMA` (dataset), `ALTER TABLE`, DML (`MERGE`/`INSERT`/`UPDATE`).
- Descompactação de `project.dataset.table` em componentes separados (ver acima).
- Migração de terminologia legada ("Legacy SQL", pré-Standard SQL) — assume-se GoogleSQL (Standard
  SQL) em toda leitura/escrita, igual à maioria absoluta do BigQuery em uso real hoje.
"""

from __future__ import annotations

import re

from ..core.ir import CheckConstraint, Column, ForeignKey, Schema, Table, UniqueConstraint, View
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

# Vocabulário BigQuery -> CanonicalType, MENOS NUMERIC/BIGNUMERIC/STRING/BYTES/GEOGRAPHY (precisam de
# lógica condicional — precisão/escala, comprimento, ou finding especial — ver `_parse_column`) e
# MENOS ARRAY/STRUCT (sem forma de palavra única, ver `_parse_column`).
_BIGQUERY_TYPE_MAP = {
    # INT64 é o ÚNICO tipo inteiro real do BigQuery — todo alias colapsa nele, e por sua vez pra
    # CanonicalType.BIGINT (não INTEGER): ver docstring do módulo pro porquê exato (INT64 é sempre 8
    # bytes, o que corresponde exatamente à faixa de BIGINT em todo outro dialeto deste projeto).
    "INT64": CanonicalType.BIGINT,
    "INT": CanonicalType.BIGINT,
    "INTEGER": CanonicalType.BIGINT,
    "SMALLINT": CanonicalType.BIGINT,
    "BIGINT": CanonicalType.BIGINT,
    "TINYINT": CanonicalType.BIGINT,
    "BYTEINT": CanonicalType.BIGINT,
    "FLOAT64": CanonicalType.FLOAT,
    "BOOL": CanonicalType.BOOLEAN,
    "BOOLEAN": CanonicalType.BOOLEAN,
    "DATE": CanonicalType.DATE,
    "DATETIME": CanonicalType.DATETIME,
    "TIME": CanonicalType.TIME,
    # TIMESTAMP do BigQuery é SEMPRE UTC/timezone-aware (momento absoluto) — ver docstring do módulo.
    "TIMESTAMP": CanonicalType.TIMESTAMP_TZ,
    # Tipo nativo estável (GA) — diferente do JSON do Oracle (só 21c+), o renderer AQUI emite JSON
    # normalmente (ver _CANONICAL_TO_BIGQUERY), sem a ressalva de "banco-destino pode ser versão
    # antiga sem isso" que existe pro Oracle.
    "JSON": CanonicalType.JSON,
}

_CREATE_TABLE_HEADER_RE = re.compile(
    r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([\w.\-]+)`?\s*(\(.*)$",
    re.IGNORECASE | re.DOTALL,
)
_CREATE_VIEW_RE = re.compile(
    # `IF NOT EXISTS` pra view: aceito na leitura por robustez, mas SEM confirmação oficial
    # encontrada de que essa forma realmente existe pra CREATE VIEW no BigQuery (ver docstring do
    # módulo) — por isso nunca é emitido pelo renderer (que sempre usa CREATE OR REPLACE VIEW).
    r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?VIEW\s+(?:IF\s+NOT\s+EXISTS\s+)?`?([\w.\-]+)`?\s+AS\s+(.*)$",
    re.IGNORECASE | re.DOTALL,
)
# CREATE VECTOR INDEX / CREATE SEARCH INDEX: construtos DDL reais do BigQuery, mas especializados
# (busca por similaridade vetorial / full-text) — NÃO são um índice secundário genérico equivalente
# ao `Index` da IR. Reconhecidos explicitamente pra não virar "statement desconhecido" genérico (ver
# docstring do módulo), mas nunca traduzidos.
_VECTOR_OR_SEARCH_INDEX_RE = re.compile(r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(VECTOR|SEARCH)\s+INDEX\b", re.IGNORECASE)
# Procedural/scripting: mesmo tratamento REVIEW_REQUIRED de trigger/procedure/function nos outros
# dialetos (ver docstring do módulo). "TABLE FUNCTION" tem que vir ANTES de "FUNCTION" sozinho no
# grupo de alternativas pra casar `CREATE TABLE FUNCTION ...` (que contém a palavra TABLE, mas não é
# uma CREATE TABLE de verdade — o header regex de CREATE TABLE não bate nisso de qualquer forma,
# porque exige `(` logo após o identificador, e aqui vem outro identificador no meio).
_PROCEDURAL_RE = re.compile(
    r"^\s*CREATE\s+(?:OR\s+REPLACE\s+)?(?:TEMP\s+|TEMPORARY\s+)?"
    r"(TABLE\s+FUNCTION|FUNCTION|PROCEDURE|MATERIALIZED\s+VIEW)\b",
    re.IGNORECASE,
)
_TYPE_WITH_ARGS_RE = re.compile(r"^(\w+)\s*(?:\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\))?$", re.IGNORECASE)
_NOT_ENFORCED_RE = re.compile(r"\s+NOT\s+ENFORCED\s*$", re.IGNORECASE)
# FOREIGN KEY em linha própria (nível de tabela), com CONSTRAINT nomeado opcional (PRIMARY KEY não
# pode ser nomeada no BigQuery — só FOREIGN KEY pode, ver docstring do módulo).
_TABLE_FK_RE = re.compile(
    r"^(?:CONSTRAINT\s+`?(\w+)`?\s+)?FOREIGN\s+KEY\s*\(([^)]*)\)\s*REFERENCES\s+`?([\w.\-]+)`?\s*\(([^)]*)\)"
    r"(?:\s+NOT\s+ENFORCED)?\s*$",
    re.IGNORECASE,
)
# FOREIGN KEY em linha de tabela pode vir prefixada por `CONSTRAINT nome` (em vez de começar direto
# com `FOREIGN KEY`) — usado só pra decidir se um item de coluna cai no branch de FK ou de coluna
# comum (ver `_parse_table_body`), o parsing de verdade é feito por `_TABLE_FK_RE` acima.
_CONSTRAINT_FK_PREFIX_RE = re.compile(r"^CONSTRAINT\s+\S+\s+FOREIGN\s+KEY\b", re.IGNORECASE)
# REFERENCES em linha, direto numa definição de coluna (forma idiomática do BigQuery pra FK de uma
# coluna só — ver os exemplos oficiais na docstring do módulo, ex:
# `sales_customer STRING REFERENCES mydataset.customer(customer_name) NOT ENFORCED`). Nenhum outro
# dialeto deste projeto usa essa forma inline (todos exigem `FOREIGN KEY(...) REFERENCES ...` mesmo
# pra uma coluna só), então essa detecção roda à parte de `_parse_column` (ver `_parse_table_body`).
_INLINE_REFERENCES_RE = re.compile(
    r"\bREFERENCES\s+`?([\w.\-]+)`?\s*\(\s*`?(\w+)`?\s*\)(?:\s+NOT\s+ENFORCED)?",
    re.IGNORECASE,
)


def _strip_identifier(value: str) -> str:
    # SÓ crase — aspas duplas em GoogleSQL delimitam STRING LITERAL, não identificador (ver docstring
    # do módulo). Aceitar aspas duplas aqui seria inventar uma leniência sem correspondência real na
    # sintaxe do BigQuery, diferente de Oracle/Postgres/SQL Server (onde aspas/colchetes são mesmo
    # formas alternativas válidas de quoting de identificador).
    return value.strip(" `")


def _strip_not_enforced(text: str) -> str:
    return _NOT_ENFORCED_RE.sub("", text.strip())


def _split_table_body_and_trailer(remainder: str) -> str:
    """A partir do texto que começa em `(` logo após `CREATE TABLE nome`, isola só o conteúdo entre
    os parênteses TOP-LEVEL da lista de colunas — descartando qualquer cláusula de armazenamento
    físico que venha DEPOIS do `)` de fechamento (`PARTITION BY ...`/`CLUSTER BY ...`/`OPTIONS(...)`,
    ver docstring do módulo). Diferente de Oracle/SQL Server/Postgres/MySQL (cujo `CREATE TABLE`
    sempre termina logo no `)` de fechamento da lista de colunas), o BigQuery real quase sempre tem
    essas cláusulas na MESMA statement — um regex guloso simples (`(.*)\\)\\s*$`, usado pelos outros
    dialetos) cortaria no `)` ERRADO (o de `OPTIONS(...)`, por exemplo, não o da lista de colunas).
    Por isso precisa de um scanner de profundidade de parênteses de verdade aqui."""
    remainder = remainder.strip()
    if not remainder.startswith("("):
        return remainder
    depth = 0
    quote_char: str | None = None
    for i, ch in enumerate(remainder):
        if quote_char:
            if ch == quote_char:
                quote_char = None
        elif ch in ("'", '"', "`"):
            quote_char = ch
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return remainder[1:i]
    return remainder[1:]


def _parse_column(item: str) -> tuple[Column | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    tokens = item.strip().split(None, 2)
    if len(tokens) < 2:
        return None, [ParseFinding(Ambiguity.UNRECOGNIZED_DDL, item, "Definição de coluna incompleta.")]
    name = _strip_identifier(tokens[0])
    type_str = tokens[1]
    rest = tokens[2] if len(tokens) > 2 else ""

    # ARRAY<...>/STRUCT<...>: sem equivalente canônico nenhum (ver docstring do módulo) — tratados
    # por inteiro, sem tentar separar "tipo" de "modificadores" (não há como, com segurança, achar
    # onde o `<...>` fecha sem um scanner de profundidade de ângulos dedicado, que não vale a pena
    # construir pra um tipo que já é inteiramente fora de escopo).
    combined_upper = f"{type_str} {rest}".upper()
    if combined_upper.startswith("ARRAY") or combined_upper.startswith("STRUCT"):
        findings.append(
            ParseFinding(
                Ambiguity.UNSUPPORTED_TYPE,
                type_str,
                f"Tipo '{type_str}' (ARRAY/STRUCT) não tem equivalente na IR canônica (sem coleções/"
                "tipos compostos) — assumido TEXT; modificadores após o tipo (ex: NOT NULL) não são "
                "analisados neste caso, ver docstring do módulo.",
            )
        )
        return Column(name=name, type=CanonicalType.TEXT), findings

    # Defesa contra espaço entre o nome do tipo e os parênteses de argumento (ex: "NUMERIC (10, 2)"
    # em vez de "NUMERIC(10,2)") — mesma técnica defensiva de dialects/sqlserver.py.
    if "(" in rest and ")" in rest and not type_str.endswith(")"):
        combined = f"{type_str} {rest}".strip()
        m2 = re.match(r"^(\w+)\s*\(\s*(\d+)\s*(?:,\s*(\d+)\s*)?\)\s*(.*)$", combined, re.IGNORECASE)
        if m2:
            type_str = f"{m2.group(1)}({m2.group(2)}{',' + m2.group(3) if m2.group(3) else ''})"
            rest = m2.group(4)

    base_match = _TYPE_WITH_ARGS_RE.match(type_str.strip())
    length = precision = scale = None
    if not base_match:
        canonical = CanonicalType.TEXT
        findings.append(
            ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{type_str}' não reconhecido — assumido TEXT.")
        )
    else:
        base = base_match.group(1).upper()
        if base in ("NUMERIC", "BIGNUMERIC"):
            # A IR não distingue NUMERIC de BIGNUMERIC (só uma faixa de precisão/escala mais ampla) —
            # ambos colapsam em CanonicalType.NUMERIC, ver docstring do módulo pros limites exatos.
            canonical = CanonicalType.NUMERIC
            precision = int(base_match.group(2)) if base_match.group(2) else None
            scale = int(base_match.group(3)) if base_match.group(3) else None
        elif base == "STRING":
            # "Parameterized data type" real e ENFORÇADO (verificado — ver docstring do módulo), não
            # apenas documentação: STRING(L) vira VARCHAR com length de verdade; STRING bare (de
            # longe a forma mais comum) vira TEXT (sem limite).
            if base_match.group(2):
                canonical = CanonicalType.VARCHAR
                length = int(base_match.group(2))
            else:
                canonical = CanonicalType.TEXT
        elif base == "BYTES":
            canonical = CanonicalType.BINARY
            # Comprimento de BYTES(n) descartado de propósito — BINARY não carrega length na IR
            # (TYPES_WITH_LENGTH só cobre VARCHAR), mesma convenção do RAW(n) do Oracle.
        elif base == "GEOGRAPHY":
            canonical = CanonicalType.TEXT
            findings.append(
                ParseFinding(
                    Ambiguity.UNSUPPORTED_TYPE,
                    type_str,
                    "Tipo 'GEOGRAPHY' não tem equivalente na IR canônica (sem tipo geoespacial) — "
                    "assumido TEXT.",
                )
            )
        else:
            canonical = _BIGQUERY_TYPE_MAP.get(base)
            if canonical is None:
                canonical = CanonicalType.TEXT
                findings.append(
                    ParseFinding(Ambiguity.UNSUPPORTED_TYPE, type_str, f"Tipo '{base}' não mapeado — assumido TEXT.")
                )

    upper_rest = rest.upper()
    nullable = "NOT NULL" not in upper_rest
    primary_key = "PRIMARY KEY" in upper_rest
    # BigQuery não tem NENHUM mecanismo de auto-incremento/identity/sequence (ver docstring do
    # módulo) — uma coluna BigQuery real nunca tem essa flag, então o parser nunca a define como True
    # (só o RENDERER pode ter que LIDAR com auto_increment=True, quando o Schema em memória veio de
    # outro dialeto — ver BigQueryRenderer.render_schema).
    auto_increment = False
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
            cols_txt = strip_outer_parens(_strip_not_enforced(stripped[len("PRIMARY KEY") :].strip()))
            for cname in (_strip_identifier(c) for c in cols_txt.split(",")):
                col = next((c for c in columns if c.name == cname), None)
                if col:
                    col.primary_key = True
        elif starts_with_ddl_keyword(upper, "FOREIGN KEY") or _CONSTRAINT_FK_PREFIX_RE.match(upper):
            m = _TABLE_FK_RE.match(stripped)
            if m:
                fk_name, cols_txt, ref_table, ref_cols_txt = m.groups()
                fks.append(
                    ForeignKey(
                        name=_strip_identifier(fk_name) if fk_name else None,
                        columns=[_strip_identifier(c) for c in cols_txt.split(",")],
                        ref_table=_strip_identifier(ref_table),
                        ref_columns=[_strip_identifier(c) for c in ref_cols_txt.split(",")],
                        on_delete=None,
                        on_update=None,
                    )
                )
            else:
                findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stripped, "FOREIGN KEY não reconhecida."))
        elif starts_with_ddl_keyword(upper, "UNIQUE"):
            # BigQuery não tem constraint UNIQUE na gramática (verificado, ver docstring do módulo) —
            # aceito na LEITURA por robustez/defensividade (pode vir de schema portado de outro
            # dialeto colado à mão), guardado normalmente na IR, mas o renderer NUNCA emite isso de
            # volta (ver BigQueryRenderer.render_schema) — sempre finding, nunca fabricado.
            cols_txt = strip_outer_parens(stripped[len("UNIQUE") :].strip())
            uniques.append(UniqueConstraint(name=None, columns=[_strip_identifier(c) for c in cols_txt.split(",")]))
        elif starts_with_ddl_keyword(upper, "CHECK"):
            # Mesmo tratamento do UNIQUE: BigQuery não suporta CHECK (verificado) — aceito e guardado
            # na leitura, nunca renderizado de volta sem finding.
            expr = strip_outer_parens(stripped[len("CHECK") :].strip())
            checks.append(CheckConstraint(name=None, expression=expr))
        else:
            col, col_findings = _parse_column(stripped)
            findings.extend(col_findings)
            if col:
                columns.append(col)
                # Forma inline de FK de uma coluna só, idiomática do BigQuery (ver docstring do
                # módulo e _INLINE_REFERENCES_RE) — não existe em nenhum outro dialeto deste projeto,
                # detectada separadamente de _parse_column (que só sabe devolver uma Column).
                ref_m = _INLINE_REFERENCES_RE.search(stripped)
                if ref_m:
                    fks.append(
                        ForeignKey(
                            name=None,
                            columns=[col.name],
                            ref_table=_strip_identifier(ref_m.group(1)),
                            ref_columns=[_strip_identifier(ref_m.group(2))],
                            on_delete=None,
                            on_update=None,
                        )
                    )

    return columns, fks, uniques, checks, findings


class BigQueryParser(DialectParser):
    name = "bigquery"

    def parse(self, sql: str) -> ParseResult:
        schema = Schema()
        findings: list[ParseFinding] = []

        for stmt in split_statements(sql):
            m = _CREATE_TABLE_HEADER_RE.match(stmt)
            if m:
                table_name = _strip_identifier(m.group(1))
                body = _split_table_body_and_trailer(m.group(2))
                columns, fks, uniques, checks, body_findings = _parse_table_body(body)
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
                schema.views.append(View(name=_strip_identifier(m.group(1)), query=m.group(2).strip()))
                continue

            m_idx = _VECTOR_OR_SEARCH_INDEX_RE.match(stmt)
            if m_idx:
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        f"CREATE {m_idx.group(1).upper()} INDEX é um construto especializado (busca "
                        "vetorial/full-text), não um índice secundário tradicional — sem conceito "
                        "correspondente na IR (Index), não convertido.",
                    )
                )
                continue

            m_proc = _PROCEDURAL_RE.match(stmt)
            if m_proc:
                findings.append(
                    ParseFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        stmt,
                        f"CREATE {m_proc.group(1).upper()} não é convertido automaticamente (corpo "
                        "procedural/derivado é específico do dialeto de origem).",
                    )
                )
                continue

            findings.append(
                ParseFinding(Ambiguity.UNRECOGNIZED_DDL, stmt, "Statement não reconhecido pelo parser BigQuery.")
            )

        return ParseResult(schema=schema, findings=findings)


# Fallback de tipos canônicos -> BigQuery pros que NÃO precisam de lógica condicional (comprimento,
# precisão/escala, bucketing) — VARCHAR/TEXT/NUMERIC/INTEGER-family/ENUM são resolvidos em
# `_render_column` antes de cair aqui (ver comentários lá).
_CANONICAL_TO_BIGQUERY = {
    CanonicalType.FLOAT: "FLOAT64",
    CanonicalType.BOOLEAN: "BOOL",
    CanonicalType.DATE: "DATE",
    CanonicalType.TIME: "TIME",
    CanonicalType.DATETIME: "DATETIME",
    CanonicalType.TIMESTAMP_TZ: "TIMESTAMP",
    CanonicalType.JSON: "JSON",
    # Sem tipo UUID nativo — STRING é a forma idiomática (GENERATE_UUID() retorna STRING). 36 é o
    # comprimento de um UUID canônico em texto (8-4-4-4-12 + hífens), mesma lógica do VARCHAR2(36) do
    # Oracle.
    CanonicalType.UUID: "STRING(36)",
    CanonicalType.BINARY: "BYTES",
}

# Limites REAIS verificados (ver docstring do módulo): NUMERIC vai até 38 dígitos de
# precisão/9 de escala; além disso, só BIGNUMERIC (faixa maior) acomoda.
_NUMERIC_MAX_PRECISION = 38
_NUMERIC_MAX_SCALE = 9


def _numeric_type_sql(col: Column) -> str:
    """NUMERIC(p,s) ou BIGNUMERIC(p,s) conforme os limites reais de cada tipo — nunca um chute, só
    escolhe o tipo concreto que efetivamente acomoda a precisão/escala pedidas (mesmo princípio do
    `_numeric_base_type` de dialects/oracle.py)."""
    if col.precision is None:
        return "NUMERIC"
    args = f"{col.precision}{',' + str(col.scale) if col.scale else ''}"
    scale = col.scale or 0
    if col.precision <= _NUMERIC_MAX_PRECISION and scale <= _NUMERIC_MAX_SCALE:
        return f"NUMERIC({args})"
    return f"BIGNUMERIC({args})"


def _q(name: str) -> str:
    """Quota `name` com backtick SE colidir com palavra reservada — sem isso, BigQuery recusa a
    coluna/tabela com erro de sintaxe real (mesmo bug real achado migrando o schema de produção da
    SiteFactory, ver dialects/mysql.py)."""
    return quote_identifier_if_reserved(name, "`")


def _render_column(col: Column, is_single_pk: bool) -> str:
    if col.type == CanonicalType.VARCHAR:
        # VARCHAR sem length (ex: vindo de outro dialeto sem tamanho explícito) renderiza como
        # STRING puro (sem parâmetro) — ao reparsear volta como TEXT, não VARCHAR (mesma razão
        # documentada em dialects/sqlserver.py pra NVARCHAR(MAX): perde a distinção VARCHAR-sem-
        # tamanho vs TEXT, mas dá um roundtrip ESTÁVEL, nunca oscilante).
        type_sql = f"STRING({col.length})" if col.length else "STRING"
    elif col.type == CanonicalType.TEXT:
        type_sql = "STRING"
    elif col.type == CanonicalType.NUMERIC:
        type_sql = _numeric_type_sql(col)
    elif col.type in (CanonicalType.INTEGER, CanonicalType.SMALLINT, CanonicalType.BIGINT):
        # Todo tipo inteiro canônico colapsa em INT64 — ver docstring do módulo (BigQuery só tem UM
        # tipo inteiro de verdade).
        type_sql = "INT64"
    elif col.type == CanonicalType.ENUM:
        # Sem tipo ENUM nativo, e sem CHECK pra emular a restrição de valores (BigQuery não suporta
        # CHECK, ver docstring do módulo) — diferente de Oracle/SQL Server/MySQL/Postgres (que
        # emulam ENUM com "coluna + CHECK IN (...)"), aqui só a coluna STRING sai; a restrição de
        # valores em si é perdida e reportada via finding dedicado em
        # BigQueryRenderer.render_schema (não aqui, mesmo padrão de "checagem inline no loop de
        # render" já usado em dialects/oracle.py pro TIME sem tipo nativo).
        max_len = max((len(v) for v in col.enum_values), default=1)
        type_sql = f"STRING({max_len})"
    else:
        type_sql = _CANONICAL_TO_BIGQUERY.get(col.type, "STRING")

    parts = [_q(col.name), type_sql]
    if col.primary_key and is_single_pk:
        # NOT ENFORCED é obrigatório no destino (verificado, ver docstring do módulo) — sempre
        # emitido, nunca omitido, mesmo que o schema de origem não tivesse essa noção.
        parts.append("PRIMARY KEY NOT ENFORCED")
    if not col.nullable and not col.primary_key:
        parts.append("NOT NULL")
    # UNIQUE nunca é emitido aqui (ver finding dedicado em render_schema) — BigQuery não tem esse
    # conceito na gramática, em nenhuma forma.
    if col.default is not None:
        parts.append(f"DEFAULT {col.default}")
    return " ".join(parts)


class BigQueryRenderer(DialectRenderer):
    name = "bigquery"

    def render_schema(self, schema: Schema) -> RenderResult:
        statements: list[str] = []
        findings: list[RenderFinding] = []

        for table in schema.tables:
            pk_cols = table.primary_key_columns
            # PK de uma coluna só: inline (`col TYPE PRIMARY KEY NOT ENFORCED`, forma idiomática dos
            # exemplos oficiais). PK composta (2+ colunas): cláusula de tabela separada
            # (`PRIMARY KEY (a,b) NOT ENFORCED`) — nunca duas cláusulas `PRIMARY KEY` inline em
            # colunas diferentes (isso definiria DUAS PKs de uma coluna só, conflitantes, não uma PK
            # composta — SQL inválido).
            single_pk = pk_cols[0] if len(pk_cols) == 1 else None
            lines: list[str] = []

            for c in table.columns:
                lines.append(_render_column(c, is_single_pk=(c.name == single_pk)))
                if c.auto_increment:
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"Coluna '{c.name}': BigQuery não tem NENHUM mecanismo de auto-incremento/"
                            "identity/sequence — comportamento descartado, coluna renderizada sem ele "
                            "(geração de valor via GENERATE_UUID()/ROW_NUMBER() é responsabilidade da "
                            "aplicação, fora do escopo de DDL); requer revisão manual.",
                        )
                    )
                if c.unique:
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"Coluna '{c.name}': BigQuery não suporta constraint UNIQUE — modificador "
                            "omitido, unicidade não é garantida pelo banco.",
                        )
                    )
                if c.type == CanonicalType.ENUM:
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"Coluna '{c.name}': BigQuery não suporta CHECK constraints — a restrição "
                            "de valores do ENUM não pode ser aplicada no banco; apenas o tipo STRING "
                            "de base é renderizado, sem a validação da lista de valores.",
                        )
                    )

            if len(pk_cols) > 1:
                lines.append(f"PRIMARY KEY ({','.join(_q(c) for c in pk_cols)}) NOT ENFORCED")

            for fk in table.foreign_keys:
                cols = ",".join(_q(c) for c in fk.columns)
                ref_cols = ",".join(_q(c) for c in fk.ref_columns)
                prefix = f"CONSTRAINT {fk.name} " if fk.name else ""
                lines.append(f"{prefix}FOREIGN KEY({cols}) REFERENCES {_q(fk.ref_table)}({ref_cols}) NOT ENFORCED")
                if fk.on_delete:
                    # Limitação real e definitiva do BigQuery: FK não tem cláusula ON DELETE NENHUMA
                    # (nem ON UPDATE, ver abaixo) — nunca fabricar uma cláusula que não existe na
                    # gramática, só avisar e omitir (mesmo princípio do ON UPDATE do Oracle, só que
                    # aqui é AMBAS as ações que faltam, não só uma).
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"FK '{fk.name or cols}': BigQuery não tem cláusula ON DELETE em foreign "
                            f"keys — ação '{fk.on_delete}' omitida (a constraint já é NOT ENFORCED de "
                            "qualquer forma, mas a cláusula nem existe na gramática); requer revisão "
                            "manual.",
                        )
                    )
                if fk.on_update:
                    findings.append(
                        RenderFinding(
                            Ambiguity.UNSUPPORTED_EXPRESSION,
                            table.name,
                            f"FK '{fk.name or cols}': BigQuery não tem cláusula ON UPDATE em foreign "
                            f"keys — ação '{fk.on_update}' omitida (mesma limitação do ON DELETE); "
                            "requer revisão manual.",
                        )
                    )

            for uq in table.unique_constraints:
                findings.append(
                    RenderFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        table.name,
                        f"UNIQUE({','.join(uq.columns)}): BigQuery não suporta constraint UNIQUE — "
                        "omitida inteiramente, nenhuma cláusula equivalente é emitida.",
                    )
                )

            for chk in table.check_constraints:
                findings.append(
                    RenderFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        table.name,
                        f"CHECK({chk.expression}): BigQuery não suporta CHECK constraints em CREATE "
                        "TABLE — omitida inteiramente; validação precisa ser feita pela aplicação.",
                    )
                )

            # Sempre CREATE TABLE puro: nunca OR REPLACE (destrutivo por padrão) nem IF NOT EXISTS
            # (ver docstring do módulo).
            statements.append(f"CREATE TABLE {_q(table.name)} (\n  " + ",\n  ".join(lines) + "\n)")

            for idx in table.indexes:
                # BigQuery não tem índice secundário tradicional em NENHUMA forma (ver docstring do
                # módulo) — nunca gerar CREATE INDEX (seria SQL inválido no destino), só avisar e
                # omitir.
                findings.append(
                    RenderFinding(
                        Ambiguity.UNSUPPORTED_EXPRESSION,
                        table.name,
                        f"Índice '{idx.name}' não renderizado — BigQuery não tem conceito de índice "
                        "secundário tradicional (sem CREATE INDEX em nenhuma forma). PARTITION BY/"
                        "CLUSTER BY existem mas são hints de layout físico estruturalmente diferentes "
                        "(não aceleram lookup por igualdade da mesma forma que um índice B-tree), fora "
                        "do escopo do conceito Index da IR — índice descartado, requer revisão manual "
                        "(considerar PARTITION BY/CLUSTER BY manualmente se fizer sentido pro caso de "
                        "uso).",
                    )
                )

        for view in schema.views:
            # Sempre CREATE OR REPLACE VIEW — idiomático e seguro (redefinir view não apaga dados,
            # diferente de OR REPLACE TABLE, ver docstring do módulo).
            statements.append(f"CREATE OR REPLACE VIEW {_q(view.name)} AS {view.query}")

        for trigger in schema.triggers:
            findings.append(
                RenderFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    trigger.name,
                    "Trigger não renderizado — corpo procedural é específico do dialeto de origem "
                    "(BigQuery também não tem trigger de tabela tradicional).",
                )
            )

        return RenderResult(sql=";\n\n".join(statements) + (";" if statements else ""), findings=findings)


register_parser("bigquery", BigQueryParser())
register_renderer("bigquery", BigQueryRenderer())
