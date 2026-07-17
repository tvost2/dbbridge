"""Parser PARCIAL de Cypher -> `GraphOperation` (Semantic IR).

Reconhece a clausula principal (MATCH/OPTIONAL MATCH/MERGE/CREATE/DELETE/DETACH DELETE/SET/REMOVE),
padroes de no (`(var:Label {prop: val})`) e relacionamento (`-[:TIPO]->`), `shortestPath(...)`, e
`RETURN <campos>`. Isto NAO e uma gramatica Cypher completa (sem suporte a `WITH`/`UNWIND`/`CALL`
encadeados em multiplas clausulas na mesma string, por exemplo) — qualquer coisa fora do
reconhecido vira `unrecognized_fragments`, nunca uma adivinhacao. Nivel `partial`, nunca
`fully_supported` (ver `refactor/capabilities.py`).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..operations import GraphOperation, OperationKind

_CLAUSE_KIND = {
    "MATCH": OperationKind.READ,
    "OPTIONAL MATCH": OperationKind.READ,
    "MERGE": OperationKind.WRITE,
    "CREATE": OperationKind.WRITE,
    "DELETE": OperationKind.DELETE,
    "DETACH DELETE": OperationKind.DELETE,
    "SET": OperationKind.UPDATE,
    "REMOVE": OperationKind.UPDATE,
}
_CLAUSE_PATTERN = re.compile(
    r"^\s*(OPTIONAL MATCH|DETACH DELETE|MATCH|MERGE|CREATE|DELETE|SET|REMOVE)\b", re.IGNORECASE
)
_NODE_PATTERN = re.compile(r"\(\s*\w*\s*:\s*([A-Za-z_][\w]*)")
_REL_PATTERN = re.compile(r"-\s*\[\s*\w*\s*:\s*([A-Za-z_][\w]*)")
_RETURN_PATTERN = re.compile(r"\bRETURN\s+(.+?)(?:$|;)", re.IGNORECASE)
_VARIABLE_LENGTH_PATTERN = re.compile(r"\*\d*\.\.\d*|\*\d+|\*(?=\])")


@dataclass
class CypherParseResult:
    operation: GraphOperation | None
    unrecognized_fragments: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "operation": self.operation.to_dict() if self.operation else None,
            "unrecognized_fragments": self.unrecognized_fragments,
        }


def parse_cypher_statement(statement: str) -> CypherParseResult:
    unrecognized: list[str] = []
    clause_match = _CLAUSE_PATTERN.match(statement)
    if not clause_match:
        return CypherParseResult(operation=None, unrecognized_fragments=[statement.strip()])

    clause = clause_match.group(1).upper()
    kind = _CLAUSE_KIND[clause]
    labels = _NODE_PATTERN.findall(statement)
    relationship_types = _REL_PATTERN.findall(statement)
    shortest_path = "shortestpath(" in statement.lower() or "shortestPath(" in statement
    variable_length = bool(_VARIABLE_LENGTH_PATTERN.search(statement))
    detach_delete = clause == "DETACH DELETE"

    return_fields: list[str] = []
    return_match = _RETURN_PATTERN.search(statement)
    if return_match:
        return_fields = [f.strip() for f in return_match.group(1).split(",") if f.strip()]

    if "WITH " in statement.upper() or "UNWIND " in statement.upper() or "CALL " in statement.upper():
        unrecognized.append("Clausula WITH/UNWIND/CALL detectada mas nao interpretada nesta versao (parser parcial).")

    op = GraphOperation(
        kind=kind,
        pattern=statement.strip(),
        labels=labels,
        relationship_types=relationship_types,
        return_fields=return_fields,
        shortest_path=shortest_path,
        variable_length=variable_length,
        detach_delete=detach_delete,
    )
    return CypherParseResult(operation=op, unrecognized_fragments=unrecognized)


__all__ = ["CypherParseResult", "parse_cypher_statement"]
