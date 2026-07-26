"""Dialeto DBF (dBASE III/IV/5, Visual FoxPro): fonte de dados LEGADA, nunca alvo.

Diferente dos outros 10 dialetos (dialects/sqlite.py etc.), DBF não tem DDL — o schema (nome/tipo/
tamanho de cada campo) vive dentro do próprio arquivo `.dbf`, no mesmo header binário que precede os
registros. Não existe "CREATE TABLE" pra extrair como texto. Por isso `DBFParser.parse(sql)` trata o
parâmetro `sql` como um CAMINHO (arquivo `.dbf` único, ou pasta com vários — cada um vira uma tabela),
não como um script SQL — mesma lógica já usada em `server/uploads/schema_introspection._build_dsn()`
pra sqlite/duckdb, onde "database" já é um caminho de arquivo em vez de uma DSN.

A leitura binária de verdade é delegada ao `dbfread` (pip install dbbridgekit[dbf]) — biblioteca pura
Python, madura, só-leitura — em vez de reimplementar o parsing de header (mesmo raciocínio já usado
pra Postgres: reaproveitar uma ferramenta madura em vez de reinventar, ver
`schema_introspection._extract_postgres_live` sobre `pg_dump`).

DBF nunca é ALVO: não existe `DBFRenderer` (nenhum `register_renderer` aqui) — não faria sentido
"escrever" de volta pra um formato dBASE, e ninguém pediu isso. `DBFSourceConnection` (fim do arquivo)
é uma conexão SOMENTE LEITURA usada como `source_connection` de `migration/data_migration.py`,
plugada direto no CLI (`cli.py`, comandos `migrate-data`/`validate`, quando `--from dbf`) — não
passa por `compat/runtime.py::connect()`, que é especificamente pra Compatibility Mode (código de
app rodando AO VIVO contra um alvo real); DBF nunca é alvo de nada.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from ..core.ir import Column, Schema, Table
from ..core.parser import DialectParser, ParseFinding, ParseResult, register_parser
from ..core.types import Ambiguity, CanonicalType

_IDENT_RE = re.compile(r"[^a-zA-Z0-9_]")


def _normalize_ident(raw: str) -> str:
    """DBF nomes de campo/tabela são historicamente CAIXA-ALTA (limite de 10-11 chars) e podem ter
    caracteres que não são identificador SQL válido — normaliza pro mesmo formato que os renderers
    (postgres.py etc.) emitem sem aspas (minúsculo, sem acento/símbolo)."""
    name = _IDENT_RE.sub("_", raw).strip("_").lower()
    if not name:
        name = "campo"
    if name[0].isdigit():
        name = f"c_{name}"
    return name


def _normalize_table_name(stem: str) -> str:
    name = _IDENT_RE.sub("_", stem).strip("_").lower()
    if not name:
        name = "tabela"
    if name[0].isdigit():
        name = f"t_{name}"
    return name


def _dbf_field_to_column(f) -> tuple[Column | None, ParseFinding | None]:
    """Mapeia um `dbfread.DBFField` pro vocabulário canônico. Cada ramo documenta a fonte da regra
    (spec dBASE/FoxPro), nunca um chute."""
    name = _normalize_ident(f.name)
    t = f.type

    if t == "0":
        # `_NullFlags`: campo interno do Visual FoxPro (bitmap de quais colunas são NULL) — nunca
        # dado do usuário, mesmo raciocínio de pular `sqlite_sequence` no dialeto sqlite.
        return None, None

    if t == "C":
        return Column(name=name, type=CanonicalType.VARCHAR, length=max(f.length, 1)), None

    if t == "N":
        if f.decimal_count > 0:
            # Campo N dBASE guarda o número como texto ASCII de largura fixa `length` (inclui sinal
            # e ponto decimal); `precision` no sentido de NUMERIC(p,s) é dígitos SIGNIFICATIVOS, daí
            # -1 pro ponto — convenção padrão usada por ferramentas de migração DBF->SQL.
            precision = max(f.length - 1, f.decimal_count)
            return Column(name=name, type=CanonicalType.NUMERIC, precision=precision, scale=f.decimal_count), None
        if f.length > 18:
            finding = ParseFinding(
                Ambiguity.UNSUPPORTED_TYPE,
                f.name,
                f"Campo numérico '{f.name}' (N, {f.length} dígitos, 0 casas decimais) excede a faixa "
                f"de BIGINT (max ~18-19 dígitos) — mapeado como NUMERIC({f.length},0) pra não truncar.",
            )
            return Column(name=name, type=CanonicalType.NUMERIC, precision=f.length, scale=0), finding
        canonical = CanonicalType.INTEGER if f.length <= 9 else CanonicalType.BIGINT
        return Column(name=name, type=canonical), None

    if t == "F":
        # Float dBASE (ponto flutuante, precisão variável) — sem casas fixas garantidas como N.
        return Column(name=name, type=CanonicalType.FLOAT), None

    if t == "I":
        # Integer (FoxPro/dBASE7): sempre 4 bytes binários = cabe em INTEGER de verdade.
        return Column(name=name, type=CanonicalType.INTEGER), None

    if t == "Y":
        # Currency (FoxPro): sempre 8 bytes binários, 4 casas decimais fixas por spec — não varia
        # com `f.length`/`f.decimal_count` (que o dbfread não popula de forma útil pra este tipo).
        return Column(name=name, type=CanonicalType.NUMERIC, precision=19, scale=4), None

    if t == "B":
        # Ambíguo entre dialetos: em Visual FoxPro é Double (8 bytes binários); em dBASE IV puro
        # seria ponteiro de memo binário. Assumido Double (uso dominante hoje é FoxPro-family) —
        # documentado como limitação explícita em refactor/capabilities.py, nunca silencioso.
        return Column(name=name, type=CanonicalType.FLOAT), None

    if t == "L":
        return Column(name=name, type=CanonicalType.BOOLEAN), None

    if t == "D":
        return Column(name=name, type=CanonicalType.DATE), None

    if t == "T":
        return Column(name=name, type=CanonicalType.DATETIME), None

    if t == "M":
        # Memo: texto de tamanho livre num arquivo companheiro (.dbt/.fpt). Conteúdo só é lido de
        # verdade na migração de DADOS (DBFSourceConnection, abaixo) — aqui só garante a coluna TEXT.
        return Column(name=name, type=CanonicalType.TEXT), None

    if t in ("G", "P"):
        finding = ParseFinding(
            Ambiguity.UNSUPPORTED_TYPE,
            f.name,
            f"Campo '{f.name}' (tipo {t}, OLE/Imagem) mapeado como BINARY — conteúdo pode não ser "
            "recuperável sem o driver/aplicação original que o gravou.",
        )
        return Column(name=name, type=CanonicalType.BINARY), finding

    finding = ParseFinding(
        Ambiguity.UNSUPPORTED_TYPE, f.name, f"Tipo de campo DBF '{t}' não reconhecido — assumido TEXT."
    )
    return Column(name=name, type=CanonicalType.TEXT), finding


def _open_dbf(path: Path):
    import dbfread

    # ignore_missing_memofile=True: precisamos só do HEADER (schema) aqui — um .dbt/.fpt ausente
    # não deveria impedir descobrir que a coluna existe, só limitaria a LEITURA do conteúdo memo
    # depois (ver DBFSourceConnection). load=False: não lê os registros, só o cabeçalho (rápido
    # mesmo em arquivos grandes).
    return dbfread.DBF(str(path), load=False, ignore_missing_memofile=True)


def _read_dbf_schema(path: Path) -> tuple[Table | None, list[ParseFinding]]:
    findings: list[ParseFinding] = []
    try:
        table_dbf = _open_dbf(path)
    except ImportError as exc:
        findings.append(
            ParseFinding(
                Ambiguity.UNRECOGNIZED_DDL, str(path), f"Leitura de .dbf requer: pip install dbbridgekit[dbf] ({exc})"
            )
        )
        return None, findings
    except Exception as exc:
        findings.append(
            ParseFinding(Ambiguity.UNRECOGNIZED_DDL, str(path), f"Não foi possível ler o cabeçalho de '{path.name}': {exc}")
        )
        return None, findings

    columns: list[Column] = []
    for f in table_dbf.fields:
        col, finding = _dbf_field_to_column(f)
        if finding:
            findings.append(finding)
        if col:
            columns.append(col)

    if not columns:
        findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, str(path), f"'{path.name}' não tem nenhuma coluna reconhecida."))
        return None, findings

    # DBF não guarda chave primária no arquivo em si (índices .cdx/.mdx, quando existem, ficam em
    # arquivos separados e NÃO são lidos aqui) — nenhuma coluna é marcada primary_key, de propósito,
    # nunca um chute de qual campo "parece" ser a chave.
    return Table(name=_normalize_table_name(path.stem), columns=columns), findings


class DBFParser(DialectParser):
    name = "dbf"

    def parse(self, sql: str) -> ParseResult:
        """`sql` aqui é um CAMINHO (arquivo `.dbf` ou pasta com `.dbf`), não DDL texto — ver
        docstring do módulo pro motivo."""
        schema = Schema()
        findings: list[ParseFinding] = []
        path = Path(sql)

        if not path.exists():
            findings.append(
                ParseFinding(
                    Ambiguity.UNRECOGNIZED_DDL,
                    sql,
                    f"Caminho '{sql}' não existe (dialeto dbf espera um arquivo .dbf ou uma pasta com "
                    ".dbf — não DDL texto).",
                )
            )
            return ParseResult(schema=schema, findings=findings)

        if path.is_dir():
            dbf_paths = sorted(p for p in path.iterdir() if p.suffix.lower() == ".dbf")
            if not dbf_paths:
                findings.append(ParseFinding(Ambiguity.UNRECOGNIZED_DDL, sql, f"Pasta '{sql}' não tem nenhum arquivo .dbf."))
        else:
            dbf_paths = [path]

        for dbf_path in dbf_paths:
            table, table_findings = _read_dbf_schema(dbf_path)
            findings.extend(table_findings)
            if table is not None:
                schema.tables.append(table)

        return ParseResult(schema=schema, findings=findings)


register_parser("dbf", DBFParser())


# ---------------------------------------------------------------------------
# Leitura de DADOS: conexão somente-leitura pra `migration/data_migration.py`. Não é um dialeto
# "connect()" genérico (ver docstring do módulo) — só entende os 3 formatos de SELECT que
# `data_migration.py` de fato emite, nunca um mini-motor SQL genérico.
# ---------------------------------------------------------------------------

_SELECT_LIMIT0_RE = re.compile(r"^SELECT\s+\*\s+FROM\s+(\w+)\s+WHERE\s+1\s*=\s*0$", re.IGNORECASE)
_SELECT_COUNT_RE = re.compile(r"^SELECT\s+COUNT\(\*\)\s+FROM\s+(\w+)$", re.IGNORECASE)
_SELECT_COLS_RE = re.compile(r"^SELECT\s+(.+?)\s+FROM\s+(\w+)$", re.IGNORECASE)


@dataclass
class _DBFTableHandle:
    dbf: object  # dbfread.DBF
    normalized_to_original: dict[str, str]


class DBFSourceCursor:
    def __init__(self, conn: "DBFSourceConnection"):
        self._conn = conn
        self.description: list[tuple[str]] | None = None
        self._rows_iter = iter(())

    def execute(self, sql: str, params=None):
        stmt = sql.strip().rstrip(";")

        m = _SELECT_LIMIT0_RE.match(stmt)
        if m:
            handle = self._conn._table(m.group(1))
            self.description = [(name,) for name in handle.normalized_to_original]
            self._rows_iter = iter(())
            return self

        m = _SELECT_COUNT_RE.match(stmt)
        if m:
            handle = self._conn._table(m.group(1))
            count = sum(1 for _ in handle.dbf)
            self.description = [("count",)]
            self._rows_iter = iter([(count,)])
            return self

        m = _SELECT_COLS_RE.match(stmt)
        if m and "COUNT(" not in m.group(1).upper():
            handle = self._conn._table(m.group(2))
            cols = [c.strip() for c in m.group(1).split(",")]
            try:
                original_cols = [handle.normalized_to_original[c] for c in cols]
            except KeyError as exc:
                raise LookupError(f"Coluna {exc} não existe na tabela DBF '{m.group(2)}'.") from None
            self.description = [(c,) for c in cols]
            self._rows_iter = (tuple(rec[oc] for oc in original_cols) for rec in handle.dbf)
            return self

        raise NotImplementedError(
            "Conexão DBF (somente leitura) só entende os padrões de SELECT usados por "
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


class DBFSourceConnection:
    """Conexão SOMENTE LEITURA sobre arquivo(s) `.dbf` real(is) — usada como `source_connection` de
    `migration/data_migration.py`. `path` pode ser um arquivo `.dbf` único ou uma pasta com vários
    (mesma convenção do `DBFParser`, nomes de tabela normalizados do mesmo jeito — ver
    `_normalize_table_name`, reaproveitada aqui pra nunca divergir entre schema e dado)."""

    def __init__(self, path: str):
        self._path = Path(path)
        if not self._path.exists():
            raise FileNotFoundError(f"Caminho DBF '{path}' não existe.")
        self._handles: dict[str, _DBFTableHandle] = {}

    def _iter_dbf_paths(self) -> list[Path]:
        if self._path.is_dir():
            return sorted(p for p in self._path.iterdir() if p.suffix.lower() == ".dbf")
        return [self._path]

    def _table(self, name: str) -> _DBFTableHandle:
        key = name.lower()
        if key not in self._handles:
            for p in self._iter_dbf_paths():
                if _normalize_table_name(p.stem) == key:
                    dbf = _open_dbf(p)
                    mapping = {_normalize_ident(f.name): f.name for f in dbf.fields if f.type != "0"}
                    self._handles[key] = _DBFTableHandle(dbf=dbf, normalized_to_original=mapping)
                    break
            else:
                raise LookupError(f"Tabela '{name}' não encontrada em '{self._path}'.")
        return self._handles[key]

    def cursor(self) -> DBFSourceCursor:
        return DBFSourceCursor(self)

    def execute(self, sql: str, params=None):
        return self.cursor().execute(sql, params)

    def commit(self):
        pass  # somente leitura — nada pra commitar.

    def close(self):
        pass


def open_dbf_source(path: str) -> DBFSourceConnection:
    return DBFSourceConnection(path)
