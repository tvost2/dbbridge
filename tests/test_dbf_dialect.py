"""Testes do dialeto DBF (dBASE III) — parser (header binário .dbf -> IR) e leitura de dados
(DBFSourceConnection). Sem renderer (DBF é fonte, nunca alvo — ver docstring de dialects/dbf.py).
"""

from __future__ import annotations

import datetime
import struct
from collections import namedtuple

import pytest

from dbbridge.core.parser import get_parser
from dbbridge.core.renderer import get_renderer
from dbbridge.core.types import CanonicalType
from dbbridge.dialects.dbf import DBFSourceConnection, _dbf_field_to_column, open_dbf_source

pytestmark = pytest.mark.dbf

dbfread = pytest.importorskip("dbfread")


def _write_dbf(path, fields, records):
    """Escreve um .dbf III válido de verdade (header + descritores de campo + registros ASCII de
    largura fixa) — mesma técnica usada pra validar a leitura via dbfread antes de escrever o
    parser real, sem depender de nenhuma lib de escrita (não existe uma mantida/pura-Python)."""
    header_len = 32 + len(fields) * 32 + 1
    rec_len = 1 + sum(f[2] for f in fields)
    today = datetime.date.today()
    with open(path, "wb") as f:
        f.write(struct.pack("<BBBBIHH20x", 0x03, today.year - 1900, today.month, today.day, len(records), header_len, rec_len))
        for name, typ, length, dec in fields:
            namefield = name.encode("ascii").ljust(11, b"\x00")
            f.write(struct.pack("<11sc4xBB14x", namefield, typ.encode("ascii"), length, dec))
        f.write(b"\x0d")
        for rec in records:
            f.write(b" ")
            for (_, typ, length, dec), value in zip(fields, rec):
                if typ == "C":
                    f.write(str(value).encode("ascii").ljust(length)[:length])
                elif typ == "N":
                    fmt = f"%{length}.{dec}f" if dec else f"%{length}d"
                    f.write((fmt % value).encode("ascii")[-length:].rjust(length))
                elif typ == "L":
                    f.write(b"T" if value else b"F")
                elif typ == "D":
                    f.write(value.strftime("%Y%m%d").encode("ascii"))
                elif typ == "F":
                    f.write(str(value).encode("ascii").ljust(length)[:length])
                else:
                    raise ValueError(f"tipo de teste não suportado: {typ}")
        f.write(b"\x1a")


@pytest.fixture
def clientes_dbf(tmp_path):
    path = tmp_path / "clientes.dbf"
    fields = [
        ("NOME", "C", 30, 0),
        ("CIDADE", "C", 20, 0),
        ("SALDO", "N", 10, 2),
        ("IDADE", "N", 3, 0),
        ("ATIVO", "L", 1, 0),
        ("CADASTRO", "D", 8, 0),
    ]
    records = [
        ("Joao Silva", "Sao Paulo", 1234.56, 41, True, datetime.date(2020, 1, 15)),
        ("Maria Souza", "Rio de Janeiro", -50.0, 27, False, datetime.date(2021, 6, 1)),
        ("Pedro Alves", "Belo Horizonte", 0.0, 33, True, datetime.date(2019, 11, 30)),
    ]
    _write_dbf(path, fields, records)
    return path


class TestParser:
    def test_parse_single_file(self, clientes_dbf):
        result = get_parser("dbf").parse(str(clientes_dbf))
        assert result.ok
        table = result.schema.table("clientes")
        assert table is not None
        assert [c.name for c in table.columns] == ["nome", "cidade", "saldo", "idade", "ativo", "cadastro"]

    def test_column_types(self, clientes_dbf):
        table = get_parser("dbf").parse(str(clientes_dbf)).schema.table("clientes")
        assert table.column("nome").type == CanonicalType.VARCHAR
        assert table.column("nome").length == 30
        assert table.column("saldo").type == CanonicalType.NUMERIC
        assert table.column("saldo").precision == 9
        assert table.column("saldo").scale == 2
        assert table.column("idade").type == CanonicalType.INTEGER
        assert table.column("ativo").type == CanonicalType.BOOLEAN
        assert table.column("cadastro").type == CanonicalType.DATE

    def test_no_primary_key_inferred(self, clientes_dbf):
        table = get_parser("dbf").parse(str(clientes_dbf)).schema.table("clientes")
        assert table.primary_key_columns == []

    def test_parse_directory_multiple_tables(self, tmp_path, clientes_dbf):
        path2 = tmp_path / "produtos.dbf"
        _write_dbf(path2, [("NOME", "C", 40, 0), ("PRECO", "N", 8, 2)], [("Caneta", 3.5)])
        result = get_parser("dbf").parse(str(tmp_path))
        assert result.ok
        names = {t.name for t in result.schema.tables}
        assert names == {"clientes", "produtos"}

    def test_missing_path_yields_finding_not_exception(self):
        result = get_parser("dbf").parse("Z:/caminho/que/nao/existe.dbf")
        assert not result.ok
        assert result.schema.tables == []

    def test_empty_directory_yields_finding(self, tmp_path):
        empty = tmp_path / "vazio"
        empty.mkdir()
        result = get_parser("dbf").parse(str(empty))
        assert not result.ok

    def test_translate_to_postgres_ddl(self, clientes_dbf):
        schema = get_parser("dbf").parse(str(clientes_dbf)).schema
        render_result = get_renderer("postgres").render_schema(schema)
        assert "CREATE TABLE" in render_result.sql
        assert "clientes" in render_result.sql
        assert "NUMERIC(9,2)" in render_result.sql or "NUMERIC(9, 2)" in render_result.sql.replace(", ", ",")


