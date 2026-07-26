"""Testes do splitter de statements/colunas respeitando parênteses e aspas — a base de todo parser
de dialeto. Se isso quebrar, todo o resto quebra junto, por isso testado isoladamente e a fundo."""

from dbbridge.core.sql_lex import (
    is_reserved_identifier,
    quote_identifier_for_dialect,
    quote_identifier_if_reserved,
    quote_identifier_if_reserved_bracket,
    split_statements,
    split_top_level_commas,
    starts_with_ddl_keyword,
    strip_outer_parens,
)


def test_split_statements_basic():
    sql = "CREATE TABLE a(id INT); CREATE TABLE b(id INT);"
    stmts = split_statements(sql)
    assert len(stmts) == 2
    assert stmts[0].startswith("CREATE TABLE a")
    assert stmts[1].startswith("CREATE TABLE b")


def test_split_statements_ignores_semicolon_inside_parens():
    sql = "CREATE TABLE a(note TEXT DEFAULT 'a;b'); CREATE TABLE b(id INT);"
    stmts = split_statements(sql)
    assert len(stmts) == 2


def test_split_statements_ignores_semicolon_inside_quotes():
    sql = "CREATE TABLE a(note TEXT DEFAULT 'has ; semicolon');"
    stmts = split_statements(sql)
    assert len(stmts) == 1


def test_split_top_level_commas_basic():
    body = "id INT, name TEXT, price NUMERIC(10,2)"
    parts = split_top_level_commas(body)
    assert parts == ["id INT", "name TEXT", "price NUMERIC(10,2)"]


def test_split_top_level_commas_ignores_comma_inside_parens():
    body = "id INT, price NUMERIC(10,2), FOREIGN KEY(a,b) REFERENCES t(x,y)"
    parts = split_top_level_commas(body)
    assert len(parts) == 3
    assert parts[2] == "FOREIGN KEY(a,b) REFERENCES t(x,y)"


def test_split_top_level_commas_ignores_comma_inside_quotes():
    body = "name TEXT DEFAULT 'a, b, c', id INT"
    parts = split_top_level_commas(body)
    assert len(parts) == 2
    assert parts[0] == "name TEXT DEFAULT 'a, b, c'"


def test_split_handles_escaped_quote_doubling():
    """SQL usa aspas simples duplicadas ('') como escape de aspas dentro de string literal."""
    body = "name TEXT DEFAULT 'it''s here', id INT"
    parts = split_top_level_commas(body)
    assert len(parts) == 2


def test_strip_outer_parens():
    assert strip_outer_parens("(a, b, c)") == "a, b, c"
    assert strip_outer_parens("a, b, c") == "a, b, c"
    assert strip_outer_parens("  (x)  ") == "x"


def test_split_statements_strips_leading_line_comment():
    """Bug real encontrado construindo os projetos de demonstração em `demos/`: um comentário `--`
    logo antes do primeiro CREATE TABLE fazia TODO dialeto (cujo regex ancora no início do texto
    já dividido) não reconhecer o statement nenhum -- silenciosamente descartado como "não
    reconhecido", nunca testado antes porque nenhum SQL de teste começava com comentário."""
    sql = "-- comentário de cabeçalho\nCREATE TABLE t(id INT);"
    stmts = split_statements(sql)
    assert len(stmts) == 1
    assert stmts[0].startswith("CREATE TABLE t")


def test_split_statements_strips_line_comment_between_statements():
    sql = "CREATE TABLE t(id INT);\n-- comentário\nCREATE TABLE u(id INT);"
    stmts = split_statements(sql)
    assert len(stmts) == 2
    assert stmts[1].startswith("CREATE TABLE u")


def test_split_statements_ignores_semicolon_inside_line_comment():
    """Sem remover o comentário ANTES do split por `;`, um `;` dentro do comentário cortaria o
    statement no lugar errado."""
    sql = "CREATE TABLE t(id INT); -- comentário com ; um ponto-e-vírgula\nCREATE TABLE u(id INT);"
    stmts = split_statements(sql)
    assert len(stmts) == 2
    assert stmts[0].startswith("CREATE TABLE t")
    assert stmts[1].startswith("CREATE TABLE u")


