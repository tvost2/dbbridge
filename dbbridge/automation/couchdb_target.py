"""Schema-as-code real pra CouchDB — mesma filosofia de `key_value_target.py` pro Redis: CouchDB nao
tem DDL nem enforcement de schema por padrao (schema-on-read), entao "renderizar schema" aqui vira
duas coisas REAIS e aplicaveis a partir do mesmo `UniversalBlueprint` que o resto do projeto usa:

1. Definicoes de indice Mango (`POST /{db}/_index`) pros campos que a IR relacional de origem
   marcou como PK/unique/FK/indice explicito. Mango EXIGE um indice cobrindo os campos usados em
   `sort` pra consulta funcionar (nao e so performance — ver `semantic/parsers/mango_query.py` e a
   nota `_SORT_REQUIRES_INDEX_NOTE` la), e evita que consultas por igualdade/comparacao caiam no
   fallback de `_all_docs` (que so indexa por `_id`).
2. Um esqueleto de funcao `validate_doc_update` (JavaScript, dentro de um design document) traduzindo
   NOT NULL -> campo obrigatorio e o tipo da coluna relacional de origem -> checagem `typeof` basica.
   Ao contrario de `graph_target.py`/`wide_column_target.py` (que geram DDL pra rodar uma vez), o JS
   gerado aqui, se aplicado de verdade, RODA A CADA ESCRITA — entao um heuristico errado tem custo
   maior, nao menor; por isso todo output fica em `manual_review`, nunca decisao final.

Duas ressalvas REAIS, verificadas contra docs.couchdb.org, e sempre expostas nas saidas (nunca
escondidas ou sobre-alegadas):

- Indice Mango NAO e uma unique constraint. CouchDB nao tem uniqueness enforcement nativo pra
  campo nenhum, exceto o `_id` do documento (unico por natureza do storage/B-tree). Nenhum indice
  gerado aqui "garante" nada — so acelera consulta e viabiliza `sort`. Unicidade real exige logica
  de aplicacao ou usar o valor unique como `_id` do documento.
- Diferente de Cassandra (`wide_column_target.py`, que BLOQUEIA tabela sem partition key porque CQL
  exige uma), CouchDB nao tem nenhum requisito estrutural equivalente: uma entidade sem PK/unique/FK
  detectavel ainda e uma colecao 100% valida (fetch por `_id` sempre funciona via `_all_docs`) — so
  nao ganha um indice Mango sugerido, porque nao ha nenhum sinal de campo de consulta pra usar
  (nunca inventamos um indice arbitrario so pra "ter algo").
- CouchDB nao tem o conceito de "collection" isolada dentro de um database, como MongoDB. O nome da
  entidade aqui e tratado como um TIPO LOGICO de documento — convencao comum e um campo discriminador
  (`type`/`doctype`) dentro do proprio documento, OU um database CouchDB por entidade. Qual convencao
  usar e uma decisao de modelagem, sinalizada como aviso, nunca escolhida automaticamente aqui.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint

# Mesmo conjunto de tipos relacionais que `wide_column_target.py::_CQL_TYPE_MAP` mapeia (backed
# pelo mesmo `ColumnType` da IR) — aqui mapeado pro `typeof` JavaScript que `validate_doc_update`
# consegue checar de forma direta e honesta. Tipos ausentes daqui (ex: "binary") NUNCA viram uma
# checagem de tipo inventada — so a checagem de presenca (obrigatorio) e gerada, e o tipo ausente
# fica registrado em warnings.
_JS_TYPEOF_MAP = {
    "integer": "number",
    "smallint": "number",
    "bigint": "number",
    "float": "number",
    "numeric": "number",
    "boolean": "boolean",
    "text": "string",
    "varchar": "string",
    "enum": "string",
    "uuid": "string",
    # JSON nao tem tipo de data nativo — CouchDB armazena datas serializadas como string (ISO 8601
    # por convencao), entao a checagem real e 'typeof === string', nunca um tipo 'date' que JS/JSON
    # nao tem.
    "date": "string",
    "time": "string",
    "datetime": "string",
    "timestamp_tz": "string",
    "json": "object",
}

_MANUAL_REVIEW_WARNING = (
    "Toda saida aqui (indices Mango e validate_doc_update) e uma sugestao heuristica a partir da IR "
    "relacional de origem, nunca uma migracao automatica final — CouchDB nao tem enforcement de "
    "schema por padrao (schema-on-read); revisao humana e sempre necessaria antes de criar o indice "
    "ou subir o design document de validacao pro banco real (manual_review)."
)
_COLLECTION_MODELING_WARNING = (
    "CouchDB nao tem 'collection' isolada dentro de um database como MongoDB — o nome de cada "
    "entidade abaixo e um TIPO LOGICO de documento; decidir entre 'um database CouchDB por entidade' "
    "ou 'um database com campo discriminador (type/doctype)' fica pra revisao humana, nao decidido "
    "automaticamente aqui."
)


@dataclass
class MangoIndexSpec:
    entity: str
    ddoc: str
    name: str
    fields: list[str]
    reason: str

    def to_dict(self) -> dict:
        return {
            "entity": self.entity,
            "ddoc": self.ddoc,
            "name": self.name,
            "fields": self.fields,
            "reason": self.reason,
        }


@dataclass
class ValidationDesignDocument:
    entity: str
    design_document: str
    javascript: str
    required_fields: list[str]

    def to_dict(self) -> dict:
        return {
            "entity": self.entity,
            "design_document": self.design_document,
            "javascript": self.javascript,
            "required_fields": self.required_fields,
        }


@dataclass
class CouchDBSchemaRendering:
    indexes: list[MangoIndexSpec] = field(default_factory=list)
    validations: list[ValidationDesignDocument] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "indexes": [i.to_dict() for i in self.indexes],
            "validations": [v.to_dict() for v in self.validations],
            "warnings": self.warnings,
        }


def _render_validate_doc_update(entity: str, fields: list[dict], required_fields: list[str]) -> tuple[str, set[str]]:
    field_by_name = {f["name"]: f for f in fields}
    lines = [
        "function (newDoc, oldDoc, userCtx, secObj) {",
        f"  // RASCUNHO heuristico pra '{entity}' a partir de NOT NULL/tipo da coluna relacional de "
        "origem.",
        "  // Revisar antes de aplicar (manual_review): so roda em escrita nova, nunca migra dado "
        "ja existente.",
        "  if (newDoc._deleted === true) { return; }",
    ]
    unmapped_types: set[str] = set()
    for name in required_fields:
        lines.append(f"  if (newDoc.{name} === undefined || newDoc.{name} === null) {{")
        lines.append(f'    throw({{forbidden: "campo obrigatorio ausente: \'{name}\'"}});')
        lines.append("  }")
        col_type = field_by_name.get(name, {}).get("type")
        js_type = _JS_TYPEOF_MAP.get(col_type) if col_type else None
        if js_type:
            lines.append(f"  if (typeof newDoc.{name} !== '{js_type}') {{")
            lines.append(f'    throw({{forbidden: "campo \'{name}\' deveria ser {js_type}"}});')
            lines.append("  }")
        elif col_type:
            unmapped_types.add(col_type)
    lines.append("}")
    return "\n".join(lines), unmapped_types


def render_couchdb_schema(blueprint: UniversalBlueprint) -> CouchDBSchemaRendering:
    indexes: list[MangoIndexSpec] = []
    validations: list[ValidationDesignDocument] = []
    warnings: list[str] = [_MANUAL_REVIEW_WARNING, _COLLECTION_MODELING_WARNING]

    fk_fields_by_entity: dict[str, set[str]] = {}
    for rel in blueprint.relationships:
        if rel.get("kind") == "foreign_key":
            fk_fields_by_entity.setdefault(rel["source_entity"], set()).update(rel["source_fields"])

    explicit_indexes_by_entity: dict[str, list[dict]] = {}
    for idx in blueprint.indexes:
        explicit_indexes_by_entity.setdefault(idx["entity"], []).append(idx)

    for entity in blueprint.entities:
        name = entity["name"]
        fields = entity.get("fields", [])
        pk_fields = [f["name"] for f in fields if f.get("primary_key")]
        unique_fields = [f["name"] for f in fields if f.get("unique") and f["name"] not in pk_fields]
        fk_fields = sorted(fk_fields_by_entity.get(name, set()) - set(pk_fields) - set(unique_fields))

        seen_field_groups: set[tuple[str, ...]] = set()

        def _add_index(field_names: list[str], reason: str) -> None:
            key = tuple(field_names)
            if not field_names or key in seen_field_groups:
                return
            seen_field_groups.add(key)
            idx_name = f"idx_{name}_{'_'.join(field_names)}"
            indexes.append(
                MangoIndexSpec(entity=name, ddoc=f"_design/{idx_name}", name=idx_name, fields=field_names, reason=reason)
            )

        for pk in pk_fields:
            _add_index(
                [pk],
                f"Chave primaria de origem ('{name}.{pk}') — indice Mango necessario pra filtrar/ordenar "
                "por esse campo (o '_id' do documento ja e unico e indexado por natureza do storage, mas "
                "isso so cobre lookup direto por _id, nao filtro/sort por outro campo).",
            )
        for uf in unique_fields:
            _add_index(
                [uf],
                f"Campo UNIQUE de origem ('{name}.{uf}') — indice Mango acelera consulta e viabiliza "
                "sort, mas NAO reproduz a constraint UNIQUE: CouchDB nao tem uniqueness enforcement "
                "nativo pra campo nenhum (so o '_id' do documento e garantidamente unico) — unicidade "
                "real exige logica de aplicacao ou usar esse valor como '_id' do documento.",
            )
        for fk in fk_fields:
            _add_index(
                [fk],
                f"Campo de foreign key de origem ('{name}.{fk}') — CouchDB nao tem JOIN nativo; indice "
                "Mango aqui so acelera a segunda consulta feita pela aplicacao (buscar o documento "
                "relacionado por esse valor), nao substitui o JOIN.",
            )
        for idx in explicit_indexes_by_entity.get(name, []):
            idx_label = idx.get("name") or "/".join(idx["fields"])
            _add_index(
                list(idx["fields"]),
                f"Indice explicito de origem ('{idx_label}') replicado como indice Mango pros mesmos "
                "campos, na MESMA ordem — Mango exige a mesma ordem do 'sort' pra poder usar o indice.",
            )

        if not seen_field_groups:
            warnings.append(
                f"Entidade '{name}' sem PK/unique/FK/indice detectado na origem — nenhum indice Mango "
                "sugerido (sem sinal suficiente pra nao ser um chute); a colecao continua 100% valida "
                "(fetch por _id via _all_docs sempre funciona), consultas por outros campos so ficam "
                "mais lentas (scan completo) ate um indice ser criado manualmente."
            )

        required_fields = [f["name"] for f in fields if not f.get("nullable", True)]
        javascript, unmapped_types = _render_validate_doc_update(name, fields, required_fields)
        if unmapped_types:
            warnings.append(
                f"Entidade '{name}': tipo(s) {sorted(unmapped_types)} sem checagem 'typeof' JS "
                "conhecida — validate_doc_update gerado so verifica presenca do campo pra esses, "
                "nunca inventa uma checagem de tipo pra tipo desconhecido."
            )
        validations.append(
            ValidationDesignDocument(
                entity=name,
                design_document=f"_design/validate_{name}",
                javascript=javascript,
                required_fields=required_fields,
            )
        )

    if blueprint.blocked:
        warnings.append(
            "Blueprint de origem tem bloqueadores semanticos nao resolvidos (ex: TRIGGER, ou destino "
            "sem adaptador de execucao registrado em automation/targets.py) — indices/validate_doc_update "
            "gerados sao rascunho, revisar antes de aplicar."
        )

    return CouchDBSchemaRendering(indexes=indexes, validations=validations, warnings=warnings)


__all__ = ["MangoIndexSpec", "ValidationDesignDocument", "CouchDBSchemaRendering", "render_couchdb_schema"]