class TestFieldTypeMapping:
    """Testes unitários de `_dbf_field_to_column` contra objetos de campo sintéticos — cobre tipos
    (M/G/P/Y/B/I/0/desconhecido) que não vale a pena escrever um .dbf binário real só pra exercitar,
    já que a única entrada que importa é (name, type, length, decimal_count)."""

    Field = namedtuple("Field", "name type length decimal_count")

    def test_memo_maps_to_text(self):
        col, finding = _dbf_field_to_column(self.Field("OBS", "M", 10, 0))
        assert col.type == CanonicalType.TEXT
        assert finding is None

    def test_currency_maps_to_fixed_numeric(self):
        col, finding = _dbf_field_to_column(self.Field("PRECO", "Y", 0, 0))
        assert col.type == CanonicalType.NUMERIC
        assert col.precision == 19
        assert col.scale == 4

    def test_integer_type_i(self):
        col, finding = _dbf_field_to_column(self.Field("QTD", "I", 4, 0))
        assert col.type == CanonicalType.INTEGER

    def test_double_type_b(self):
        col, finding = _dbf_field_to_column(self.Field("MEDIA", "B", 8, 0))
        assert col.type == CanonicalType.FLOAT

    def test_general_ole_yields_binary_with_finding(self):
        col, finding = _dbf_field_to_column(self.Field("FOTO", "G", 10, 0))
        assert col.type == CanonicalType.BINARY
        assert finding is not None

    def test_null_flags_field_is_skipped(self):
        col, finding = _dbf_field_to_column(self.Field("_NullFlags", "0", 1, 0))
        assert col is None
        assert finding is None

    def test_unknown_type_falls_back_to_text_with_finding(self):
        col, finding = _dbf_field_to_column(self.Field("X", "Q", 5, 0))
        assert col.type == CanonicalType.TEXT
        assert finding is not None

    def test_large_integer_without_decimals_becomes_bigint(self):
        col, finding = _dbf_field_to_column(self.Field("BIGNUM", "N", 15, 0))
        assert col.type == CanonicalType.BIGINT
        assert finding is None

    def test_oversized_integer_falls_back_to_numeric_with_finding(self):
        col, finding = _dbf_field_to_column(self.Field("HUGE", "N", 25, 0))
        assert col.type == CanonicalType.NUMERIC
        assert col.precision == 25
        assert col.scale == 0
        assert finding is not None


class TestDataConnection:
    def test_column_introspection_query(self, clientes_dbf):
        conn = open_dbf_source(str(clientes_dbf))
        cur = conn.execute("SELECT * FROM clientes WHERE 1=0")
        assert [c[0] for c in cur.description] == ["nome", "cidade", "saldo", "idade", "ativo", "cadastro"]
        assert cur.fetchall() == []

    def test_count_query(self, clientes_dbf):
        conn = open_dbf_source(str(clientes_dbf))
        cur = conn.execute("SELECT COUNT(*) FROM clientes")
        assert cur.fetchone()[0] == 3

    def test_select_columns_returns_real_rows(self, clientes_dbf):
        conn = open_dbf_source(str(clientes_dbf))
        cur = conn.execute("SELECT nome,cidade,saldo,idade,ativo,cadastro FROM clientes")
        rows = cur.fetchall()
        assert len(rows) == 3
        assert rows[0][0] == "Joao Silva"
        assert rows[0][1] == "Sao Paulo"
        assert rows[0][4] is True
        assert rows[0][5] == datetime.date(2020, 1, 15)
        assert rows[1][4] is False

    def test_fetchmany_batches(self, clientes_dbf):
        conn = open_dbf_source(str(clientes_dbf))
        cur = conn.execute("SELECT nome FROM clientes")
        first_batch = cur.fetchmany(2)
        assert len(first_batch) == 2
        second_batch = cur.fetchmany(2)
        assert len(second_batch) == 1

    def test_unrecognized_sql_raises(self, clientes_dbf):
        conn = open_dbf_source(str(clientes_dbf))
        with pytest.raises(NotImplementedError):
            conn.execute("DELETE FROM clientes")

    def test_missing_table_raises(self, clientes_dbf):
        conn = open_dbf_source(str(clientes_dbf))
        with pytest.raises(LookupError):
            conn.execute("SELECT COUNT(*) FROM inexistente")

    def test_missing_path_raises_on_construction(self):
        with pytest.raises(FileNotFoundError):
            DBFSourceConnection("Z:/nao/existe.dbf")


def test_full_pipeline_dbf_to_postgres_via_migrate_data(clientes_dbf, tmp_path):
    """Prova de ponta a ponta usando SQLite como alvo real (sem exigir Postgres rodando pro teste
    de unidade padrão — a prova contra Postgres real de verdade foi feita manualmente à parte, ver
    docs/dbf-postgres-proof.md): schema DBF -> DDL -> aplicado -> dados copiados -> contagem bate.
    """
    import sqlite3

    from dbbridge.core.planner import translate
    from dbbridge.migration.data_migration import migrate_data

    result = translate(str(clientes_dbf), "dbf", "sqlite")
    assert not result.review_required

    target_db = tmp_path / "target.db"
    target_conn = sqlite3.connect(target_db)
    target_conn.executescript(result.sql)

    source_conn = open_dbf_source(str(clientes_dbf))
    migration_result = migrate_data(source_conn, target_conn, ["clientes"])

    assert migration_result.all_counts_match
    assert migration_result.total_rows == 3
    row = target_conn.execute("SELECT nome, saldo FROM clientes WHERE nome=?", ("Joao Silva",)).fetchone()
    assert row[0] == "Joao Silva"
    assert abs(row[1] - 1234.56) < 0.01
