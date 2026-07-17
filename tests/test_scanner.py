"""Testes do scanner AST — generalizado por par de dialetos (diferente do PostgresModel, que só
conhecia SQLite->Postgres)."""

import textwrap

from dbbridge.scanner.scanner import RISK_HIGH, RISK_LOW, scan_file, scan_project


def _write(tmp_path, name, code):
    path = tmp_path / name
    path.write_text(textwrap.dedent(code), encoding="utf-8")
    return path


def test_placeholder_flagged_when_dialects_differ(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute("SELECT * FROM t WHERE id=?", (id,))
    """,
    )
    findings = scan_file(path, source="sqlite", target="postgres")
    assert any(f.category == "PLACEHOLDER" for f in findings)


def test_placeholder_not_flagged_when_dialects_share_style(tmp_path):
    """MySQL e Postgres usam o mesmo %s — não deveria haver achado de placeholder aqui."""
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute("SELECT * FROM t WHERE id=%s", (id,))
    """,
    )
    findings = scan_file(path, source="postgres", target="mysql")
    assert not any(f.category == "PLACEHOLDER" for f in findings)


def test_autoincrement_flagged_for_source_dialect(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c):
            c.execute("CREATE TABLE t(id INTEGER PRIMARY KEY AUTOINCREMENT)")
    """,
    )
    findings = scan_file(path, source="sqlite", target="postgres")
    assert any(f.category == "AUTOINCREMENT" and f.risk == RISK_LOW for f in findings)


def test_insert_or_replace_always_high_risk(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c):
            c.execute("INSERT OR REPLACE INTO t(id) VALUES (?)", (1,))
    """,
    )
    findings = scan_file(path, source="sqlite", target="postgres")
    assert any(f.category == "INSERT_OR_REPLACE" and f.risk == RISK_HIGH for f in findings)


def test_sqlite_master_flagged_only_when_target_is_not_sqlite(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c):
            c.execute("SELECT name FROM sqlite_master WHERE type='table'")
    """,
    )
    findings_pg = scan_file(path, source="sqlite", target="postgres")
    assert any(f.category == "SQLITE_MASTER" for f in findings_pg)


def test_scan_project_produces_report_with_source_and_target(tmp_path):
    _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute("SELECT * FROM t WHERE id=?", (id,))
    """,
    )
    report = scan_project(tmp_path, source="sqlite", target="postgres")
    assert report.source == "sqlite"
    assert report.target == "postgres"
    assert len(report.findings) >= 1


def test_finds_sql_inside_fstring(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, table, id):
            c.execute(f"SELECT * FROM {table} WHERE id=?", (id,))
    """,
    )
    findings = scan_file(path, "sqlite", "postgres")
    assert any(f.category == "PLACEHOLDER" for f in findings)


def test_finds_sql_via_string_concatenation(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute("SELECT * FROM t " + "WHERE id=?", (id,))
    """,
    )
    findings = scan_file(path, "sqlite", "postgres")
    assert any(f.category == "PLACEHOLDER" for f in findings)


def test_finds_sql_via_join_call(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, cols, id):
            c.execute(','.join(cols) + ' WHERE id=?', (id,))
    """,
    )
    findings = scan_file(path, "sqlite", "postgres")
    assert any(f.category == "PLACEHOLDER" for f in findings)


def test_bare_variable_sql_yields_no_findings(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, query, id):
            c.execute(query, (id,))
    """,
    )
    findings = scan_file(path, "sqlite", "postgres")
    assert findings == []


def test_insert_or_ignore_high_risk_for_unsupported_target(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c):
            c.execute("INSERT OR IGNORE INTO t(id) VALUES (?)", (1,))
    """,
    )
    findings = scan_file(path, "sqlite", "mysql")
    assert any(f.category == "INSERT_OR_IGNORE" and f.risk == RISK_HIGH for f in findings)


def test_pragma_flagged_only_when_target_is_not_sqlite(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c):
            c.execute("PRAGMA table_info(t)")
    """,
    )
    findings = scan_file(path, source="sqlite", target="postgres")
    assert any(f.category == "PRAGMA" for f in findings)

    findings_same = scan_file(path, source="sqlite", target="sqlite")
    assert not any(f.category == "PRAGMA" for f in findings_same)


def test_like_flagged_as_case_sensitivity_risk_for_postgres_target(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, name):
            c.execute("SELECT * FROM t WHERE name LIKE ?", (name,))
    """,
    )
    findings = scan_file(path, source="sqlite", target="postgres")
    assert any(f.category == "LIKE_CASE_SENSITIVITY" for f in findings)


def test_like_not_flagged_when_already_ilike(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, name):
            c.execute("SELECT * FROM t WHERE name ILIKE ?", (name,))
    """,
    )
    findings = scan_file(path, source="sqlite", target="postgres")
    assert not any(f.category == "LIKE_CASE_SENSITIVITY" for f in findings)


def test_scan_project_skips_excluded_directories(tmp_path):
    venv_dir = tmp_path / "venv"
    venv_dir.mkdir()
    _write(
        venv_dir,
        "vendored.py",
        """
        def f(c, id):
            c.execute("SELECT * FROM t WHERE id=?", (id,))
    """,
    )
    _write(
        tmp_path,
        "app.py",
        """
        def f(c, id):
            c.execute("SELECT * FROM t WHERE id=?", (id,))
    """,
    )
    report = scan_project(tmp_path, source="sqlite", target="postgres")
    assert all("venv" not in str(f.file) for f in report.findings)
    assert any("app.py" in str(f.file) for f in report.findings)


def test_parse_error_reported_not_crashed(tmp_path):
    path = tmp_path / "broken.py"
    path.write_text("def f(:\n    pass", encoding="utf-8")
    findings = scan_file(path, "sqlite", "postgres")
    assert len(findings) == 1
    assert findings[0].category == "PARSE_ERROR"


def test_scan_report_to_text_includes_source_and_target():
    from dbbridge.scanner.scanner import Finding, ScanReport
    from pathlib import Path

    r = ScanReport(
        source="sqlite",
        target="postgres",
        findings=[
            Finding(Path("a.py"), 1, "PLACEHOLDER", RISK_LOW, "?", "traduz sozinho"),
            Finding(Path("a.py"), 2, "INSERT_OR_REPLACE", RISK_HIGH, "x", "revisar"),
        ],
    )
    text = r.to_text()
    assert "Origem: sqlite -> Destino: postgres" in text
    assert "Total: 2" in text
    assert "1 de alto risco" in text


def test_report_to_dict_includes_source_target():
    from dbbridge.scanner.scanner import Finding, ScanReport
    from pathlib import Path

    report = ScanReport(
        source="sqlite",
        target="postgres",
        findings=[
            Finding(Path("a.py"), 1, "PLACEHOLDER", RISK_LOW, "?", "x"),
        ],
    )
    d = report.to_dict()
    assert d["source"] == "sqlite"
    assert d["target"] == "postgres"
    assert d["total"] == 1
