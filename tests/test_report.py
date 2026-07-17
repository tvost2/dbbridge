"""Testes puros de reports/report.py — normalização de dataclass/dict/list/Path pra texto/JSON."""

from dataclasses import dataclass
from pathlib import Path

from dbbridge.reports.report import render_report


@dataclass
class _Inner:
    name: str
    path: Path


@dataclass
class _Outer:
    total: int
    items: list
    inner: _Inner


def test_render_report_json_with_plain_dataclass():
    payload = _Outer(total=2, items=["a", "b"], inner=_Inner(name="x", path=Path("a.py")))
    text = render_report("Título", payload, fmt="json")
    import json

    parsed = json.loads(text)
    assert parsed["title"] == "Título"
    assert parsed["data"]["total"] == 2
    assert parsed["data"]["items"] == ["a", "b"]
    assert parsed["data"]["inner"]["path"] == "a.py"  # Path virou string


def test_render_report_text_with_plain_dataclass():
    payload = _Outer(total=1, items=["x"], inner=_Inner(name="y", path=Path("b.py")))
    text = render_report("Título", payload, fmt="text")
    assert "=== Título ===" in text
    assert "total: 1" in text
    assert "name: y" in text


def test_render_report_prefers_to_dict_when_available():
    class WithToDict:
        def to_dict(self):
            return {"custom": True}

    text = render_report("T", WithToDict(), fmt="json")
    import json

    assert json.loads(text)["data"] == {"custom": True}


def test_render_report_text_with_list_of_scalars():
    payload = {"tags": ["a", "b", "c"]}

    class Wrapper:
        def to_dict(self):
            return payload

    text = render_report("T", Wrapper(), fmt="text")
    assert "a" in text and "b" in text and "c" in text