def test_split_statements_strips_block_comment():
    sql = "/* comentário\nem bloco, várias linhas */\nCREATE TABLE t(id INT);"
    stmts = split_statements(sql)
    assert len(stmts) == 1
    assert stmts[0].startswith("CREATE TABLE t")


def test_split_statements_preserves_dashdash_inside_string_literal():
    """`--` dentro de uma string literal NÃO é comentário -- precisa continuar fazendo parte do
    valor, nunca ser removido por engano."""
    sql = "CREATE TABLE t(note TEXT DEFAULT 'not -- a comment');"
    stmts = split_statements(sql)
    assert len(stmts) == 1
    assert "not -- a comment" in stmts[0]


def test_starts_with_ddl_keyword_requires_word_boundary():
    """Bug real encontrado migrando um schema de producao de verdade (157 tabelas, plataforma
    SiteFactory): uma coluna chamada `checked_in_at` virava maiusculo `CHECKED_IN_AT`, que
    `str.startswith("CHECK")` reconhecia como inicio de uma clausula CHECK de tabela por engano
    (prefixo textual puro, sem checar fronteira de palavra) -- corrompia o schema inteiro
    silenciosamente em TODOS os 10 dialetos relacionais. Mesmo risco pra `unique_id`/`unique_code`
    contra o prefixo UNIQUE."""
    assert starts_with_ddl_keyword("CHECKED_IN_AT TEXT NOT NULL", "CHECK") is False
    assert starts_with_ddl_keyword("UNIQUE_CODE TEXT", "UNIQUE") is False
    assert starts_with_ddl_keyword("UNIQUENESS_SCORE REAL", "UNIQUE") is False
    # Casos positivos reais continuam reconhecidos: espaço, parêntese, ou fim de string.
    assert starts_with_ddl_keyword("CHECK(price >= 0)", "CHECK") is True
    assert starts_with_ddl_keyword("CHECK (price >= 0)", "CHECK") is True
    assert starts_with_ddl_keyword("UNIQUE(email)", "UNIQUE") is True
    assert starts_with_ddl_keyword("UNIQUE (email)", "UNIQUE") is True
    assert starts_with_ddl_keyword("PRIMARY KEY(id)", "PRIMARY KEY") is True
    assert starts_with_ddl_keyword("FOREIGN KEY(a) REFERENCES b(a)", "FOREIGN KEY") is True


def test_is_reserved_identifier_case_insensitive():
    """Bug real encontrado migrando o schema de produção da SiteFactory (157 tabelas): colunas
    chamadas `key`/`read` são palavras reservadas SQL — sem quoting, o destino recusa com erro de
    sintaxe real (confirmado contra um MySQL de verdade)."""
    assert is_reserved_identifier("key") is True
    assert is_reserved_identifier("KEY") is True
    assert is_reserved_identifier("Key") is True
    assert is_reserved_identifier("read") is True
    assert is_reserved_identifier("order") is True
    assert is_reserved_identifier("group") is True
    # nomes comuns, nao reservados -- nunca quotados por engano
    assert is_reserved_identifier("name") is False
    assert is_reserved_identifier("email") is False
    assert is_reserved_identifier("status") is False
    assert is_reserved_identifier("keyword") is False  # contem "key" mas nao É "key"


def test_quote_identifier_if_reserved_only_quotes_when_needed():
    assert quote_identifier_if_reserved("key", '"') == '"key"'
    assert quote_identifier_if_reserved("name", '"') == "name"
    assert quote_identifier_if_reserved("key", "`") == "`key`"


def test_quote_identifier_if_reserved_bracket_uses_sqlserver_style():
    assert quote_identifier_if_reserved_bracket("key") == "[key]"
    assert quote_identifier_if_reserved_bracket("name") == "name"


def test_quote_identifier_for_dialect_picks_correct_quote_char():
    assert quote_identifier_for_dialect("key", "mysql") == "`key`"
    assert quote_identifier_for_dialect("key", "postgres") == '"key"'
    assert quote_identifier_for_dialect("key", "sqlite") == '"key"'
    assert quote_identifier_for_dialect("name", "mysql") == "name"
    # dialeto sem quoting verificado ainda (ex: sqlserver via Compatibility Mode) -- nunca aplica
    # uma regra nao testada especificamente pra esse caso.
    assert quote_identifier_for_dialect("key", "sqlserver") == "key"
    assert quote_identifier_for_dialect("key", None) == "key"
