"""Compatibility Mode do DBBridge: código escrito contra a sintaxe de `source_dialect` roda de
verdade contra um banco `target_dialect`, sem reescrita — o mesmo papel que PostgresModel cumpre só
pro par SQLite->Postgres, generalizado para o catalogo comercial atual.

    from dbbridge import connect
    db = connect(source_dialect="sqlite", target_dialect="postgres", dsn="host=... dbname=...")
    db.execute("SELECT * FROM users WHERE id=?", (1,))  # vira %s por baixo, de verdade no Postgres
"""

from __future__ import annotations

import logging
import re

logger = logging.getLogger("dbbridge")

_PLACEHOLDER_STYLE = {"sqlite": "?", "postgres": "%s", "mysql": "%s", "duckdb": "?", "snowflake": "%s", "sqlserver": "?"}
_SUPPORTED_TARGETS = ("sqlite", "postgres", "mysql", "duckdb", "snowflake", "sqlserver")

_LAST_INSERT_ROWID_RE = re.compile(r"last_insert_rowid\(\)", re.IGNORECASE)
_LASTVAL_RE = re.compile(r"lastval\(\)", re.IGNORECASE)
_INSERT_OR_IGNORE_RE = re.compile(r"INSERT\s+OR\s+IGNORE\s+INTO", re.IGNORECASE)


_MYSQL_DSN_KEY_MAP = {"dbname": "database", "database": "database", "host": "host", "user": "user", "password": "password", "port": "port"}


def _parse_mysql_dsn(dsn: str) -> dict:
    """PyMySQL espera kwargs nomeados (`host=`, `database=`, `user=`, `password=`, `port=`) em vez
    de uma DSN única — este parser aceita o mesmo formato libpq-like `chave=valor chave=valor`
    já usado pra DSN do Postgres em todo o resto do projeto (ex: `host=localhost dbname=app
    user=root password=secret port=3306`), pra quem troca de destino não precisar aprender um
    formato de DSN diferente por dialeto."""
    kwargs: dict = {}
    for part in dsn.split():
        if "=" not in part:
            continue
        key, _, value = part.partition("=")
        mapped = _MYSQL_DSN_KEY_MAP.get(key.strip().lower())
        if not mapped:
            continue
        kwargs[mapped] = int(value) if mapped == "port" else value
    return kwargs


_SNOWFLAKE_DSN_KEYS = ("account", "user", "password", "warehouse", "database", "schema", "role")


