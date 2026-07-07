"""Compatibility Mode do DBBridge: código escrito contra a sintaxe de `source_dialect` roda de
verdade contra um banco `target_dialect`, sem reescrita — o mesmo papel que PostgresModel cumpre só
pro par SQLite->Postgres, generalizado (Fase 1: os dois sentidos SQLite<->Postgres já funcionam;
MySQL/SQL Server entram nas Fases 2/5 assim que os dialetos tiverem parser/renderer reais).

    from dbbridge import connect
    db = connect(source_dialect="sqlite", target_dialect="postgres", dsn="host=... dbname=...")
    db.execute("SELECT * FROM users WHERE id=?", (1,))  # vira %s por baixo, de verdade no Postgres
"""
from __future__ import annotations

import logging
import re

logger = logging.getLogger("dbbridge")

_PLACEHOLDER_STYLE = {"sqlite": "?", "postgres": "%s", "mysql": "%s", "sqlserver": "?"}
_SUPPORTED_TARGETS = ("sqlite", "postgres")

_LAST_INSERT_ROWID_RE = re.compile(r"last_insert_rowid\(\)", re.IGNORECASE)
_LASTVAL_RE = re.compile(r"lastval\(\)", re.IGNORECASE)
_INSERT_OR_IGNORE_RE = re.compile(r"INSERT\s+OR\s+IGNORE\s+INTO", re.IGNORECASE)


def translate_query(sql: str, source_dialect: str, target_dialect: str) -> str:
    """Tradução pura texto->texto pro par (source, target) — mesma peça central que PostgresModel,
    só que parametrizada pelos dois lados em vez de assumir sqlite->postgres sempre."""
    out = sql
    if source_dialect == target_dialect:
        return out

    if source_dialect == "sqlite" and target_dialect == "postgres":
        out = _LAST_INSERT_ROWID_RE.sub("lastval()", out)
        if _INSERT_OR_IGNORE_RE.search(out):
            out = _INSERT_OR_IGNORE_RE.sub("INSERT INTO", out)
            out = out.rstrip().rstrip(";") + " ON CONFLICT DO NOTHING"
    elif source_dialect == "postgres" and target_dialect == "sqlite":
        out = _LASTVAL_RE.sub("last_insert_rowid()", out)
        # "INSERT ... ON CONFLICT DO NOTHING" -> "INSERT OR IGNORE ..." só no caso simples (sem
        # DO UPDATE, que não tem equivalente direto em INSERT OR IGNORE — fica como está, sem
        # tradução perigosa, se detectarmos DO UPDATE presente).
        if re.search(r"ON\s+CONFLICT.*DO\s+NOTHING", out, re.IGNORECASE | re.DOTALL) and \
                not re.search(r"DO\s+UPDATE", out, re.IGNORECASE):
            out = re.sub(r"INSERT\s+INTO", "INSERT OR IGNORE INTO", out, count=1, flags=re.IGNORECASE)
            out = re.sub(r"\s*ON\s+CONFLICT.*DO\s+NOTHING\s*", " ", out, flags=re.IGNORECASE | re.DOTALL).rstrip()

    src_ph = _PLACEHOLDER_STYLE.get(source_dialect, "?")
    tgt_ph = _PLACEHOLDER_STYLE.get(target_dialect, "?")
    if src_ph != tgt_ph:
        out = out.replace(src_ph, tgt_ph)

    return out


def _log_sql_error(original_sql, translated_sql, params, source_dialect, target_dialect, exc):
    logger.error(
        "Falha ao executar SQL traduzido (%s -> %s).\n"
        "--- SQL original ---\n%s\n--- SQL traduzido ---\n%s\n--- Parâmetros ---\n%r\n--- Erro ---\n%s",
        source_dialect, target_dialect, original_sql, translated_sql, params, exc,
    )


class Row:
    __slots__ = ("_keys", "_values")

    def __init__(self, keys, values):
        self._keys = keys
        self._values = values

    def __getitem__(self, key):
        if isinstance(key, int):
            return self._values[key]
        try:
            idx = self._keys.index(key)
        except ValueError:
            raise KeyError(key)
        return self._values[idx]

    def keys(self):
        return list(self._keys)

    def __iter__(self):
        return iter(self._values)

    def __len__(self):
        return len(self._values)

    def __repr__(self):
        return f"Row({dict(zip(self._keys, self._values))!r})"


class Cursor:
    def __init__(self, raw_cursor, source_dialect: str, target_dialect: str, row_factory=None):
        self._cur = raw_cursor
        self._source = source_dialect
        self._target = target_dialect
        self._row_factory = row_factory

    def execute(self, sql: str, params=None):
        translated = translate_query(sql, self._source, self._target)
        try:
            if params is None:
                self._cur.execute(translated)
            else:
                self._cur.execute(translated, params)
        except Exception as e:
            _log_sql_error(sql, translated, params, self._source, self._target, e)
            raise
        return self

    def fetchone(self):
        row = self._cur.fetchone()
        return self._wrap(row) if row is not None else None

    def fetchall(self):
        return [self._wrap(r) for r in self._cur.fetchall()]

    def _wrap(self, row):
        if self._row_factory:
            return self._row_factory(row)
        return row

    def __getattr__(self, name):
        return getattr(self._cur, name)


class Connection:
    def __init__(self, raw_conn, source_dialect: str, target_dialect: str, row_factory=None):
        self._conn = raw_conn
        self._source = source_dialect
        self._target = target_dialect
        self._row_factory = row_factory

    def _new_cursor(self) -> Cursor:
        return Cursor(self._conn.cursor(), self._source, self._target, row_factory=self._row_factory)

    def execute(self, sql: str, params=None):
        return self._new_cursor().execute(sql, params)

    def cursor(self) -> Cursor:
        return self._new_cursor()

    def commit(self):
        self._conn.commit()

    def rollback(self):
        self._conn.rollback()

    def close(self):
        self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        if exc_type is None:
            self.commit()
        else:
            self.rollback()
        self.close()


def connect(source_dialect: str, target_dialect: str, dsn: str) -> Connection:
    """Ponto de entrada público. `dsn` é a string de conexão no formato que o driver do
    `target_dialect` espera (caminho de arquivo pro sqlite3, string psycopg pro postgres)."""
    if target_dialect not in _SUPPORTED_TARGETS:
        raise NotImplementedError(
            f"Compatibility Mode ainda não implementado pro destino '{target_dialect}' "
            f"(suportados nesta fase: {_SUPPORTED_TARGETS}).")

    if target_dialect == "postgres":
        import psycopg
        from psycopg.rows import dict_row

        raw = psycopg.connect(dsn, row_factory=dict_row)

        def row_factory(row):
            return Row(list(row.keys()), list(row.values())) if row else row

        return Connection(raw, source_dialect, target_dialect, row_factory=row_factory)

    if target_dialect == "sqlite":
        import sqlite3

        raw = sqlite3.connect(dsn)
        raw.row_factory = sqlite3.Row

        def row_factory(row):
            return Row(row.keys(), tuple(row)) if row else row

        return Connection(raw, source_dialect, target_dialect, row_factory=row_factory)

    raise AssertionError("inalcançável — já validado por _SUPPORTED_TARGETS acima")
