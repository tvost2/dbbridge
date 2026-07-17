"""Testes do splitter de statements/colunas respeitando parênteses e aspas — a base de todo parser
de dialeto. Se isso quebrar, todo o resto quebra junto, por isso testado isoladamente e a fundo."""

from dbbridge.core.sql_lex import split_statements, split_top_level_commas, strip_outer_parens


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
