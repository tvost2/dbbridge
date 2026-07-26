"""Testes do dialeto MySQL."""

from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType


def _parse(sql):
    return get_parser("mysql").parse(sql)


def test_parse_mysql_table_autoincrement_and_types():
    result = _parse("CREATE TABLE users(id INT AUTO_INCREMENT PRIMARY KEY, name VARCHAR(120) NOT NULL, data JSON)")
    assert result.ok
    table = result.schema.table("users")
    assert table.column("id").auto_increment
    assert table.column("id").primary_key
    assert table.column("name").type == CanonicalType.VARCHAR
    assert table.column("name").length == 120
    assert table.column("data").type == CanonicalType.JSON


def test_parse_mysql_enum():
    result = _parse("CREATE TABLE tickets(status ENUM('open','closed') NOT NULL)")
    col = result.schema.table("tickets").column("status")
    assert col.type == CanonicalType.ENUM
    assert col.enum_values == ["open", "closed"]


def test_parse_mysql_constraints_index_and_view():
    result = _parse(
        "CREATE TABLE sites(id INT PRIMARY KEY); "
        "CREATE TABLE users(id INT PRIMARY KEY, site_id INT, UNIQUE(site_id), "
        "FOREIGN KEY(site_id) REFERENCES sites(id) ON DELETE CASCADE, CHECK(site_id > 0)); "
        "CREATE INDEX idx_users_site ON users(site_id); "
        "CREATE VIEW active_users AS SELECT * FROM users"
    )
    users = result.schema.table("users")
    assert users.foreign_keys[0].on_delete == "CASCADE"
    assert users.unique_constraints[0].columns == ["site_id"]
    assert users.check_constraints[0].expression == "site_id > 0"
    assert users.indexes[0].name == "idx_users_site"
    assert result.schema.views[0].name == "active_users"


def test_render_varchar_without_length_falls_back_to_text_not_bare_varchar():
    """Bug real encontrado migrando um schema de producao de verdade (SiteFactory, 157 tabelas):
    `builders.name VARCHAR` vindo do SQLite (sem tamanho — SQLite aceita VARCHAR como afinidade de
    tipo pura) virava "VARCHAR" puro no MySQL, que EXIGE tamanho explicito — erro de sintaxe real
    (1064) confirmado contra um MySQL de verdade. TEXT e' a saida segura (sem teto que trunque
    dado real), mesmo principio ja usado em dialects/oracle.py/dialects/db2.py."""
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(tables=[Table(name="t", columns=[Column("name", CanonicalType.VARCHAR, length=None)])])
    result = get_renderer("mysql").render_schema(schema)
    assert "VARCHAR" not in result.sql
    assert "TEXT" in result.sql


def test_render_mysql_autoincrement_and_enum():
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="tickets",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True, auto_increment=True, nullable=False),
                    Column("status", CanonicalType.ENUM, enum_values=["open", "closed"], nullable=False),
                ],
            )
        ]
    )
    result = get_renderer("mysql").render_schema(schema)
    assert "AUTO_INCREMENT PRIMARY KEY" in result.sql
    assert "ENUM('open','closed')" in result.sql


def test_mysql_trigger_marked_review_required():
    result = _parse("CREATE TRIGGER trg BEFORE INSERT ON t FOR EACH ROW SET NEW.x = 1")
    assert not result.ok


def test_alter_table_add_column_appends_to_existing_table():
    """Extensao real de catalogo: ALTER TABLE ADD COLUMN (a evolucao de schema mais comum em
    qualquer app real) -- reaproveita o mesmo _parse_column ja usado dentro de CREATE TABLE."""
    result = _parse('CREATE TABLE t(id INT PRIMARY KEY); ALTER TABLE t ADD COLUMN nickname VARCHAR(50);')
    assert result.ok
    table = result.schema.table("t")
    assert table is not None
    assert "nickname" in [c.name for c in table.columns]


def test_alter_table_add_constraint_is_never_misparsed_as_column():
    """Guarda contra a mesma classe de bug do keyword-boundary: ADD CONSTRAINT/PRIMARY KEY/etc NAO
    pode virar uma coluna bogus chamada 'CONSTRAINT'/'PRIMARY' -- fica como finding honesto."""
    result = _parse("CREATE TABLE t(id INTEGER PRIMARY KEY, other INTEGER); "
                     "ALTER TABLE t ADD CONSTRAINT ck CHECK (other > 0);")
    table = result.schema.table("t")
    assert [c.name for c in table.columns] == ["id", "other"]
    assert any(f.kind.value == "unrecognized_ddl" for f in result.findings)


def test_render_quotes_reserved_word_column_with_backtick():
    """Bug real encontrado migrando o schema de produção da SiteFactory (157 tabelas):
    `message_templates.key` — MySQL recusa `key VARCHAR(60)` sem quoting (erro de sintaxe 1064
    confirmado contra um MySQL de verdade). Corrigido: coluna/tabela reservada sai entre backticks;
    coluna comum continua saindo sem quote (mínima diferença visual pro SQL de antes da correção)."""
    from dbbridge.core.ir import Column, Schema, Table

    schema = Schema(
        tables=[
            Table(
                name="t",
                columns=[
                    Column("id", CanonicalType.INTEGER, primary_key=True),
                    Column("key", CanonicalType.VARCHAR, length=60, nullable=False),
                    Column("name", CanonicalType.VARCHAR, length=50),
                ],
            )
        ]
    )
    result = get_renderer("mysql").render_schema(schema)
    assert "`key` VARCHAR(60)" in result.sql
    assert "name VARCHAR(50)" in result.sql  # comum, sem quote
    # reparseia de volta e confirma que a coluna reservada continua reconhecida corretamente
    reparsed = get_parser("mysql").parse(result.sql)
    assert reparsed.ok
    assert [c.name for c in reparsed.schema.table("t").columns] == ["id", "key", "name"]
