"""Utilitários de split de texto SQL respeitando parênteses e aspas — usados por TODO dialeto pra
separar statements (`;`) e itens de coluna dentro de um `CREATE TABLE(...)` (`,`). Não é um
tokenizer/parser SQL completo (não entende gramática, só profundidade de parênteses e strings) —
o suficiente pra dividir texto corretamente sem cortar no meio de uma expressão como
`CHECK(price >= 0 AND price <= 1000)` ou um default `DEFAULT 'a, b'`.
"""

from __future__ import annotations

import re


def _split_respecting_parens_and_quotes(text: str, sep: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    quote_char: str | None = None
    current: list[str] = []
    i = 0
    while i < len(text):
        ch = text[i]
        if quote_char:
            current.append(ch)
            if ch == quote_char:
                # aspa duplicada dentro de string ('' ou "") = escape, não fecha a string
                if i + 1 < len(text) and text[i + 1] == quote_char:
                    current.append(text[i + 1])
                    i += 1
                else:
                    quote_char = None
        elif ch in ("'", '"'):
            quote_char = ch
            current.append(ch)
        elif ch == "(":
            depth += 1
            current.append(ch)
        elif ch == ")":
            depth -= 1
            current.append(ch)
        elif ch == sep and depth == 0:
            parts.append("".join(current))
            current = []
        else:
            current.append(ch)
        i += 1
    if current:
        parts.append("".join(current))
    return [p.strip() for p in parts if p.strip()]


def _strip_comments(text: str) -> str:
    """Remove comentários SQL (`-- até fim de linha` e `/* bloco */`) respeitando aspas -- sem
    isso, um comentário contendo `;` cortaria um statement no lugar errado, e um comentário
    imediatamente antes do primeiro `CREATE TABLE` fazia TODO dialeto (o regex de cada um ancora
    no início do texto já stripado) não reconhecer o statement nenhum (achado construindo os
    projetos de demonstração em `demos/` -- nenhum teste antes tinha SQL com comentário líder)."""
    result: list[str] = []
    quote_char: str | None = None
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if quote_char:
            result.append(ch)
            if ch == quote_char:
                if i + 1 < n and text[i + 1] == quote_char:
                    result.append(text[i + 1])
                    i += 2
                    continue
                quote_char = None
            i += 1
            continue
        if ch in ("'", '"'):
            quote_char = ch
            result.append(ch)
            i += 1
            continue
        if ch == "-" and i + 1 < n and text[i + 1] == "-":
            newline = text.find("\n", i)
            i = newline if newline != -1 else n
            continue
        if ch == "/" and i + 1 < n and text[i + 1] == "*":
            end = text.find("*/", i + 2)
            i = (end + 2) if end != -1 else n
            continue
        result.append(ch)
        i += 1
    return "".join(result)


def split_statements(sql: str) -> list[str]:
    """Separa um script em statements individuais por `;` no nível 0 de parênteses/aspas.
    Comentários são removidos antes do split (ver `_strip_comments`)."""
    return _split_respecting_parens_and_quotes(_strip_comments(sql), ";")


def split_top_level_commas(text: str) -> list[str]:
    """Separa por `,` no nível 0 — usado pra dividir os itens dentro de `CREATE TABLE nome(...)`."""
    return _split_respecting_parens_and_quotes(text, ",")


def strip_outer_parens(text: str) -> str:
    text = text.strip()
    if text.startswith("(") and text.endswith(")"):
        return text[1:-1].strip()
    return text


_KEYWORD_BOUNDARY_CACHE: dict[str, re.Pattern[str]] = {}


def starts_with_ddl_keyword(text: str, keyword: str) -> bool:
    """Verifica se `text` (ja em maiusculas) comeca com a palavra-chave de constraint `keyword`
    (ex: "CHECK", "UNIQUE", "PRIMARY KEY") seguida de fronteira de palavra real (espaco, `(`, ou
    fim da string) — nunca so prefixo textual puro (`str.startswith`). Bug real encontrado
    migrando um schema de producao de verdade (157 tabelas): uma coluna chamada `checked_in_at`
    virava maiusculo `CHECKED_IN_AT`, que `"CHECKED_IN_AT".startswith("CHECK")` reconhecia como
    inicio de uma clausula CHECK de tabela — o resto do nome da coluna (`ED_IN_AT`) virava a
    'expressao' do CHECK, corrompendo o schema inteiro silenciosamente. Mesmo risco real pra
    colunas como `unique_id`/`unique_code` contra o prefixo UNIQUE. Usado em todos os 10 dialetos
    relacionais (sqlite/postgres/mysql/oracle/sqlserver/db2/duckdb/snowflake/bigquery/redshift)."""
    pattern = _KEYWORD_BOUNDARY_CACHE.get(keyword)
    if pattern is None:
        pattern = re.compile(r"^" + re.escape(keyword) + r"(?=[\s(]|$)")
        _KEYWORD_BOUNDARY_CACHE[keyword] = pattern
    return pattern.match(text) is not None


_ALTER_TABLE_ADD_COLUMN_RE = re.compile(
    r'ALTER\s+TABLE\s+["\'`\[]?(\w+)["\'`\]]?\s+ADD\s+(?:COLUMN\s+)?'
    r"(?!CONSTRAINT\b|PRIMARY\b|FOREIGN\b|UNIQUE\b|CHECK\b)(.+)",
    re.IGNORECASE | re.DOTALL,
)


def parse_alter_table_add_column(stmt: str) -> tuple[str, str] | None:
    """Reconhece `ALTER TABLE nome ADD [COLUMN] definicao` — a variante de evolução de schema mais
    comum em qualquer dialeto SQL real (`ADD CONSTRAINT`/`ADD PRIMARY KEY`/etc. são EXCLUÍDOS de
    propósito via negative lookahead, nunca tratados como definição de coluna por engano — ficam
    como `ParseFinding` honesto de "não reconhecido", mesmo princípio de nunca fingir suporte que
    não existe). Devolve `(nome_tabela, texto_da_definição_da_coluna)` ou `None`. Usado por todos
    os 10 dialetos relacionais, cada um reaproveitando seu próprio `_parse_column` já existente —
    nenhuma lógica de tipo/constraint duplicada aqui."""
    m = _ALTER_TABLE_ADD_COLUMN_RE.match(stmt.strip())
    if not m:
        return None
    return m.group(1), m.group(2).strip()


# Palavras reservadas ANSI SQL-92/SQL:2003 (o núcleo estável, comum a praticamente todo motor SQL
# real) mais um punhado de nomes de coluna comuns que colidem na prática (achado real: SiteFactory,
# um schema de produção de 157 tabelas de verdade, tinha colunas chamadas `key` e `read`). Lista
# deliberadamente conservadora (prefere quotar demais — inofensivo — a quotar de menos, que gera
# erro de sintaxe real no destino, exatamente o bug que motivou isto). Compartilhada por todos os 10
# dialetos relacionais; cada um só escolhe o CARACTERE de quoting certo (backtick/aspas duplas/
# colchetes), a lista de palavras é a mesma em todos.
RESERVED_IDENTIFIERS = frozenset(
    {
        "ADD", "ALL", "ALTER", "AND", "ANY", "AS", "ASC", "BEGIN", "BETWEEN", "BY", "CASCADE",
        "CASE", "CAST", "CHECK", "COLLATE", "COLUMN", "COMMIT", "CONSTRAINT", "CREATE", "CROSS",
        "CURRENT", "CURRENT_DATE", "CURRENT_TIME", "CURRENT_TIMESTAMP", "CURRENT_USER", "CURSOR",
        "DATABASE", "DEFAULT", "DEFERRABLE", "DELETE", "DESC", "DISTINCT", "DROP", "ELSE", "END",
        "ESCAPE", "EXCEPT", "EXISTS", "EXPLAIN", "EXTERNAL", "FALSE", "FETCH", "FOR", "FOREIGN",
        "FROM", "FULL", "FUNCTION", "GRANT", "GROUP", "HAVING", "IF", "IN", "INDEX", "INNER",
        "INSERT", "INTERSECT", "INTO", "IS", "JOIN", "KEY", "LEFT", "LIKE", "LIMIT", "LOCAL",
        "LOCK", "MATCH", "NATURAL", "NO", "NOT", "NULL", "OFFSET", "ON", "ONLY", "OR", "ORDER",
        "OUTER", "OVER", "PARTITION", "PRIMARY", "PROCEDURE", "RANGE", "READ", "REFERENCES",
        "RESTRICT", "REVOKE", "RIGHT", "ROLLBACK", "ROW", "ROWS", "SCHEMA", "SELECT", "SEQUENCE",
        "SESSION_USER", "SET", "SOME", "SYSTEM_USER", "TABLE", "TABLESPACE", "TEMPORARY", "THEN",
        "TO", "TRANSACTION", "TRIGGER", "TRUE", "TRUNCATE", "UNION", "UNIQUE", "UNKNOWN", "UPDATE",
        "USER", "USING", "VALUES", "VIEW", "WHEN", "WHERE", "WINDOW", "WITH", "WRITE",
    }
)


def is_reserved_identifier(name: str) -> bool:
    """Verifica se `name` colide com uma palavra reservada SQL — sem isso, uma coluna real chamada
    `key`/`read`/`order`/etc. gera SQL invalido no destino (achado real migrando o schema de
    producao da SiteFactory: `message_templates.key`/`user_notifications.read` quebravam com erro
    de sintaxe 1064 no MySQL). Case-insensitive (mesma comparacao que todo motor SQL real faz pra
    palavra-chave)."""
    return name.upper() in RESERVED_IDENTIFIERS


def quote_identifier_if_reserved(name: str, quote_char: str) -> str:
    """Envolve `name` no caractere de quoting do dialeto (aspa dupla, backtick, ou colchete de
    abertura pro SQL Server — ver `quote_identifier_if_reserved_bracket` pros dois caracteres) SE
    e só se colidir com uma palavra reservada — identificadores comuns continuam saindo sem quote,
    minimizando a diferença visual pro SQL já gerado antes desta correção."""
    if is_reserved_identifier(name):
        return f"{quote_char}{name}{quote_char}"
    return name


def quote_identifier_if_reserved_bracket(name: str) -> str:
    """Mesma lógica de `quote_identifier_if_reserved`, mas pro quoting de colchetes do SQL Server
    (`[nome]` — abertura e fechamento são caracteres diferentes, não dá pra reaproveitar a versão
    de caractere único)."""
    if is_reserved_identifier(name):
        return f"[{name}]"
    return name


# Caractere de quoting de identificador por dialeto de DESTINO real (o que `compat.runtime.connect`
# de fato suporta) — usado por `migration/data_migration.py`, que gera SQL genérico sem conhecer o
# dialeto de cada lado da migração além do que a própria `Connection` carrega
# (`Connection.target_dialect`). SQL Server fica de fora do dict (usa colchete, dois caracteres
# diferentes) — tratado à parte por `quote_identifier_for_dialect`.
_DIALECT_QUOTE_CHAR = {
    "sqlite": '"',
    "postgres": '"',
    "mysql": "`",
    "duckdb": '"',
    "snowflake": '"',
    "oracle": '"',
    "db2": '"',
    "bigquery": "`",
    "redshift": '"',
}


def quote_identifier_for_dialect(name: str, dialect: str) -> str:
    """Quota `name` SE colidir com palavra reservada, escolhendo o caractere certo pro `dialect`
    de destino real. Dialeto desconhecido (ainda sem Compatibility Mode, ex: sqlserver) devolve o
    nome sem alteração — mesmo princípio de nunca aplicar uma regra que não foi verificada pra esse
    caso especificamente."""
    quote_char = _DIALECT_QUOTE_CHAR.get(dialect)
    if quote_char is None:
        return name
    return quote_identifier_if_reserved(name, quote_char)
