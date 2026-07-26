"""Dialeto Redis: fonte de dados LEGADA (mesmo padrão de `dialects/dbf.py`), nunca alvo — já existe
`automation/key_value_target.py` pra RENDERIZAR schema-as-code Redis a partir de uma IR (a metade
"alvo" do fluxo `eject`); isto aqui é o lado OPOSTO: ler um Redis DE VERDADE e inferir uma `Schema`
real a partir dos padrões de chave observados, pra permitir migrar PRA FORA de um Redis usado como
banco principal (o uso pretendido é cache/sessão/fila/dado temporário — ver
`refactor/capabilities.py`/`docs/limitations.md` — não fonte de verdade de um domínio inteiro).

Redis não tem schema: a estrutura é inferida por CONVENÇÃO de nomenclatura de chave (o padrão mais
usado no ecossistema, `entidade:id[:campo]`, ex: `user:123` ou `user:123:email`) e pelo TYPE real de
cada chave (string/hash/list/set/zset/stream), via `SCAN` (nunca `KEYS *`, que bloqueia o servidor)
sobre uma AMOSTRA — nunca o banco inteiro, que pode ter milhões de chaves. Isto é HEURÍSTICO por
natureza, nunca fingido como exato — cada ambiguidade vira `ParseFinding`, nunca um chute silencioso:

- Prefixo (parte antes do primeiro `:`) vira nome de tabela; chave sem `:` cai na tabela sintética
  `_root_keys`.
- HASH: uma coluna por campo observado na amostra (união entre as chaves amostradas do prefixo),
  todas TEXT (Redis não tem tipo nativo além de string binária).
- STRING: uma única coluna `value` TEXT.
- LIST/SET/ZSET/STREAM: sem equivalente colunar direto — a tabela ainda é criada (só a coluna `id`),
  e cada ocorrência vira `ParseFinding` (`UNSUPPORTED_EXPRESSION`), nunca modelada como coluna.
- Prefixo com TYPE misto na amostra (ex: `session:*` tem tanto string quanto hash) vira
  `ParseFinding` (`AMBIGUOUS_DEFAULT`) — a tabela usa o TYPE majoritário da amostra, o resto fica
  só reportado.
- Toda tabela ganha uma coluna `id` (o sufixo da chave após o prefixo) marcada `primary_key=True` —
  nunca uma chave primária de negócio adivinhada, é literalmente a chave Redis.

`RedisSourceConnection` (fim do arquivo) é uma conexão SOMENTE LEITURA usada como `source_connection`
de `migration/data_migration.py` — mesma integração que `dbf.py`, plugada no CLI via `--from redis`.
Só entende os 3 padrões de SELECT que `data_migration.py` de fato emite, nunca um mini-motor SQL
genérico.
"""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field

from ..core.ir import Column, Schema, Table
from ..core.parser import DialectParser, ParseFinding, ParseResult, register_parser
from ..core.types import Ambiguity, CanonicalType

_DEFAULT_SAMPLE_SIZE = 5000
_DEFAULT_KEYS_PER_PREFIX = 50
_ROOT_TABLE = "_root_keys"
_IDENT_RE = re.compile(r"[^a-zA-Z0-9_]")


def _normalize_ident(raw: str) -> str:
    name = _IDENT_RE.sub("_", raw).strip("_").lower()
    if not name:
        name = "campo"
    if name[0].isdigit():
        name = f"c_{name}"
    return name


def _split_key(key: str) -> tuple[str, str]:
    """`user:123:email` -> ("user", "123:email"); `user:123` -> ("user", "123"); `standalone` ->
    (_ROOT_TABLE, "standalone") — mesma convenção pros dois lados (parser aqui, conexão abaixo)."""
    if ":" not in key:
        return _ROOT_TABLE, key
    prefix, rest = key.split(":", 1)
    return _normalize_ident(prefix) or _ROOT_TABLE, rest


@dataclass
class _PrefixSample:
    keys: list[str] = field(default_factory=list)
    type_counts: Counter = field(default_factory=Counter)
    hash_fields: set[str] = field(default_factory=set)


def _collect_sample(client, *, sample_size: int, keys_per_prefix: int) -> dict[str, _PrefixSample]:
    prefixes: dict[str, _PrefixSample] = defaultdict(_PrefixSample)
    scanned = 0
    for key in client.scan_iter(count=1000):
        if scanned >= sample_size:
            break
        scanned += 1
        table_name, _ = _split_key(key)
        sample = prefixes[table_name]
        if len(sample.keys) >= keys_per_prefix:
            continue
        sample.keys.append(key)
        key_type = client.type(key)
        sample.type_counts[key_type] += 1
        if key_type == "hash":
            sample.hash_fields.update(client.hkeys(key))
    return dict(prefixes)


