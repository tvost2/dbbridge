"""Parser PARCIAL de Gremlin (TinkerPop) -> `GraphOperation` (Semantic IR).

Gremlin NAO e declarativo como Cypher (ver `cypher.py`): e uma API fluente e IMPERATIVA,
step-a-step (`g.V().has(...).out(...).valueMap()`), entao este parser nao reusa os regex de
padrao de `cypher.py` -- ele tokeniza a cadeia de chamadas em nivel top (respeitando
parenteses/colchetes/aspas aninhados) e classifica cada `.step(args)` individualmente.

Steps reconhecidos (nomes e semantica verificados contra
https://tinkerpop.apache.org/docs/current/reference/, TinkerPop 3.8.x):

  - inicio: `V(ids...)`, `E(ids...)`
  - filtro: `has(key)`, `has(key, value)`, `has(label, key, value)`, `hasLabel(labels...)`,
    `hasId(ids...)`
  - travessia: `out(edgeLabels...)`, `in(edgeLabels...)`, `both(edgeLabels...)`
  - escrita: `addV(label)`, `addE(label)`, `property(key, value)`
  - remocao: `drop()`
  - projecao (equivalente a RETURN): `valueMap(keys...)`, `elementMap(keys...)`, `values(keys...)`
  - sinal de travessia de comprimento variavel: `repeat(...)`, `until(...)`, `times(n)`, `path()`
  - `limit(n)` -- reconhecido, mas SEM campo equivalente em `GraphOperation` nesta versao (ver
    tratamento explicito abaixo, nunca descartado em silencio).

Qualquer step fora dessa lista (Gremlin tem dezenas: `order`, `select`, `as`, `coalesce`, `union`,
`where`, `by`, `group`, `fold`, `unfold`, `sideEffect`, `emit`, `simplePath`, `not`, `dedup`, ...)
vira `unrecognized_fragments`, NUNCA uma adivinhacao.

Duas limitacoes estruturais desta versao, deliberadamente explicitadas (nunca escondidas):

1. O conteudo INTERNO de `repeat(...)`/`until(...)` (uma sub-travessia usada como argumento, ex:
   `repeat(out('knows'))`) NAO e inspecionado recursivamente -- so o nivel top da cadeia
   encadeada em `g` e tokenizado. Labels/tipos de relacionamento dentro desse sub-traversal nao
   sao extraidos; um aviso explicito e emitido sempre que isso ocorre, em vez de fingir que o
   sub-traversal foi varrido.
2. `shortestPath()` do TinkerPop so existe via processamento OLAP dedicado
   (`.withComputer()...shortestPath().with(ShortestPath.target, ...)`, ver
   https://tinkerpop.apache.org/javadocs/current/full/org/apache/tinkerpop/gremlin/process/computer/traversal/step/map/ShortestPath.html)
   -- nao ha equivalente OLTP simples ao `shortestPath()` do Cypher. `GraphOperation.shortest_path`
   NUNCA e setado como True aqui; se o texto aparecer, vira um fragmento nao reconhecido.

Nivel `partial`, nunca `fully_supported` (ver `refactor/capabilities.py`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..operations import GraphOperation, OperationKind

# Steps que este parser interpreta com confianca (qualquer outro nome vira fragmento nao reconhecido).
_KNOWN_STEPS = {
    "V",
    "E",
    "has",
    "hasLabel",
    "hasId",
    "out",
    "in",
    "both",
    "addV",
    "addE",
    "property",
    "drop",
    "valueMap",
    "elementMap",
    "values",
    "limit",
    "path",
    "repeat",
    "until",
    "times",
}

_WRITE_STEPS = {"addV", "addE"}
_PROJECTION_STEPS = {"valueMap", "elementMap", "values"}
_STEP_PATTERN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)\((.*)\)$", re.DOTALL)
_NUMBER_PATTERN = re.compile(r"-?\d+")
_FLOAT_PATTERN = re.compile(r"-?\d+\.\d+")


@dataclass
class GremlinParseResult:
    operation: GraphOperation | None
    unrecognized_fragments: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "operation": self.operation.to_dict() if self.operation else None,
            "unrecognized_fragments": self.unrecognized_fragments,
        }


def _split_top_level(text: str, sep: str) -> list[str]:
    """Divide `text` em `sep`, respeitando profundidade de parenteses/colchetes e aspas -- usado
    tanto pra separar steps encadeados (`sep="."`) quanto argumentos dentro de um step (`sep=","`).
    Nunca divide dentro de uma sub-expressao entre parenteses nem dentro de uma string literal."""
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    quote: str | None = None
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
            continue
        if ch in ("'", '"'):
            quote = ch
            buf.append(ch)
            continue
        if ch in "([":
            depth += 1
            buf.append(ch)
            continue
        if ch in ")]":
            depth -= 1
            buf.append(ch)
            continue
        if ch == sep and depth == 0:
            parts.append("".join(buf))
            buf = []
            continue
        buf.append(ch)
    parts.append("".join(buf))
    return [p.strip() for p in parts]


def _literal(raw: str) -> object:
    """Melhor esforco pra desembrulhar um argumento textual: string entre aspas -> str sem aspas;
    inteiro/float puro -> int/float; caso contrario (identificador, predicado tipo `gt(30)`,
    enum Java, etc.) mantido como texto BRUTO -- nunca avaliado/interpretado como valor real."""
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in ("'", '"'):
        return raw[1:-1]
    if _FLOAT_PATTERN.fullmatch(raw):
        return float(raw)
    if _NUMBER_PATTERN.fullmatch(raw):
        return int(raw)
    if raw in ("true", "false"):
        return raw == "true"
    return raw


def _literal_str(raw: str) -> str:
    """Mesmo desembrulho de aspas de `_literal`, mas pra contextos onde o valor e SEMPRE um nome
    (label de vertice/aresta, campo de retorno) -- nunca numero/booleano, entao o tipo de retorno e
    `str` de verdade, nao o `object` generico de `_literal` (que existe pra cobrir valores de
    comparacao em `.has()`, onde numero/booleano fazem sentido)."""
    value = _literal(raw)
    return value if isinstance(value, str) else str(value)


def parse_gremlin_traversal(traversal: str) -> GremlinParseResult:
    text = traversal.strip()
    segments = [s for s in _split_top_level(text, ".") if s]
    if not segments or segments[0] != "g":
        # Convencao quase universal do TinkerPop: a traversal source se chama `g`. Sem esse anchor
        # no comeco, nao ha confianca suficiente pra tratar isso como uma travessia Gremlin real.
        return GremlinParseResult(operation=None, unrecognized_fragments=[text])

    unrecognized: list[str] = []
    labels: list[str] = []
    relationship_types: list[str] = []
    properties: dict = {}
    filters: list[dict] = []
    return_fields: list[str] = []
    step_names: list[str] = []
    start_kind: str | None = None  # "vertex" | "edge" -- de onde a travessia parte
    has_drop = False
    has_property_step = False
    has_nested_traversal_step = False

    for segment in segments[1:]:
        match = _STEP_PATTERN.match(segment)
        if not match:
            unrecognized.append(f"Fragmento nao reconhecido como step Gremlin valido: '{segment}'.")
            continue
        name, args_text = match.group(1), match.group(2)
        step_names.append(name)

        if name not in _KNOWN_STEPS:
            unrecognized.append(f"Step '.{name}({args_text})' nao reconhecido nesta versao (parser parcial de Gremlin).")
            continue

        args = _split_top_level(args_text, ",") if args_text.strip() else []

        if name in ("V", "addV") and start_kind is None:
            start_kind = "vertex"
        elif name in ("E", "addE") and start_kind is None:
            start_kind = "edge"

        if name == "hasLabel":
            if not args:
                unrecognized.append("'.hasLabel()' sem nenhum label -- forma nao reconhecida.")
            labels.extend(_literal_str(a) for a in args)
        elif name == "hasId":
            if not args:
                unrecognized.append("'.hasId()' sem nenhum id -- forma nao reconhecida.")
            for a in args:
                filters.append({"id": _literal(a)})
        elif name == "has":
            if len(args) == 1:
                filters.append({"key": _literal(args[0])})
            elif len(args) == 2:
                filters.append({"key": _literal(args[0]), "value": _literal(args[1])})
            elif len(args) == 3:
                filters.append({"label": _literal(args[0]), "key": _literal(args[1]), "value": _literal(args[2])})
            else:
                unrecognized.append(f"'.has({args_text})' com {len(args)} argumento(s) -- forma nao reconhecida.")
        elif name in ("out", "in", "both"):
            relationship_types.extend(_literal_str(a) for a in args)
        elif name == "addV":
            if args:
                labels.append(_literal_str(args[0]))
            # addV() sem argumento e Gremlin valido (vertex label default) -- nada a registrar.
        elif name == "addE":
            if args:
                relationship_types.append(_literal_str(args[0]))
            else:
                unrecognized.append("'.addE()' sem edge label -- Gremlin exige um label; nao interpretado.")
        elif name == "property":
            has_property_step = True
            if len(args) == 2:
                properties[_literal(args[0])] = _literal(args[1])  # type: ignore[index]
            elif len(args) < 2:
                unrecognized.append(f"'.property({args_text})' sem par key/value completo -- nao interpretado.")
            else:
                unrecognized.append(
                    f"'.property({args_text})' com {len(args)} argumentos -- possivel forma com Cardinality "
                    "explicita (ex: `property(Cardinality.list, key, value)`), nao interpretada nesta versao."
                )
        elif name == "drop":
            has_drop = True
        elif name in _PROJECTION_STEPS:
            if args:
                return_fields.extend(_literal_str(a) for a in args)
            else:
                # Sem chaves explicitas, `valueMap()`/`elementMap()`/`values()` devolvem TODAS as
                # propriedades -- "*" e uma escolha deliberada de representacao (nunca um dado
                # inventado), documentada aqui em vez de deixar `return_fields` vazio (que já
                # significa "nenhuma projecao pedida" em outros parsers desta camada).
                return_fields.append("*")
        elif name == "limit":
            # Reconhecido com confianca, mas `GraphOperation` nao tem campo de limite nesta versao
            # (so `RelationalOperation`/`DocumentOperation` tem `limit`) -- nunca descartado em
            # silencio: o valor fica registrado aqui, nao interpretado como resultado ilimitado.
            unrecognized.append(
                f"'.limit({args_text})' reconhecido, mas GraphOperation nao tem campo de limite nesta versao "
                "-- valor descartado, NUNCA interpretado como resultado ilimitado."
            )
        elif name in ("repeat", "until"):
            has_nested_traversal_step = True
        # "path"/"times" nao carregam dado proprio alem de contribuir pro sinal de variable_length
        # (calculado abaixo a partir do conjunto de step_names).

    if has_nested_traversal_step:
        unrecognized.append(
            "'.repeat(...)'/'.until(...)' detectado(s) -- o conteudo INTERNO dessas sub-travessias "
            "nao e inspecionado recursivamente nesta versao (parser de nivel 1, so a cadeia top-level "
            "em 'g' e tokenizada); labels/tipos de relacionamento dentro do sub-traversal nao sao extraidos."
        )

    if "shortestpath" in text.lower():
        unrecognized.append(
            "'shortestPath()' do TinkerPop exige processamento OLAP (.withComputer() + "
            ".with(ShortestPath.target, ...)) -- sem equivalente OLTP simples ao shortestPath() do Cypher; "
            "nao interpretado nesta versao, GraphOperation.shortest_path permanece False."
        )

    kind = _infer_kind(step_names, has_drop, has_property_step)
    variable_length = "path" in step_names or ("repeat" in step_names and ("times" in step_names or "until" in step_names))
    # Invariante do modelo de grafo de propriedades: uma aresta nunca fica "orfa" (sem os dois
    # vertices extremos) -- remover um vertice sempre remove em cascata suas arestas incidentes,
    # sem precisar de nenhuma clausula separada (diferente do Cypher, onde DELETE simples FALHA se
    # o no tiver relacionamentos, exigindo DETACH DELETE). Por isso, dropar um VERTICE equivale
    # sempre a um DETACH DELETE; dropar so uma ARESTA nao tem nada a "destacar".
    detach_delete = kind == OperationKind.DELETE and start_kind != "edge"

    op = GraphOperation(
        kind=kind,
        pattern=text,
        labels=labels,
        relationship_types=relationship_types,
        properties=properties,
        filters=filters,
        return_fields=return_fields,
        shortest_path=False,
        variable_length=variable_length,
        detach_delete=detach_delete,
    )
    return GremlinParseResult(operation=op, unrecognized_fragments=unrecognized)


def _infer_kind(step_names: list[str], has_drop: bool, has_property_step: bool) -> OperationKind:
    # Heuristica de classificacao paralela a `_CLAUSE_KIND` de cypher.py -- mas Gremlin e
    # imperativo (uma cadeia de steps, nao uma unica clausula inicial), entao a decisao olha pro
    # CONJUNTO de steps presentes, em ordem de prioridade: criacao > remocao > atualizacao > leitura.
    if any(s in _WRITE_STEPS for s in step_names):
        return OperationKind.WRITE
    if has_drop:
        return OperationKind.DELETE
    if has_property_step:
        return OperationKind.UPDATE
    return OperationKind.READ


__all__ = ["GremlinParseResult", "parse_gremlin_traversal"]
