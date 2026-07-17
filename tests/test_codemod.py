"""Testes do codemod — generalizado por par de dialetos, mesmo princípio do PostgresModel (span
cirúrgico via AST, nunca replace bruto, casos ambíguos viram REVIEW_REQUIRED)."""

import ast
import textwrap

from dbbridge.codemod.codemod import APPLIED, REVIEW_REQUIRED, SKIPPED_COMPLEX, apply_changes, plan_file


def _write(tmp_path, name, code):
    path = tmp_path / name
    path.write_text(textwrap.dedent(code), encoding="utf-8")
    return path


def test_plans_placeholder_translation_sqlite_to_postgres(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute('SELECT * FROM t WHERE id=?', (id,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    applied = [c for c in changes if c.status == APPLIED]
    assert len(applied) == 1
    assert applied[0].after == "'SELECT * FROM t WHERE id=%s'"


def test_no_change_when_dialects_share_placeholder(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute('SELECT * FROM t WHERE id=%s', (id,))
    """,
    )
    changes = plan_file(path, "postgres", "mysql")
    assert changes == []


def test_insert_or_replace_marked_review_required(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c):
            c.execute("INSERT OR REPLACE INTO t(id) VALUES (?)", (1,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    assert len(changes) == 1
    assert changes[0].status == REVIEW_REQUIRED


def test_fstring_marked_skipped_complex(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, table, id):
            c.execute(f"SELECT * FROM {table} WHERE id=?", (id,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    assert any(c.status == SKIPPED_COMPLEX for c in changes)


def test_apply_preserves_formatting_and_writes_backup(tmp_path):
    original = textwrap.dedent("""\
        import os

        def f(c, id):
            x = 1
            c.execute('SELECT * FROM t WHERE id=?', (id,))
            return x
    """)
    path = tmp_path / "a.py"
    path.write_text(original, encoding="utf-8")

    changes = plan_file(path, "sqlite", "postgres")
    backup_dir = tmp_path / "backups"
    ok = apply_changes(path, changes, backup_dir)
    assert ok is True

    new_source = path.read_text(encoding="utf-8")
    assert "%s" in new_source
    assert list(backup_dir.glob("*.bak"))
    ast.parse(new_source)


def test_apply_result_always_valid_python(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id, name):
            c.execute('SELECT * FROM a WHERE id=?', (id,))
            c.execute('SELECT * FROM b WHERE name=?', (name,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    apply_changes(path, changes, tmp_path / "backups")
    ast.parse(path.read_text(encoding="utf-8"))


def test_plans_placeholder_translation_postgres_to_sqlite(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute('SELECT * FROM t WHERE id=%s', (id,))
    """,
    )
    changes = plan_file(path, "postgres", "sqlite")
    applied = [c for c in changes if c.status == APPLIED]
    assert len(applied) == 1
    assert applied[0].after == "'SELECT * FROM t WHERE id=?'"


def test_apply_preserves_raw_string_prefix(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute(r"SELECT * FROM t WHERE id=?", (id,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    applied = [c for c in changes if c.status == APPLIED]
    assert len(applied) == 1
    assert applied[0].after == 'r"SELECT * FROM t WHERE id=%s"'


def test_apply_preserves_triple_quoted_string(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        '''
        def f(c, id):
            c.execute("""SELECT * FROM t WHERE id=?""", (id,))
    ''',
    )
    changes = plan_file(path, "sqlite", "postgres")
    applied = [c for c in changes if c.status == APPLIED]
    assert len(applied) == 1
    assert applied[0].after == '"""SELECT * FROM t WHERE id=%s"""'


def test_apply_rewraps_in_other_quote_when_content_has_original_delimiter(tmp_path):
    """Conteúdo traduzido carrega uma aspas simples literal (nome='foo') — como o delimitador
    original também era aspas simples, o rewrap precisa trocar pro OUTRO tipo de aspas (dupla)
    pra continuar sendo um literal Python válido."""
    path = _write(
        tmp_path,
        "a.py",
        r"""
        def f(c, id):
            c.execute('SELECT * FROM t WHERE name=\'foo\' AND id=?', (id,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    applied = [c for c in changes if c.status == APPLIED]
    assert len(applied) == 1
    assert applied[0].after == "\"SELECT * FROM t WHERE name='foo' AND id=%s\""


def test_plan_marks_review_required_when_both_quote_styles_present(tmp_path):
    """Quando o SQL traduzido carrega os dois tipos de aspas (simples e dupla), não há como
    reserializar como literal Python de forma segura sem escape manual — vira REVIEW_REQUIRED
    em vez de arriscar gerar um arquivo com sintaxe quebrada."""
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute("SELECT * FROM t WHERE id=? -- comment with 'apostrophe' and \\"quoted\\"", (id,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    assert len(changes) == 1
    assert changes[0].status == REVIEW_REQUIRED
    assert "dois tipos de aspas" in changes[0].reason


def test_apply_changes_no_applied_returns_true_without_touching_file(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c):
            c.execute("INSERT OR REPLACE INTO t(id) VALUES (?)", (1,))
    """,
    )
    original = path.read_text(encoding="utf-8")
    changes = plan_file(path, "sqlite", "postgres")
    assert changes[0].status == REVIEW_REQUIRED

    ok = apply_changes(path, changes, tmp_path / "backups")
    assert ok is True
    assert path.read_text(encoding="utf-8") == original
    assert not (tmp_path / "backups").exists()


def test_apply_skips_change_when_line_no_longer_matches(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute('SELECT * FROM t WHERE id=?', (id,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    assert changes[0].status == APPLIED

    # simula o arquivo mudando entre o plan e o apply: mesma contagem de linhas, mas o
    # execute() daquela linha não existe mais.
    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    lines[changes[0].line - 1] = "    pass\n"
    path.write_text("".join(lines), encoding="utf-8")

    ok = apply_changes(path, changes, tmp_path / "backups")
    assert ok is True
    assert "pass" in path.read_text(encoding="utf-8")


def test_apply_skips_change_when_content_changed_since_planning(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute('SELECT * FROM t WHERE id=?', (id,))
    """,
    )
    changes = plan_file(path, "sqlite", "postgres")
    assert changes[0].status == APPLIED

    modified = path.read_text(encoding="utf-8").replace("WHERE id=?", "WHERE id=? AND x=1")
    path.write_text(modified, encoding="utf-8")

    ok = apply_changes(path, changes, tmp_path / "backups")
    assert ok is True
    assert "AND x=1" in path.read_text(encoding="utf-8")
    assert "%s" not in path.read_text(encoding="utf-8")


def test_apply_multiline_string_literal(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        '''
        def f(c, id):
            c.execute("""
                SELECT * FROM t
                WHERE id=?
            """, (id,))
    ''',
    )
    changes = plan_file(path, "sqlite", "postgres")
    applied = [c for c in changes if c.status == APPLIED]
    assert len(applied) == 1

    ok = apply_changes(path, changes, tmp_path / "backups")
    assert ok is True
    new_source = path.read_text(encoding="utf-8")
    assert "%s" in new_source
    ast.parse(new_source)


def test_apply_reverts_on_syntax_error(tmp_path):
    path = _write(
        tmp_path,
        "a.py",
        """
        def f(c, id):
            c.execute('SELECT * FROM t WHERE id=?', (id,))
    """,
    )
    original = path.read_text(encoding="utf-8")
    changes = plan_file(path, "sqlite", "postgres")
    assert changes[0].status == APPLIED

    # corrompe deliberadamente o texto de substituição (derruba a aspas de fechamento) pra
    # simular uma mudança que quebraria a sintaxe — o _rewrap de verdade nunca produz isso
    # sozinho; isso exercita a rede de segurança que reverte a partir do backup.
    changes[0].after = changes[0].after[:-1]
    ok = apply_changes(path, changes, tmp_path / "backups")
    assert ok is False
    assert path.read_text(encoding="utf-8") == original