def _table_from_sample(table_name: str, sample: _PrefixSample) -> tuple[Table, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    dominant_type, dominant_count = sample.type_counts.most_common(1)[0]
    if len(sample.type_counts) > 1:
        minority = {t: c for t, c in sample.type_counts.items() if t != dominant_type}
        findings.append(
            ParseFinding(
                Ambiguity.AMBIGUOUS_DEFAULT,
                table_name,
                f"Prefixo '{table_name}' tem chaves de TYPE misto na amostra ({dominant_type}="
                f"{dominant_count}, {minority}) — schema inferido a partir só do TYPE majoritário "
                f"('{dominant_type}'); os outros tipos de chave sob este prefixo não viraram coluna.",
            )
        )

    columns = [Column(name="id", type=CanonicalType.VARCHAR, length=255, primary_key=True)]

    if dominant_type == "string":
        columns.append(Column(name="value", type=CanonicalType.TEXT))
    elif dominant_type == "hash":
        for field_name in sorted(sample.hash_fields):
            columns.append(Column(name=_normalize_ident(field_name), type=CanonicalType.TEXT))
        if not sample.hash_fields:
            findings.append(
                ParseFinding(
                    Ambiguity.UNSUPPORTED_EXPRESSION,
                    table_name,
                    f"Prefixo '{table_name}' é HASH mas nenhum campo foi observado na amostra.",
                )
            )
    else:
        findings.append(
            ParseFinding(
                Ambiguity.UNSUPPORTED_EXPRESSION,
                table_name,
                f"Prefixo '{table_name}' é do tipo Redis '{dominant_type}' (LIST/SET/ZSET/STREAM) — "
                "sem equivalente colunar direto; só a chave (coluna 'id') foi modelada, o conteúdo "
                "precisa de revisão manual antes de qualquer migração.",
            )
        )

    return Table(name=table_name, columns=columns), findings


def infer_schema_from_redis(
    client, *, sample_size: int = _DEFAULT_SAMPLE_SIZE, keys_per_prefix: int = _DEFAULT_KEYS_PER_PREFIX
) -> tuple[Schema, list[ParseFinding]]:
    """Escaneia até `sample_size` chaves (nunca o banco inteiro) via `SCAN` (nunca `KEYS *`),
    agrupa por prefixo e infere uma `Table` por grupo. `client` é um `redis.Redis` já conectado
    (aceita qualquer objeto com `.scan_iter`/`.type`/`.hkeys`, pra permitir teste com `fakeredis`
    sem precisar de um servidor real)."""
    prefixes = _collect_sample(client, sample_size=sample_size, keys_per_prefix=keys_per_prefix)
    schema = Schema()
    findings: list[ParseFinding] = []
    for table_name in sorted(prefixes):
        table, table_findings = _table_from_sample(table_name, prefixes[table_name])
        findings.extend(table_findings)
        schema.tables.append(table)
    return schema, findings


class RedisParser(DialectParser):
    name = "redis"

    def parse(self, sql: str) -> ParseResult:
        """`sql` aqui é uma URI de conexão Redis (ex: `redis://localhost:6379/0`), não DDL texto —
        mesma convenção de `dialects/dbf.py` (lá é um caminho de arquivo; aqui é uma URI de rede)."""
        try:
            import redis
        except ImportError as exc:
            return ParseResult(
                schema=Schema(),
                findings=[
                    ParseFinding(
                        Ambiguity.UNRECOGNIZED_DDL, sql, f"Leitura de Redis requer: pip install dbbridgekit[redis] ({exc})"
                    )
                ],
            )

        try:
            client = redis.Redis.from_url(sql, decode_responses=True, socket_connect_timeout=5)
            client.ping()
        except Exception as exc:
            return ParseResult(
                schema=Schema(),
                findings=[ParseFinding(Ambiguity.UNRECOGNIZED_DDL, sql, f"Não foi possível conectar em '{sql}': {exc}")],
            )

        schema, findings = infer_schema_from_redis(client)
        if not schema.tables:
            findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, sql, "Redis em '{sql}' não tem nenhuma chave."))
        return ParseResult(schema=schema, findings=findings)


register_parser("redis", RedisParser())


# ---------------------------------------------------------------------------
# Leitura de DADOS: conexão somente-leitura pra `migration/data_migration.py`. Não é um dialeto
# "connect()" genérico — só entende os 3 padrões de SELECT que `data_migration.py` de fato emite,
# nunca um mini-motor SQL genérico (mesma disciplina de `dialects/dbf.py::DBFSourceConnection`).
# ---------------------------------------------------------------------------

