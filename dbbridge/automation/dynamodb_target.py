"""Renderer real de tabela DynamoDB — DynamoDB nao tem DDL tradicional (o item nao tem schema fixo,
so as CHAVES tem), mas tem uma filosofia de modelagem bem mais exigente que a de Redis: a fisica da
tabela (particionamento e ordenacao dos itens) e decidida no momento da criacao pela partition key +
sort key opcional, e quem deve guiar essa decisao e o PADRAO DE ACESSO da aplicacao, nao a forma dos
dados (ver "NoSQL Design for DynamoDB" e "Best practices for using sort keys",
docs.aws.amazon.com/amazondynamodb). Diferente de Redis, aqui existe um conceito real de indice
secundario (GSI/LSI) que precisa ser modelado — e errar essa modelagem e caro de corrigir depois.

Este renderer DELIBERADAMENTE nao colapsa varias entidades numa unica tabela fisica compartilhada
("single-table design" no sentido mais agressivo popularizado em material da AWS/re:Invent) — fazer
isso direito exige saber os padroes de consulta reais combinados entre entidades (que consultas
precisam trazer pai+filhos na mesma resposta, que faixa de dados cabe numa unica particao), e essa
informacao simplesmente nao existe no `UniversalBlueprint` estrutural (ele so tem entidades, campos e
relacionamentos declarados, nunca as queries de verdade da aplicacao). Assumir isso seria inventar um
padrao de acesso sem base nenhuma — exatamente o que este projeto se recusa a fazer.

Em vez disso, cada entidade recebe uma sugestao de tabela PROPRIA (default conservador, mais facil de
fundir manualmente depois se o time confirmar os padroes de acesso do que desfazer uma fusao errada):
  - partition key: derivada da primary key relacional de origem, nunca inventada; o VALOR sugerido
    usa o prefixo de tipo de entidade (`ENTITY#id`) — convencao real documentada pela AWS (ver
    "Choosing the Right DynamoDB Partition Key", AWS Database Blog, e os exemplos de single-table
    design em bp-sort-keys.html/bp-adjacency-graphs.html).
  - sort key: só quando a propria primary key de origem ja e composta — isso e uma hierarquia que ja
    existe no schema relacional (nao inventada aqui); vira sort key composta seguindo o padrao
    documentado de "composite sort keys" (ex: `ORDER#2024-01-15#<id>`, ver bp-sort-keys.html).
  - GSI: por relacionamento de foreign key, pra suportar a consulta "todos os X de um Y" — mesma
    logica de `graph_target.py` (FK vira aresta tipada) e `key_value_target.py`/`wide_column_target.py`
    (FK nunca e dropada em silencio); aqui vira indice secundario real, com o aviso de consistencia
    eventual que GSIs sempre tem.

TUDO aqui e `manual_review`, sempre — ainda mais que Redis, porque uma escolha errada de partition
key em DynamoDB normalmente só é descoberta em produção sob carga desigual ("hot partition"), e
corrigi-la exige recriar a tabela inteira e migrar os dados; LSI em particular só pode ser definido
no momento da criação da tabela (nunca depois, diferente de GSI). Nunca inventamos um padrão de
acesso que não temos como verificar — quando falta informação (ex: entidade sem primary key), a
saída é um bloqueio explícito, nunca um palpite.

Fatos verificados na documentação oficial da AWS (docs.aws.amazon.com/amazondynamodb) usados nas
heurísticas e avisos abaixo, em vez de confiar em memória de treinamento:
  - Tamanho máximo de item: 400 KB, somando nome + valor de todos os atributos (Constraints /
    "DynamoDB item sizes and formats").
  - GSI: leitura sempre eventualmente consistente (`ConsistentRead=true` não é suportado em GSI, só
    em tabela base e LSI); pode ser criado/removido depois da tabela já existir via `UpdateTable`;
    quota padrão de 20 GSIs por tabela (HowItWorks.ReadConsistency.html, GSI.OnlineOps.html,
    ServiceQuotas.html).
  - LSI: precisa ser definido na criação da tabela (não pode ser adicionado depois); quota de 5 LSIs
    por tabela; compartilha a partition key da tabela base, só a sort key muda (LSI.html).
  - Sort key composta/hierárquica é o padrão documentado para modelar relacionamento um-para-muitos
    e permitir `begins_with`/`between` (bp-sort-keys.html).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .blueprint import UniversalBlueprint

# Heuristica de nome pra campo "tipo data/hora" — usada so pra SUGERIR uma sort key de GSI que
# aproveite o padrao documentado de sort key hierarquica (`ORDER#2024-01-15#<id>`, bp-sort-keys.html)
# quando a entidade ja tem um campo desse tipo. Nunca inventa um campo que nao existe.
_DATE_LIKE_HINTS = ("date", "data", "time", "timestamp", "created", "updated", "_at")

# Tipos de coluna que podem crescer sem limite conhecido em tempo de design — relevante pro limite
# real de 400 KB por item do DynamoDB (verificado, ver docstring do modulo).
_POTENTIALLY_LARGE_TYPES = {"text", "json", "binary"}


def _singular(name: str) -> str:
    return name[:-1] if name.endswith("s") and len(name) > 1 else name


def _entity_prefix(entity_name: str) -> str:
    # Convencao documentada pela AWS pra valor de partition key em design single-table: prefixo do
    # tipo de entidade em maiusculo (`USER#id`, `ORDER#id`) — feito aqui so no VALOR sugerido, nunca
    # no nome do atributo (o atributo continua sendo o campo real da primary key de origem).
    return _singular(entity_name).upper()


def _pk_fields(entity: dict) -> list[str]:
    return [f["name"] for f in entity.get("fields", []) if f.get("primary_key")]


def _date_like_field(entity: dict, exclude: set[str]) -> str | None:
    for f in entity.get("fields", []):
        name = f["name"]
        if name in exclude:
            continue
        lowered = name.lower()
        if any(hint in lowered for hint in _DATE_LIKE_HINTS):
            return name
    return None


def _large_value_fields(entity: dict) -> list[str]:
    return [f["name"] for f in entity.get("fields", []) if f.get("type") in _POTENTIALLY_LARGE_TYPES]


@dataclass
class DynamoDBGSISpec:
    name: str
    partition_key: str
    sort_key: str | None
    source_relationship: str
    reason: str
    consistency: str = "eventual"  # GSI so tem leitura eventualmente consistente — nunca "strong"

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "partition_key": self.partition_key,
            "sort_key": self.sort_key,
            "source_relationship": self.source_relationship,
            "reason": self.reason,
            "consistency": self.consistency,
        }


@dataclass
class DynamoDBTableSpec:
    entity: str
    partition_key: str
    partition_key_value_pattern: str
    sort_key: str | None
    sort_key_value_pattern: str | None
    reason: str
    global_secondary_indexes: list[DynamoDBGSISpec] = field(default_factory=list)
    manual_review: bool = True

    def to_dict(self) -> dict:
        return {
            "entity": self.entity,
            "partition_key": self.partition_key,
            "partition_key_value_pattern": self.partition_key_value_pattern,
            "sort_key": self.sort_key,
            "sort_key_value_pattern": self.sort_key_value_pattern,
            "reason": self.reason,
            "global_secondary_indexes": [g.to_dict() for g in self.global_secondary_indexes],
            "manual_review": self.manual_review,
        }


@dataclass
class DynamoDBSchemaRendering:
    tables: list[DynamoDBTableSpec] = field(default_factory=list)
    tables_blocked: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "tables": [t.to_dict() for t in self.tables],
            "tables_blocked": self.tables_blocked,
            "warnings": self.warnings,
        }


def render_dynamodb_schema(blueprint: UniversalBlueprint) -> DynamoDBSchemaRendering:
    tables: list[DynamoDBTableSpec] = []
    blocked: list[str] = []
    warnings: list[str] = [
        "Toda tabela sugerida aqui e uma INTENCAO de design a partir da estrutura declarada "
        "(primary key/foreign key), nunca uma decisao final — DynamoDB nao tem DDL tradicional pra "
        "validar contra, e a escolha certa de partition/sort key depende dos padroes de consulta "
        "REAIS da aplicacao, que este blueprint nao conhece; revisao humana e sempre necessaria "
        "antes de criar a tabela (manual_review)."
    ]

    any_gsi_suggested = False

    for entity in blueprint.entities:
        name = entity["name"]
        pk_fields = _pk_fields(entity)

        if not pk_fields:
            blocked.append(name)
            warnings.append(
                f"Entidade '{name}' sem primary key na origem — nao ha base confiavel pra sugerir "
                "partition key, e inventar uma seria arbitrario (particionamento errado exige "
                "recriar a tabela inteira e migrar dados pra corrigir depois). Nenhuma tabela foi "
                "sugerida pra essa entidade; precisa de manual_review dos padroes de acesso reais "
                "antes de qualquer design de chave."
            )
            continue

        partition_field = pk_fields[0]
        prefix = _entity_prefix(name)
        partition_value_pattern = f"{prefix}#{{{partition_field}}}"

        sort_key: str | None = None
        sort_value_pattern: str | None = None
        reason_parts = [
            f"Partition key sugerida a partir da primary key '{partition_field}' da tabela "
            f"relacional de origem; valor com prefixo de tipo de entidade ('{prefix}#') seguindo a "
            "convencao documentada pela AWS pra identificar o tipo do item e evitar colisao caso "
            "esta tabela seja fundida com outras depois (single-table design)."
        ]

        if len(pk_fields) > 1:
            remaining = pk_fields[1:]
            sort_key = "_".join(remaining) if len(remaining) > 1 else remaining[0]
            sort_value_pattern = "#".join(f"{{{f}}}" for f in remaining)
            reason_parts.append(
                f"Primary key composta na origem ({', '.join(pk_fields)}) — hierarquia que JA existe "
                f"no schema relacional (nao inventada aqui) sugere sort key '{sort_key}', seguindo o "
                "padrao documentado de composite/hierarchical sort keys (permite begins_with/between "
                "por faixa)."
            )
            reason_parts.append(
                "Ao montar o valor composto, respeitar os limites reais de tamanho de chave string "
                "do DynamoDB: partition key ate 2048 bytes, sort key ate 1024 bytes (alem do limite "
                "geral de 400 KB por item, que cobre todos os atributos)."
            )

        large_fields = _large_value_fields(entity)
        if large_fields:
            reason_parts.append(
                f"Campo(s) {', '.join(large_fields)} sao de tipo potencialmente grande/sem limite "
                "conhecido em tempo de design — DynamoDB tem limite real de 400 KB por item (nome + "
                "valor de todos os atributos somados); se for mapeado pra tipo Map/List (documento "
                "aninhado), o aninhamento so vai ate 32 niveis de profundidade. Se algum desses "
                "campos puder crescer alem do limite de 400 KB, considerar guardar o conteudo no "
                "Amazon S3 e manter so a referencia no item."
            )

        gsis: list[DynamoDBGSISpec] = []
        for rel in blueprint.relationships:
            if rel.get("kind") != "foreign_key" or rel["source_entity"] != name:
                continue
            fk_fields = rel["source_fields"]
            if set(fk_fields) == {partition_field}:
                # FK ja EH a propria partition key desta entidade (ex: tabela de extensao 1:1, ou
                # entidade particionada pelo id do pai) — consultar "todos os filhos do pai X" ja
                # funciona com a partition key da tabela base; GSI adicional seria redundante.
                continue

            gsi_key = "_".join(fk_fields) if len(fk_fields) > 1 else fk_fields[0]
            date_field = _date_like_field(entity, exclude=set(fk_fields) | set(pk_fields))
            if date_field:
                gsi_sort = date_field
                sort_reason = (
                    f"campo '{date_field}' parece data/hora — usado como sort key do GSI pra "
                    "permitir consulta por faixa cronologica dentro de cada pai, seguindo o padrao "
                    "documentado de sort key hierarquica (ex: 'ORDER#2024-01-15#<id>')."
                )
            else:
                gsi_sort = partition_field
                sort_reason = (
                    f"nenhum campo do tipo data/hora foi encontrado nesta entidade; usando a propria "
                    f"partition key ('{partition_field}') como sort key do GSI so pra garantir "
                    "entradas unicas por filho — confirmar com o time se o padrao de consulta real "
                    "precisa de outra ordenacao antes de criar o indice."
                )

            gsis.append(
                DynamoDBGSISpec(
                    name=f"gsi_{gsi_key}",
                    partition_key=gsi_key,
                    sort_key=gsi_sort,
                    source_relationship=f"{name}.{'/'.join(fk_fields)} -> {rel['target_entity']}",
                    reason=(
                        f"Foreign key '{name}.{'/'.join(fk_fields)}' -> '{rel['target_entity']}' nao "
                        "vira JOIN em DynamoDB; GSI sugerido pra suportar a consulta 'todos os "
                        f"{name} de um {rel['target_entity']}' sem Scan. Leitura em GSI e SEMPRE "
                        "eventualmente consistente (ConsistentRead=true nao e suportado em GSI, so em "
                        "tabela base e LSI) — confirmar se isso e aceitavel pro padrao de "
                        f"leitura-apos-escrita desta consulta. Sort key: {sort_reason}"
                    ),
                )
            )
            any_gsi_suggested = True

        tables.append(
            DynamoDBTableSpec(
                entity=name,
                partition_key=partition_field,
                partition_key_value_pattern=partition_value_pattern,
                sort_key=sort_key,
                sort_key_value_pattern=sort_value_pattern,
                reason=" ".join(reason_parts),
                global_secondary_indexes=gsis,
                manual_review=True,
            )
        )

    if any_gsi_suggested:
        warnings.append(
            "GSI pode ser criado/removido depois que a tabela ja existe via UpdateTable (um por vez, "
            "quota padrao de 20 GSIs por tabela) — diferente de LSI, que so pode ser definido no "
            "momento da criacao da tabela e nunca depois (quota de 5 LSIs por tabela, mesma partition "
            "key da tabela base, so a sort key muda). Se o padrao de acesso precisar de uma sort key "
            "alternativa mantendo a MESMA partition key da tabela base, essa decisao (LSI) precisa "
            "ser tomada e confirmada ANTES de criar a tabela — nao inventamos essa escolha aqui."
        )

    if blueprint.blocked:
        warnings.append(
            "Blueprint de origem tem bloqueadores semanticos nao resolvidos — design de tabela "
            "gerado aqui e um rascunho ainda mais preliminar, revisar junto com esses bloqueadores "
            "antes de aplicar (manual_review)."
        )

    return DynamoDBSchemaRendering(tables=tables, tables_blocked=blocked, warnings=warnings)


__all__ = [
    "DynamoDBGSISpec",
    "DynamoDBTableSpec",
    "DynamoDBSchemaRendering",
    "render_dynamodb_schema",
]
