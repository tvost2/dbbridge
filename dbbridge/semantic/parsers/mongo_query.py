"""Parser PARCIAL de query/pipeline MongoDB -> `DocumentOperation` (Semantic IR).

Deliberadamente parcial: reconhece os estagios de pipeline e formas de `find()` mais comuns (ver
`_RECOGNIZED_STAGES`); qualquer estagio/operador nao reconhecido cai em `unrecognized`, NUNCA e
silenciosamente ignorado ou convertido por adivinhacao — mesmo principio de "nunca inventar
traducao perigosa" do resto do projeto. Nivel de suporte declarado: `partial` (ver
`refactor/capabilities.py`), nunca `fully_supported`.

Entrada e a estrutura de dados ja parseada (dict/list — o formato natural de uma chamada PyMongo),
nao texto bruto: extrair esse dict de dentro do codigo Python/JS e responsabilidade de
`refactor/languages/`, nao deste modulo.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from ..operations import DocumentOperation, OperationKind

_RECOGNIZED_STAGES = {
    "$match",
    "$project",
    "$group",
    "$sort",
    "$limit",
    "$skip",
    "$lookup",
    "$graphLookup",
    "$facet",
    "$bucket",
    "$bucketAuto",
    "$unionWith",
    "$merge",
    "$replaceRoot",
    "$sample",
    "$unwind",
    "$count",
    "$addFields",
}


@dataclass
class MongoParseResult:
    operation: DocumentOperation
    unrecognized_stages: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"operation": self.operation.to_dict(), "unrecognized_stages": self.unrecognized_stages}


def parse_find(
    collection: str,
    filter: dict | None = None,
    *,
    projection: dict | None = None,
    sort: list[str] | None = None,
    limit: int | None = None,
    skip: int | None = None,
) -> MongoParseResult:
    op = DocumentOperation(
        kind=OperationKind.READ,
        collection=collection,
        filters=[filter] if filter else [],
        projections=list(projection) if projection else [],
        sort=sort or [],
        limit=limit,
        skip=skip,
    )
    return MongoParseResult(operation=op)


def parse_aggregate_pipeline(collection: str, pipeline: list[dict]) -> MongoParseResult:
    stages: list[dict] = []
    unrecognized: list[str] = []
    for stage in pipeline:
        if not stage:
            continue
        stage_name = next(iter(stage))
        if stage_name in _RECOGNIZED_STAGES:
            stages.append({"stage": stage_name, "spec": stage[stage_name]})
        else:
            unrecognized.append(stage_name)

    op = DocumentOperation(kind=OperationKind.READ, collection=collection, pipeline_stages=stages)
    return MongoParseResult(operation=op, unrecognized_stages=unrecognized)


def parse_write(
    collection: str, kind: OperationKind, *, filter: dict | None = None, upsert: bool = False, in_transaction: bool = False
) -> MongoParseResult:
    op = DocumentOperation(
        kind=kind,
        collection=collection,
        filters=[filter] if filter else [],
        upsert=upsert,
        in_transaction=in_transaction,
    )
    return MongoParseResult(operation=op)


__all__ = ["MongoParseResult", "parse_find", "parse_aggregate_pipeline", "parse_write"]
