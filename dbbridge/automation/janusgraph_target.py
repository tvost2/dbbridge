"""Renderer real de schema JanusGraph -- pega o mesmo `UniversalBlueprint` que `graph_target.py`
(Neo4j/Cypher) ja usa e gera codigo Gremlin de verdade contra a Management System API do
JanusGraph, que e ESTRUTURALMENTE diferente de Cypher: nao existe `CREATE CONSTRAINT`/`CREATE
INDEX` declarativo -- schema e definido programaticamente via
`mgmt = graph.openManagement()` + builders (`makePropertyKey`/`makeVertexLabel`/`makeEdgeLabel`/
`buildIndex`) + `mgmt.commit()`.

Sintaxe verificada contra a documentacao real (nao adivinhada de memoria):
- https://docs.janusgraph.org/schema/ (property keys, vertex labels, edge labels, multiplicity)
- https://docs.janusgraph.org/schema/index-management/index-performance/ (buildCompositeIndex /
  buildMixedIndex)
- https://tinkerpop.apache.org/javadocs (tipos de dado nativos suportados por property key)

Duas diferencas estruturais reais em relacao ao Neo4j que este renderer trata explicitamente (nunca
escondidas atras de uma traducao 1-pra-1 ingenua):

1. Property keys em JanusGraph sao GLOBAIS ao grafo inteiro (uma unica definicao de tipo vale pra
   TODOS os vertex labels que usam aquele nome de propriedade) -- diferente de colunas SQL, que sao
   por tabela. Se duas entidades tem um campo de mesmo nome mas tipo diferente, isso e um conflito
   real de schema, reportado como aviso (mantendo a primeira declaracao), nunca uma sobrescrita
   silenciosa.
2. Indice MISTO (`buildMixedIndex`, pra busca textual/range/geoespacial) exige um backend de
   indexacao externo configurado (Elasticsearch/Solr/Lucene via `index.<name>.backend` no
   `janusgraph.properties`) -- NAO vem habilitado por padrao numa instalacao nova. Por isso este
   renderer NUNCA gera `buildMixedIndex` (assumir que o backend esta configurado seria inventar uma
   capacidade nao verificada); toda necessidade de indice vira `buildCompositeIndex` (igualdade
   exata, sempre disponivel nativamente) + um aviso explicando a limitacao e a alternativa.

Nao e um simulador com conexao real (sem dependencia de `gremlinpython`/servidor JanusGraph de
verdade nesta rodada) -- e geracao de schema real e testavel sem rede, no mesmo espirito de
`graph_target.py`/`core/renderer.py`.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint

# (classe Java pro .dataType(), nota de ressalva quando o mapeamento nao e nativo/exato)
_JANUS_TYPE_MAP: dict[str, tuple[str, str | None]] = {
    "integer": ("Integer", None),
    "smallint": ("Short", None),
    "bigint": ("Long", None),
    "float": ("Double", None),
    "numeric": (
        "Object",
        "JanusGraph nao tem tipo nativo de precisao arbitraria (BigDecimal) -- Object.class aceita "
        "qualquer valor serializavel, mas sem validacao de tipo; precisao real exigiria um "
        "AttributeSerializer customizado.",
    ),
    "boolean": ("Boolean", None),
    "text": ("String", None),
    "varchar": ("String", None),
    "date": ("Date", None),
    "time": (
        "Object",
        "JanusGraph nao tem tipo nativo de hora-do-dia isolada (sem data) -- Object.class como fallback seguro.",
    ),
    "datetime": ("Date", None),
    "timestamp_tz": (
        "Date",
        "java.util.Date representa um instante absoluto sem campo de fuso horario -- o offset original "
        "nao e preservado, so o instante em si.",
    ),
    "json": (
        "String",
        "JanusGraph nao tem tipo JSON nativo -- armazenado como texto serializado; desserializar fica "
        "por conta da aplicacao.",
    ),
    "uuid": ("UUID", None),
    "binary": (
        "Object",
        "JanusGraph nao lista um tipo binario nativo (byte[]) na documentacao -- Object.class como "
        "fallback seguro, exigiria AttributeSerializer customizado pra byte[] real.",
    ),
    "enum": (
        "String",
        "Valor do enum guardado como String -- JanusGraph nao aplica a restricao de valores permitidos "
        "(sem CHECK constraint equivalente).",
    ),
}

_MIXED_INDEX_LIMITATION = (
    "Indice(s) composto(s) (buildCompositeIndex) gerado(s) pra igualdade exata -- sempre disponivel "
    "nativamente. JanusGraph tambem oferece indice MISTO (buildMixedIndex) pra busca textual/range/"
    "geoespacial, mas isso exige um backend de indexacao externo (Elasticsearch/Solr/Lucene) configurado "
    "via 'index.<name>.backend' no janusgraph.properties -- nao habilitado por padrao numa instalacao "
    "nova, entao nao foi gerado aqui (assumir que o backend existe seria inventar uma capacidade nao "
    "verificada)."
)


@dataclass
class JanusGraphSchemaRendering:
    gremlin: str
    vertex_labels: list[str] = field(default_factory=list)
    edge_labels: list[str] = field(default_factory=list)
    property_keys: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "gremlin": self.gremlin,
            "vertex_labels": self.vertex_labels,
            "edge_labels": self.edge_labels,
            "property_keys": self.property_keys,
            "warnings": self.warnings,
        }


def _singular(name: str) -> str:
    return name[:-1] if name.endswith("s") and len(name) > 1 else name


def _vertex_label_for(entity_name: str) -> str:
    # Mesma convencao usada em `graph_target.py`: PascalCase singular (heuristica conservadora, so
    # remove um 's' final) -- mantido consistente entre os dois renderers de grafo do projeto.
    singular = _singular(entity_name)
    return singular[:1].upper() + singular[1:]


def _edge_label_for(source_entity: str, target_entity: str) -> str:
    return f"HAS_{_singular(target_entity).upper()}" if source_entity != target_entity else "RELATES_TO"


def render_janusgraph_schema(blueprint: UniversalBlueprint) -> JanusGraphSchemaRendering:
    lines: list[str] = ["mgmt = graph.openManagement();"]
    vertex_labels: list[str] = []
    edge_labels: list[str] = []
    property_keys: list[str] = []
    warnings: list[str] = []
    declared_props: dict[str, str] = {}  # nome -> tipo canonico ja declarado (property keys sao globais)
    any_index_emitted = False

    for entity in blueprint.entities:
        label = _vertex_label_for(entity["name"])
        lines.append(f"{label} = mgmt.makeVertexLabel('{label}').make();")
        vertex_labels.append(label)

        fields = entity.get("fields", [])
        pk_fields = [f["name"] for f in fields if f.get("primary_key")]
        unique_fields = [f["name"] for f in fields if f.get("unique") and f["name"] not in pk_fields]

        for f in fields:
            pname = f["name"]
            ptype = f["type"]
            if pname in declared_props:
                if declared_props[pname] != ptype:
                    warnings.append(
                        f"Property key '{pname}' ja declarada com tipo '{declared_props[pname]}' (outra "
                        f"entidade), mas '{entity['name']}.{pname}' e do tipo '{ptype}' -- property keys "
                        "do JanusGraph sao GLOBAIS ao grafo (nao por vertex label, ao contrario de colunas "
                        "SQL por tabela); mantendo a primeira declaracao, conflito precisa de revisao manual."
                    )
                continue
            declared_props[pname] = ptype
            java_type, note = _JANUS_TYPE_MAP.get(ptype, ("String", None))
            if ptype not in _JANUS_TYPE_MAP:
                warnings.append(f"Tipo '{ptype}' de '{entity['name']}.{pname}' sem mapeamento JanusGraph conhecido -- usando String.class.")
            elif note:
                warnings.append(f"'{entity['name']}.{pname}' ({ptype}): {note}")
            lines.append(f"{pname} = mgmt.makePropertyKey('{pname}').dataType({java_type}.class).cardinality(Cardinality.SINGLE).make();")
            property_keys.append(pname)

        for pk in pk_fields:
            idx_name = f"{entity['name']}_{pk}_composite"
            lines.append(f"mgmt.buildIndex('{idx_name}', Vertex.class).addKey({pk}).unique().buildCompositeIndex();")
            any_index_emitted = True
        for uf in unique_fields:
            idx_name = f"{entity['name']}_{uf}_composite"
            lines.append(f"mgmt.buildIndex('{idx_name}', Vertex.class).addKey({uf}).unique().buildCompositeIndex();")
            any_index_emitted = True
        if not pk_fields and not unique_fields:
            warnings.append(
                f"Entidade '{entity['name']}' sem chave primaria/unica -- nenhum indice composto de "
                "unicidade gerado (JanusGraph nao inventa uma chave arbitraria)."
            )

    for idx in blueprint.indexes:
        if idx.get("unique"):
            continue  # ja coberto acima via unique_fields (evita indice duplicado)
        label = _vertex_label_for(idx["entity"])
        idx_name = idx.get("name") or f"{idx['entity']}_{'_'.join(idx['fields'])}_composite"
        add_keys = "".join(f".addKey({field_name})" for field_name in idx["fields"])
        lines.append(f"mgmt.buildIndex('{idx_name}', Vertex.class){add_keys}.buildCompositeIndex(); // {label}")
        any_index_emitted = True

    for rel in blueprint.relationships:
        if rel.get("kind") != "foreign_key":
            continue
        edge_label = _edge_label_for(rel["source_entity"], rel["target_entity"])
        edge_labels.append(edge_label)
        # Multiplicidade MANY2ONE (nao o default MULTI): uma foreign key de coluna escalar SEMPRE
        # representa "no maximo um alvo por linha de origem" (n:1) -- exatamente o exemplo canonico
        # de MANY2ONE na propria documentacao do JanusGraph ("mother": muitos filhos apontam pra
        # uma mae, cada filho tem no maximo uma). Usar o default MULTI aqui seria enfraquecer uma
        # restricao que a FK relacional de origem ja garantia.
        lines.append(f"{edge_label} = mgmt.makeEdgeLabel('{edge_label}').multiplicity(MANY2ONE).make();")
        source_fields = ", ".join(rel["source_fields"])
        lines.append(
            f"// Foreign key '{rel['source_entity']}.{source_fields}' -> '{rel['target_entity']}' vira aresta "
            f"tipada '{edge_label}' -- instancias sao criadas durante a carga de dados via "
            f"g.V(...).addE('{edge_label}').to(...) (Management API so declara o EDGE LABEL de schema aqui, "
            "nunca aresta de dado)."
        )

    lines.append("mgmt.commit();")

    if any_index_emitted:
        warnings.append(_MIXED_INDEX_LIMITATION)

    if blueprint.blocked:
        warnings.append(
            "Blueprint de origem tem bloqueadores semanticos nao resolvidos (ex: TRIGGER, ou destino sem "
            "adaptador de execucao registrado em automation/targets.py) -- Gremlin gerado e um rascunho, "
            "revisar antes de aplicar."
        )

    return JanusGraphSchemaRendering(
        gremlin="\n".join(lines),
        vertex_labels=vertex_labels,
        edge_labels=edge_labels,
        property_keys=property_keys,
        warnings=warnings,
    )


__all__ = ["JanusGraphSchemaRendering", "render_janusgraph_schema"]
