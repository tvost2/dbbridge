"""Renderer real de modelagem Firestore -- pega o `UniversalBlueprint` ja existente (o mesmo
blueprint que MongoDB/Redis/Neo4j/Cassandra/Elasticsearch ja usam) e projeta uma RECOMENDACAO DE
MODELAGEM Firestore-especifica a partir do schema relacional de origem:

1. Colecoes (uma por entidade de origem).
2. Sugestao de INDICE COMPOSTO onde a origem ja declarou um indice/constraint multi-coluna --
   indice composto e conceitualmente o mais proximo que Firestore tem de "schema": indice de campo
   unico e automatico pra cada campo, mas qualquer combinacao real de multiplos campos
   (filtro + orderBy em campo diferente, orderBy composto, `array-contains`/`array-contains-any` +
   outra clausula, ou multiplos campos com filtro de desigualdade) normalmente exige um indice
   composto definido explicitamente -- sem ele a query FALHA em runtime (o SDK real devolve um erro
   com o link exato do Console/gcloud pra criar o indice faltante). Verificado em:
   https://firebase.google.com/docs/firestore/query-data/index-overview e
   https://firebase.google.com/docs/firestore/query-data/multiple-range-fields
3. Nota de collection vs subcollection por foreign key -- seguindo a orientacao real da Google
   (https://firebase.google.com/docs/firestore/manage-data/structure-data): subcollection quando o
   filho pertence a UM SO pai (lista que cresce sem inflar o documento pai, ainda com collection
   group query disponivel); colecao de nivel raiz + campo de referencia quando o filho aponta pra
   mais de um pai distinto (tipico de tabela de juncao muitos-para-muitos) ou quando a consulta
   cruzada entre entidades e mais importante que a localidade hierarquica.

Firestore e SCHEMALESS por design -- nao ha DDL pra gerar. Por isso, assim como
`automation/key_value_target.py` faz pro Redis, TODA saida aqui e sinalizada como `manual_review`:
indice composto tem custo real de armazenamento e de leitura de entradas de indice (verificado em
https://firebase.google.com/docs/firestore/pricing), e a decisao de collection/subcollection e uma
decisao de modelagem que so a aplicacao real (com os padroes de consulta de verdade) pode validar --
nunca aplicado automaticamente.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint


@dataclass
class CompositeIndexSuggestion:
    collection: str
    fields: list[str]
    reason: str

    def to_dict(self) -> dict:
        return {"collection": self.collection, "fields": self.fields, "reason": self.reason}


@dataclass
class RelationshipModelingNote:
    parent_collection: str
    child_collection: str
    fk_fields: list[str]
    strategy: str  # "subcollection" | "root_level_reference"
    reason: str

    def to_dict(self) -> dict:
        return {
            "parent_collection": self.parent_collection,
            "child_collection": self.child_collection,
            "fk_fields": self.fk_fields,
            "strategy": self.strategy,
            "reason": self.reason,
        }


@dataclass
class FirestoreSchemaRendering:
    collections: list[str] = field(default_factory=list)
    composite_index_suggestions: list[CompositeIndexSuggestion] = field(default_factory=list)
    relationship_notes: list[RelationshipModelingNote] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "collections": self.collections,
            "composite_index_suggestions": [s.to_dict() for s in self.composite_index_suggestions],
            "relationship_notes": [n.to_dict() for n in self.relationship_notes],
            "warnings": self.warnings,
        }


def _unique_constraint_warnings(blueprint: UniversalBlueprint) -> list[str]:
    warnings: list[str] = []
    for entity in blueprint.entities:
        for f in entity.get("fields", []):
            if f.get("unique") and not f.get("primary_key"):
                warnings.append(
                    f"'{entity['name']}.{f['name']}' e UNIQUE na origem, mas Firestore nao tem constraint de "
                    "unicidade nativa em campo arbitrario -- so o ID do documento e garantidamente unico dentro "
                    "de uma colecao. Emular isso exige usar o proprio valor unico como ID do documento, ou uma "
                    "colecao auxiliar de 'lock' verificada em transacao (manual_review)."
                )
    return warnings


def _composite_index_suggestions(blueprint: UniversalBlueprint) -> list[CompositeIndexSuggestion]:
    suggestions: list[CompositeIndexSuggestion] = []
    for idx in blueprint.indexes:
        fields = idx.get("fields", [])
        if len(fields) <= 1:
            continue
        idx_label = idx.get("name") or "/".join(fields)
        suggestions.append(
            CompositeIndexSuggestion(
                collection=idx["entity"],
                fields=list(fields),
                reason=(
                    f"Indice multi-coluna '{idx_label}' na origem sugere que a aplicacao filtra/ordena "
                    f"'{idx['entity']}' pelos campos {fields} em conjunto -- em Firestore, indice de campo unico "
                    "nao cobre combinacao de campos, entao esse padrao normalmente exige um indice composto "
                    "explicito (sem ele, a query falha em runtime). A ORDEM final dos campos no indice composto "
                    "real deve seguir o padrao de consulta verdadeiro da aplicacao (campos de igualdade primeiro, "
                    "depois o campo de desigualdade mais seletivo por ultimo) -- a ordem herdada da origem "
                    "relacional e so um ponto de partida, nunca a definicao final. Cada indice composto criado "
                    "tem custo real de armazenamento e de leitura de entradas de indice; nao criar sem confirmar "
                    "o padrao de consulta real (manual_review)."
                ),
            )
        )
    return suggestions


def _relationship_modeling_notes(blueprint: UniversalBlueprint) -> list[RelationshipModelingNote]:
    fk_relationships = [r for r in blueprint.relationships if r.get("kind") == "foreign_key"]

    parents_of: dict[str, set[str]] = {}
    for rel in fk_relationships:
        parents_of.setdefault(rel["source_entity"], set()).add(rel["target_entity"])

    notes: list[RelationshipModelingNote] = []
    for rel in fk_relationships:
        child = rel["source_entity"]
        parent = rel["target_entity"]
        distinct_parents = parents_of.get(child, set())
        fk_fields = list(rel["source_fields"])

        if len(distinct_parents) == 1:
            strategy = "subcollection"
            reason = (
                f"'{child}' referencia um unico pai distinto ('{parent}') via foreign key -- candidato natural a "
                f"subcollection '{parent}/{{id}}/{child}'. Orientacao oficial da Google: subcollection mantem o "
                "tamanho do documento pai constante conforme a lista de filhos cresce, e ainda permite "
                f"'collection group query' cruzando os '{child}' de TODOS os '{parent}' de uma vez. Atencao: "
                "apagar o documento pai NAO apaga a subcollection automaticamente (limpeza recursiva precisa ser "
                "explicita, seja via Cloud Function ou ferramenta dedicada) -- revisar se o padrao de acesso real "
                "precisa consultar esses registros independente do pai antes de aninhar (manual_review)."
            )
        else:
            strategy = "root_level_reference"
            reason = (
                f"'{child}' referencia mais de um pai distinto ({sorted(distinct_parents)}) -- um documento so "
                "pode viver sob UM caminho de subcollection por vez, entao aninhar sob qualquer um dos pais "
                "perderia a relacao com os outros. Orientacao oficial da Google recomenda colecao de nivel raiz "
                f"com campo de referencia (guardando o valor de '{'/'.join(fk_fields)}', ou uma DocumentReference "
                "equivalente) nesse caso -- tipico de relacionamento muitos-para-muitos e mais adequado quando "
                "consulta cruzada entre entidades importa mais que localidade hierarquica (manual_review)."
            )

        notes.append(
            RelationshipModelingNote(
                parent_collection=parent,
                child_collection=child,
                fk_fields=fk_fields,
                strategy=strategy,
                reason=reason,
            )
        )
    return notes


def render_firestore_schema(blueprint: UniversalBlueprint) -> FirestoreSchemaRendering:
    collections = [e["name"] for e in blueprint.entities]
    warnings: list[str] = [
        "Firestore nao tem DDL (schemaless por design) -- toda sugestao aqui (indice composto, "
        "subcollection vs colecao raiz) e uma RECOMENDACAO DE MODELAGEM, nunca uma migracao automatica; "
        "exige revisao humana antes de aplicar (manual_review)."
    ]

    warnings.extend(_unique_constraint_warnings(blueprint))

    composite_index_suggestions = _composite_index_suggestions(blueprint)
    if not composite_index_suggestions:
        warnings.append(
            "Nenhum indice/constraint multi-coluna encontrado na origem -- nenhuma sugestao de indice composto "
            "foi gerada. Isso NAO significa que nenhum indice composto sera necessario: composto e uma "
            "exigencia da CONSULTA real (filtro + orderBy em campos diferentes), nao so do schema; revisar os "
            "padroes de consulta reais da aplicacao antes de assumir que nada precisa ser criado."
        )

    relationship_notes = _relationship_modeling_notes(blueprint)

    if not collections:
        warnings.append("Blueprint sem entidades -- nenhuma colecao Firestore foi projetada.")

    if blueprint.blocked:
        warnings.append(
            "Blueprint de origem tem bloqueadores semanticos nao resolvidos (ex: TRIGGER, ou destino sem "
            "adaptador de execucao registrado em automation/targets.py) -- toda recomendacao aqui e rascunho "
            "pra revisao, nao um plano pronto pra aplicar."
        )

    return FirestoreSchemaRendering(
        collections=collections,
        composite_index_suggestions=composite_index_suggestions,
        relationship_notes=relationship_notes,
        warnings=warnings,
    )


__all__ = [
    "CompositeIndexSuggestion",
    "RelationshipModelingNote",
    "FirestoreSchemaRendering",
    "render_firestore_schema",
]