def _parse_snowflake_dsn(dsn: str) -> dict:
    """Mesmo formato libpq-like `chave=valor chave=valor` já usado pro Postgres/MySQL em todo o
    resto do projeto (ex: `account=orgname-accountname user=tvost password=... warehouse=COMPUTE_WH
    database=DBBRIDGE_TEST schema=PUBLIC`), pra quem troca de destino não precisar aprender um
    formato de DSN diferente por dialeto. `account` é obrigatório pro Snowflake (identifica o
    tenant/conta na nuvem — não tem equivalente em host/porta como os outros dialetos)."""
    kwargs: dict = {}
    for part in dsn.split():
        if "=" not in part:
            continue
        key, _, value = part.partition("=")
        key = key.strip().lower()
        if key in _SNOWFLAKE_DSN_KEYS:
            kwargs[key] = value
    if "account" not in kwargs:
        raise ValueError(
            "DSN do Snowflake precisa de 'account=<orgname>-<accountname>' (ver "
            "docs.snowflake.com/en/user-guide/admin-account-identifier) -- não tem equivalente "
            "host/porta como os outros dialetos."
        )
    return kwargs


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
        if re.search(r"ON\s+CONFLICT.*DO\s+NOTHING", out, re.IGNORECASE | re.DOTALL) and not re.search(
            r"DO\s+UPDATE", out, re.IGNORECASE
        ):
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
        source_dialect,
        target_dialect,
        original_sql,
        translated_sql,
        params,
        exc,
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
            # Acesso por nome case-insensitive -- mesmo comportamento REAL e documentado do
            # sqlite3.Row nativo que este wrapper envolve pro alvo sqlite (ver connect() acima).
            # Sem isto, uma query escrita em minuscula (convencao usual) quebra especificamente
            # contra um alvo Snowflake, que devolve nome de coluna nao-citada em MAIUSCULA
            # (identifier folding do proprio motor, verificado empiricamente) -- nao seria a query
            # que estaria errada, seria este wrapper perdendo uma garantia que o sqlite3.Row
            # original ja dava.
            lowered = key.lower()
            for i, k in enumerate(self._keys):
                if k.lower() == lowered:
                    return self._values[i]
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
            # Mesmo raciocínio de translate_query, só que pro lado das EXCEÇÕES: sem isto, código
            # que capturasse `sqlite3.IntegrityError` parava de capturar qualquer coisa assim que
            # o mesmo connect() apontasse pro Postgres/MySQL (cada driver tem sua própria
            # hierarquia). `translate_error` preserva a exceção nativa em `.original`/`__cause__`.
            from ..core.errors import translate_error

            raise translate_error(self._target, e) from e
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
    def __init__(
        self,
        raw_conn,
        source_dialect: str,
        target_dialect: str,
        row_factory=None,
        after_transaction_end=None,
        cursor_factory=None,
    ):
        self._conn = raw_conn
        self._source = source_dialect
        self._target = target_dialect
        self._row_factory = row_factory
        # Gancho opcional, `None` por padrao (sqlite3/psycopg/pymysql nunca passam isto -- zero
        # mudanca de comportamento pros 3 destinos ja existentes). So o DuckDB usa: ver
        # `connect()` abaixo pro motivo real (autocommit por padrao, sem transacao implicita
        # de longa duracao como os outros 3 drivers tem).
        self._after_transaction_end = after_transaction_end
        # Gancho opcional, `None` por padrao (chama `self._conn.cursor()` sem argumento -- zero
        # mudanca pros 4 destinos ja existentes). So o Snowflake usa: `cursor()` sem argumento
        # devolve tupla posicional pura, so `cursor(snowflake.connector.DictCursor)` (um ARGUMENTO
        # POSICIONAL na chamada, nao configuravel na conexao) devolve dict -- ver `connect()`.
        self._cursor_factory = cursor_factory

    @property
    def target_dialect(self) -> str:
        return self._target

    @property
    def source_dialect(self) -> str:
        return self._source

    def _new_cursor(self) -> Cursor:
        raw_cursor = self._cursor_factory(self._conn) if self._cursor_factory else self._conn.cursor()
        return Cursor(raw_cursor, self._source, self._target, row_factory=self._row_factory)

    def execute(self, sql: str, params=None):
        return self._new_cursor().execute(sql, params)

    def cursor(self) -> Cursor:
        return self._new_cursor()

    def commit(self):
        self._conn.commit()
        if self._after_transaction_end:
            self._after_transaction_end(self._conn)

    def rollback(self):
        self._conn.rollback()
        if self._after_transaction_end:
            self._after_transaction_end(self._conn)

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
            f"(suportados nesta fase: {_SUPPORTED_TARGETS})."
        )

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

    if target_dialect == "mysql":
        try:
            import pymysql
            import pymysql.cursors
        except ImportError as exc:
            raise ImportError(
                "Compatibility Mode com destino MySQL requer: pip install dbbridgekit[mysql]"
            ) from exc

        raw = pymysql.connect(**_parse_mysql_dsn(dsn), cursorclass=pymysql.cursors.DictCursor)

        def row_factory(row):
            return Row(list(row.keys()), list(row.values())) if row else row

        return Connection(raw, source_dialect, target_dialect, row_factory=row_factory)

    if target_dialect == "duckdb":
        try:
            import duckdb
        except ImportError as exc:
            raise ImportError(
                "Compatibility Mode com destino DuckDB requer: pip install dbbridgekit[duckdb]"
            ) from exc

        raw = duckdb.connect(dsn)

        # Limitacao REAL do driver duckdb-python (verificada, nao suposta): ao contrario de
        # sqlite3.Row/psycopg dict_row/pymysql DictCursor, nao existe NENHUM row-factory nativo
        # aqui -- fetch*() sempre devolve tupla posicional pura, sem jeito de configurar o
        # connection/cursor pra devolver algo com `.keys()`. Por isso `row_factory` aqui e so
        # passthrough (nunca fabrica um wrapper fingindo ter acesso por nome que o driver nao da) --
        # codigo de aplicacao via Compatibility Mode contra DuckDB precisa usar `row[0]`/`row[1]`
        # posicional, nunca `row["coluna"]`. Isso NAO afeta `migration/` (schema/data/validator já
        # toleram tupla pura via `hasattr(row, "keys")`).
        def row_factory(row):
            return row

        # Diferenca REAL de comportamento (verificada, nao suposta): duckdb-python roda em
        # autocommit por padrao -- cada statement fora de um bloco `BEGIN` explicito e sua PROPRIA
        # transacao implicitamente finalizada, ao contrario de sqlite3/psycopg/pymysql, que abrem
        # uma transacao implicita de longa duracao logo apos a primeira instrucao e so a encerram
        # num `commit()`/`rollback()` explicito. Sem isto, `Connection.rollback()` levantaria
        # `duckdb.TransactionException: cannot rollback - no transaction is active` sempre que o
        # statement que falhou fosse o PRIMEIRO da "transacao" (nada foi de fato aberto) -- quebraria
        # a promessa central do Compatibility Mode de "mesmo codigo de aplicacao funciona em
        # qualquer destino" pra qualquer app que capture uma excecao e chame `.rollback()` (padrao
        # extremamente comum). `raw.begin()` logo apos conectar, e de novo apos cada commit/rollback
        # (via `after_transaction_end`), reproduz o modelo dos outros 3 destinos.
        raw.begin()

        def after_transaction_end(conn):
            conn.begin()

        # Bug real encontrado empiricamente (nao suposto): `duckdb.DuckDBPyConnection.cursor()` nao
        # e' um cursor leve como sqlite3/psycopg/pymysql — e' uma conexao/contexto de transacao
        # PROPRIO e independente. `Connection._new_cursor()` (a classe generica logo acima) chama
        # `self._conn.cursor()` a cada `execute()`, entao cada statement ia parar num contexto de
        # transacao diferente do `raw.begin()` feito acima, e `rollback()` virava um no-op silencioso
        # (nada era desfeito — reproduzido com um teste direto: INSERT nao commitado sobrevivia a um
        # rollback explicito). Forcar `cursor_factory` a devolver a PROPRIA conexao (que o driver
        # duckdb aceita chamar `.execute()`/`.fetchone()`/`.fetchall()` diretamente, mesma API de um
        # cursor) faz todo statement compartilhar o mesmo contexto de transacao que `begin()`/
        # `commit()`/`rollback()` gerenciam — verificado que resolve o rollback real.
        return Connection(
            raw,
            source_dialect,
            target_dialect,
            row_factory=row_factory,
            after_transaction_end=after_transaction_end,
            cursor_factory=lambda conn: conn,
        )

    if target_dialect == "snowflake":
        try:
            import snowflake.connector
        except ImportError as exc:
            raise ImportError(
                "Compatibility Mode com destino Snowflake requer: pip install dbbridgekit[snowflake]"
            ) from exc

        raw = snowflake.connector.connect(**_parse_snowflake_dsn(dsn), login_timeout=20)

        # Diferenca REAL de comportamento (verificada empiricamente contra uma conta Snowflake de
        # verdade, nao suposta): snowflake-connector-python roda em autocommit por padrao (mesmo
        # `.autocommit()` docstring do driver confirma: "Defaults to True") -- mesma classe de
        # problema ja encontrada com o DuckDB, mas AINDA MAIS perigosa aqui: ao contrario do
        # DuckDB (que levanta `TransactionException` alto e claro quando `.rollback()` nao tem
        # nada pra desfazer), o `.rollback()` do Snowflake em autocommit NAO LEVANTA EXCECAO
        # NENHUMA -- so vira um no-op silencioso, com o INSERT/UPDATE ja commitado permanecendo
        # commitado. Um app que capture uma excecao e chame `.rollback()` (padrao extremamente
        # comum) acharia que desfez a escrita, mas na verdade nao desfez nada. Corrigido chamando
        # `raw.autocommit(False)` uma unica vez logo apos conectar -- verificado empiricamente que
        # isso e suficiente (ao contrario do DuckDB, NAO precisa de hook `after_transaction_end`
        # pra reabrir transacao a cada commit/rollback: `ALTER SESSION SET autocommit=false` e uma
        # configuracao de SESSAO que persiste, entao uma nova transacao implicita comeca sozinha
        # apos cada commit/rollback, mesmo modelo do sqlite3/psycopg/pymysql).
        raw.autocommit(False)

        # Limitacao REAL do driver (verificada): PRIMARY KEY/UNIQUE/FOREIGN KEY sao aceitos na
        # sintaxe mas NAO enforçados pelo engine (confirmado: inserir uma PK duplicada nao levanta
        # excecao nenhuma) -- ja documentado em docs/compatibility-matrix.md. NOT NULL É enforçado
        # de verdade (confirmado). Ver dialects/snowflake.py::translate_error() pro mapeamento real.

        # DictCursor devolve um dict de verdade (chaves em MAIUSCULA por padrao -- Snowflake
        # normaliza identificador nao-citado pra maiusculo, mesmo comportamento do proprio SQL
        # engine, nao um capricho do driver), envolvido no mesmo `Row` que Postgres/MySQL usam
        # pra manter `.keys()`/indexacao por nome consistente entre destinos.
        def cursor_factory(conn):
            return conn.cursor(snowflake.connector.DictCursor)

        def row_factory(row):
            return Row(list(row.keys()), list(row.values())) if row else row

        return Connection(
            raw, source_dialect, target_dialect, row_factory=row_factory, cursor_factory=cursor_factory
        )

    raise AssertionError("inalcançável — já validado por _SUPPORTED_TARGETS acima")
