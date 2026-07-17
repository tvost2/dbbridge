"""FeatureSet — capacidades REAIS por banco, uma flag por recurso especifico (nao generico tipo
"blueprint"/"simulation"). Isto e o que o `capability_analyzer.py` consulta pra nunca assumir que
"tem renderer" significa "suporta a operacao pedida".

Cada valor abaixo foi escolhido com base em comportamento REAL e documentado de cada banco (versoes
recentes, config padrao) — nunca "provavelmente suporta". Onde o recurso so existe via extensao/
modulo NAO habilitado por padrao (PostGIS, pgvector, RedisJSON, RediSearch, MongoDB Atlas Vector
Search), a flag fica `False` com a razao registrada em `notes`, em vez de assumir que o cliente já
tem a extensão instalada.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class FeatureSet:
    supports_transactions: bool = False
    supports_recursive_queries: bool = False
    supports_graph_traversal: bool = False
    supports_full_text: bool = False
    supports_vector_search: bool = False
    supports_change_streams: bool = False
    supports_pubsub: bool = False
    supports_ttl: bool = False
    supports_json_documents: bool = False
    supports_nested_documents: bool = False
    supports_materialized_views: bool = False
    supports_secondary_indexes: bool = False
    supports_geospatial: bool = False
    supports_partition_keys: bool = False
    supports_clustering_keys: bool = False
    supports_recursive_cte: bool = False
    supports_schema_validation: bool = False
    supports_embedded_documents: bool = False
    supports_multi_document_transactions: bool = False
    supports_upsert: bool = False
    supports_window_functions: bool = False
    supports_arrays: bool = False
    supports_json_path: bool = False
    supports_aggregation_pipeline: bool = False
    supports_graph_patterns: bool = False
    supports_shortest_path: bool = False
    supports_pattern_matching: bool = False
    supports_search_scoring: bool = False
    supports_search_highlighting: bool = False
    supports_streams: bool = False
    supports_expiration: bool = False
    supports_atomic_scripts: bool = False
    notes: tuple[str, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict:
        data = {k: v for k, v in vars(self).items() if k != "notes"}
        data["notes"] = list(self.notes)
        return data

    def has(self, feature: str) -> bool:
        return bool(getattr(self, feature, False))


FEATURE_SETS: dict[str, FeatureSet] = {
    "sqlite": FeatureSet(
        supports_transactions=True,
        supports_recursive_queries=True,
        supports_recursive_cte=True,
        supports_window_functions=True,
        supports_json_path=True,
        supports_upsert=True,
        supports_secondary_indexes=True,
        supports_full_text=True,
        notes=("FTS5 (full-text) e uma extensao compilada na maioria das distribuicoes, mas nao universal.",),
    ),
    "postgres": FeatureSet(
        supports_transactions=True,
        supports_recursive_queries=True,
        supports_recursive_cte=True,
        supports_window_functions=True,
        supports_arrays=True,
        supports_json_documents=True,
        supports_json_path=True,
        supports_upsert=True,
        supports_secondary_indexes=True,
        supports_materialized_views=True,
        supports_full_text=True,
        supports_pubsub=True,
        supports_schema_validation=True,
        notes=(
            "supports_geospatial e supports_vector_search ficam False por padrao: exigem extensao "
            "PostGIS/pgvector, nao habilitada por padrao numa instalacao nova.",
        ),
    ),
    "mysql": FeatureSet(
        supports_transactions=True,
        supports_recursive_queries=True,
        supports_recursive_cte=True,
        supports_window_functions=True,
        supports_json_documents=True,
        supports_json_path=True,
        supports_upsert=True,
        supports_secondary_indexes=True,
        supports_full_text=True,
        supports_geospatial=True,
        notes=("Requer InnoDB (padrao desde 5.5) pra transacoes; MyISAM nao suporta.",),
    ),
    "mongodb": FeatureSet(
        supports_transactions=True,
        supports_multi_document_transactions=True,
        supports_change_streams=True,
        supports_json_documents=True,
        supports_nested_documents=True,
        supports_embedded_documents=True,
        supports_arrays=True,
        supports_aggregation_pipeline=True,
        supports_upsert=True,
        supports_secondary_indexes=True,
        supports_schema_validation=True,
        supports_full_text=True,
        supports_geospatial=True,
        supports_ttl=True,
        supports_expiration=True,
        supports_streams=True,
        notes=(
            "Transacoes multi-documento exigem replica set (nao standalone).",
            "supports_vector_search fica False: Atlas Vector Search e um recurso do Atlas gerenciado, "
            "nao do MongoDB self-hosted padrao.",
        ),
    ),
    "couchdb": FeatureSet(
        supports_json_documents=True,
        supports_nested_documents=True,
        supports_embedded_documents=True,
        supports_secondary_indexes=True,
        supports_schema_validation=True,
        supports_change_streams=True,
        supports_upsert=True,
        notes=(
            "supports_transactions/supports_multi_document_transactions ficam False: CouchDB so tem "
            "atomicidade por DOCUMENTO (via MVCC/_rev), sem transacao multi-documento nenhuma.",
            "supports_secondary_indexes via indice Mango (POST /{db}/_index) — mas NAO e uma unique "
            "constraint (CouchDB nao aplica unicidade em campo nenhum exceto o proprio _id).",
            "supports_change_streams via o feed `_changes` (mecanismo real e documentado desde "
            "versoes antigas do CouchDB, conceitualmente similar ao change stream do MongoDB).",
            "supports_aggregation_pipeline fica False: CouchDB usa views map/reduce (JavaScript), um "
            "paradigma fundamentalmente diferente do pipeline de agregacao do MongoDB, sem "
            "equivalente direto.",
            "supports_schema_validation via funcao `validate_doc_update` (JavaScript, roda a cada "
            "escrita) — nao e um validador declarativo como o $jsonSchema do MongoDB.",
        ),
    ),
    "firestore": FeatureSet(
        supports_transactions=True,
        supports_multi_document_transactions=True,
        supports_json_documents=True,
        supports_nested_documents=True,
        supports_embedded_documents=True,
        supports_secondary_indexes=True,
        supports_change_streams=True,
        supports_upsert=True,
        supports_ttl=True,
        supports_expiration=True,
        notes=(
            "supports_transactions/supports_multi_document_transactions: transacoes ACID reais, "
            "podem tocar multiplos documentos/colecoes (dentro dos limites documentados de tempo/"
            "numero de operacoes).",
            "supports_secondary_indexes: indice de campo unico e automatico; qualquer combinacao "
            "real de multiplos campos normalmente exige um INDICE COMPOSTO definido explicitamente "
            "(sem ele a query falha em runtime, nao so degrada performance) — ver "
            "semantic/parsers/firestore_query.py e automation/firestore_target.py.",
            "supports_change_streams via listeners em tempo real (`onSnapshot`).",
            "supports_full_text fica False: sem busca textual nativa — integracao com Algolia/"
            "Typesense/Elasticsearch e a solucao real usada em producao.",
            "supports_geospatial fica False: existe o tipo GeoPoint, mas sem operador de query "
            "geoespacial nativo (raio/proximidade exige geohashing manual do lado da aplicacao).",
            "supports_schema_validation fica False: Firestore e schemaless por design — Security "
            "Rules controlam ACESSO, nao validam schema/tipo de dado.",
        ),
    ),
    "redis": FeatureSet(
        supports_transactions=True,
        supports_ttl=True,
        supports_expiration=True,
        supports_pubsub=True,
        supports_streams=True,
        supports_atomic_scripts=True,
        notes=(
            "MULTI/EXEC nao tem rollback verdadeiro (falha parcial nao desfaz comandos ja executados).",
            "supports_json_documents/supports_secondary_indexes/supports_vector_search ficam False: "
            "exigem os modulos RedisJSON/RediSearch, nao inclusos no Redis open-source padrao.",
        ),
    ),
    "dynamodb": FeatureSet(
        supports_transactions=True,
        supports_multi_document_transactions=True,
        supports_change_streams=True,
        supports_ttl=True,
        supports_expiration=True,
        supports_secondary_indexes=True,
        supports_partition_keys=True,
        supports_clustering_keys=True,
        supports_upsert=True,
        supports_json_documents=True,
        supports_nested_documents=True,
        supports_embedded_documents=True,
        supports_arrays=True,
        notes=(
            "supports_transactions/supports_multi_document_transactions via TransactWriteItems/"
            "TransactGetItems: ACID all-or-nothing, ate 100 acoes/itens distintos, tamanho agregado "
            "<= 4 MB, isolamento SERIALIZABLE entre operacoes transacionais.",
            "supports_clustering_keys usa o vocabulario 'sort key' do DynamoDB (mesmo papel "
            "estrutural do clustering key do Cassandra); LSI (sort key alternativa com a MESMA "
            "partition key) so pode ser definido na criacao da tabela (max. 5/tabela) e nunca "
            "depois; GSI pode ser criado/removido a qualquer momento via UpdateTable (max. "
            "20/tabela) mas so tem leitura eventualmente consistente.",
            "supports_ttl/supports_expiration: exclusao NAO e instantanea — item some de leituras "
            "assim que o timestamp expira, mas a remocao fisica em background acontece "
            "'tipicamente dentro de alguns dias' (sem SLA de latencia fixa documentado).",
            "supports_json_documents/nested_documents/embedded_documents/arrays: tipos List e Map "
            "suportam aninhamento ate 32 niveis, mas NAO ha JSONPath completo (sem wildcard/"
            "recursive descent) — por isso supports_json_path fica False.",
            "supports_vector_search fica False: sem busca vetorial nativa (a oferta oficial da AWS "
            "e integracao zero-ETL com Amazon OpenSearch Service, um servico separado).",
            "supports_full_text/aggregation_pipeline/graph_traversal/window_functions/"
            "recursive_cte/materialized_views/geospatial/pubsub/atomic_scripts ficam False: nenhum "
            "existe nativamente (sem scripting server-side tipo Lua do Redis, so condition "
            "expressions e TransactWriteItems).",
            "supports_schema_validation fica False: DynamoDB so valida o tipo das key attributes na "
            "escrita, sem validador de schema pra atributos non-key.",
        ),
    ),
    "neo4j": FeatureSet(
        supports_transactions=True,
        supports_graph_traversal=True,
        supports_graph_patterns=True,
        supports_pattern_matching=True,
        supports_shortest_path=True,
        supports_secondary_indexes=True,
        supports_schema_validation=True,
        supports_full_text=True,
        supports_geospatial=True,
        supports_vector_search=True,
        notes=("supports_vector_search exige Neo4j 5.11+ (indice vetorial nativo).",),
    ),
    "janusgraph": FeatureSet(
        supports_transactions=True,
        supports_graph_traversal=True,
        supports_graph_patterns=True,
        supports_pattern_matching=True,
        supports_secondary_indexes=True,
        notes=(
            "Usa Gremlin, nao Cypher — parser parcial dedicado em semantic/parsers/gremlin.py.",
            "supports_secondary_indexes via buildCompositeIndex (igualdade exata, sempre disponivel "
            "nativamente). supports_full_text/geospatial ficam False: buildMixedIndex (busca "
            "textual/range/geoespacial) exige um backend de indexacao externo configurado "
            "(Elasticsearch/Solr/Lucene), nao habilitado por padrao numa instalacao nova.",
        ),
    ),
    "cassandra": FeatureSet(
        supports_partition_keys=True,
        supports_clustering_keys=True,
        supports_secondary_indexes=True,
        supports_ttl=True,
        supports_expiration=True,
        supports_arrays=True,
        supports_upsert=True,
        supports_materialized_views=True,
        notes=(
            "supports_transactions fica False: so ha lightweight transactions (CAS via Paxos), sem ACID "
            "multi-linha real.",
            "Secondary index e suportado mas desencorajado em producao pra colunas de alta cardinalidade.",
        ),
    ),
    "scylladb": FeatureSet(
        supports_partition_keys=True,
        supports_clustering_keys=True,
        supports_secondary_indexes=True,
        supports_ttl=True,
        supports_expiration=True,
        supports_arrays=True,
        supports_upsert=True,
        supports_materialized_views=True,
        notes=("Protocolo/CQL compativel com Cassandra — mesmas ressalvas de transacao.",),
    ),
    "elasticsearch": FeatureSet(
        supports_full_text=True,
        supports_search_scoring=True,
        supports_search_highlighting=True,
        supports_nested_documents=True,
        supports_aggregation_pipeline=True,
        supports_geospatial=True,
        supports_json_documents=True,
        supports_arrays=True,
        supports_vector_search=True,
        notes=("supports_vector_search via campo dense_vector + kNN search (8.x+).",),
    ),
    "opensearch": FeatureSet(
        supports_full_text=True,
        supports_search_scoring=True,
        supports_search_highlighting=True,
        supports_nested_documents=True,
        supports_aggregation_pipeline=True,
        supports_geospatial=True,
        supports_json_documents=True,
        supports_arrays=True,
        supports_vector_search=True,
        notes=("Fork do Elasticsearch — mesmo suporte a kNN/vector search nativo.",),
    ),
}


def get_feature_set(database: str) -> FeatureSet:
    """Banco sem entrada conhecida devolve um `FeatureSet` totalmente `False` (nunca assume
    capacidade nao verificada) — quem chama deve tratar isso como "capacidades desconhecidas",
    nao como "sem capacidades", e recusar operacoes em vez de assumir suporte."""
    return FEATURE_SETS.get(database, FeatureSet())


__all__ = ["FeatureSet", "FEATURE_SETS", "get_feature_set"]
