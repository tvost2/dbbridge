"""Renderer real de grafo (Cypher/Neo4j) — pega o `UniversalBlueprint` ja existente (o mesmo
blueprint que MongoDB/qualquer familia ja usa) e gera DDL Cypher de verdade: constraint de
unicidade por chave primaria, indice por campo de foreign key, e o mapeamento de relacionamento
(tabela com FK vira aresta tipada, nao mais um "blueprint" abstrato).

Nao e um simulador com conexao real (isso exigiria adicionar `neo4j` como dependencia obrigatoria e
um servidor Neo4j de verdade pra testar, fora de escopo desta rodada) — e uma geracao de schema
real e testavel sem rede, no mesmo espirito de `core/renderer.py` pros dialetos SQL.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint


@dataclass
class GraphSchemaRendering:
    cypher: str
    node_labels: list[str] = field(default_factory=list)
    relationship_types: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "cypher": self.cypher,
            "node_labels": self.node_labels,
            "relationship_types": self.relationship_types,
            "warnings": self.warnings,
        }


def _singular(name: str) -> str:
    return name[:-1] if name.endswith("s") and len(name) > 1 else name


def _label_for(entity_name: str) -> str:
    # Convencao Neo4j: labels de no em PascalCase, singular quando o nome de origem for plural
    # simples (ex: "users" -> "User") — heuristica conservadora, so remove um 's' final.
    singular = _singular(entity_name)
    return singular[:1].upper() + singular[1:]


def _relationship_type_for(source_entity: str, target_entity: str) -> str:
    return f"HAS_{_singular(target_entity).upper()}" if source_entity != target_entity else "RELATES_TO"


def render_graph_schema(blueprint: UniversalBlueprint) -> GraphSchemaRendering:
    lines: list[str] = []
    node_labels: list[str] = []
    relationship_types: list[str] = []
    warnings: list[str] = []

    for entity in blueprint.entities:
        label = _label_for(entity["name"])
        node_labels.append(label)
        pk_fields = [f["name"] for f in entity.get("fields", []) if f.get("primary_key")]
        for pk in pk_fields:
            lines.append(
                f"CREATE CONSTRAINT {entity['name']}_{pk}_unique IF NOT EXISTS "
                f"FOR (n:{label}) REQUIRE n.{pk} IS UNIQUE;"
            )
        unique_fields = [f["name"] for f in entity.get("fields", []) if f.get("unique") and f["name"] not in pk_fields]
        for uf in unique_fields:
            lines.append(
                f"CREATE CONSTRAINT {entity['name']}_{uf}_unique IF NOT EXISTS FOR (n:{label}) REQUIRE n.{uf} IS UNIQUE;"
            )
        if not pk_fields and not unique_fields:
            warnings.append(f"Entidade '{entity['name']}' sem chave primaria/unica — sem constraint gerada.")

    for idx in blueprint.indexes:
        label = _label_for(idx["entity"])
        idx_name = idx.get("name") or f"{idx['entity']}_{'_'.join(idx['fields'])}_idx"
        fields_expr = ", ".join(f"n.{f}" for f in idx["fields"])
        lines.append(f"CREATE INDEX {idx_name} IF NOT EXISTS FOR (n:{label}) ON ({fields_expr});")

    for rel in blueprint.relationships:
        if rel.get("kind") != "foreign_key":
            continue
        source_label = _label_for(rel["source_entity"])
        target_label = _label_for(rel["target_entity"])
        rel_type = _relationship_type_for(rel["source_entity"], rel["target_entity"])
        relationship_types.append(rel_type)
        source_fields = ", ".join(rel["source_fields"])
        lines.append(
            f"// Foreign key '{rel['source_entity']}.{source_fields}' -> '{rel['target_entity']}' vira "
            f"aresta tipada: (:{source_label})-[:{rel_type}]->(:{target_label}) — criada durante a carga "
            f"de dados (MATCH + CREATE/MERGE), nao faz parte do DDL de schema."
        )

    if blueprint.blocked:
        warnings.append(
            "Blueprint de origem tem bloqueadores semanticos nao resolvidos (ex: TRIGGER, ou destino sem "
            "adaptador de execucao registrado em automation/targets.py) — DDL gerado e um rascunho, revisar "
            "antes de aplicar."
        )

    return GraphSchemaRendering(
        cypher="\n".join(lines), node_labels=node_labels, relationship_types=relationship_types, warnings=warnings
    )


__all__ = ["GraphSchemaRendering", "render_graph_schema"]
