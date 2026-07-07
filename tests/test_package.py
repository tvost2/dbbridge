"""Trava a API pública de nível de pacote — o exemplo de Compatibility Mode da missão usa
`from dbbridge import connect`, então esse símbolo precisa continuar exportado no topo, não só em
`dbbridge.compat.runtime`."""
import dbbridge


def test_top_level_exports_translate_and_connect():
    assert dbbridge.translate is not None
    assert dbbridge.connect is not None
    assert dbbridge.TranslationResult is not None
    assert set(dbbridge.__all__) == {"translate", "TranslationResult", "connect"}


def test_translate_reachable_from_top_level_package():
    result = dbbridge.translate("CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT)", "sqlite", "postgres")
    assert "IDENTITY" in result.sql
