"""Inferencia REVERSA: bancos documentais/chave-valor -> `core.ir.Schema` relacional real.

Todo o resto do projeto (parser -> IR -> renderer) so andava numa direcao: SQL de origem vira IR,
IR vira SQL de destino. Pra "MongoDB -> PostgreSQL" (um dos criterios de aceitacao explicitos do
`eject`) precisamos do sentido contrario: dado um punhado de documentos de amostra, inferir tabelas/
colunas/tipos suficientes pra gerar DDL real via o MESMO `core.renderer` que ja existe — nenhum
renderer novo, so um jeito novo de chegar num `Schema`.

Isto e deliberadamente CONSERVADOR: tipo ambiguo ou campo heterogeneo nunca vira uma adivinhacao
silenciosa, sempre uma `SemanticNote` de REVIEW_REQUIRED (mesmo principio de "nunca inventar
traducao perigosa" do resto do projeto).
"""

from __future__ import annotations

import datetime
from dataclasses import dataclass, field

from ..core.ir import Column, ForeignKey, Schema, SemanticNote, Table
from ..core.types import CanonicalType, SemanticRisk


@dataclass
class ReverseInferenceReport:
    schema: Schema
    notes: list[SemanticNote] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "tables": [t.name for t in self.schema.tables],
            "notes": [{"risk": n.risk.value, "target": n.target, "message": n.message} for n in self.notes],
        }


def _infer_value_type(values: list) -> tuple[CanonicalType, bool]:
    """Retorna (tipo, e_ambiguo). `e_ambiguo=True` quando os valores amostrados tem tipos Python
    incompativeis entre si (campo polimorfico) — nesse caso o tipo escolhido (TEXT) e so um "melhor
    esforco seguro", nunca apresentado como certeza."""
    non_null = [v for v in values if v is not None]
    if not non_null:
        return CanonicalType.TEXT, True

    kinds: set[str] = set()
    for v in non_null:
        if isinstance(v, bool):
            kinds.add("bool")
        elif isinstance(v, int):
            kinds.add("int")
        elif isinstance(v, float):
            kinds.add("float")
        elif isinstance(v, str):
            kinds.add("str")
        elif isinstance(v, (datetime.datetime, datetime.date)):
            kinds.add("datetime")
        elif isinstance(v, (dict, list)):
            kinds.add("nested")
        else:
            kinds.add("other")

    if len(kinds) > 1:
        return CanonicalType.JSON if "nested" in kinds else CanonicalType.TEXT, True

    kind = kinds.pop()
    mapping = {
        "bool": CanonicalType.BOOLEAN,
        "int": CanonicalType.INTEGER,
        "float": CanonicalType.FLOAT,
        "str": CanonicalType.TEXT,
        "datetime": CanonicalType.DATETIME,
        "nested": CanonicalType.JSON,
        "other": CanonicalType.TEXT,
    }
    return mapping[kind], kind in ("nested", "other")


def infer_schema_from_documents(
    collections: dict[str, list[dict]], *, known_collection_names: set[str] | None = None
) -> ReverseInferenceReport:
    """`collections`: `{"users": [{"id": 1, "name": "a", "site_id": 3}, ...], ...}` — normalmente
    amostras reais lidas do banco de origem (ver `equivalence.py`/CLI `--sample-from-uri`), mas
    tambem aceita fixtures de teste ja em memoria."""
    known_collection_names = known_collection_names or set(collections)
    schema = Schema()
    notes: list[SemanticNote] = []

    for name, documents in collections.items():
        table = Table(name=name)
        field_names: list[str] = []
        for doc in documents:
            for key in doc:
                if key not in field_names:
                    field_names.append(key)

        for key in field_names:
            values = [doc.get(key) for doc in documents]
            canonical_type, ambiguous = _infer_value_type(values)
            nullable = any(doc.get(key) is None or key not in doc for doc in documents)
            is_identity = key in ("_id", "id")
            column = Column(
                name="id" if key == "_id" else key,
                type=canonical_type,
                nullable=nullable and not is_identity,
                primary_key=is_identity,
                auto_increment=False,
            )
            table.columns.append(column)

            if ambiguous:
                notes.append(
                    SemanticNote(
                        SemanticRisk.REVIEW_REQUIRED,
                        f"{name}.{key}",
                        "Campo com tipos heterogeneos ou aninhados entre os documentos amostrados; "
                        f"inferido como {canonical_type.value} como melhor esforco.",
                        "Revisar manualmente antes de aplicar — considerar normalizar em tabela propria.",
                    )
                )
            elif canonical_type == CanonicalType.JSON:
                notes.append(
                    SemanticNote(
                        SemanticRisk.REVIEW_REQUIRED,
                        f"{name}.{key}",
                        "Campo aninhado (objeto/array) colapsado para JSON — normalizacao relacional "
                        "exigiria tabela auxiliar.",
                        "Decidir entre manter como JSON nativo ou normalizar em tabela associada.",
                    )
                )

            if key.endswith("_id") and not is_identity:
                referenced = key[: -len("_id")]
                candidates = {referenced, f"{referenced}s"} & known_collection_names
                if candidates:
                    ref_table = sorted(candidates)[0]
                    table.foreign_keys.append(ForeignKey(name=None, columns=[column.name], ref_table=ref_table, ref_columns=["id"]))
                else:
                    notes.append(
                        SemanticNote(
                            SemanticRisk.REVIEW_REQUIRED,
                            f"{name}.{key}",
                            "Campo com sufixo '_id' sugere referencia, mas nenhuma colecao "
                            f"correspondente ('{referenced}') foi encontrada entre as amostras.",
                            "Confirmar manualmente a tabela referenciada antes de criar a foreign key.",
                        )
                    )

        schema.tables.append(table)

    return ReverseInferenceReport(schema=schema, notes=notes)


__all__ = ["ReverseInferenceReport", "infer_schema_from_documents"]
