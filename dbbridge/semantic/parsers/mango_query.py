"""Parser PARCIAL de Mango (`_find`, CouchDB) -> `DocumentOperation` (Semantic IR).

Mango foi desenhado pelos proprios autores do CouchDB pra ficar estruturalmente parecido com o
selector de query do MongoDB (`$eq`/`$gt`/`$lt`/`$in`/`$or`/`$and`/`$exists`/...), mas NAO e 1:1 —
diferencas REAIS e documentadas (docs.couchdb.org/en/stable/ddocs/mango.html), nao suposicao:

- `$beginsWith` existe em Mango (desde CouchDB 3.4) e NAO existe em MongoDB — operador de prefixo
  que usa indice json de forma eficiente (Mongo exigiria `$regex` ancorado, sem operador dedicado).
- `$keyMapMatch` existe em Mango (casa pelo menos uma CHAVE de um campo-mapa contra um selector) e
  NAO tem equivalente direto no selector de `find()` do MongoDB.
- Mango NAO tem `$expr`, `$where`, `$jsonSchema`, os operadores geoespaciais (`$geoWithin`/
  `$geoIntersects`/`$near`/`$centerSphere`) nem os bitwise (`$bitsAllSet`/`$bitsAllClear`/...) que
  MongoDB tem.
- `$regex` em Mango NAO aceita um `$options` separado como MongoDB — flags (ex: case-insensitive)
  vao embutidas no proprio padrao via sintaxe inline do PCRE, tipo `"(?i)padrao"`. A documentacao do
  CouchDB tambem afirma explicitamente que `$regex` NUNCA usa indice (sempre varre), o que e uma
  garantia mais forte/pessimista do que o MongoDB declara pro dele.
- A doc do CouchDB agrupa `$all`/`$elemMatch`/`$allMatch`/`$keyMapMatch` como "combination operators"
  junto de `$and`/`$or`/`$not`/`$nor` — MongoDB documenta os primeiros como "array query operators",
  categoria separada dos operadores logicos. E so taxonomia de documentacao (nao muda o uso), mas e
  uma diferenca real entre as duas docs que vale registrar pra quem for comparar as duas APIs.
- Mango EXIGE um indice ja criado (`POST /db/_index`) cobrindo os campos de `sort`, NA MESMA ORDEM,
  pra query funcionar — sem isso a consulta FALHA (`no_usable_index` / "No index exists for this
  sort, try indexing by the sort fields."), nao e so uma questao de performance como seria em
  MongoDB (que faz sort sem indice — so mais lento, nunca erro). Ver `automation/couchdb_target.py`.

CouchDB tambem tem um SEGUNDO mecanismo de consulta, mais antigo e fundamentalmente diferente:
views map/reduce (JavaScript, dentro de design documents), que nao sao baseadas em selector. Esse
modulo trata QUALQUER construcao baseada em view como reconhecida-mas-nao-interpretada (mesmo
principio de `dialects/oracle.py` pra corpo de PROCEDURE/TRIGGER PL/SQL): nunca tentamos interpretar
o JS de `map`/`reduce` pra adivinhar o que ele calcula, so reconhecemos a construcao como valida e
sinalizamos isso explicitamente (`recognize_view_definition`), e permitimos representar uma
CONSULTA contra uma view existente como `DocumentOperation` sem fingir que sabemos o que a view
calcula (`parse_view_query`).

Entrada e a estrutura de dados ja parseada (dict/list — o formato natural do corpo JSON de uma
chamada `POST /db/_find` ou de um design document), nao texto bruto: extrair esse dict de dentro do
codigo da aplicacao e responsabilidade de `refactor/languages/`, nao deste modulo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..operations import DocumentOperation, OperationKind

# "Condition operators" na doc do CouchDB — aplicados a um campo especifico.
_CONDITION_OPERATORS = {
    "$lt",
    "$lte",
    "$eq",
    "$ne",
    "$gte",
    "$gt",
    "$exists",
    "$type",
    "$in",
    "$nin",
    "$size",
    "$mod",
    "$regex",
    "$beginsWith",  # CouchDB 3.4+, sem equivalente em MongoDB (ver docstring do modulo).
}

# "Combination operators" na doc do CouchDB — inclui logicos (`$and`/`$or`/`$not`/`$nor`) E os que
# MongoDB chama de "array query operators" (`$all`/`$elemMatch`/`$allMatch`), mais `$keyMapMatch`
# (sem equivalente direto no selector de find() do MongoDB).
_COMBINATION_OPERATORS = {
    "$and",
    "$or",
    "$not",
    "$nor",
    "$all",
    "$elemMatch",
    "$allMatch",
    "$keyMapMatch",
}

# `$text` so funciona se o plugin de busca (Clouseau ou Nouveau, servicos Java externos) estiver
# habilitado — NAO vem ligado por padrao numa instalacao nova (ver FeatureSet proposto pra
# "couchdb", supports_full_text=False). Reconhecido, mas sempre com nota explicita.
_SEARCH_PLUGIN_OPERATORS = {"$text"}

_RECOGNIZED_OPERATORS = _CONDITION_OPERATORS | _COMBINATION_OPERATORS | _SEARCH_PLUGIN_OPERATORS

# Chaves cujo valor e uma LISTA de selectors aninhados (precisa recursar em cada item).
_NESTED_SELECTOR_LIST_KEYS = {"$and", "$or", "$nor"}
# Chaves cujo valor e um UNICO selector aninhado (precisa recursar direto no valor).
_NESTED_SELECTOR_DICT_KEYS = {"$not", "$elemMatch", "$allMatch"}
# Chaves cujo valor e uma lista de LITERAIS (nao selectors) — nunca recursar dentro delas.
_LITERAL_LIST_KEYS = {"$in", "$nin", "$all"}

_SORT_REQUIRES_INDEX_NOTE = (
    "Mango exige um indice ja criado cobrindo os campos de 'sort', na mesma ordem, ou a consulta "
    "falha (erro 'no_usable_index') — diferente de MongoDB, que ordena sem indice (so mais lento, "
    "nunca erro). Ver automation/couchdb_target.py para sugestao de indice a partir da IR de origem."
)
_REGEX_NO_INDEX_NOTE = (
    "'$regex' documentado pelo CouchDB como nunca usando indice (sempre varredura) — evitar em "
    "datasets grandes; flags (ex: case-insensitive) vao inline no padrao, tipo '(?i)padrao', Mango "
    "nao tem um '$options' separado como MongoDB."
)
_SEARCH_PLUGIN_NOTE = (
    "'$text' so funciona com o plugin de busca (Clouseau ou Nouveau, servico Java externo) "
    "habilitado — nao vem ligado por padrao; sem ele, a consulta falha."
)
_UPSERT_MVCC_NOTE = (
    "CouchDB nao tem upsert atomico verdadeiro: PUT numa doc existente exige o '_rev' atual "
    "(MVCC) — o chamador precisa ja saber o _rev (normalmente via GET previo), diferente do "
    "'upsert: true' do MongoDB, que nao exige o cliente saber o estado anterior."
)
_MULTI_DOC_TX_NOTE = (
    "CouchDB nao suporta transacao multi-documento (por design, dado o modelo distribuido) — "
    "so ha atomicidade por documento via MVCC/_rev. Ver FeatureSet proposto pra 'couchdb': "
    "supports_multi_document_transactions=False."
)
_VIEW_NOT_INTERPRETED_NOTE = (
    "Consulta contra view map/reduce (design document), NAO baseada em selector Mango — "
    "construcao reconhecida como valida, mas o corpo JavaScript de map/reduce da view NAO e "
    "interpretado/traduzido aqui (mesmo principio de dialects/oracle.py pra corpo de "
    "PROCEDURE/TRIGGER PL/SQL: nunca adivinhamos o que o JS calcula). Ver recognize_view_definition."
)


@dataclass
class MangoParseResult:
    operation: DocumentOperation
    recognized_operators: list[str] = field(default_factory=list)
    unrecognized_operators: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "operation": self.operation.to_dict(),
            "recognized_operators": self.recognized_operators,
            "unrecognized_operators": self.unrecognized_operators,
            "notes": self.notes,
        }


def _walk_selector(node: object, used: set[str], unrecognized: list[str]) -> None:
    """Percorre um selector Mango recursivamente coletando operadores usados. Qualquer chave
    iniciada em '$' que nao esteja em `_RECOGNIZED_OPERATORS` vira `unrecognized`, NUNCA e
    silenciosamente ignorada (mesmo principio de `mongo_query.py` pra estagios de pipeline)."""
    if isinstance(node, dict):
        for key, value in node.items():
            if isinstance(key, str) and key.startswith("$"):
                if key in _RECOGNIZED_OPERATORS:
                    used.add(key)
                else:
                    unrecognized.append(key)
                if key in _NESTED_SELECTOR_LIST_KEYS and isinstance(value, list):
                    for sub in value:
                        _walk_selector(sub, used, unrecognized)
                elif key in _NESTED_SELECTOR_DICT_KEYS and isinstance(value, dict):
                    _walk_selector(value, used, unrecognized)
                elif key in _LITERAL_LIST_KEYS:
                    continue  # valor e lista de literais, nao selectors aninhados.
                elif key not in _NESTED_SELECTOR_LIST_KEYS and key not in _NESTED_SELECTOR_DICT_KEYS:
                    _walk_selector(value, used, unrecognized)
            else:
                _walk_selector(value, used, unrecognized)
    elif isinstance(node, list):
        for item in node:
            _walk_selector(item, used, unrecognized)


def _notes_for_selector(used_operators: set[str], sort: list[str] | None) -> list[str]:
    notes: list[str] = []
    if sort:
        notes.append(_SORT_REQUIRES_INDEX_NOTE)
    if "$regex" in used_operators:
        notes.append(_REGEX_NO_INDEX_NOTE)
    if "$text" in used_operators:
        notes.append(_SEARCH_PLUGIN_NOTE)
    return notes


def parse_find(
    collection: str,
    selector: dict | None = None,
    *,
    fields: list[str] | None = None,
    sort: list[str] | None = None,
    limit: int | None = None,
    skip: int | None = None,
) -> MangoParseResult:
    """Parseia o corpo (ja em dict) de uma chamada `POST /{db}/_find` -> `DocumentOperation`.

    Nomeado com o vocabulario real de Mango (`selector`/`fields`), nao os nomes do driver PyMongo
    (`filter`/`projection`) usados em `mongo_query.py` — a estrutura resultante e a mesma IR
    (`DocumentOperation`), so os nomes de parametro respeitam a API real de cada banco.
    """
    used: set[str] = set()
    unrecognized: list[str] = []
    if selector:
        _walk_selector(selector, used, unrecognized)

    op = DocumentOperation(
        kind=OperationKind.READ,
        collection=collection,
        filters=[selector] if selector else [],
        projections=list(fields) if fields else [],
        sort=sort or [],
        limit=limit,
        skip=skip,
    )
    return MangoParseResult(
        operation=op,
        recognized_operators=sorted(used),
        unrecognized_operators=unrecognized,
        notes=_notes_for_selector(used, sort),
    )


def parse_write(
    collection: str,
    kind: OperationKind,
    *,
    selector: dict | None = None,
    upsert: bool = False,
    in_transaction: bool = False,
) -> MangoParseResult:
    """Parseia uma operacao de escrita (PUT/DELETE de documento, ou `_bulk_docs`) -> `DocumentOperation`.

    `selector` aqui so faz sentido pra UPDATE/DELETE direcionado por um `_find` previo (CouchDB nao
    tem um `updateMany(filter, ...)` atomico como MongoDB — cada documento e escrito individualmente
    com seu proprio `_id`/`_rev`); mantido como lista de filtros na IR pelo mesmo motivo que
    `mongo_query.py::parse_write` mantem.
    """
    used: set[str] = set()
    unrecognized: list[str] = []
    if selector:
        _walk_selector(selector, used, unrecognized)

    op = DocumentOperation(
        kind=kind,
        collection=collection,
        filters=[selector] if selector else [],
        upsert=upsert,
        in_transaction=in_transaction,
    )
    notes: list[str] = []
    if upsert:
        notes.append(_UPSERT_MVCC_NOTE)
    if in_transaction:
        notes.append(_MULTI_DOC_TX_NOTE)
    return MangoParseResult(
        operation=op,
        recognized_operators=sorted(used),
        unrecognized_operators=unrecognized,
        notes=notes,
    )


def parse_view_query(
    collection: str,
    design_document: str,
    view_name: str,
    *,
    key: object = None,
    startkey: object = None,
    endkey: object = None,
    group: bool = False,
    group_level: int | None = None,
    reduce: bool | None = None,
    include_docs: bool = False,
    descending: bool = False,
    limit: int | None = None,
    skip: int | None = None,
) -> MangoParseResult:
    """Reconhece uma consulta contra uma view map/reduce (`GET /{db}/_design/{ddoc}/_view/{view}`)
    como `DocumentOperation`, SEM interpretar o que a view calcula. Os parametros da consulta
    (key/startkey/endkey/group/reduce/...) sao capturados verbatim num estagio de pipeline
    explicitamente rotulado `$mapReduceView` — nunca traduzidos pra selector, porque nao sabemos (e
    nao adivinhamos) a semantica do `map`/`reduce` JavaScript por tras da view.
    """
    spec = {
        "design_document": design_document,
        "view": view_name,
        "key": key,
        "startkey": startkey,
        "endkey": endkey,
        "group": group,
        "group_level": group_level,
        "reduce": reduce,
        "include_docs": include_docs,
        "descending": descending,
    }
    op = DocumentOperation(
        kind=OperationKind.READ,
        collection=collection,
        pipeline_stages=[{"stage": "$mapReduceView", "spec": spec}],
        limit=limit,
        skip=skip,
    )
    return MangoParseResult(operation=op, notes=[_VIEW_NOT_INTERPRETED_NOTE])


_BUILTIN_REDUCE_FUNCTIONS = {"_sum", "_count", "_stats"}


@dataclass
class ViewDefinition:
    name: str
    map_source: str
    has_reduce: bool
    reduce_is_builtin: bool | None
    reduce_source: str | None

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "map_source": self.map_source,
            "has_reduce": self.has_reduce,
            "reduce_is_builtin": self.reduce_is_builtin,
            "reduce_source": self.reduce_source,
        }


@dataclass
class DesignDocumentViewRecognition:
    design_document: str
    views: list[ViewDefinition] = field(default_factory=list)
    malformed_views: list[str] = field(default_factory=list)
    note: str = _VIEW_NOT_INTERPRETED_NOTE

    def to_dict(self) -> dict:
        return {
            "design_document": self.design_document,
            "views": [v.to_dict() for v in self.views],
            "malformed_views": self.malformed_views,
            "note": self.note,
        }


def recognize_view_definition(design_document: str, design_doc_body: dict) -> DesignDocumentViewRecognition:
    """Reconhece (sem interpretar) as views map/reduce de um design document ja parseado (dict JSON
    real de `_design/<nome>`). Nunca levanta excecao pra entrada malformada — views cujo formato
    nao bate com `{"map": "...", "reduce"?: "..."}` sao registradas em `malformed_views`, nao
    derrubam a chamada (mesmo principio de "nunca crashar, nunca adivinhar" do resto do projeto).
    """
    views: list[ViewDefinition] = []
    malformed: list[str] = []
    raw_views = design_doc_body.get("views") if isinstance(design_doc_body, dict) else None

    if isinstance(raw_views, dict):
        for view_name, view_spec in raw_views.items():
            if not isinstance(view_spec, dict) or "map" not in view_spec:
                malformed.append(str(view_name))
                continue
            reduce_source = view_spec.get("reduce")
            has_reduce = reduce_source is not None
            reduce_is_builtin = (reduce_source in _BUILTIN_REDUCE_FUNCTIONS) if has_reduce else None
            views.append(
                ViewDefinition(
                    name=str(view_name),
                    map_source=view_spec["map"],
                    has_reduce=has_reduce,
                    reduce_is_builtin=reduce_is_builtin,
                    reduce_source=reduce_source,
                )
            )

    return DesignDocumentViewRecognition(design_document=design_document, views=views, malformed_views=malformed)


__all__ = [
    "MangoParseResult",
    "ViewDefinition",
    "DesignDocumentViewRecognition",
    "parse_find",
    "parse_write",
    "parse_view_query",
    "recognize_view_definition",
]
