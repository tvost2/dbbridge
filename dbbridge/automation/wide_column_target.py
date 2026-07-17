"""Renderer real wide-column (CQL/Cassandra, protocolo-compativel com ScyllaDB) — mesmo principio
de `graph_target.py`: pega o `UniversalBlueprint` ja existente e gera CQL de verdade, inferindo
partition key/clustering key a partir de primary key/indexes da IR relacional de origem.

Antes de gerar CQL, valida que existe pelo menos uma partition key candidata — sem isso, CQL real
NAO seria gerado (toda tabela Cassandra PRECISA de partition key); o blueprint fica com um aviso
explicito em vez de inventar uma partition key arbitraria.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint

_CQL_TYPE_MAP = {
    "integer": "int",
    "smallint": "smallint",
    "bigint": "bigint",
    "float": "double",
    "numeric": "decimal",
    "boolean": "boolean",
    "text": "text",
    "varchar": "text",
    "date": "date",
    "time": "time",
    "datetime": "timestamp",
    "timestamp_tz": "timestamp",
    "json": "text",
    "uuid": "uuid",
    "binary": "blob",
    "enum": "text",
}


@dataclass
class WideColumnSchemaRendering:
    cql: str
    tables_rendered: list[str] = field(default_factory=list)
    tables_blocked: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "cql": self.cql,
            "tables_rendered": self.tables_rendered,
            "tables_blocked": self.tables_blocked,
            "warnings": self.warnings,
        }


def render_wide_column_schema(blueprint: UniversalBlueprint, *, keyspace: str = "dbbridge") -> WideColumnSchemaRendering:
    lines: list[str] = []
    rendered: list[str] = []
    blocked: list[str] = []
    warnings: list[str] = []

    for entity in blueprint.entities:
        name = entity["name"]
        fields = entity.get("fields", [])
        pk_fields = [f["name"] for f in fields if f.get("primary_key")]
        if not pk_fields:
            blocked.append(name)
            warnings.append(
                f"Tabela '{name}' sem chave primaria — Cassandra exige partition key explicita; "
                "nenhum CQL foi gerado pra essa tabela (nunca inventamos uma chave arbitraria)."
            )
            continue

        # Heuristica conservadora: primeira coluna PK vira partition key; PKs adicionais viram
        # clustering key (ordem de declaracao) — usuario pode reescrever manualmente se a
        # distribuicao de carga esperada pedir uma partition key composta diferente.
        partition_key = [pk_fields[0]]
        clustering_keys = pk_fields[1:]

        columns_cql = []
        for f in fields:
            cql_type = _CQL_TYPE_MAP.get(f["type"], "text")
            if f["type"] not in _CQL_TYPE_MAP:
                warnings.append(f"Tipo '{f['type']}' de '{name}.{f['name']}' sem mapeamento CQL conhecido — usando 'text'.")
            columns_cql.append(f"  {f['name']} {cql_type}")

        pk_clause = f"PRIMARY KEY (({', '.join(partition_key)})" + (
            f", {', '.join(clustering_keys)})" if clustering_keys else ")"
        )
        table_cql = [f"CREATE TABLE IF NOT EXISTS {keyspace}.{name} (", ",\n".join(columns_cql) + ",", f"  {pk_clause}", ");"]
        if clustering_keys:
            table_cql.append(
                f"-- clustering order sugerido: WITH CLUSTERING ORDER BY ({clustering_keys[0]} DESC) "
                "(ajustar conforme padrao de leitura real)"
            )
        lines.append("\n".join(table_cql))
        rendered.append(name)

        for idx in blueprint.indexes:
            if idx["entity"] == name and not idx.get("unique"):
                for field_name in idx["fields"]:
                    lines.append(f"CREATE INDEX IF NOT EXISTS ON {keyspace}.{name} ({field_name});")

    for rel in blueprint.relationships:
        if rel.get("kind") != "foreign_key":
            continue
        warnings.append(
            f"Relacao '{rel['source_entity']}.{'/'.join(rel['source_fields'])}' -> '{rel['target_entity']}' "
            "nao tem JOIN nativo em CQL — denormalizar (duplicar dado) ou fazer segunda consulta na aplicacao."
        )

    return WideColumnSchemaRendering(cql="\n\n".join(lines), tables_rendered=rendered, tables_blocked=blocked, warnings=warnings)


__all__ = ["WideColumnSchemaRendering", "render_wide_column_schema"]