_SELECT_LIMIT0_RE = re.compile(r"^SELECT\s+\*\s+FROM\s+(\w+)\s+WHERE\s+1\s*=\s*0$", re.IGNORECASE)
_SELECT_COUNT_RE = re.compile(r"^SELECT\s+COUNT\(\*\)\s+FROM\s+(\w+)$", re.IGNORECASE)
_SELECT_COLS_RE = re.compile(r"^SELECT\s+(.+?)\s+FROM\s+(\w+)$", re.IGNORECASE)


def _row_for_key(client, table_name: str, key: str, columns: list[str]) -> tuple:
    key_type = client.type(key)
    _, suffix = _split_key(key)
    values: dict[str, str | None] = {"id": suffix}
    if key_type == "hash":
        values.update(client.hgetall(key))
    elif key_type == "string":
        values["value"] = client.get(key)
    return tuple(values.get(c) for c in columns)


class RedisSourceCursor:
    def __init__(self, conn: "RedisSourceConnection"):
        self._conn = conn
        self.description: list[tuple[str]] | None = None
        self._rows_iter = iter(())

    def execute(self, sql: str, params=None):
        stmt = sql.strip().rstrip(";")

        m = _SELECT_LIMIT0_RE.match(stmt)
        if m:
            columns = self._conn._columns_for(m.group(1))
            self.description = [(c,) for c in columns]
            self._rows_iter = iter(())
            return self

        m = _SELECT_COUNT_RE.match(stmt)
        if m:
            count = sum(1 for _ in self._conn._keys_for(m.group(1)))
            self.description = [("count",)]
            self._rows_iter = iter([(count,)])
            return self

        m = _SELECT_COLS_RE.match(stmt)
        if m and "COUNT(" not in m.group(1).upper():
            table_name = m.group(2)
            columns = [c.strip() for c in m.group(1).split(",")]
            client = self._conn._client
            self.description = [(c,) for c in columns]
            self._rows_iter = (
                _row_for_key(client, table_name, key, columns) for key in self._conn._keys_for(table_name)
            )
            return self

        raise NotImplementedError(
            "Conexão Redis (somente leitura) só entende os padrões de SELECT usados por "
            "migration/data_migration.py (SELECT * FROM t WHERE 1=0 / SELECT col,... FROM t / "
            f"SELECT COUNT(*) FROM t) — recebido: {sql!r}"
        )

    def fetchone(self):
        return next(self._rows_iter, None)

    def fetchall(self):
        return list(self._rows_iter)

    def fetchmany(self, size: int = 1):
        out = []
        for _ in range(size):
            row = next(self._rows_iter, None)
            if row is None:
                break
            out.append(row)
        return out


class RedisSourceConnection:
    """Conexão SOMENTE LEITURA sobre um Redis DE VERDADE — usada como `source_connection` de
    `migration/data_migration.py`. Colunas por tabela são re-inferidas na conexão (mesma lógica de
    `infer_schema_from_redis`) pra nunca divergir do que `RedisParser` já reportou como schema."""

    def __init__(self, uri: str, *, sample_size: int = _DEFAULT_SAMPLE_SIZE, keys_per_prefix: int = _DEFAULT_KEYS_PER_PREFIX):
        import redis

        self._client = redis.Redis.from_url(uri, decode_responses=True, socket_connect_timeout=5)
        self._client.ping()
        self._sample_size = sample_size
        self._keys_per_prefix = keys_per_prefix
        self._columns_cache: dict[str, list[str]] = {}

    def _columns_for(self, table_name: str) -> list[str]:
        if table_name not in self._columns_cache:
            schema, _ = infer_schema_from_redis(
                self._client, sample_size=self._sample_size, keys_per_prefix=self._keys_per_prefix
            )
            for table in schema.tables:
                self._columns_cache[table.name] = [c.name for c in table.columns]
        if table_name not in self._columns_cache:
            raise LookupError(f"Tabela '{table_name}' não encontrada neste Redis.")
        return self._columns_cache[table_name]

    def _keys_for(self, table_name: str):
        prefix = "" if table_name == _ROOT_TABLE else f"{table_name}:"
        for key in self._client.scan_iter(count=1000):
            found_table, _ = _split_key(key)
            if found_table == table_name:
                yield key

    def cursor(self) -> RedisSourceCursor:
        return RedisSourceCursor(self)

    def execute(self, sql: str, params=None):
        return self.cursor().execute(sql, params)

    def commit(self):
        pass  # somente leitura — nada pra commitar.

    def close(self):
        self._client.close()


def open_redis_source(uri: str) -> RedisSourceConnection:
    return RedisSourceConnection(uri)


__all__ = [
    "RedisParser",
    "RedisSourceConnection",
    "infer_schema_from_redis",
    "open_redis_source",
]
