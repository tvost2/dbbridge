"""Testes puros da IR — dataclasses simples, sem parser/renderer envolvido."""

from dbbridge.core.ir import Column, ForeignKey, Schema, Table
from dbbridge.core.types import CanonicalType


def test_column_defaults():
    col = Column(name="id", type=CanonicalType.INTEGER)
    assert col.nullable is True
    assert col.primary_key is False
    assert col.auto_increment is False


def test_table_column_lookup():
    t = Table(name="users", columns=[Column("id", CanonicalType.INTEGER), Column("name", CanonicalType.TEXT)])
    assert t.column("name").type == CanonicalType.TEXT
    assert t.column("nope") is None


def test_table_primary_key_columns():
    t = Table(
        name="t",
        columns=[
            Column("id", CanonicalType.INTEGER, primary_key=True),
            Column("name", CanonicalType.TEXT),
        ],
    )
    assert t.primary_key_columns == ["id"]


def test_schema_table_lookup():
    s = Schema(tables=[Table(name="a"), Table(name="b")])
    assert s.table("b").name == "b"
    assert s.table("c") is None


def test_foreign_key_fields():
    fk = ForeignKey(name="fk_site", columns=["site_id"], ref_table="sites", ref_columns=["id"], on_delete="CASCADE")
    assert fk.ref_table == "sites"
    assert fk.on_delete == "CASCADE"
    assert fk.on_update is None
