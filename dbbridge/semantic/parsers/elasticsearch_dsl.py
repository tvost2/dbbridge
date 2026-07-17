"""Parser PARCIAL de query DSL Elasticsearch/OpenSearch -> `SearchOperation` (Semantic IR).

Separa explicitamente QUERY (`body["query"]`) de AGGREGATION (`body["aggs"]`/`["aggregations"]`) e
de MAPPING (que NAO e responsabilidade deste parser — ver `automation/search_target.py` pra
projecao de mapping). Entrada e o dict do corpo da requisicao (`{"query": {...}, "aggs": {...}}`),
o formato natural de uma chamada do cliente Python/JS oficial — nao texto bruto.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..operations import OperationKind, SearchOperation

_RECOGNIZED_QUERY_TYPES = {"match", "match_phrase", "term", "terms", "bool", "range", "wildcard", "multi_match", "query_string"}


@dataclass
class ElasticsearchParseResult:
    operation: SearchOperation
    unrecognized_query_types: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"operation": self.operation.to_dict(), "unrecognized_query_types": self.unrecognized_query_types}


def parse_search_request(index: str, body: dict) -> ElasticsearchParseResult:
    unrecognized: list[str] = []
    query = body.get("query") or {}
    query_type = next(iter(query), None) if query else None
    if query_type and query_type not in _RECOGNIZED_QUERY_TYPES:
        unrecognized.append(query_type)
        query_type = None

    aggregations = []
    aggs_block = body.get("aggs") or body.get("aggregations") or {}
    for agg_name, agg_spec in aggs_block.items():
        agg_type = next(iter(agg_spec), None)
        aggregations.append({"name": agg_name, "type": agg_type})

    nested_fields = []
    if query_type == "bool":
        for clause in ("must", "should", "filter", "must_not"):
            for sub in query.get("bool", {}).get(clause, []) or []:
                if isinstance(sub, dict) and "nested" in sub:
                    nested_fields.append(sub["nested"].get("path", ""))

    vector_search = "knn" in body

    op = SearchOperation(
        kind=OperationKind.READ,
        index=index,
        query_type=query_type,
        aggregations=aggregations,
        nested_fields=[f for f in nested_fields if f],
        highlight="highlight" in body,
        score=body.get("track_scores", True) is not False,
        vector_search=vector_search,
    )
    return ElasticsearchParseResult(operation=op, unrecognized_query_types=unrecognized)


__all__ = ["ElasticsearchParseResult", "parse_search_request"]
