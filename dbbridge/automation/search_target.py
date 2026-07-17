"""Projector real de busca (Elasticsearch/OpenSearch, mesmo formato de mapping) — separa
explicitamente MAPPING (o que este modulo gera: `field types`, `analyzers` basico) de QUERY (fora
de escopo aqui; ver `docs/guide.md` sobre a camada semantica de operacao pra parsing de query DSL).

Elasticsearch/OpenSearch nao devem substituir o banco relacional automaticamente — este projector
so descreve como um INDICE DE PROJECAO (nao a fonte de verdade) ficaria, o planner (ver
`refactor/planner.py`) decide se e complemento ou substituicao.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint

_ES_TYPE_MAP = {
    "integer": "integer",
    "smallint": "short",
    "bigint": "long",
    "float": "double",
    "numeric": "scaled_float",
    "boolean": "boolean",
    "text": "text",
    "varchar": "keyword",
    "date": "date",
    "time": "keyword",
    "datetime": "date",
    "timestamp_tz": "date",
    "json": "object",
    "uuid": "keyword",
    "binary": "binary",
    "enum": "keyword",
}


@dataclass
class SearchIndexRendering:
    mappings: dict[str, dict]
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"mappings": self.mappings, "warnings": self.warnings}


def render_search_index_mappings(blueprint: UniversalBlueprint) -> SearchIndexRendering:
    mappings: dict[str, dict] = {}
    warnings: list[str] = []

    for entity in blueprint.entities:
        properties = {}
        for f in entity.get("fields", []):
            es_type = _ES_TYPE_MAP.get(f["type"], "keyword")
            if f["type"] not in _ES_TYPE_MAP:
                warnings.append(
                    f"Tipo '{f['type']}' de '{entity['name']}.{f['name']}' sem mapeamento ES conhecido — usando 'keyword'."
                )
            prop: dict = {"type": es_type}
            if es_type == "text":
                # campo de texto ganha um sub-campo 'keyword' pra agregacao/ordenacao exata, sem
                # perder a busca full-text no campo principal — padrao comum do proprio Elastic.
                prop["fields"] = {"keyword": {"type": "keyword", "ignore_above": 256}}
            if es_type == "scaled_float":
                # `scaling_factor` e OBRIGATORIO pro mapping `scaled_float` -- sem ele, a criacao
                # do indice falha de verdade contra um servidor real (`mapper_parsing_exception:
                # Field [scaling_factor] is required`, verificado empiricamente). Usa a `scale`
                # real do NUMERIC(p,s) de origem quando disponivel; sem isso, 2 casas decimais
                # (scaling_factor=100) e o padrao mais comum pra campo monetario, mas SEMPRE com
                # aviso explicito -- nunca um valor assumido silenciosamente.
                scale = f.get("scale")
                if scale is None:
                    scale = 2
                    warnings.append(
                        f"'{entity['name']}.{f['name']}' e NUMERIC sem escala declarada — assumindo "
                        f"2 casas decimais (scaling_factor=100) pro mapping scaled_float; "
                        f"revisar se a escala real for diferente."
                    )
                prop["scaling_factor"] = 10**scale
            properties[f["name"]] = prop
        mappings[entity["name"]] = {"mappings": {"properties": properties}}

    if not blueprint.entities:
        warnings.append("Blueprint sem entidades — nenhum indice de busca foi projetado.")

    return SearchIndexRendering(mappings=mappings, warnings=warnings)


__all__ = ["SearchIndexRendering", "render_search_index_mappings"]
