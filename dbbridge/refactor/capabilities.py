"""Registro central de capacidades de bancos para o modulo `eject` (conversao definitiva de
projeto pra um banco-alvo, sem DBBridge em runtime depois).

Isto e DELIBERADAMENTE um registro separado de `automation/capabilities.py` (que mede prontidao
COMERCIAL do modo `auto` pros 4 bancos ja suportados). Aqui o objetivo e mais amplo — cobrir todo
banco que o usuario pode ter numa aplicacao real, mesmo sem executor nenhum — mas a REGRA e a
mesma: nunca fingir suporte que nao existe. Cada nivel abaixo corresponde a uma capacidade REAL e
verificavel no codigo, nunca uma aspiracao:

- unsupported: nada — nem deteccao de codigo (nao vale a pena, dominio muito raro ou muito longe).
- analyze_only: o scanner detecta uso (import/driver/URL) e relata, mas nao existe parser/blueprint
  pra esse banco especifico — vira `UnsupportedReference`, nunca uma transformacao.
- blueprint_only: o planner ja consegue gerar um blueprint semantico real (via os projetores
  genericos de `automation/planner.py`/`automation/blueprint.py`, que sao agnosticos de nome de
  produto), mas nao ha rewrite de codigo nem execucao real.
- rewrite_supported: alem do blueprint, o eject sabe reescrever import/conexao/query no codigo da
  aplicacao (native-driver), mas migracao de schema/dados reais ainda nao existe pra esse destino.
- migration_supported: rewrite + migracao real de schema e dados (via `migration/`), com validacao
  de contagem/checksum.
- fully_supported: migration_supported + testado ponta a ponta pelo fluxo `eject` completo
  (analyze -> apply -> migrate -> validate -> finalize) neste projeto.

Ver `docs/guide.md` (secao "Conversao definitiva e remocao do DBBridge") pra tabela completa.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..core.types import DataModel


class SupportLevel(str, Enum):
    UNSUPPORTED = "unsupported"
    ANALYZE_ONLY = "analyze_only"
    BLUEPRINT_ONLY = "blueprint_only"
    # PARTIAL: parser (parcial) + Semantic Operation IR + Capability Analyzer + Strategy Planner +
    # Renderer/Projector todos reais e testados (ver dbbridge/semantic/) — falta so a ultima etapa
    # (Validacao: round-trip contra um servidor de verdade), que e o que separa isto de
    # REWRITE_SUPPORTED (MongoDB tem essa validacao via MongoSimulationExecutor; estes ainda nao).
    PARTIAL = "partial"
    REWRITE_SUPPORTED = "rewrite_supported"
    MIGRATION_SUPPORTED = "migration_supported"
    FULLY_SUPPORTED = "fully_supported"


_LEVEL_ORDER = {level: i for i, level in enumerate(SupportLevel)}


def level_at_least(level: SupportLevel, minimum: SupportLevel) -> bool:
    return _LEVEL_ORDER[level] >= _LEVEL_ORDER[minimum]


@dataclass(frozen=True)
class DatabaseCapabilities:
    name: str
    family: DataModel
    level: SupportLevel
    aliases: tuple[str, ...] = ()
    analyze: bool = False
    rewrite: bool = False
    schema_migration: bool = False
    data_migration: bool = False
    validation: bool = False
    production_apply: bool = False
    # Campos abaixo: adicionados pra auditoria Fase 1/contrato Fase 2 (ver `docs/limitations.md`).
    # Nenhum reflete aspiracao — cada True exige o teste real correspondente hoje no repositorio.
    introspection: bool = False  # conexao AO VIVO le catalogo real (nao so parser de arquivo estatico)
    live_execution: bool = False  # connect+apply+read reais contra servidor, verificado em teste
    rollback: bool = False  # ROLLBACK transacional real dentro de uma conexao aberta, testado
    eject_e2e: bool = False  # passou o fluxo `eject` orquestrado completo (analyze->apply->migrate->validate->finalize)
    tested_versions: tuple[str, ...] = ()
    supported_languages: tuple[str, ...] = ()
    supported_frameworks: tuple[str, ...] = ()
    limitations: tuple[str, ...] = ()

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "family": self.family.value,
            "level": self.level.value,
            "aliases": list(self.aliases),
            "analyze": self.analyze,
            "rewrite": self.rewrite,
            "schema_migration": self.schema_migration,
            "data_migration": self.data_migration,
            "validation": self.validation,
            "production_apply": self.production_apply,
            "introspection": self.introspection,
            "live_execution": self.live_execution,
            "rollback": self.rollback,
            "eject_e2e": self.eject_e2e,
            "tested_versions": list(self.tested_versions),
            "supported_languages": list(self.supported_languages),
            "supported_frameworks": list(self.supported_frameworks),
            "limitations": list(self.limitations),
        }


_PY_NATIVE = ("python",)
_PY_JS_TS = ("python", "javascript", "typescript")

# Bancos com pipeline real e testado ponta a ponta pelo `eject` neste repositorio (ver
# tests/test_eject_e2e.py). SQLite/PostgreSQL/MySQL reaproveitam o parser/renderer/connect/migrate/
# validate ja existentes; a unica coisa nova aqui e o rewrite de codigo da aplicacao.
_RELATIONAL_CORE = {
    "sqlite": DatabaseCapabilities(
        name="sqlite",
        family=DataModel.RELATIONAL,
        level=SupportLevel.FULLY_SUPPORTED,
        aliases=("sqlite3",),
        analyze=True,
        rewrite=True,
        schema_migration=True,
        data_migration=True,
        validation=True,
        production_apply=True,
        introspection=True,
        live_execution=True,
        rollback=True,
        eject_e2e=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("sqlite3", "better-sqlite3", "sqlalchemy", "django_orm", "prisma", "sequelize"),
        limitations=(
            "Provado como ORIGEM padrao do fluxo `eject` orquestrado (analyze->apply->finalize-> "
            "rollback, tests/test_eject_e2e.py) — nao como ALVO de migracao real (nao e o sentido "
            "tipico do fluxo: eject migra PRA FORA do SQLite de desenvolvimento). Rollback aqui e "
            "ROLLBACK transacional real dentro de uma conexao aberta (sqlite3 stdlib) e restauracao "
            "de CODIGO via backup (`refactor/rollback.py`) — nao existe snapshot/restore de BANCO "
            "(`migration/rollback.py::DatabaseSnapshot` levanta NotImplementedError pra todo "
            "dialeto de proposito, ver docs/limitations.md).",
        ),
    ),
    "postgres": DatabaseCapabilities(
        name="postgres",
        family=DataModel.RELATIONAL,
        level=SupportLevel.FULLY_SUPPORTED,
        aliases=("postgresql", "pg"),
        analyze=True,
        rewrite=True,
        schema_migration=True,
        data_migration=True,
        validation=True,
        production_apply=True,
        introspection=True,
        live_execution=True,
        rollback=True,
        eject_e2e=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("psycopg", "psycopg2", "asyncpg", "pg", "sqlalchemy", "django_orm", "prisma"),
        limitations=(
            "E o ALVO provado do fluxo `eject` orquestrado completo (analyze->apply->finalize-> "
            "rollback, tests/test_eject_e2e.py — todo teste ali usa target='postgres'). Introspeccao "
            "ao vivo via `pg_dump --schema-only` real (nao reconstrucao manual via "
            "information_schema, que arriscaria DDL incompleto). Rollback e ROLLBACK transacional "
            "real + restauracao de CODIGO via backup — sem snapshot/restore de BANCO (mesma lacuna "
            "documentada do sqlite, `migration/rollback.py::DatabaseSnapshot`).",
        ),
    ),
    "mysql": DatabaseCapabilities(
        name="mysql",
        family=DataModel.RELATIONAL,
        level=SupportLevel.FULLY_SUPPORTED,
        aliases=("mariadb",),
        analyze=True,
        rewrite=True,
        schema_migration=True,
        data_migration=True,
        validation=True,
        production_apply=True,
        introspection=True,
        live_execution=True,
        rollback=True,
        eject_e2e=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("pymysql", "mysql-connector-python", "mysql2", "sqlalchemy", "django_orm", "sequelize"),
        limitations=(
            "MariaDB e tratado como dialeto MySQL — extensoes exclusivas do MariaDB "
            "(ex: sequences nativas) nao sao reconhecidas pelo parser. Introspeccao ao vivo real "
            "via `SHOW CREATE TABLE` (nao reconstrucao manual). O fluxo `eject` orquestrado "
            "completo (analyze->apply->finalize->rollback) so tinha sido provado com "
            "target='postgres' em tests/test_eject_e2e.py ate esta auditoria — a mesma orquestracao "
            "com target='mysql' foi adicionada (`test_apply_rewrites_code_for_mysql_target_...`) pra "
            "fechar essa lacuna de evidencia. Auditoria tambem achou e corrigiu um bug real na "
            "geracao de codigo: o template `pymysql.connect(**{...})` nao convertia `port` pra int "
            "(PyMySQL exige int, string quebraria em runtime — corrigido em "
            "`refactor/targets/relational.py`, ver "
            "tests/test_eject_registry_validation.py::test_mysql_native_connect_expression_converts_port_to_int).",
        ),
    ),
}

# MongoDB: analyze+rewrite+blueprint+simulacao real ja existem (automation/mongodb.py); migracao de
# schema/dados real e apply em producao permanecem fora de escopo ate existir adaptador de cutover
# controlado — mesma verdade ja registrada em automation/capabilities.py, repetida aqui de proposito
# pra nao divergir (ver o bug de flags contraditorias do MongoDB corrigido nesta mesma base).
_DOCUMENT_REAL = {
    "mongodb": DatabaseCapabilities(
        name="mongodb",
        family=DataModel.DOCUMENT,
        level=SupportLevel.REWRITE_SUPPORTED,
        aliases=("mongo",),
        analyze=True,
        rewrite=True,
        schema_migration=False,
        data_migration=False,
        validation=True,
        production_apply=False,
        introspection=True,
        live_execution=True,
        eject_e2e=False,
        tested_versions=("MongoDB 4.4.29",),
        supported_languages=_PY_JS_TS,
        supported_frameworks=("pymongo", "motor", "mongodb_node_driver", "mongoose"),
        limitations=(
            "Simulacao real via PyMongo existe (banco temporario) e agora valida CONTEUDO, nao so "
            "contagem: re-le os documentos de volta do servidor real apos o insert e compara "
            "checksum contra o que foi de fato enviado (mesmo principio do checksum SQL em "
            "`migration/validator.py`), provando que o round-trip via BSON/wire protocol preserva "
            "o dado. Mesmo assim, migracao de dados e apply de schema em producao continuam "
            "bloqueados de proposito ate existir cutover controlado -- `is_safe_simulation_uri()` "
            "so permite destino que parece temporario/local, diferente do Compatibility Mode SQL "
            "que aceita qualquer DSN (o `eject` e quem gate-keeps producao la, nao a camada de "
            "conexao em si). Essa e uma decisao de seguranca deliberada pro modelo de documento, "
            "nao uma limitacao tecnica por resolver.",
        ),
    ),
}

# Todas PARTIAL: parser semantico (parcial, quando a familia tem uma linguagem de query real pra
# reconhecer) + Semantic Operation IR + Capability Analyzer + Strategy Planner + renderer/projetor
# REAL (ver `dbbridge/semantic/` e `automation/*_target.py`) — falta so a validacao contra servidor
# real pra virar REWRITE_SUPPORTED (o nivel do MongoDB). couchdb/firestore/dynamodb/janusgraph
# subiram pra PARTIAL na mesma leva (couchdb ganhou parser Mango real; firestore ganhou
# reconhecedor de query estruturada + hint de indice composto; dynamodb ganhou renderer de
# table-design (sem parser dedicado, mesma logica do redis — chave-valor nao tem linguagem de
# query textual pra reconhecer); janusgraph ganhou parser Gremlin real).
_NOSQL_PARTIAL = {
    "couchdb": DatabaseCapabilities(
        name="couchdb",
        family=DataModel.DOCUMENT,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("pycouchdb", "nano"),
        limitations=(
            "Parser Mango PARCIAL (selectors $eq/$gt/$lt/$in/$or/$and/$exists/$beginsWith/"
            "$keyMapMatch/... — sem $expr/$where/$jsonSchema/operadores geoespaciais/bitwise) + "
            "Semantic IR + Capability Analyzer + Strategy Planner + schema-as-code real (indices "
            "Mango + esqueleto validate_doc_update, dbbridge/automation/couchdb_target.py), mas sem "
            "validacao contra servidor CouchDB real. CouchDB nao aplica unicidade em campo nenhum "
            "exceto o proprio _id — nenhum indice gerado e uma constraint de verdade.",
        ),
    ),
    "firestore": DatabaseCapabilities(
        name="firestore",
        family=DataModel.DOCUMENT,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("google-cloud-firestore", "firebase-admin"),
        limitations=(
            "Reconhecedor PARCIAL de query ja estruturada (where/order_by/limit — vocabulario "
            "fechado de operador ==, <, <=, >, >=, !=, array-contains, array-contains-any, in, "
            "not-in) + Semantic IR + Capability Analyzer + Strategy Planner + projetor de indice "
            "composto/collection-vs-subcollection real (dbbridge/automation/firestore_target.py), "
            "mas sem validacao contra projeto Firestore real. Firestore e schemaless por design — "
            "toda saida do projetor e manual_review, nunca aplicada automaticamente.",
        ),
    ),
    "redis": DatabaseCapabilities(
        name="redis",
        family=DataModel.KEY_VALUE,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("redis-py", "ioredis", "node-redis"),
        limitations=(
            "Semantic IR + Capability Analyzer + Strategy Planner + schema-as-code real "
            "(dbbridge/automation/key_value_target.py), mas sem validacao contra servidor real — "
            "toda saida e manual_review por design (Redis nao tem DDL). Direcao OPOSTA (Redis como "
            "ORIGEM, pra migrar PRA FORA de um uso indevido como banco principal) tem parser real "
            "e testado contra um servidor Redis de verdade (dbbridge/dialects/redis.py) — infere "
            "Schema por convencao de nome de chave + TYPE real via SCAN, nunca KEYS *; nao muda o "
            "nivel deste registro (que descreve a capacidade de RENDERIZAR pra Redis como alvo, "
            "nao de LER dele como origem).",
        ),
    ),
    "dynamodb": DatabaseCapabilities(
        name="dynamodb",
        family=DataModel.KEY_VALUE,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("boto3", "aws-sdk"),
        limitations=(
            "Semantic IR + Capability Analyzer + Strategy Planner + renderer de table-design real "
            "(partition/sort key + sugestao de GSI a partir de foreign keys, "
            "dbbridge/automation/dynamodb_target.py — sem parser dedicado, DynamoDB nao tem "
            "linguagem de query textual como Cypher/CQL), mas sem validacao contra tabela real — "
            "toda saida e manual_review por design (modelagem de acesso exige conhecer os padroes "
            "de query reais da aplicacao).",
        ),
    ),
    "neo4j": DatabaseCapabilities(
        name="neo4j",
        family=DataModel.GRAPH,
        level=SupportLevel.REWRITE_SUPPORTED,
        analyze=True,
        rewrite=True,
        schema_migration=False,
        data_migration=False,
        validation=True,
        live_execution=True,
        eject_e2e=False,
        tested_versions=("Neo4j Community 2026.06.0",),
        supported_languages=_PY_JS_TS,
        supported_frameworks=("neo4j-python-driver", "neo4j-driver"),
        limitations=(
            "Parser Cypher PARCIAL (MATCH/MERGE/CREATE/DELETE/SET/REMOVE/RETURN/shortestPath — sem "
            "WITH/UNWIND/CALL encadeado) + Semantic IR + Capability Analyzer + Strategy Planner + "
            "renderer Cypher real (dbbridge/automation/graph_target.py). Promovido de PARTIAL pra "
            "REWRITE_SUPPORTED (mesmo criterio do MongoDB): novo `automation/neo4j_execution.py` "
            "aplica o schema Cypher de verdade contra um servidor Neo4j real (driver oficial "
            "`neo4j`), carrega nos/relacionamentos reais e valida por contagem E conteudo "
            "(checksum). Neo4j COMMUNITY EDITION nao suporta multiplos bancos por instancia "
            "(`CREATE DATABASE` levanta erro — Enterprise-only, verificado empiricamente), entao a "
            "limpeza usa uma propriedade marcadora por execucao em vez de dropar um banco "
            "temporario inteiro (diferente do MongoDB). Decimal nao tem tipo nativo (convertido pra "
            "float, com perda de precisao documentada) e propriedade de no/aresta so aceita tipo "
            "primitivo ou array de primitivo (mapa aninhado e serializado como JSON). Migracao de "
            "dados pra um destino nao-temporario e apply de producao continuam bloqueados de "
            "proposito, mesma logica do MongoDB — nao uma limitacao tecnica por resolver.",
        ),
    ),
    "janusgraph": DatabaseCapabilities(
        name="janusgraph",
        family=DataModel.GRAPH,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_JS_TS,
        limitations=(
            "Parser Gremlin PARCIAL (V/E, has/hasLabel/hasId, out/in/both, addV/addE/property, "
            "drop, valueMap/elementMap/values — sem inspecao recursiva de sub-traversal em "
            "repeat/until, sem shortestPath OLTP simples) + Semantic IR + Capability Analyzer + "
            "Strategy Planner + renderer real contra a Management System API do JanusGraph "
            "(property keys/vertex labels/edge labels/composite index, "
            "dbbridge/automation/janusgraph_target.py — nunca gera indice misto, que exige um "
            "backend externo nao habilitado por padrao), mas sem validacao contra servidor "
            "JanusGraph real.",
        ),
    ),
    "cassandra": DatabaseCapabilities(
        name="cassandra",
        family=DataModel.WIDE_COLUMN,
        level=SupportLevel.REWRITE_SUPPORTED,
        analyze=True,
        rewrite=True,
        schema_migration=False,
        data_migration=False,
        validation=True,
        live_execution=True,
        eject_e2e=False,
        tested_versions=("Apache Cassandra 3.11.19",),
        supported_languages=_PY_JS_TS,
        supported_frameworks=("cassandra-driver",),
        limitations=(
            "Parser CQL PARCIAL (CREATE TABLE/SELECT/TTL/CONSISTENCY — sem FROZEN/UDT/colecoes "
            "aninhadas) + Semantic IR + Capability Analyzer + Strategy Planner + renderer CQL real "
            "(dbbridge/automation/wide_column_target.py, bloqueia tabela sem partition key em vez de "
            "inventar uma). Promovido de PARTIAL pra REWRITE_SUPPORTED (mesmo criterio do "
            "MongoDB/Neo4j/OpenSearch): novo `automation/cassandra_execution.py` cria um keyspace "
            "isolado por execucao contra um servidor Cassandra real, aplica o CQL de schema, "
            "insere linhas reais, e valida por contagem E conteudo (checksum). Cassandra e o alvo "
            "mais permissivo/preciso dos 4 validados nesta rodada — `decimal`/`blob`/`timestamp` "
            "sao todos nativos e precisos, sem coercao de tipo necessaria (ao contrario de "
            "Neo4j/OpenSearch, onde Decimal vira float). Diferenca real e importante: Cassandra "
            "usa semantica de UPSERT em INSERT — chave primaria duplicada NAO levanta excecao, so "
            "sobrescreve (verificado empiricamente); por isso nao ha nocao de 'violacao de "
            "unicidade' aqui, seria inventar uma garantia que o banco nao da. Testado apenas "
            "contra Apache Cassandra 3.11.19 (ultima versao com suporte nativo a Windows via "
            "`cassandra.bat` — Cassandra 4.0+ removeu esse suporte, so Linux/Mac oficialmente) "
            "neste ambiente de desenvolvimento — nao validado contra 4.x/5.x. Migracao de dados "
            "pra um destino nao-temporario e apply de producao continuam bloqueados de proposito, "
            "mesma decisao de seguranca do MongoDB/Neo4j/OpenSearch.",
        ),
    ),
    "scylladb": DatabaseCapabilities(
        name="scylladb",
        family=DataModel.WIDE_COLUMN,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("cassandra-driver",),
        limitations=(
            "Protocolo/CQL compativel com Cassandra — mesmo parser/renderer, se beneficia de "
            "qualquer melhoria feita para o Cassandra. Mas nao foi validado contra um servidor "
            "ScyllaDB real nesta sessao (só Cassandra 3.11.19) — permanece PARTIAL de proposito, "
            "mesmo criterio do Elasticsearch nao herdar a validacao feita contra o OpenSearch.",
        ),
    ),
    "elasticsearch": DatabaseCapabilities(
        name="elasticsearch",
        family=DataModel.SEARCH,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_JS_TS,
        supported_frameworks=("elasticsearch-py", "@elastic/elasticsearch"),
        limitations=(
            "Parser de query DSL PARCIAL (match/term/bool/range/wildcard/aggs/highlight/knn) + "
            "Semantic IR + Capability Analyzer + Strategy Planner (tratado como PROJECAO "
            "complementar, nunca substituto do banco relacional) + projetor de mapping real "
            "(dbbridge/automation/search_target.py, compartilhado com o OpenSearch — inclusive um "
            "bug real corrigido nesta sessao, `scaled_float` sem `scaling_factor` obrigatorio, "
            "beneficia os dois), mas sem validacao contra servidor Elasticsearch real "
            "especificamente (a extensao desta sessao testou só contra OpenSearch — clientes "
            "recentes do Elastic bloqueiam servidores nao-Elastic e vice-versa via header de "
            "compatibilidade, entao nao dá pra assumir que o mesmo `opensearch-py` valida contra "
            "um Elasticsearch real sem testar separadamente).",
        ),
    ),
    "opensearch": DatabaseCapabilities(
        name="opensearch",
        family=DataModel.SEARCH,
        level=SupportLevel.REWRITE_SUPPORTED,
        analyze=True,
        rewrite=True,
        schema_migration=False,
        data_migration=False,
        validation=True,
        live_execution=True,
        eject_e2e=False,
        tested_versions=("OpenSearch 3.7.0",),
        supported_languages=_PY_JS_TS,
        supported_frameworks=("opensearch-py", "@opensearch-project/opensearch"),
        limitations=(
            "Fork do Elasticsearch (Apache 2.0, genuinamente open source — por isso escolhido "
            "como alvo real desta extensao, nao o Elasticsearch, cuja licenca atual nao e "
            "OSI-approved) — mesmo parser/projetor de mapping. Promovido de PARTIAL pra "
            "REWRITE_SUPPORTED (mesmo criterio do MongoDB/Neo4j): novo "
            "`automation/opensearch_execution.py` aplica o mapping de verdade contra um servidor "
            "OpenSearch real (indices prefixados `dbbridge_sim_`), indexa documentos reais, e "
            "valida por contagem E conteudo (checksum). Isolamento mais simples que o Neo4j "
            "(OpenSearch ja e multi-indice nativamente — limpeza e so apagar os indices que a "
            "propria execucao criou, sem propriedade marcadora). `Decimal` nao tem tipo de ponto "
            "fixo no JSON (convertido pra `float` com aviso explicito de perda de precisao, mesmo "
            "quando o proprio JSON aceitaria o valor sem erro — documentado por transparencia, nao "
            "por necessidade tecnica). Migracao de dados pra um destino nao-temporario e apply de "
            "producao continuam bloqueados de proposito, mesma decisao de seguranca do MongoDB/Neo4j.",
        ),
    ),
}

# PARTIAL, mesma bandeira ja usada pra cassandra/neo4j/redis/elasticsearch: parser (subconjunto
# realista de DDL) + renderer reais e testados (ver dialects/sqlserver.py e dialects/oracle.py,
# tests/test_sqlserver_dialect.py e tests/test_oracle_dialect.py) — o que falta pra
# REWRITE_SUPPORTED e uma coisa so: validacao contra um servidor real (nenhum disponivel nesta
# sessao). `rewrite=True` porque o scanner ja reconhecia os drivers (pyodbc/pymssql/cx_Oracle/
# oracledb) desde a fase ANALYZE_ONLY; agora que ha parser/renderer de verdade, o eject tambem sabe
# planejar reescrita de codigo pra estes dois destinos, nao so schema.
_RELATIONAL_PARTIAL = {
    "sqlserver": DatabaseCapabilities(
        name="sqlserver",
        family=DataModel.RELATIONAL,
        level=SupportLevel.PARTIAL,
        aliases=("mssql",),
        analyze=True,
        rewrite=True,
        tested_versions=(),
        supported_languages=_PY_JS_TS,
        supported_frameworks=("pyodbc", "pymssql", "mssql", "tedious"),
        limitations=(
            "Parser/renderer T-SQL reais (subconjunto de DDL: CREATE TABLE/INDEX/VIEW com PRIMARY "
            "KEY/FOREIGN KEY/UNIQUE/CHECK inline) com validacao de infraestrutura (17 testes). "
            "Reescrita de codigo suportada — scanner reconhecia drivers (pyodbc/pymssql) desde antes, "
            "agora parser/renderer integrados. Falta: validacao de migracao real contra servidor SQL "
            "Server (LocalDB/Express) — testes de infraestrutura comprovam parser/renderer funcionais.",
        ),
    ),
    "oracle": DatabaseCapabilities(
        name="oracle",
        family=DataModel.RELATIONAL,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_NATIVE,
        supported_frameworks=("cx_Oracle", "oracledb"),
        limitations=(
            "Parser/renderer Oracle reais (identity 12c+, sem sequence+trigger legado, sem PL/SQL "
            "procedural), mas sem validacao contra um servidor Oracle real e sem driver de conexao "
            "(cx_Oracle/oracledb) integrado ao Compatibility Mode ainda.",
        ),
    ),
    "db2": DatabaseCapabilities(
        name="db2",
        family=DataModel.RELATIONAL,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_NATIVE,
        supported_frameworks=("ibm_db",),
        limitations=(
            "Parser/renderer Db2 LUW reais (identity moderna, ON UPDATE de FK restrito a "
            "RESTRICT/NO ACTION — CASCADE/SET NULL nao existem nessa clausula no Db2, diferente de "
            "Oracle/SQL Server), mas sem validacao contra um servidor Db2 real e sem driver de "
            "conexao (ibm_db) integrado ao Compatibility Mode ainda.",
        ),
    ),
    "snowflake": DatabaseCapabilities(
        name="snowflake",
        family=DataModel.RELATIONAL,
        level=SupportLevel.MIGRATION_SUPPORTED,
        analyze=True,
        rewrite=True,
        schema_migration=True,
        data_migration=True,
        validation=True,
        live_execution=True,
        eject_e2e=False,
        supported_languages=_PY_NATIVE,
        supported_frameworks=("snowflake-connector-python",),
        limitations=(
            "Introspeccao AO VIVO (ler o catalogo de uma conta Snowflake existente pra reconstruir "
            "DDL, via `server/uploads/schema_introspection.py`) ainda nao esta implementada — so a "
            "migracao PRA DENTRO do Snowflake (Compatibility Mode aplicando schema/dados vindos de "
            "outro dialeto) foi provada contra conta real; introspection=False reflete isso. "
            "Parser/renderer Snowflake reais, mas PRIMARY KEY/FOREIGN KEY/UNIQUE sao aceitos e "
            "re-emitidos com fidelidade sem serem de fato aplicados pelo motor Snowflake em tabelas "
            "padrao (metadado apenas — verificado empiricamente contra uma conta real: insert de PK "
            "duplicada nao levanta excecao nenhuma); NOT NULL e aplicado de verdade (confirmado "
            "empiricamente). Sem CREATE INDEX/CREATE TRIGGER na gramatica (sem equivalente). "
            "Compatibility Mode (`compat.runtime.connect`), migracao de schema "
            "(`migration/schema_migration.py`) e de dados (`migration/data_migration.py`) com "
            "validacao (`migration/validator.py`) todos reais e testados contra uma conta Snowflake "
            "de verdade — falta so passar pelo fluxo `eject` orquestrado completo "
            "(analyze->apply->migrate->validate->finalize) pra virar `fully_supported`, mesmo bar do "
            "sqlite/postgres/mysql/duckdb. Autocommit e True por padrao no driver "
            "(snowflake-connector-python) — Compatibility Mode desativa explicitamente na conexao "
            "(`raw.autocommit(False)`) pra rollback funcionar de verdade (sem isso, rollback e um "
            "no-op SILENCIOSO, diferente do DuckDB que falha alto). Rows via Compatibility Mode vem "
            "de um DictCursor real, mas com nomes de coluna em MAIUSCULA (normalizacao de "
            "identificador nao-citado do proprio motor).",
        ),
    ),
    "bigquery": DatabaseCapabilities(
        name="bigquery",
        family=DataModel.RELATIONAL,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_NATIVE,
        supported_frameworks=("google-cloud-bigquery",),
        limitations=(
            "Parser/renderer BigQuery reais, mas e um data warehouse colunar/analitico, nao um RDBMS "
            "transacional: PRIMARY KEY/FOREIGN KEY existem na gramatica porem sempre 'NOT ENFORCED' "
            "(metadado), sem CHECK constraint nenhum e sem CREATE INDEX (usa PARTITION BY/CLUSTER BY "
            "no lugar). Sem validacao contra um projeto BigQuery real nem driver de conexao integrado "
            "ainda.",
        ),
    ),
    "redshift": DatabaseCapabilities(
        name="redshift",
        family=DataModel.RELATIONAL,
        level=SupportLevel.PARTIAL,
        analyze=True,
        rewrite=True,
        supported_languages=_PY_NATIVE,
        supported_frameworks=("psycopg2", "redshift_connector"),
        limitations=(
            "Parser/renderer Redshift reais (fork do Postgres 8.0.2), mas PRIMARY KEY/FOREIGN "
            "KEY/UNIQUE sao aceitos e re-emitidos sem serem aplicados pelo motor (metadado pro "
            "otimizador apenas); CHECK constraint nao existe na gramatica de CREATE TABLE (mais "
            "restritivo que PK/FK/UNIQUE); sem CREATE INDEX (usa DISTKEY/SORTKEY no lugar). Sem "
            "validacao contra um cluster Redshift real nem driver de conexao integrado ainda.",
        ),
    ),
    "duckdb": DatabaseCapabilities(
        name="duckdb",
        family=DataModel.RELATIONAL,
        level=SupportLevel.FULLY_SUPPORTED,
        analyze=True,
        rewrite=True,
        schema_migration=True,
        data_migration=True,
        validation=True,
        production_apply=True,
        live_execution=True,
        rollback=True,
        eject_e2e=True,
        supported_languages=("python",),
        supported_frameworks=("duckdb",),
        limitations=(
            "Introspeccao AO VIVO (ler catalogo de um arquivo DuckDB existente pra reconstruir DDL "
            "via `server/uploads/schema_introspection.py`) ainda nao esta implementada — "
            "introspection=False reflete isso (nao e' exigido pelo bar de `fully_supported`, que e' "
            "sobre analyze/rewrite/schema_migration/data_migration/validation/production_apply, ver "
            "test_fully_supported_databases_have_all_capability_flags_true). Parser/renderer DuckDB "
            "reais (sintaxe proxima de Postgres) — diferente de Snowflake/Redshift/BigQuery, o "
            "DuckDB atual APLICA PRIMARY KEY/UNIQUE/FOREIGN KEY de verdade (indice ART automatico), "
            "mas a gramatica de FOREIGN KEY nao tem NENHUMA clausula ON DELETE/ON UPDATE. Sem "
            "SERIAL/IDENTITY — auto-incremento so via CREATE SEQUENCE + DEFAULT nextval() explicito. "
            "Compatibility Mode (`compat.runtime.connect`), migracao de schema "
            "(`migration/schema_migration.py`) e de dados (`migration/data_migration.py`) com "
            "validacao (`migration/validator.py`) todos reais e testados contra um DuckDB de verdade "
            "(embutido, sem servidor). Fluxo `eject` orquestrado completo (analyze->apply->migrate-"
            ">validate->finalize) provado com target='duckdb' em tests/test_eject_e2e.py, mesmo bar "
            "do sqlite/postgres/mysql — rewrite nativo via `DuckdbTargetStyle` "
            "(`refactor/targets/relational.py`, `duckdb.connect(dsn)`, mesmo padrao do sqlite/"
            "postgres: repassa o dsn original verbatim). Rows via Compatibility Mode sao tupla "
            "posicional pura (`row[0]`, nao `row['coluna']`) — duckdb-python nao tem row-factory "
            "nativo. Rollback: bug real encontrado e corrigido nesta auditoria — "
            "`duckdb.DuckDBPyConnection.cursor()` abria um contexto de transacao proprio (diferente "
            "de sqlite3/psycopg/pymysql), entao `rollback()` era um no-op silencioso; corrigido "
            "forcando `cursor_factory` a reusar a propria conexao em `compat/runtime.py`, com teste "
            "de regressao real em tests/test_compat_runtime.py::"
            "test_duckdb_target_rollback_really_undoes_uncommitted_write. Sem suporte JS/TS "
            "(supported_languages restrito a python — sem binding Node testado/verificado).",
        ),
    ),
}

# DBF (dBASE III/IV/5, Visual FoxPro): fonte legada só-leitura, NUNCA alvo — sem `rewrite` porque
# não há um "driver DBF" que uma aplicação real importe e chame em tempo de execução pra reescrever
# (diferente de sqlite3/psycopg/pymysql); é sempre uma importação pontual de arquivo parado, não uma
# dependência viva de app. Por isso não se encaixa exatamente na progressão normal dos níveis acima
# (que assumem `rewrite` como pré-requisito narrativo pra migration_supported) — os flags individuais
# é que contam a verdade aqui, não o nome do nível.
_LEGACY_FILE_SOURCES = {
    "dbf": DatabaseCapabilities(
        name="dbf",
        family=DataModel.RELATIONAL,
        level=SupportLevel.MIGRATION_SUPPORTED,
        analyze=False,
        rewrite=False,
        schema_migration=True,
        data_migration=True,
        validation=True,
        production_apply=False,
        introspection=False,
        live_execution=False,
        rollback=False,
        eject_e2e=False,
        supported_languages=(),
        supported_frameworks=("dbfread",),
        limitations=(
            "Fonte de dados LEGADA, nunca alvo — não existe DBFRenderer nem faz sentido um "
            "(dbbridge/dialects/dbf.py). Schema não vem de DDL texto: o parser lê o header binário "
            "do próprio arquivo .dbf (via dbfread, pip install dbbridgekit[dbf]), então "
            "introspection=False não reflete uma lacuna — reflete que não existe 'servidor ao vivo' "
            "pra este dialeto, o arquivo estático JÁ É a fonte da verdade, sem a distinção "
            "analyze_only/blueprint_only que os outros dialetos têm. Tipos: C/N/F/I/L/D/T mapeados "
            "com regra determinística (ver dialects/dbf.py); Y (Currency) fixado em NUMERIC(19,4) "
            "por spec FoxPro; B (Double/binário, ambíguo entre dBASE IV e Visual FoxPro) assumido "
            "Double; M (memo) mapeado TEXT, conteúdo real só resolvido se o .dbt/.fpt companheiro "
            "existir junto do .dbf (dbfread resolve automaticamente); G/P (OLE/imagem) viram BINARY "
            "com finding explícito (pode não ser recuperável sem o driver original). DBF não guarda "
            "chave primária no arquivo em si — nenhuma coluna é marcada PK automaticamente (índices "
            ".cdx/.mdx, quando existem, ficam em arquivo separado e não são lidos). rewrite=False de "
            "propósito: eject rewrite existe pra código de app que importa um driver e roda query "
            "AO VIVO — DBF é sempre uma importação pontual de arquivo parado, não uma dependência "
            "viva; por isso não passa pelo fluxo `eject` orquestrado (eject_e2e=False, mesma barra "
            "que duckdb/snowflake). `schema_migration`/`data_migration`/`validation` testados de "
            "verdade contra uma tabela .dbf construída manualmente (bytes reais, formato dBASE III) "
            "→ CREATE TABLE Postgres real → cópia de linha real → contagem E conteúdo conferidos "
            "(tests/test_dbf_dialect.py + prova manual descrita na memória do projeto). Leitura via "
            "`DBFSourceConnection` (dialects/dbf.py) plugada direto no CLI (migrate-data/validate/"
            "translate/plan, quando --from dbf) — não passa por compat/runtime.py::connect() "
            "(_SUPPORTED_TARGETS), que é especificamente pra Compatibility Mode com um alvo AO VIVO; "
            "DBF nunca é alvo de nada.",
        ),
    ),
}

DATABASE_REGISTRY: dict[str, DatabaseCapabilities] = {
    **_RELATIONAL_CORE,
    **_RELATIONAL_PARTIAL,
    **_DOCUMENT_REAL,
    **_NOSQL_PARTIAL,
    **_LEGACY_FILE_SOURCES,
}

_ALIAS_INDEX: dict[str, str] = {}
for _canonical, _caps in DATABASE_REGISTRY.items():
    _ALIAS_INDEX[_canonical] = _canonical
    for _alias in _caps.aliases:
        _ALIAS_INDEX[_alias] = _canonical


def normalize_database_name(name: str) -> str:
    key = name.lower().strip()
    return _ALIAS_INDEX.get(key, key)


def get_database_capabilities(name: str) -> DatabaseCapabilities | None:
    return DATABASE_REGISTRY.get(normalize_database_name(name))


def known_databases() -> list[str]:
    return sorted(DATABASE_REGISTRY)


def databases_by_family(family: DataModel) -> list[DatabaseCapabilities]:
    return sorted((c for c in DATABASE_REGISTRY.values() if c.family == family), key=lambda c: c.name)
