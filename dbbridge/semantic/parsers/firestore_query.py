"""Parser PARCIAL de query Firestore (ja estruturada) -> `DocumentOperation` (Semantic IR).

Firestore NAO tem uma linguagem de query textual nem um dict de filtro estilo MongoDB: a API real
(Python/Node/Java, `google-cloud-firestore`) e um builder fluente de metodos encadeados --
`collection.where(field, op, value).order_by(field, direction=...).limit(n)`. Extrair essa cadeia
de dentro do codigo-fonte da aplicacao e responsabilidade de `refactor/languages/`, fora de escopo
aqui (mesmo recorte que `semantic/parsers/mongo_query.py` ja documenta pro Mongo). Este modulo
recebe a query JA ESTRUTURADA: uma lista de tuplas `(field, operator, value)` de clausulas `where`,
mais `order_by`/`limit`/`offset` opcionais -- mesmo nivel de abstracao do `parse_find()` do Mongo,
so que a forma do filtro e outra (tuplas, nao um dict aninhado), porque a API real do Firestore e
outra.

Vocabulario de operador -- verificado contra a documentacao oficial (firebase.google.com/docs/
firestore e cloud.google.com/firestore/docs, 2026): `==`, `<`, `<=`, `>`, `>=`, `!=`,
`array-contains`, `array-contains-any`, `in`, `not-in`. Qualquer operador fora dessa lista fechada
vira sinal explicito em `unrecognized_operators`, NUNCA convertido por adivinhacao (mesmo principio
de `mongo_query.py`/`cql.py`: nivel de suporte `partial`, nunca `fully_supported`).

Tambem valida regras de forma de query que sao restricoes REAIS e documentadas da API (nao
estilisticas): `!=`/`not-in` no maximo uma vez cada e nunca combinados entre si; `in`/
`array-contains-any` limitados a 30 valores de disjuncao, `not-in` a 10; `array-contains-any` no
maximo uma vez por query. Combinacoes invalidas viram `invalid_combinations`, nunca "corrigidas"
silenciosamente.

O calculo mais importante deste modulo e o `composite_index_hint`: um palpite MECANICO (aplicando
regra documentada, nunca adivinhacao) sobre se a combinacao de where/order_by, DA FORMA COMO FOI
PASSADA, exigiria um indice composto explicito em runtime. Firestore cria um indice de campo unico
automaticamente pra cada campo, mas QUALQUER combinacao real de multiplos campos (filtro + orderBy
em campo diferente, orderBy composto, `array-contains`/`array-contains-any` + outra clausula,
multiplos campos com filtro de desigualdade) normalmente exige um indice composto definido
manualmente -- sem ele, a query falha em runtime (o SDK real devolve um erro com o link exato do
Console/gcloud pra criar o indice faltante; nao ha degradacao silenciosa, ha falha dura). Verificado
em:
  - https://firebase.google.com/docs/firestore/query-data/index-overview
  - https://firebase.google.com/docs/firestore/query-data/multiple-range-fields (2024+: Firestore
    passou a permitir filtro de desigualdade em MULTIPLOS campos na mesma query -- ate 10 campos --
    algo que documentacao/memoria mais antiga descrevia como proibido; sempre exige indice
    composto quando usado).

Este hint e so um SINAL pro nivel de UMA query. A decisao de "quais indices compostos criar de
fato" pra um schema inteiro (a partir de indexes/unique/foreign keys da origem relacional) fica em
`automation/firestore_target.py`, que segue a mesma disciplina de `automation/key_value_target.py`:
sempre `manual_review`, nunca aplicado automaticamente (indice composto tem custo real de
armazenamento e de leitura de entradas de indice em Firestore).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..operations import DocumentOperation, OperationKind

# Vocabulario real de operador do Firestore -- lista fechada, verificada contra a documentacao
# oficial, nunca extrapolada por analogia com outro banco (Firestore NAO tem $regex, $exists,
# $elemMatch, etc. do MongoDB).
RECOGNIZED_OPERATORS = frozenset(
    {"==", "<", "<=", ">", ">=", "!=", "array-contains", "array-contains-any", "in", "not-in"}
)

_EQUALITY_OPERATORS = frozenset({"==", "in"})
_RANGE_OPERATORS = frozenset({"<", "<=", ">", ">=", "!="})
_ARRAY_OPERATORS = frozenset({"array-contains", "array-contains-any"})

# Limites documentados (verificados em cloud.google.com/firestore/docs/query-data/queries e
# .../multiple-range-fields) -- nunca inventados.
_MAX_RANGE_FIELDS = 10
_MAX_DISJUNCTION_VALUES = 30  # 'in' / 'array-contains-any'
_MAX_NOT_IN_VALUES = 10

_RECOGNIZED_DIRECTIONS = frozenset({"ASCENDING", "DESCENDING"})

WhereClause = tuple[str, str, Any]


@dataclass
class CompositeIndexHint:
    """Sinal MECANICO (nunca palpite) sobre se a query, da forma como foi passada, exigiria um
    indice composto explicito pra rodar em producao sem falhar em runtime."""

    required: bool
    fields: list[str] = field(default_factory=list)
    reason: str = ""

    def to_dict(self) -> dict:
        return {"required": self.required, "fields": self.fields, "reason": self.reason}


@dataclass
class FirestoreParseResult:
    operation: DocumentOperation
    unrecognized_operators: list[str] = field(default_factory=list)
    unrecognized_order_directions: list[str] = field(default_factory=list)
    invalid_combinations: list[str] = field(default_factory=list)
    composite_index_hint: CompositeIndexHint | None = None

    def to_dict(self) -> dict:
        return {
            "operation": self.operation.to_dict(),
            "unrecognized_operators": self.unrecognized_operators,
            "unrecognized_order_directions": self.unrecognized_order_directions,
            "invalid_combinations": self.invalid_combinations,
            "composite_index_hint": self.composite_index_hint.to_dict() if self.composite_index_hint else None,
        }


def _normalize_order_by(order_by: list[Any] | None) -> tuple[list[tuple[str, str]], list[str]]:
    normalized: list[tuple[str, str]] = []
    unrecognized: list[str] = []
    for entry in order_by or []:
        if isinstance(entry, str):
            normalized.append((entry, "ASCENDING"))
            continue
        field_name, direction = entry
        upper = direction.upper() if isinstance(direction, str) else direction
        if upper not in _RECOGNIZED_DIRECTIONS:
            unrecognized.append(f"{field_name} {direction!r}")
            continue
        normalized.append((field_name, upper))
    return normalized, unrecognized


def _composite_index_hint(
    equality_fields: set[str], range_fields: set[str], array_fields: set[str], order_fields: list[str]
) -> CompositeIndexHint:
    distinct_fields = sorted(equality_fields | range_fields | array_fields | set(order_fields))

    if len(order_fields) > 1:
        return CompositeIndexHint(
            True,
            distinct_fields,
            "orderBy() composto (mais de um campo) sempre exige indice composto -- indice de "
            "campo unico so cobre ordenacao por UM campo (verificado em index-overview).",
        )

    all_fields = equality_fields | range_fields | array_fields | set(order_fields)
    if array_fields and len(all_fields) > len(array_fields):
        return CompositeIndexHint(
            True,
            distinct_fields,
            "'array-contains'/'array-contains-any' combinado com qualquer outra clausula (filtro "
            "adicional ou orderBy) esta listado na documentacao oficial entre os casos que exigem "
            "indice composto explicito.",
        )

    if len(range_fields) > 1:
        return CompositeIndexHint(
            True,
            distinct_fields,
            "multiplos campos com filtro de desigualdade (<,<=,>,>=,!=) na mesma query -- "
            "suportado desde o recurso 'range/inequality filters on multiple fields' -- sempre "
            "exige indice composto explicito, nunca e satisfeito so por indices de campo unico.",
        )

    if range_fields and (equality_fields or (order_fields and order_fields[0] not in range_fields)):
        return CompositeIndexHint(
            True,
            distinct_fields,
            "filtro de desigualdade combinado com filtro de igualdade em outro campo, ou com "
            "orderBy que nao comeca pelo campo de desigualdade, exige indice composto.",
        )

    if order_fields and len(all_fields) > 1:
        return CompositeIndexHint(
            True,
            distinct_fields,
            "filtro(s) combinados com orderBy tocando mais de um campo distinto no total exigem "
            "indice composto.",
        )

    if len(equality_fields) > 1 and not order_fields:
        return CompositeIndexHint(
            False,
            distinct_fields,
            "multiplos filtros de igualdade (==/in) em campos diferentes, sem orderBy, sao "
            "cobertos por indices de campo unico automaticos ('compound equality queries') -- "
            "Firestore nao exige indice composto nesse caso especifico.",
        )

    return CompositeIndexHint(
        False,
        distinct_fields,
        "consulta toca no maximo um campo relevante (ou nenhum filtro/orderBy) -- coberta por "
        "indice automatico de campo unico, sem necessidade de indice composto.",
    )


def parse_query(
    collection: str,
    where: list[WhereClause] | None = None,
    *,
    order_by: list[Any] | None = None,
    limit: int | None = None,
    offset: int | None = None,
    projections: list[str] | None = None,
) -> FirestoreParseResult:
    """Reconhece uma query Firestore ja estruturada (equivalente a uma cadeia real
    `collection.where(...).where(...).order_by(...).limit(...)`) como `DocumentOperation`.

    `where` e uma lista de tuplas `(field, operator, value)` -- `operator` precisa estar em
    `RECOGNIZED_OPERATORS`; fora disso vira `unrecognized_operators`, nunca convertido. `order_by`
    aceita nome de campo (`str`, ordem ascendente implicita) ou `(field, direction)` com
    `direction` em `{"ASCENDING", "DESCENDING"}` (nomes reais da API do Firestore) -- direcao fora
    disso vira `unrecognized_order_directions`.
    """
    where = where or []
    filters: list[dict] = []
    unrecognized_operators: list[str] = []
    invalid_combinations: list[str] = []

    equality_fields: set[str] = set()
    range_fields: set[str] = set()
    array_fields: set[str] = set()

    not_in_count = 0
    neq_count = 0
    array_contains_any_count = 0

    for clause in where:
        if len(clause) != 3:
            invalid_combinations.append(f"clausula where mal formada (esperado (field, operator, value)): {clause!r}")
            continue
        field_name, op, value = clause
        if op not in RECOGNIZED_OPERATORS:
            unrecognized_operators.append(op)
            continue

        filters.append({"field": field_name, "operator": op, "value": value})

        if op in _EQUALITY_OPERATORS:
            equality_fields.add(field_name)
        elif op in _RANGE_OPERATORS:
            range_fields.add(field_name)
        elif op in _ARRAY_OPERATORS:
            array_fields.add(field_name)

        if op == "not-in":
            not_in_count += 1
            if isinstance(value, (list, tuple)) and len(value) > _MAX_NOT_IN_VALUES:
                invalid_combinations.append(
                    f"'not-in' em '{field_name}' tem {len(value)} valores -- maximo documentado e {_MAX_NOT_IN_VALUES}."
                )
        elif op == "!=":
            neq_count += 1
        elif op == "array-contains-any":
            array_contains_any_count += 1
            if isinstance(value, (list, tuple)) and len(value) > _MAX_DISJUNCTION_VALUES:
                invalid_combinations.append(
                    f"'array-contains-any' em '{field_name}' tem {len(value)} valores -- "
                    f"maximo documentado e {_MAX_DISJUNCTION_VALUES}."
                )
        elif op == "in":
            if isinstance(value, (list, tuple)) and len(value) > _MAX_DISJUNCTION_VALUES:
                invalid_combinations.append(
                    f"'in' em '{field_name}' tem {len(value)} valores -- maximo documentado e {_MAX_DISJUNCTION_VALUES}."
                )

    if not_in_count > 1:
        invalid_combinations.append("'not-in' so pode aparecer uma vez por query.")
    if neq_count > 1:
        invalid_combinations.append("'!=' so pode aparecer uma vez por query.")
    if not_in_count and neq_count:
        invalid_combinations.append("'not-in' nao pode ser combinado com '!=' na mesma query.")
    if array_contains_any_count > 1:
        invalid_combinations.append("'array-contains-any' so pode aparecer uma vez por query.")
    if len(range_fields) > _MAX_RANGE_FIELDS:
        invalid_combinations.append(
            f"{len(range_fields)} campos com filtro de desigualdade -- maximo documentado e {_MAX_RANGE_FIELDS}."
        )

    normalized_order_by, unrecognized_directions = _normalize_order_by(order_by)
    order_fields = [f for f, _ in normalized_order_by]
    sort_repr = [f"{f} {direction}" for f, direction in normalized_order_by]

    operation = DocumentOperation(
        kind=OperationKind.READ,
        collection=collection,
        filters=filters,
        projections=list(projections) if projections else [],
        sort=sort_repr,
        limit=limit,
        skip=offset,
    )

    hint = _composite_index_hint(equality_fields, range_fields, array_fields, order_fields)

    return FirestoreParseResult(
        operation=operation,
        unrecognized_operators=unrecognized_operators,
        unrecognized_order_directions=unrecognized_directions,
        invalid_combinations=invalid_combinations,
        composite_index_hint=hint,
    )


def parse_write(
    collection: str,
    kind: OperationKind,
    *,
    merge: bool = False,
    in_transaction: bool = False,
) -> FirestoreParseResult:
    """`set()`/`update()`/`delete()` ja estruturados. `merge=True` e o upsert real do Firestore
    (`set(doc, data, merge=True)`: cria se nao existir, atualiza os campos informados se existir);
    `update()` puro (sem merge) FALHA se o documento nao existir -- nao e upsert (verificado em
    firebase.google.com/docs/firestore/manage-data/add-data)."""
    operation = DocumentOperation(
        kind=kind,
        collection=collection,
        upsert=merge,
        in_transaction=in_transaction,
    )
    return FirestoreParseResult(operation=operation)


__all__ = [
    "RECOGNIZED_OPERATORS",
    "CompositeIndexHint",
    "FirestoreParseResult",
    "parse_query",
    "parse_write",
]
