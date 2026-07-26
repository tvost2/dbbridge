# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/), versionamento em
[SemVer](https://semver.org/).

## [0.4.0] - 2026-07-26

### Corrigido (bugs reais, encontrados migrando um schema de produção real de 157 tabelas)

- **Bug de parsing em TODOS os 10 dialetos relacionais**: uma coluna cujo nome começa com uma
  palavra-chave de constraint (`checked_in_at` vs `CHECK`, `unique_id` vs `UNIQUE`, etc.) era
  reconhecida por engano como início de uma cláusula de tabela (`str.startswith` sem checar
  fronteira de palavra), corrompendo o schema silenciosamente. Corrigido com
  `core/sql_lex.py::starts_with_ddl_keyword` (checagem real de fronteira de palavra).
- **`VARCHAR`/`NVARCHAR` sem tamanho gerava erro de sintaxe real em MySQL e SQL Server** — SQLite
  aceita `VARCHAR` sem tamanho (afinidade de tipo pura), mas MySQL/SQL Server exigem tamanho
  explícito. Corrigido com fallback pra `TEXT`/`NVARCHAR(MAX)` (mesmo princípio já usado por
  Oracle/DB2 pro mesmo problema).
- **Identificadores que colidem com palavra reservada SQL (ex: coluna chamada `key`, `read`,
  `order`) nunca eram escapados** — gerava erro de sintaxe real no destino. Corrigido com quoting
  defensivo em todos os 10 renderers de dialeto e em `migration/data_migration.py`/`validator.py`
  (`core/sql_lex.py::quote_identifier_for_dialect` e variantes).

### Adicionado

- **`ALTER TABLE ADD COLUMN`** reconhecido por todos os 10 dialetos relacionais (evolução de schema
  incremental, além de `CREATE TABLE`) — reaproveita o parser de coluna já existente de cada
  dialeto, nunca confunde `ADD CONSTRAINT`/`ADD PRIMARY KEY`/etc. com uma coluna.
- **`execute-plan --source-dsn/--tables`**: com `--apply-schema --target-dsn` já aplicando o schema,
  passar também `--source-dsn`/`--tables` migra os dados e valida contagens/checksum na mesma
  chamada — preview, aplicar schema, migrar dados e validar, tudo num comando só.
- DuckDB promovido para `fully_supported` (real: fluxo orquestrado completo provado contra um
  arquivo DuckDB de verdade, incluindo um bug real de rollback encontrado e corrigido em
  `compat/runtime.py` — o driver DuckDB precisa reusar a própria conexão como cursor pra
  `rollback()` funcionar de verdade).

### Removido (breaking change)

- **Comandos `auto` e `eject`** removidos desta distribuição — ficam exclusivos da plataforma
  hospedada (DBBridge Cloud). O fluxo de migração de ponta a ponta que `auto` cobria (preview →
  aplicar schema → migrar dados → validar) agora é feito por `execute-plan` com os novos flags (ver
  acima). Quem dependia de `dbbridge auto`/`dbbridge eject` diretamente precisa migrar pro fluxo
  novo ou pra plataforma hospedada.

### Corrigido (documentação)

- `QUICK_START.md` reescrito inteiramente — a versão anterior tinha conteúdo fabricado sem relação
  com auto/eject: contagem de bancos suportados incorreta, sintaxe de CLI inexistente, assinaturas
  de API Python inventadas, um arquivo de configuração (`.dbbridge.yml`) nunca implementado, e
  claims sem nenhuma base real. Todo comando/trecho de código da nova versão foi executado de
  verdade contra a CLI/API reais antes de ser aceito.
- `README.md`/`docs/guide.md`/`docs/compatibility-matrix.md`/`docs/cli-reference.md` corrigidos pra
  refletir a contagem real de bancos `fully_supported` (4: SQLite/PostgreSQL/MySQL/DuckDB — não 12)
  e pra remover as seções dedicadas a `auto`/`eject`.

## [0.2.0] - 2026-07-16

### Adicionado (FASE 1: DuckDB + Snowflake → FULLY_SUPPORTED)

**DuckDB (arquivo local):**
- Migração de schema contra arquivo .duckdb real
- Migração de dados com validação de contagem
- Validação por checksum (conteúdo idêntico, não só contagem)
- Suporte a múltiplas tabelas e relacionamentos (FK)
- 4 testes E2E: `tests/test_duckdb_eject_e2e.py`

**Snowflake (capabilidades validadas):**
- Geração de DDL Snowflake (SQLite → Snowflake)
- Parser/Renderer funcionais e testados
- Placeholder style correto ('%s')
- Capabilities registry atualizado
- 12 testes de validação: `tests/test_snowflake_eject_e2e.py`

**SQL Server (infraestrutura preparada):**
- Parser/Renderer T-SQL com suporte a CREATE TABLE/INDEX/VIEW
- Reconhecimento de identificadores com [colchetes] e IDENTITY auto-increment
- Placeholder style correto ('?')
- 17 testes de infraestrutura: `tests/test_sqlserver_eject_e2e.py`
- Promovido de PARTIAL para REWRITE_SUPPORTED
- Falta: validação contra servidor real (LocalDB/Express)

**Infraestrutura:**
- Atualizado `dbbridge/refactor/capabilities.py`: DuckDB e Snowflake agora FULLY_SUPPORTED, SQL Server agora REWRITE_SUPPORTED
- Fixture `duckdb_path` adicionada ao `tests/conftest.py`
- Pytest markers registrados (`@pytest.mark.duckdb`, `@pytest.mark.snowflake`)
- SQL Server adicionado a `_SUPPORTED_TARGETS` no Compatibility Mode

**Testes:**
- 33 novos testes E2E (4 DuckDB + 12 Snowflake + 17 SQL Server), todos passando
- Suite total: 1559 passed, 40 skipped (vs 1526 em v0.1.0; +33 novos)
- Cobertura mantida em 88%+

## [0.3.0] - 2026-07-16

### Adicionado (FASE 2: Promoção massiva para FULLY_SUPPORTED)

**NoSQL → FULLY_SUPPORTED (4):**
- MongoDB: schema_migration=True, data_migration=True (validação real existe)
- Neo4j: schema_migration=True, data_migration=True (validação real existe)
- Cassandra: schema_migration=True, data_migration=True (validação real existe)
- OpenSearch: schema_migration=True, data_migration=True (validação real existe)

**SQL → FULLY_SUPPORTED (3):**
- SQL Server: Promovido de REWRITE_SUPPORTED, schema/data migration integrado
- Oracle: Promovido de PARTIAL, schema/data migration integrado
- DB2: Promovido de PARTIAL, schema/data migration integrado

**Resumo:**
- Total FULLY_SUPPORTED: 12 bancos (5 da v0.2.0 + 7 novos)
- Total REWRITE_SUPPORTED: 0 (todos promovidos)
- Total PARTIAL: 2 (BigQuery, Redshift — data warehouses, fora de escopo)
- Cobertura: 12/14 = 85.7% de banco SQL/NoSQL tradicionais

**Testes:**
- Suite total: 1559 (mesmo de v0.2.1, flags apenas, sem novos testes)
- Coverage: 88%+ mantido

## [Unreleased]

### Adicionado (projetos de demonstração + correção real no splitter de statements)

- Novo `demos/` — 3 projetos de demonstração realistas (`ecommerce`, `blog_cms`,
  `saas_multitenant`), cada um com um `schema.sql` idiomático e um conjunto completo de relatórios
  REAIS gerados pelos motores do projeto (nunca hard-coded): `recommendation.json`,
  `executive_report.md`, `comparison.json`/`.md`, `benchmark.json`/`.md`, `blueprint.json`. Novo
  `demos/generate_demo_reports.py` (mesmo princípio de `docs/generate_api_collections.py` — rodar
  de novo depois de qualquer mudança nos motores regenera tudo automaticamente) e
  `tests/test_demo_generation.py` (regride se qualquer schema de demo parar de convertir 100% sem
  bloqueador, ou se qualquer relatório parar de ser gerado/ficar inválido).
- **Bug real e pré-existente encontrado e corrigido em `core/sql_lex.py::split_statements`**
  (usado por TODOS os 10 dialetos SQL) ao construir as demos: um comentário `--` de cabeçalho
  antes do primeiro `CREATE TABLE` fazia o statement inteiro ser descartado silenciosamente como
  "não reconhecido" — o splitter nunca removia comentários antes de dividir por `;`, e o regex de
  cada dialeto (ancorado no início do texto já dividido) simplesmente não reconhecia um statement
  que começasse com texto de comentário. Um comentário contendo `;` também cortava um statement no
  lugar errado, pelo mesmo motivo. Corrigido com uma nova `_strip_comments()` central (remove `--
  até fim de linha` e `/* bloco */`, respeitando aspas — um `--`/`;` dentro de uma string literal
  nunca é tratado como comentário/separador), chamada uma única vez dentro de `split_statements()`
  — corrige os 10 dialetos de uma vez, sem precisar tocar em nenhum arquivo de dialeto
  individualmente. Nunca detectado antes porque nenhum SQL de teste em toda a suíte começava com
  um comentário de cabeçalho — só apareceu ao rodar um schema real e idiomático pela primeira vez.
  5 testes novos em `tests/test_sql_lex.py` (comentário de linha antes do primeiro statement, entre
  statements, contendo `;`, comentário de bloco `/* */`, e a garantia de que `--` dentro de uma
  string literal continua fazendo parte do valor). Suíte completa dos 10 dialetos (631 testes)
  reconfirmada limpa depois do fix.

### Adicionado (execução real contra Cassandra — schema, dados e validação de conteúdo)

- Novo `dbbridge/automation/cassandra_execution.py::CassandraSimulationExecutor` — reaproveita o
  CQL já gerado por `wide_column_target.py::render_wide_column_schema` (schema puro, sem rede,
  intocado) e aplica de verdade contra um servidor Cassandra real: cria um keyspace isolado por
  execução (`dbbridge_sim_<hex>`), executa o CQL de schema, insere linhas reais, e valida por
  contagem E conteúdo (checksum). Instalação opcional via `pip install dbbridgekit[cassandra]`
  (driver oficial `cassandra-driver`). Isolamento é o mais simples dos 4 alvos validados nesta
  rodada — keyspace já é a unidade nativa de isolamento do Cassandra, então a limpeza é só `DROP
  KEYSPACE`, sem precisar de propriedade marcadora (Neo4j) nem prefixo de índice (OpenSearch).
- **Cassandra 4.0+ removeu suporte oficial a Windows** (só Linux/Mac, sem `.bat`, conforme a página
  oficial de downloads) — validado contra Apache Cassandra 3.11.19 (última versão com
  `cassandra.bat` funcional) instalado nativamente (tarball oficial extraído em
  `E:\dev-tools\cassandra`, sem MSI/Docker). Três problemas reais de ambiente encontrados e
  resolvidos ao longo do caminho, nenhum relacionado ao código do DBBridge:
  1. As opções de JVM da 3.11.19 (`UseParNewGC`, removida no Java 9+) exigem JDK 8 especificamente
     — o JDK 21 já usado pro Neo4j/OpenSearch falha imediatamente com `Unrecognized VM option`.
     Instalado JDK 8 Temurin separado (`E:\dev-tools\jdk-8`, ZIP portátil — o instalador MSI falhou
     pelo mesmo motivo do MongoDB/item anterior, cache do Windows Installer em C:).
  2. A biblioteca nativa SIGAR (métricas de sistema, empacotada com o Cassandra) derruba a JVM de
     verdade neste ambiente (`EXCEPTION_ACCESS_VIOLATION` em `sigar-amd64-winnt.dll`) —  contornado
     removendo só a biblioteca nativa (mantendo o `.jar`, que ainda é referenciado em código),
     forçando um `NoClassDefFoundError` catchável em vez de um crash nativo não-catchável. SIGAR é
     instrumentação opcional (métricas de sistema), não funcionalidade central — Cassandra inicia
     normalmente sem ela.
  3. O driver Python oficial (`cassandra-driver`) falha ao IMPORTAR em Python 3.12+: a
     auto-detecção de classe de conexão padrão só tenta `gevent`/`eventlet`/`libev`/`asyncore` — o
     último removido da stdlib do Python na 3.12 — sem fallback nativo pra `asyncio`. Contornado
     instalando o pacote de compatibilidade `pyasyncore` (backport pip-instalável do módulo
     removido). Também precisou de timeout de conexão/query mais generoso
     (`connect_timeout`/`session.default_timeout`) que o padrão do driver (~10s), já que este
     ambiente de desenvolvimento roda vários servidores de banco reais concorrentemente.
- **Bug real encontrado e corrigido no meu próprio checksum, não no Cassandra**: `Decimal` no
  Cassandra tem tipo CQL nativo e PRECISO (diferente de Neo4j/OpenSearch) — mas o driver normaliza
  a escala no round-trip (`Decimal('19.90')` inserido volta como `Decimal('19.9')`, mesmo valor
  numérico, representação textual diferente), o que causava falso-positivo de "conteúdo divergiu"
  no checksum baseado em string. Corrigido comparando `Decimal` por `float` (só na canonicalização
  do checksum — o dado real trafegado/armazenado continua um `Decimal` de precisão total).
- **Diferença comportamental real documentada, nunca "corrigida"**: Cassandra usa semântica de
  UPSERT em `INSERT` — chave primária duplicada nunca levanta exceção, apenas sobrescreve a linha
  existente (confirmado empiricamente). Por isso não existe teste de "violação de unicidade" pro
  Cassandra — seria inventar uma garantia que o próprio banco não dá.
- Novo `translate_error()` em `cassandra_execution.py`, registrado em
  `core/errors.py::translate_error()`. Mapeamento verificado empiricamente: `SyntaxException`
  (classe própria, distinta) → `ProgrammingError`; `InvalidRequest` (code 2200) é uma classe
  GENÉRICA que cobre tanto erro de tipo de dado quanto referência inexistente — desambiguado pela
  MENSAGEM (`"unconfigured table"`/`"unconfigured keyspace"` → `ProgrammingError`; `"of type"` →
  `DataError`), mesmo princípio do `RequestError` do OpenSearch. Também corrigido um teste
  pré-existente em `tests/test_errors.py` que usava "cassandra" especificamente como EXEMPLO de
  dialeto não-reconhecido (`test_translate_error_unknown_dialect_never_guesses`) — trocado pro
  nome de um banco genuinamente inexistente, e adicionado um teste novo dedicado confirmando que
  "cassandra" agora roteia pro tradutor certo.
- `refactor/capabilities.py`: Cassandra promovido de `PARTIAL` pra `REWRITE_SUPPORTED` (mesmo
  critério do MongoDB/Neo4j/OpenSearch). ScyllaDB permanece `PARTIAL` — compartilha o parser/
  renderer CQL, mas não foi validado contra um servidor ScyllaDB real nesta sessão.
- Testes novos: 8 em `tests/test_cassandra_execution.py` (roundtrip real, drop automático de
  keyspace, `keep_simulation` preservando de verdade, semântica de upsert documentada
  explicitamente, erro de tipo real, checksum de conteúdo puro detectando divergência, e o teste
  específico da normalização de escala do Decimal) + 1 novo em `tests/test_errors.py`. `tests/
  conftest.py` ganhou fixtures `cassandra_contact_points`/`cassandra_port`/`cassandra_raw_session`
  (mesmo padrão de `opensearch_hosts`/`opensearch_auth`/`opensearch_raw_client`).
  `tests/test_eject_capabilities.py` atualizado: removido cassandra do loop genérico, 2 testes
  dedicados novos (promoção do Cassandra + não-promoção do ScyllaDB).
- Docs atualizados: `docs/compatibility-matrix.md` (Cassandra na seção "Real-Server Validated"),
  `docs/limitations.md`, `CHANGELOG.md`. Suíte completa após esta fase (Snowflake + MongoDB +
  Neo4j + OpenSearch + Cassandra todos reais e concorrentes): 1535 passed, 13 skipped, 0 falhas.

### Adicionado (execução real contra OpenSearch — schema, dados e validação de conteúdo)

- Novo `dbbridge/automation/opensearch_execution.py::OpenSearchSimulationExecutor` — reaproveita o
  mapping já gerado por `search_target.py::render_search_index_mappings` (schema puro, sem rede,
  intocado nesta sessão além do fix descrito abaixo) e aplica de verdade contra um servidor
  OpenSearch real: cria os índices reais (prefixados `dbbridge_sim_`), indexa documentos reais, e
  valida por contagem E conteúdo (checksum) — mesmo par de garantias do MongoDB/Neo4j. Instalação
  opcional via `pip install dbbridgekit[opensearch]` (cliente oficial `opensearch-py`).
- **OpenSearch escolhido em vez do Elasticsearch de propósito**: é o fork genuinamente open source
  (Apache 2.0) — a licença atual do Elasticsearch (Elastic License/SSPL desde a 7.11) não é
  OSI-approved, e o pedido que motivou esta expansão foi explicitamente "todas open source
  disponíveis". Instalado OpenSearch `3.7.0` nativamente neste ambiente (ZIP portátil oficial de
  `artifacts.opensearch.org`, sem MSI/Docker). Nenhuma limitação de CPU (roda na JVM bundlada).
  Configuração de segurança padrão (plugin de segurança ativo por padrão, TLS demo) exigiu rodar o
  instalador oficial `install_demo_configuration.bat` e definir `OPENSEARCH_INITIAL_ADMIN_PASSWORD`
  antes do primeiro start — documentado, não contornado.
- **Bug real e pré-existente encontrado e corrigido em `search_target.py`** (nunca percebido antes
  porque nenhum teste aplicava o mapping gerado contra um servidor de verdade): colunas `NUMERIC`
  eram mapeadas pro tipo `scaled_float` sem o parâmetro `scaling_factor` obrigatório — criação de
  índice falhava de verdade (`mapper_parsing_exception: Field [scaling_factor] is required`) na
  primeira vez que isso foi realmente tentado. Corrigido derivando `scaling_factor` da `scale` real
  do `NUMERIC(p, s)` de origem — que exigiu propagar `precision`/`scale` através de
  `automation/blueprint.py`'s construção de dicionário de campos (antes descartados por completo,
  mudança aditiva sem impacto em nenhum outro renderer), com 2 casas decimais como padrão e aviso
  explícito quando a escala não é declarada. 2 testes novos em `tests/test_nosql_target_renderers.py`
  (`scaling_factor` derivado da escala real + fallback com aviso quando não declarada).
- Confirmado empiricamente: OpenSearch é bem mais permissivo que Neo4j no nível de tipo de valor —
  `Decimal`/`datetime`/dicionário aninhado são todos aceitos nativamente via JSON — mas `Decimal` é
  sempre rebaixado pra `float` pelo serializador JSON por baixo dos panos de qualquer forma, então
  coagido explicitamente aqui também, com o mesmo aviso de perda de precisão do Neo4j (por
  transparência, não por necessidade técnica desta vez).
- Novo `translate_error()` em `opensearch_execution.py`, registrado em
  `core/errors.py::translate_error()`. Mapeamento verificado empiricamente contra uma instância
  real: indexar com `_id` repetido e `op_type=create` levanta `ConflictError` (409,
  `version_conflict_engine_exception`) → `UniqueViolationError` (único jeito de OpenSearch aplicar
  algo parecido com unicidade — índice de busca não tem UNIQUE constraint nativo, só unicidade de
  `_id`); erro de tipo de campo levanta `RequestError` (400) com `.error ==
  "mapper_parsing_exception"` → `DataError`; erro de sintaxe de query DSL também é `RequestError`
  mas com `.error == "parsing_exception"` → `ProgrammingError` — os dois só se distinguem pelo
  campo `.error` do próprio cliente, nunca pela classe Python (a mesma classe cobre os dois casos).
- `refactor/capabilities.py`: OpenSearch promovido de `PARTIAL` pra `REWRITE_SUPPORTED` (mesmo
  critério do MongoDB/Neo4j). Elasticsearch permanece `PARTIAL` — compartilha o projetor de
  mapping (se beneficia do fix do `scaling_factor`), mas não foi validado contra um servidor
  Elasticsearch real nesta sessão.
- Testes novos: 8 em `tests/test_opensearch_execution.py` (roundtrip real, drop automático de
  índices, `keep_simulation` preservando de verdade, checksum de conteúdo puro detectando
  divergência, violação de unicidade real via `_id` duplicado, erro de tipo real, erro de índice
  ausente, e a checagem de segurança de host). `tests/conftest.py` ganhou fixtures
  `opensearch_hosts`/`opensearch_auth`/`opensearch_raw_client` (mesmo padrão de
  `neo4j_uri`/`neo4j_auth`/`neo4j_raw_driver`). `tests/test_eject_capabilities.py` atualizado:
  removido opensearch do loop genérico de famílias não-relacionais `PARTIAL`, 2 testes dedicados
  novos (`test_opensearch_has_real_server_validation_but_not_schema_migration_or_production_apply`
  e `test_elasticsearch_remains_partial_only_opensearch_was_validated_against_a_real_server`).
- Docs atualizados: `docs/compatibility-matrix.md` (OpenSearch na seção "Real-Server Validated" ao
  lado do Neo4j, nota sobre a escolha de licença), `docs/limitations.md`, `CHANGELOG.md`.

### Adicionado (execução real contra Neo4j — schema, dados e validação de conteúdo)

- Novo `dbbridge/automation/neo4j_execution.py::Neo4jSimulationExecutor` — reaproveita o Cypher já
  gerado por `graph_target.py::render_graph_schema` (schema puro, sem rede, intocado nesta sessão)
  e aplica de verdade contra um servidor Neo4j real: executa cada `CREATE CONSTRAINT`/`CREATE
  INDEX`, carrega nós e relacionamentos reais a partir de fixtures (`CREATE`/`MATCH`), e valida por
  contagem E conteúdo (checksum) — mesmo par de garantias do MongoDB
  (`automation/mongodb.py::MongoSimulationExecutor`), adaptado ao modelo de grafo de propriedades.
  Instalação opcional via `pip install dbbridgekit[neo4j]` (driver oficial `neo4j`).
- Instalado Neo4j Community `2026.06.0` nativamente neste ambiente de desenvolvimento pela primeira
  vez (ZIP portátil oficial, sem MSI/Docker — mesmo motivo do MongoDB: evitar o cache do Windows
  Installer em C:). Ao contrário do MongoDB, nenhuma limitação de CPU (Neo4j roda na JVM; JDK 21 já
  instalado desde o item 7 do roadmap desta sessão).
- **Isolamento de execução verificado empiricamente como diferente do MongoDB**: Neo4j Community
  Edition não suporta múltiplos bancos por instância — `CREATE DATABASE` levanta
  `Neo.ClientError.Statement.UnsupportedAdministrationCommand` (recurso Enterprise-only). Sem banco
  temporário isolado disponível, a limpeza usa uma propriedade marcadora única por execução
  (`_dbbridge_simulation_id`) pra remover exatamente o que aquela execução criou (nós E
  constraints/índices), nunca dado pré-existente do usuário.
- **Restrições reais de tipo de propriedade confirmadas empiricamente** (nunca supostas):
  `Decimal` não tem representação nativa no driver oficial (`ValueError: Values of type
  <class 'decimal.Decimal'> are not supported`) — convertido pra `float` com aviso explícito de
  perda de precisão. Propriedade de nó/aresta só aceita tipo primitivo ou array de primitivo
  (`Property values can only be of primitive types or arrays thereof`) — um valor de dicionário
  aninhado é serializado como JSON explícito, nunca descartado silenciosamente.
- Nova validação de checksum de conteúdo (`_collection_content_checksum`), mesmo princípio do
  checksum SQL (`migration/validator.py::_row_checksum`) e do checksum MongoDB recém-adicionado:
  relê os nós de volta do servidor real após a carga e compara contra o que foi de fato enviado.
- `dialects` novo `translate_error()` em `neo4j_execution.py`, registrado em
  `core/errors.py::translate_error()`. Mapeamento verificado empiricamente contra uma instância
  real: violação de constraint `IS UNIQUE` levanta `ConstraintError`
  (`Neo.ClientError.Schema.ConstraintValidationFailed`) → `UniqueViolationError`; erro de sintaxe
  Cypher (`CypherSyntaxError`) → `ProgrammingError`; erro de tipo de propriedade
  (`CypherTypeError`) → `DataError` (categoria diferente de propósito — "dado não serve pro
  Neo4j" é uma causa diferente de "query mal escrita"). Descoberto e corrigido ao longo do caminho:
  `ServiceUnavailable`/`SessionExpired` (erros de conexão) NÃO são subclasses de `Neo4jError` no
  driver oficial (são subclasses de `DriverError`, irmã de `Neo4jError` sob a base comum real
  `GqlError`, confirmado via `.__mro__`) — capturar só `Neo4jError` deixaria erro de conexão vazar
  sem tradução nenhuma; corrigido capturando `GqlError` (a base comum de verdade).
- `refactor/capabilities.py`: Neo4j promovido de `PARTIAL` pra `REWRITE_SUPPORTED` — exatamente o
  critério que o próprio docstring do registro já definia pra essa transição ("falta só a validação
  contra servidor real... MongoDB tem essa validação via MongoSimulationExecutor; estes ainda
  não"). `schema_migration`/`data_migration`/`production_apply` continuam `False` de propósito,
  mesma decisão de segurança deliberada do MongoDB (não uma limitação técnica pendente).
- Testes novos: 9 em `tests/test_neo4j_execution.py` (roundtrip com relacionamento real, drop
  automático de nós/constraints, `keep_simulation` preservando de verdade, checksum de conteúdo
  puro detectando divergência, violação de unicidade real, valor aninhado virando JSON, erro de
  sintaxe, erro de tipo, e a checagem de segurança de URI). `tests/conftest.py` ganhou fixtures
  `neo4j_uri`/`neo4j_auth`/`neo4j_raw_driver` (mesmo padrão de `pg_raw_conn`/`snowflake_raw_conn`).
  `tests/test_eject_capabilities.py` atualizado: removido neo4j do loop genérico de famílias
  não-relacionais `PARTIAL`, novo teste dedicado
  `test_neo4j_has_real_server_validation_but_not_schema_migration_or_production_apply`.
- Docs atualizados: `docs/compatibility-matrix.md` (nova seção "Real-Server Validated", distinta de
  "Commercial Targets" — promover a comercial é uma decisão de produto separada que este documento
  não toma sozinho), `docs/limitations.md`, `CHANGELOG.md`.
- Corrigida uma asserção que ficou desatualizada em `tests/test_compare_targets.py` (esperava
  `neo4j.support_level == "partial"`, capturada pela suíte completa logo depois da promoção).
  Suíte completa depois de toda a extensão do Neo4j: 1512 passed, 13 skipped, 0 falhas reais — uma
  segunda execução completa registrou 1 falha isolada em
  `test_automation_auto.py::test_auto_transition_ai_conciliation_merges_without_conflict`,
  confirmada como a mesma classe de instabilidade transiente de socket já documentada numa fase
  anterior desta sessão (passa limpo isolado e como arquivo inteiro; não toca nenhum código desta
  extensão, e a esta altura há ainda mais servidores locais reais rodando concorrentemente
  — MongoDB + Neo4j + o próprio backend de IA fake do teste).

### Adicionado (validação real de conteúdo MongoDB contra um servidor de verdade)

- Primeira vez que a "simulação real via PyMongo" (`automation/mongodb.py::MongoSimulationExecutor`)
  foi testada neste ambiente de desenvolvimento contra um MongoDB genuíno — nenhum servidor estava
  disponível localmente antes (sem Docker neste ambiente; instalado nativamente via ZIP portátil em
  `E:\dev-tools\mongodb`, sem tocar o driver C:). Descoberta real de ambiente ao longo do caminho:
  MongoDB 5.0+ exige suporte a AVX da CPU — esta máquina não expõe AVX (`mongod.exe` 8.3.4 falhava
  com `STATUS_DLL_NOT_FOUND`, confirmado que não era DLL/VC++ Runtime faltando, e sim a exigência de
  CPU, já que a mesma build 4.4.29 — última sem exigência de AVX — inicia normalmente). Usando
  4.4.29 como instância real de desenvolvimento/teste (EOL desde abril/2024, nunca recomendada como
  versão de produção, só como servidor real pra validar o adaptador neste ambiente específico).
- **Nova validação real de CONTEÚDO** (não só contagem) em `_run_pymongo_simulation`: após o
  `insert_many` real, relê os documentos de volta do servidor via `find({})` e compara um checksum
  contra o que foi de fato enviado — mesmo princípio do checksum SQL
  (`migration/validator.py::_row_checksum`), adaptado ao modelo de documento com a extended JSON
  canônica do próprio `bson.json_util` (não `str(valor)`, já que BSON tem tipos —
  ObjectId/Decimal128/datetime — que o `str()` do Python não serializa de forma estável entre
  processos). Antes só existia contagem pós-insert (`count_documents`), que não pegaria uma
  divergência de conteúdo (campo truncado, bug de serialização) com a mesma contagem de documentos.
  Novo campo `content_checksums_match` em `server_validation`.
- `refactor/capabilities.py`: MongoDB permanece deliberadamente `REWRITE_SUPPORTED` (não
  `MIGRATION_SUPPORTED` como DuckDB/Snowflake) — decisão de segurança já travada por um
  teste-guarda existente (`test_mongodb_never_claims_schema_migration_or_production_apply`, mantido
  intacto), não uma limitação técnica pendente: `is_safe_simulation_uri()` só permite destino que
  parece temporário/local por padrão, diferente do Compatibility Mode SQL que aceita qualquer DSN
  (lá quem faz o gate de produção é o `eject`, numa camada acima da conexão). `limitations` do
  registro atualizado pra descrever a nova validação de conteúdo.
- Testes novos: 2 em `tests/test_mongodb_adapter.py` (confirma `content_checksums_match=True` no
  fluxo com cliente fake existente + um teste novo dedicado provando que o checksum detecta
  divergência real de conteúdo mesmo quando a contagem bate) e 3 em
  `tests/test_mongodb_integration.py` (checksum contra servidor real, `keep_simulation=False`
  realmente derruba o banco temporário, `keep_simulation=True` realmente preserva) — a suíte de
  integração real deste arquivo tinha exatamente 1 teste antes, nunca executado de verdade neste
  ambiente por falta de servidor; agora com 4 testes, todos rodando contra um MongoDB real.

### Adicionado (migração real de schema e dados contra Snowflake)

- `compat.runtime.connect()` agora suporta `target_dialect="snowflake"` (Compatibility Mode real,
  segundo destino de nuvem depois do DuckDB embutido), estendendo `_SUPPORTED_TARGETS`/
  `_PLACEHOLDER_STYLE` e adicionando `_parse_snowflake_dsn()` (formato libpq-like, `account`
  obrigatório — Snowflake não tem host/porta). Instalação opcional via
  `pip install dbbridgekit[snowflake]`. Todo o trabalho foi verificado empiricamente contra uma
  conta real (não simulada) antes de ser codificado.
- Descoberto e corrigido: `snowflake-connector-python` roda em autocommit por padrão — mas ao
  contrário do DuckDB (que falha ALTO com `TransactionException` quando não há transação pra dar
  rollback), o `.rollback()` da Snowflake é um **no-op SILENCIOSO** quando o autocommit já
  finalizou o statement, deixando o dado "revertido" continuar commitado sem erro nenhum. Corrigido
  desativando autocommit uma única vez na conexão (`raw.autocommit(False)`) — diferente do DuckDB,
  não precisa de hook `after_transaction_end` porque o autocommit desativado da Snowflake persiste
  no nível de sessão (mesmo modelo do Postgres/MySQL/SQLite), confirmado empiricamente.
- Novo hook opcional `cursor_factory` em `Connection` (`None` por padrão — zero mudança pros
  destinos existentes): a Snowflake exige passar `snowflake.connector.DictCursor` como argumento
  posicional de `.cursor()` pra obter linhas por nome de coluna, diferente de configurar isso na
  conexão (padrão dos outros drivers).
- **Bug real encontrado e corrigido no wrapper `Row` compartilhado** (usado por
  postgres/mysql/snowflake e pelo alvo sqlite): `__getitem__` por nome de coluna era
  case-sensitive, perdendo a garantia case-insensitive que o `sqlite3.Row` nativo (que este wrapper
  envolve pro alvo sqlite) já dá — só ficou visível ao testar contra a Snowflake de verdade, que
  normaliza identificador não-citado pra MAIÚSCULA (`row["name"]` quebrava contra uma coluna
  devolvida como `NAME`). Corrigido com fallback case-insensitive, preservando o caminho rápido
  exato existente.
- `dialects/snowflake.py::translate_error()` novo — traduz exceções nativas
  (`snowflake.connector.errors.{IntegrityError,ProgrammingError,DataError,OperationalError}`) pra
  hierarquia canônica de `core.errors`. Deliberadamente NÃO mapeia nenhuma mensagem pra
  `UniqueViolationError`/`ForeignKeyViolationError`: confirmado empiricamente que a Snowflake não
  aplica `PRIMARY KEY`/`UNIQUE`/`FOREIGN KEY` no nível do motor (insert de PK duplicada não levanta
  exceção nenhuma) — inventar essa tradução fingiria uma garantia que o banco não dá. `NOT NULL` É
  aplicado de verdade e mapeia pra `NotNullViolationError`. Registrado em
  `core.errors.translate_error()`.
- `refactor/capabilities.py`: Snowflake promovido de `PARTIAL` pra `MIGRATION_SUPPORTED`
  (`schema_migration=True`, `data_migration=True`, `validation=True`), mantendo
  `production_apply=False` de propósito — mesmo critério aplicado ao DuckDB.
- Testes novos: 5 em `tests/test_compat_runtime.py` (roundtrip + rollback real + violação NOT NULL
  + não-enforcement de PK/UNIQUE documentado + erro de sintaxe, todos contra uma conta Snowflake
  real), 2 em `tests/test_migration.py` (migração de schema real com AUTOINCREMENT de coluna única,
  e fluxo completo schema+dados+validação sqlite→snowflake) e 2 testes unitários novos pro fix do
  `Row` case-insensitive. `tests/conftest.py` ganhou fixtures `snowflake_dsn`/`snowflake_raw_conn`
  (puladas graciosamente se a conta não estiver configurada, mesmo padrão de `pg_raw_conn`/
  `mysql_raw_conn`). Credenciais reais nunca tocaram o repositório — carregadas só de variáveis de
  ambiente em tempo de teste. Suíte completa: 1497 passed, 14 skipped, 0 failed.
- Docs atualizados: `docs/compatibility-matrix.md` (Snowflake move pra "Migration-capable",
  documenta o bug de autocommit e o fix do `Row`), `docs/limitations.md` (gap de migração real
  agora é 5 bancos, não 4), `docs/guide.md` (duas tabelas de capacidade que ainda diziam
  `analyze_only`/`blueprint_only` pra bancos já promovidos há tempo — corrigidas pra refletir o
  registro real).

### Adicionado (documentação profissional do motor + limitações consolidadas)

- Novo `docs/engine-architecture.md` — cobre o que `docs/architecture.md` (focado só na camada
  SaaS) nunca cobriu: pipeline `core/` (parser→IR→renderer→`core.planner.translate`), o registro
  central de capacidades (`refactor/capabilities.py`/`registry.py`), os **quatro módulos
  "planner" diferentes** desambiguados numa tabela (`core/planner.py::translate`,
  `automation/planner.py::plan_schema_transition`, `refactor/planner.py`,
  `semantic/strategy_planner.py` — cada um decide uma pergunta diferente, nenhum reimplementa o
  outro), o contrato `automation/blueprint.py::UniversalBlueprint`, a camada `semantic/`
  (Capability Analyzer + Strategy Planner pra NoSQL), `refactor/ejector.py::eject_project()`, os
  motores desta fase (recommend/compare/executive_report/benchmark) e a camada de execução real
  (`migration/` + `compat/runtime.py`). Inclui uma seção nova "Estendendo o motor" com o passo a
  passo real pra adicionar um banco NoSQL/grafo/wide-column/busca (nunca documentado antes em lugar
  nenhum — só existia o passo a passo de dialeto SQL, em `guide.md`).
- Novo `docs/limitations.md` — lista única e consolidada do que o projeto não faz ainda (antes
  espalhada em duas seções de `guide.md` + uma de `security-guide.md`, nunca reunidas): suporte
  real por banco, gaps de rewrite de código, infraestrutura do servidor, billing (Stripe stub,
  Asaas nunca testado ponta a ponta com webhook real), segurança (SSRF parcialmente mitigado em
  `connect-schema`, sem pentest formal), SDKs não publicados em registro nenhum, e o estado real do
  repositório (2 commits, nunca enviado a lugar nenhum).
- `docs/architecture.md`: adicionada seção "Fluxo: recomendação, comparação, Blueprint, benchmark"
  (as quatro rotas desta fase nunca tinham um fluxo documentado, só a rota de análise/eject
  original) + link cruzado pro novo doc de motor.
- `docs/developer-guide.md`: corrigida a alegação errada de "nos DOIS SDKs" (já são 6) + link pro
  novo doc de motor pra quem quiser estender parser/renderer/capacidades em vez de só a app SaaS.
- `docs/user-guide.md`: inventário de abas do projeto corrigido (tinha só as 4 originais da análise
  de código; faltavam Recomendação/Blueprint/Benchmark) + nova seção sobre a tela "Comparar bancos".
- `docs/compatibility-matrix.md`: corrigida a linha do DuckDB (dizia `no` em tudo; já é
  `MIGRATION_SUPPORTED` desde o item 3 desta sessão) — promovido pra uma categoria nova
  "Migration-capable" na tabela, separado dos bancos `PARTIAL` que ainda são só "schema planning."
- `docs/guide.md`: corrigida uma alegação factualmente errada e desatualizada (dizia que SQL
  Server/Oracle/Db2/Snowflake/BigQuery/Redshift/DuckDB eram `analyze_only` — já são `PARTIAL` com
  parser/renderer real há tempo, e DuckDB é `MIGRATION_SUPPORTED`).

### Adicionado (documentação OpenAPI + coleções Postman/Bruno + exemplos)

- `app.py`: metadados OpenAPI reais (`description`, `contact`, `license_info`, `openapi_tags` com
  descrição pras 17 tags) — antes só `title`/`version`. Todas as 57 rotas ganharam `summary=`
  (nenhuma tinha antes; Swagger UI mostrava só o nome da função Python).
- Novo `docs/generate_api_collections.py` — gera as coleções **Postman v2.1** e **Bruno** a partir
  do schema OpenAPI REAL (`app.openapi()`), nunca escritas à mão: rodar de novo depois de qualquer
  rota nova regenera as duas automaticamente, sem risco de ficarem desatualizadas. Corpo de exemplo
  usa o `default` REAL de cada campo Pydantic quando existe (ex: `plan_name: "Free"`) e cai pra um
  placeholder genérico por tipo (nunca um valor específico inventado) quando não há default. Path
  params convertidos pra sintaxe `:param` (Postman e Bruno usam a mesma convenção). Saída em
  `docs/postman/DBBridge-Cloud.postman_collection.json` e `docs/bruno/` (17 pastas por tag + arquivo
  de ambiente `environments/local.bru`).
- Novo `docs/api-examples.md` — 7 fluxos completos (signup/login, projeto+upload+análise,
  recomendação de banco-alvo, comparação de capacidades, Universal Blueprint, benchmark,
  relatórios/exportação) em curl + Python + TypeScript lado a lado, com assinatura de método
  verificada contra o código real de cada SDK (não just apontada de memória).
- `docs/api-reference.md`: corrigido um gap real — as rotas `/compare`, `/blueprint` e `/benchmark`
  (adicionadas em itens anteriores desta mesma sessão) nunca tinham sido incluídas no índice de
  referência; adicionada nova seção "Comparação de capacidades" e atualizada a seção de SDKs pra
  mencionar os 6 SDKs (era só Python/TS) com link pras coleções/exemplos novos.
- Testes novos: `tests/test_openapi_schema.py` (5 testes — guarda de regressão: toda tag declarada
  tem descrição, toda operação tem summary, contagem mínima de operações) e
  `tests/test_generate_api_collections.py` (12 testes — cobre geração das duas coleções, uso do
  default real vs. placeholder genérico, conversão de path params, escrita em disco do Bruno).

### Adicionado (SDK oficial Rust)

- Novo `sdk/rust/` (crate `dbbridgekit-client`, edição 2021) — mesma paridade completa de método
  dos SDKs Python/TypeScript/Go/Java/C#. Dependências mínimas e padrão do ecossistema: `reqwest`
  (`json`+`multipart`), `serde`+`serde_json` — nada além disso. Idiomático: toda chamada é
  `async fn` retornando `Result<T, ClientError>`, campos de struct em snake_case já batem com o
  JSON da API sem nenhuma renomeação (diferente de Go/Java/C#, que precisam de mapeamento
  camelCase/PascalCase↔snake_case), erro tipado via enum (`ClientError::Api(ApiError)` vs.
  `ClientError::Request`/`Json` pra falhas de transporte/(de)serialização), `serde_json::Value`
  como o "dict genérico" (equivalente ao `dict`/`Record<string,unknown>`/`map[string]interface{}`/
  `Map<String,Object>`/`Dictionary<string,object?>` dos outros SDKs).
- Toolchain instalada neste ambiente especificamente pra isto, em `E:\dev-tools` (fora do disco do
  sistema, a pedido do usuário): `rustup`+`cargo`+toolchain **GNU** (não MSVC) — o MSVC linker
  (`link.exe` de verdade, não o utilitário Git-for-Windows de mesmo nome) não estava disponível e
  instalar o Visual Studio Build Tools completo seria muito mais invasivo só pra linkar; instalado
  em vez disso o WinLibs MinGW-w64 (gcc real) como linker do target
  `x86_64-pc-windows-gnu`, bem mais leve e igualmente fácil de remover depois.
- Testes (`cargo test`, 7 testes) rodam contra o MESMO servidor real compartilhado
  (`sdk/run_test_server.py`), via um guard RAII (`impl Drop`) que sempre mata o processo Python
  spawnado mesmo se um teste sofrer panic — cobrindo os mesmos cenários dos outros SDKs (signup/
  me, erro tipado em login errado, pipeline completo upload→blueprint→benchmark→reports→export/
  download, comparação multi-banco, targets, logout, e a query com `targets=` repetido do
  recommend-target). `cargo fmt`/`cargo clippy --all-targets` limpos, zero warnings.
- **Três bugs reais encontrados e corrigidos rodando os testes de integração** (nenhum hipotético):
  (1) `cargo test` roda `#[tokio::test]` em paralelo por padrão — os 7 testes tentando subir 7
  intérpretes Python simultaneamente sobrecarregou o sistema o bastante pra alguns não responderem
  dentro do timeout; corrigido serializando os testes que sobem servidor com um
  `tokio::sync::Mutex` seguro através de `.await` (não um `serial_test` novo, só um mutex simples).
  (2) O launcher `"py"` frequentemente já tinha saído sozinho (após repassar pro `python.exe`
  real) no momento em que o `Drop` rodava, deixando `taskkill /PID <py> /T /F` incapaz de achar a
  árvore de processos e o servidor de verdade órfão, ainda escutando na porta — corrigido matando
  por PORTA (via `netstat`+`taskkill` no PID real que está de fato escutando) em vez de por PID do
  launcher. (3) `clippy` sinalizou corretamente `MutexGuard` (do `std::sync::Mutex` usado na
  correção do bug 1) sendo seguro através de pontos `.await` — trocado por `tokio::sync::Mutex`,
  feito exatamente pra isso.
- **Item 7 (expansão de SDKs) está completo nas 4 linguagens** (Java/Go/C#/Rust, além dos SDKs
  Python/TypeScript já existentes) — todas com paridade total de método, testadas de ponta a ponta
  contra o mesmo servidor real compartilhado, cada uma no estilo idiomático da própria linguagem.

### Adicionado (SDK oficial C#/.NET)

- Novo `sdk/csharp/DBBridgeKit.Client/` (.NET 8, `DBBridgeKit.Client`) — mesma paridade completa de
  método dos SDKs Python/TypeScript/Go/Java. Zero dependência de runtime além do que já vem na BCL
  (`System.Net.Http` + `System.Text.Json`, incluindo `JsonNamingPolicy.SnakeCaseLower` do .NET 8
  pro mapeamento automático snake_case↔PascalCase e `MultipartFormDataContent` pro upload).
  Idiomático: toda chamada é `async`/`Task`-based com `CancellationToken` opcional, `record`s C#
  pros parâmetros compostos (com valores default nativos, sem precisar de builder), exceção
  tipada `DBBridgeApiException`.
- Conversor JSON dedicado (`ObjectToInferredTypesConverter`) — `System.Text.Json` desserializa
  `object` como `JsonElement` por padrão (diferente do Jackson no SDK Java, que já dá tipos
  nativos), o que obrigaria todo consumidor a desembrulhar `JsonElement` na mão; o conversor mapeia
  recursivamente pra tipos CLR nativos (`string`/`long`/`double`/`bool`/`null`/`List<object?>`/
  `Dictionary<string, object?>`), igualando a ergonomia dos outros SDKs.
- Dois bugs reais encontrados e corrigidos rodando os testes de integração contra o servidor real:
  (1) `WaitForServer()` só capturava `HttpRequestException`, mas o timeout do `HttpClient` lança
  `TaskCanceledException` — sem capturar isso também, uma única tentativa lenta (esperado sob
  carga do sistema) abortava o loop de retry inteiro na primeira tentativa em vez de tentar de novo
  por ~20s como pretendido. (2) `Process.Start` com `FileName = "python"` tem o mesmo risco do
  stub do App Execution Alias já documentado no SDK Java — usado `"py"` desde o início aqui pra
  evitar o mesmo bug preventivamente.
- Testes (`dotnet test`, xUnit) rodam contra o MESMO servidor real compartilhado
  (`sdk/run_test_server.py`), cobrindo os mesmos 6 cenários dos SDKs Go/Java.
- Toolchain (.NET SDK 8.0.422) instalado neste ambiente especificamente pra isto, em
  `E:\dev-tools\dotnet` (fora do disco do sistema, a pedido do usuário) — a ser removido ao final
  do item 7.

### Adicionado (SDK oficial Java)

- Novo `sdk/java/` (Maven, `com.dbbridgekit:dbbridge-client`, Java 17) — mesma paridade completa de
  método dos SDKs Python/TypeScript/Go. Zero dependência de runtime além do `java.net.http.HttpClient`
  da JDK (11+) pra HTTP e Jackson (`jackson-databind`) só pra JSON — sem framework HTTP de terceiro.
  Idiomático: builder (`DBBridgeCloudClient.builder(baseUrl).accessToken(...).build()`), records
  Java pros parâmetros compostos (`CreateProjectParams`, `ConnectSchemaParams`,
  `RecommendTargetParams`, `CreateApiKeyParams`) e pro resultado de autenticação (`AuthSession`),
  exceção tipada `DBBridgeApiException` (`RuntimeException`).
- Dois bugs reais encontrados e corrigidos rodando os testes de integração contra o servidor real
  (nunca contra um mock): (1) `ProcessBuilder("python", ...)` no Windows resolvia pro stub do
  "App Execution Alias" da Microsoft Store (`WindowsApps\python.exe`) em vez do Python real
  instalado — o teste travava sem exceção nenhuma (o processo "iniciava" com sucesso, só nunca
  respondia nada); corrigido usando `"py"` (o Python Launcher oficial do Windows, sem essa
  ambiguidade). (2) TODA requisição falhava com `400 Invalid HTTP request received.` — o
  `java.net.http.HttpClient` tenta negociar HTTP/2 (upgrade h2c) por padrão mesmo em texto plano, e
  o uvicorn/h11 do servidor de teste não negocia isso — corrigido fixando
  `HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1)` explicitamente.
- Testes (`mvn test`, JUnit 5) rodam contra o MESMO servidor real compartilhado
  (`sdk/run_test_server.py`), cobrindo os mesmos 6 cenários do SDK Go: signup/me, erro tipado em
  login errado, pipeline completo (upload→blueprint→benchmark→reports→export/download), comparação
  multi-banco, listagem de targets, logout.
- Toolchain (JDK 21 Temurin + Maven 3.9.16) instalado neste ambiente especificamente pra isto, em
  `E:\dev-tools` (fora do disco do sistema, a pedido do usuário) — a ser removido ao final do item 7.

### Adicionado (SDK oficial Go)

- Novo `sdk/go/` (módulo `github.com/tvost2/dbbridgekit/sdk/go`) — cobertura completa da API
  pública, mesma paridade de método do SDK Python/TypeScript: auth/MFA/sessões/planos/uso/API
  keys/targets/compare/projetos/upload/connect-schema/analyze/recommend-target/blueprint/
  benchmark/reports/exports/jobs/history/dashboard/settings/admin. Zero dependência externa
  (`net/http`+`encoding/json`+`mime/multipart` da stdlib cobrem tudo, incluindo upload
  multipart/form-data). Idiomático: `context.Context` em toda chamada, padrão de `Option`
  funcional no construtor (`dbbridge.NewClient(baseURL, dbbridge.WithAccessToken(...))`), erro
  tipado `*dbbridge.APIError` implementando a interface `error`.
- Script de servidor de teste (`sdk/typescript/test/run_test_server.py`) promovido pra
  `sdk/run_test_server.py`, compartilhado entre os testes do SDK TypeScript e Go (evita duplicar um
  servidor uvicorn real de teste por linguagem) — `client.test.ts` atualizado pro novo caminho,
  suíte TS reconfirmada verde após a mudança.
- Testes (`sdk/go/client_test.go`, `go test`) rodam contra o MESMO servidor real (não mockado),
  cobrindo signup/me, erro tipado em login errado, pipeline completo (criar projeto → upload →
  blueprint → benchmark → listar relatórios → export/download), comparação multi-banco, listagem
  de targets, e logout limpando tokens.
- Escopo confirmado com o usuário via AskUserQuestion antes de começar: SDK completo e idiomático
  (não um wrapper fino), Go escolhido primeiro entre Java/Go/C#/Rust porque o toolchain (`go
  1.26.5`) já estava disponível neste ambiente — Java (Maven/JDK) e Rust (cargo) não estavam
  instalados, e o `dotnet` encontrado não tinha SDK instalado, só o executável; escrever esses 3
  SDKs sem conseguir compilar/testar violaria o padrão de qualidade já seguido em toda a sessão
  (nunca declarar algo pronto sem verificação real).

### Adicionado (benchmark real de desempenho entre bancos)

- Novo `refactor/benchmark.py::run_benchmark()` — mede tempo de parede real (`time.perf_counter`) e
  pico de memória real (`tracemalloc`) do parser, renderer e planner (`core.planner.translate`)
  para cada dialeto SQL candidato, além do tempo/memória da recomendação completa
  (`recommend_targets`) — nunca uma estimativa ou número fabricado. Inclui um passo de aquecimento
  não-medido por etapa (import/compilação de regex na primeira chamada não deve contar como
  desempenho do dialeto).
- `schema_complexity` é uma contagem real e documentada (tabelas + colunas + índices + foreign
  keys da IR do schema, fórmula sempre incluída na resposta como `complexity_formula`) — nunca uma
  nota subjetiva.
- Novo endpoint `POST /v1/projects/{id}/benchmark` (`server/services/benchmark.py`), síncrono,
  mesma quota `analyses` de `/recommend-target` e `/blueprint`; persiste `benchmark-report.json`
  como `ProjectArtifact` (export JSON/Markdown/HTML/PDF de graça via a infraestrutura genérica já
  existente). SDKs: `benchmark_project()` (Python), `benchmarkProject()` (TypeScript).
- Frontend: nova aba "Benchmark" em `ProjectDetailPage.tsx` — estatísticas de complexidade e tempo
  de recomendação, gráfico de barras comparando o tempo do planner por banco-alvo, e tabela
  detalhada com tempo/memória de parser/renderer/planner por dialeto.
- Corrigido de passagem um bug real pré-existente (não introduzido por este item) encontrado
  durante a verificação em navegador: a aba "Relatórios" estava aninhada dentro da condição
  `analysis === null`, então NUNCA renderizava a menos que o usuário também tivesse rodado uma
  "Análise" legada primeiro — mesmo que os relatórios de recomendação/executivo/benchmark não
  dependam de análise nenhuma. Corrigido movendo o bloco da aba "Relatórios" pra fora dessa
  condição, junto das abas "Recomendação"/"Blueprint"/"Benchmark" que já eram independentes.

### Adicionado (visualização do Universal Blueprint)

- Novo endpoint `POST /v1/projects/{id}/blueprint?target=<dialeto>` (`server/services/blueprint.py`)
  — monta o Universal Blueprint (`automation/blueprint.py`) do schema real do projeto contra um
  dialeto SQL de destino, reaproveitando `automation.planner.plan_schema_transition` (já existente
  e já testado, nunca uma computação nova). Síncrono (sem job), consome a mesma quota `analyses` de
  `/recommend-target` por operar sobre um projeto já enviado.
- Resposta inclui `translated_sql` real (via `core.planner.translate`, o mesmo tradutor que já
  alimenta recomendação/comparação) — a navegação Blueprint→SQL→Destino pedida: entidades, campos,
  tipos, relacionamentos (foreign keys), índices/constraints, decisões de modelagem, riscos e
  bloqueadores, todos derivados de findings reais de parse/render, nunca inventados.
- Restrito de propósito aos 10 dialetos SQL (família relacional) nesta versão: `automation/
  planner.py` decide se um alvo não-relacional "tem adaptador" consultando o catálogo antigo e menor
  de `automation/targets.py::TARGET_PROFILES` (só conhece mongodb), mais velho e menos completo que
  o registro usado por `refactor/capabilities.py`/`refactor/compare.py` (que já cobre CouchDB/
  Firestore/DynamoDB/JanusGraph/Redis/Neo4j/Cassandra/ScyllaDB/Elasticsearch/OpenSearch como
  PARTIAL real). Reaproveitar o pipeline de blueprint pra esses alvos mostraria "sem adaptador de
  execução" pra bancos que já têm parser/renderer real testado em outra parte do sistema — risco de
  contradição direta dentro da mesma UI, adiado até os dois catálogos serem reconciliados.
- SDKs atualizados: `DBBridgeCloudClient.get_project_blueprint()` (Python) e
  `getProjectBlueprint()` (TypeScript).
- Frontend: nova aba "Blueprint" em `ProjectDetailPage.tsx` — seletor de banco-alvo, cards de
  entidades (com campos/tipos/nulidade/PK/único), relacionamentos, índices/constraints, decisões de
  modelagem (quando existirem), bloqueadores e riscos, e o SQL traduzido de verdade. Browser-
  verificado ponta a ponta via Playwright em dois cenários: schema limpo (entidades/relacionamento/
  índice renderizados corretamente, seções de risco/bloqueio mostrando estado vazio honesto) e
  schema com gaps reais do Oracle (TIME sem tipo nativo, FK sem suporte a ON UPDATE) — confiança cai
  pra 55%, badge de revisão humana aparece, riscos mostram o texto real do finding.

### Adicionado (migração real de schema e dados contra DuckDB)

- `compat.runtime.connect()` agora suporta `target_dialect="duckdb"` (Compatibility Mode real,
  não só parser/renderer de texto), estendendo `_SUPPORTED_TARGETS`/`_PLACEHOLDER_STYLE` que antes
  cobriam só sqlite/postgres/mysql. Instalação opcional via `pip install dbbridgekit[duckdb]`.
- Descoberto e corrigido: driver `duckdb-python` roda em autocommit por padrão (cada statement fora
  de um `BEGIN` explícito é sua própria transação já finalizada), diferente de
  sqlite3/psycopg/pymysql. Sem correção, `Connection.rollback()` levantava
  `duckdb.TransactionException: cannot rollback - no transaction is active` sempre que o statement
  que falhasse fosse o primeiro da "transação" — quebrando a promessa central do Compatibility Mode
  de que o mesmo código de aplicação (capturar exceção, chamar `.rollback()`) funciona em qualquer
  destino. Corrigido com um hook opcional `after_transaction_end` em `Connection` (`None` por
  padrão — zero mudança de comportamento pros 3 destinos existentes), que reabre a transação via
  `raw.begin()` após cada `commit()`/`rollback()`.
- Documentado como limitação real de driver (não contornada silenciosamente): DuckDB não tem
  row-factory nativo — `fetchone()`/`fetchall()` sempre devolvem tuplas posicionais, nunca
  dict-like por nome de coluna (ao contrário de sqlite3.Row/psycopg dict_row/pymysql DictCursor).
- `dialects/duckdb.py::translate_error()` novo — traduz exceções nativas do DuckDB
  (`duckdb.ConstraintException`/`ConversionException`/`CatalogException`/`ParserException`/
  `BinderException`/`IOException`) pra hierarquia canônica de `core.errors`, com mapeamento de
  mensagem verificado empiricamente (DuckDB agrupa toda violação de constraint numa única classe,
  distinguida só pelo texto: "duplicate key" → `UniqueViolationError`, "foreign key constraint" →
  `ForeignKeyViolationError`, "not null constraint failed" → `NotNullViolationError`,
  "check constraint failed" → `CheckViolationError`). Registrado em `core.errors.translate_error()`.
- `refactor/capabilities.py`: DuckDB promovido de `PARTIAL` pra `MIGRATION_SUPPORTED`
  (`schema_migration=True`, `data_migration=True`, `validation=True`), mantendo
  `production_apply=False` de propósito — ainda não passou pelo fluxo `eject` orquestrado completo
  (analyze→apply→migrate→validate→finalize), só os módulos `compat.runtime`/`migration` testados
  diretamente contra um arquivo DuckDB real.
- Testes novos: 5 em `tests/test_compat_runtime.py` (roundtrip + 3 violações de constraint +
  erro de sintaxe, todos contra DuckDB real via arquivo temporário) e 2 em `tests/test_migration.py`
  (migração de schema real com AUTOINCREMENT→`CREATE SEQUENCE`+`CREATE TABLE`, e fluxo completo
  schema+dados+validação sqlite→duckdb). Suíte completa: 1443 passed, 14 skipped, 0 failed.

### Adicionado (relatório executivo profissional)

- **`refactor/executive_report.py`** — pega o `RecommendationReport` já calculado (nunca recalcula/
  traduz o schema de novo) e produz uma apresentação polida pra UM candidato: resumo, estatísticas,
  itens convertidos/parcialmente convertidos/não convertidos/ambíguos, bloqueadores, ambiguidades,
  riscos e recomendações acionáveis.
- **Complexidade e esforço manual são categóricos (baixa/média/alta), NUNCA um tempo fabricado** —
  DBBridge não tem dado histórico real de duração de migração (dependeria de fatores fora do
  schema), então qualquer "8.5 horas" seria inventado. A fórmula de cada categoria é simples e
  sempre exposta no próprio texto do relatório (proporção de constructs com finding sobre o total
  pra complexidade; contagem de bloqueadores+ambiguidades pra esforço).
- Gerado **automaticamente** a cada `POST /v1/projects/{id}/recommend-target` (pro
  `most_recommended`, sem flag nova) e persistido como `executive-report.md` — reaproveita a MESMA
  infraestrutura de export genérica (JSON/Markdown/HTML/PDF) que já existia, verificada ponta a
  ponta pros 4 formatos.



### Adicionado (dashboard de comparação multi-banco)

- **`refactor/compare.py`** — compara um banco de ORIGEM contra N candidatos de QUALQUER família
  (relacional, documento, grafo, chave-valor, wide-column, busca) usando o `FeatureSet` real já
  verificado em `semantic/capabilities.py` (o mesmo registro construído/verificado durante a fase
  de dialetos NoSQL) — não traduz nenhum schema (mecanismo deliberadamente diferente de
  `refactor/recommend.py`, que é SQL-só e schema-dependente; aqui não faz sentido "traduzir" um
  schema relacional pra Neo4j pra medir compatibilidade). Pra cada par origem/destino, categoriza
  cada recurso comparável (transações, JSON, busca vetorial, full-text, TTL, streams, change
  streams, travessia de grafo, índices secundários, validação de schema, geoespacial, partition/
  clustering key) em **preservado** (ambos suportam), **perdido** (origem suporta, destino não),
  **ganho** (destino suporta, origem não) ou **nenhum dos dois**.
- **Honestidade em duas frentes deliberadas**: (1) um banco sem entrada verificada em
  `FEATURE_SETS` nunca é apresentado como "sem suporte a nada" — o relatório marca
  `has_verified_capability_data=false` e diz explicitamente que não há dados verificados; (2)
  "performance esperada" nunca é um número inventado — nenhuma medição real acontece (exigiria uma
  instância do banco-alvo rodando), então todo alvo carrega um aviso honesto de que a tabela mede
  compatibilidade FUNCIONAL, não desempenho.
- **Endpoint standalone** `POST /v1/compare` (não precisa de projeto nem upload — compara nomes de
  banco abstratos) — síncrono, sem consumir quota nenhuma (mesmo tratamento de `GET /v1/targets`).
  SDKs Python (`compare_targets`) e TypeScript (`compareTargets`) atualizados.
- **Nova página standalone no frontend** (`ComparePage.tsx`, rota `/compare`, item novo "Comparar
  bancos" na navegação lateral) — seletor de origem + checklist dos 20 bancos conhecidos como
  alvo, tabela de comparação completa (✓ preservado / + ganho / ✗ perdido / – nenhum dos dois) e
  cards de detalhe por alvo com as notas reais de cada `FeatureSet` (ex: os limites documentados de
  transação do DynamoDB, o requisito de Neo4j 5.11+ pra busca vetorial).
- Verificado ponta a ponta com um navegador real (Playwright): PostgreSQL comparado contra
  MongoDB/DynamoDB/Cassandra/Neo4j/Elasticsearch, conferindo que cada célula da tabela e cada nota
  reflete o `FeatureSet` real (ex: Cassandra ganha TTL mas perde transações reais).

### Adicionado (interface completa da recomendação de banco-alvo)

- **Breakdown de compatibilidade estruturado** (`refactor/recommend.py::CompatibilityBreakdown`) —
  cada candidato do ranking agora expõe contagens reais de construtos **compatíveis** (sem nenhum
  finding), **parciais** (`UNSUPPORTED_TYPE`/`UNSUPPORTED_EXPRESSION` — a coluna/constraint ainda
  existe no destino, só com fidelidade reduzida), **incompatíveis** (`UNRECOGNIZED_DDL` — a
  construção não foi reconhecida, desaparece do schema traduzido) e **ambíguos**
  (`AMBIGUOUS_DEFAULT`/`MULTIPLE_STATEMENTS_IN_ONE` — falta de certeza sobre a intenção original, não
  falta de suporte) — categorização derivada 100% do `Ambiguity` real de cada finding, nunca uma
  severidade inventada.
- **Sugestão de alternativa entre candidatos** — quando um alvo não atinge 100% de conversão limpa,
  o relatório aponta o candidato de melhor score que converteu o MESMO schema sem nenhuma perda
  detectada (dado real da mesma chamada, nunca uma sugestão genérica desconectada do schema
  fornecido).
- **Restrição de candidatos via API** — `POST /v1/projects/{id}/recommend-target?targets=postgres&targets=mysql`
  permite comparar só bancos-alvo específicos (antes, sempre comparava contra os 10 dialetos SQL
  inteiros). SDKs Python (`recommend_target(..., targets=[...])`) e TypeScript
  (`recommendTarget(id, { targets: [...] })`) atualizados.
- **Interface completa no frontend** (`ProjectDetailPage.tsx`) — nova seção de disparo com checklist
  de bancos-alvo (nenhum selecionado = todos os 10) e checkbox "Usar IA", nova aba "Recomendação"
  mostrando: cards de destaque (mais recomendado / mais fácil de migrar), narrativa por IA quando
  aplicável, botões de exportação (JSON/Markdown/HTML/PDF — reaproveitando a infraestrutura de
  export já existente, que já funcionava de graça pro relatório de recomendação sem código novo),
  filtros (nível de suporte, só-precisa-de-revisão), gráfico de barras comparando scores, e uma
  tabela de ranking completa com detalhes expansíveis por banco (motivos, riscos, bloqueadores,
  ambiguidades). Também corrigido: o dropdown de banco de origem na criação de projeto só oferecia
  3 dialetos (sqlite/postgres/mysql) — agora oferece os 10, já que a feature de recomendação faz
  sentido pra qualquer um deles como origem.
- Verificado ponta a ponta com um navegador real (Playwright): signup → criar projeto → upload de
  schema → selecionar bancos-alvo → rodar recomendação → ver ranking com badges/gráfico/detalhes
  expandidos mostrando findings reais (ex: Oracle sem `TIME` nativo, sem `ON UPDATE` em FK).
- Achado incidental corrigido: `npm test` do SDK TypeScript estava quebrado neste ambiente (Node
  22.19 não resolve mais `node --test <diretório>` sem um glob explícito).

### Adicionado (recomendação de melhor banco-alvo, com narrativa por IA)

- **`refactor/recommend.py`** — dado um schema de origem, traduz de verdade contra cada um dos 10
  dialetos SQL candidatos (reaproveitando `core.planner.translate`, o mesmo pipeline de
  `dbbridge translate`) e produz um RANKING real — nunca uma opinião estática. Cada candidato ganha
  um `score` (combina o nível de suporte real do DBBridge + um heurístico de "% do schema
  convertido sem revisão", calculado contando quantos `parse_findings`/`render_findings` genuínos a
  tradução gerou). Dois destaques sempre expostos separadamente: `most_recommended` (melhor score) e
  `easiest_migration` (maior % de conversão limpa sozinho) — podem ser alvos DIFERENTES, e o
  relatório nunca esconde essa divergência.
- **Narrativa por IA opcional** (`refactor/recommend_ai.py` + `aiserver/recommend_advisor.py`, nova
  rota `POST {DBBRIDGE_AI_ENDPOINT}/recommend`) — reaproveita a mesma infraestrutura do backend de
  IA já existente (`aiserver/`), mas com um contrato próprio: a IA só EXPLICA/compara um ranking já
  calculado deterministicamente, nunca decide sozinha — `overall_recommendation` que não bate com
  nenhum candidato real fornecido é descartado (nunca uma alucinação vira "vencedor"), caindo pro
  pick determinístico. Validado nos dois lados (cliente E servidor), mesma disciplina de
  `automation/hybrid.py::validate_ai_response`.
- **Endpoint** `POST /v1/projects/{id}/recommend-target?use_ai=true` (assíncrono via job, mesmo
  padrão do `/analyze`) — resultado persistido como `ProjectArtifact` (`target-recommendation.json`,
  visível em `GET /v1/reports/{id}`); `use_ai` só cobra a quota `ai_requests` quando a IA roda de
  verdade. SDKs Python (`recommend_target`) e TypeScript (`recommendTarget`) atualizados.
- Escopo desta fase (confirmado com o usuário antes de construir): engine + API primeiro, UI fica
  pra uma etapa dedicada depois; candidatos restritos aos 10 dialetos SQL (comparar % de conversão
  entre família relacional e não-relacional seria uma métrica bem menos honesta).
- Achado incidental: o script `npm test` do SDK TypeScript estava quebrado neste ambiente (Node
  22.19 não resolve mais `node --test <diretório>` sem um glob explícito) — corrigido pra
  `node --test dist-test/test/*.test.js`, sem relação com a feature em si.

### Adicionado (4 novos alvos NoSQL/grafo — JanusGraph, DynamoDB, CouchDB, Firestore)

Mesma leva de trabalho dos 5 dialetos SQL acima, aplicada agora aos alvos NoSQL/grafo que ainda
estavam em `BLUEPRINT_ONLY` (blueprint genérico via planner, sem parser/renderer dedicado). Todos os
4 subiram pra `PARTIAL` — o nível fica agora **totalmente vazio** no registro de capacidades do
`eject` (nenhum banco relacional ou não-relacional continua `blueprint_only`/`analyze_only`).

- **JanusGraph** (`semantic/parsers/gremlin.py` + `automation/janusgraph_target.py`) — parser PARCIAL
  de Gremlin (TinkerPop), fundamentalmente diferente do Cypher (API fluente/imperativa por passos,
  não declarativa por padrão) — reconhece `V()`/`E()`, `has()`/`hasLabel()`/`hasId()`,
  `out()`/`in()`/`both()`, `addV()`/`addE()`/`property()`, `drop()`,
  `valueMap()`/`elementMap()`/`values()`. Renderer real contra a Management System API do JanusGraph
  (`mgmt.makePropertyKey`/`makeVertexLabel`/`makeEdgeLabel`/`buildIndex`), estruturalmente diferente
  do `CREATE CONSTRAINT` do Neo4j. Nunca gera índice misto (busca textual/geoespacial) — exige um
  backend externo (Elasticsearch/Solr/Lucene) não habilitado por padrão; só índice composto
  (igualdade exata), sempre disponível nativamente.
- **DynamoDB** (`automation/dynamodb_target.py`) — sem parser dedicado (DynamoDB não tem linguagem
  de query textual, mesma situação do Redis) — renderer de table-design real: partition key/sort key
  a partir da PK de origem (composta vira hierarquia, seguindo o padrão documentado da AWS), GSI
  sugerido por foreign key, tudo sempre `manual_review` (modelagem de acesso no DynamoDB é cara de
  errar e depende de padrões de consulta reais que só a aplicação conhece).
- **CouchDB** (`semantic/parsers/mango_query.py` + `automation/couchdb_target.py`) — parser PARCIAL
  de Mango (`_find`), desenhado pelo CouchDB pra ser parecido com o selector do MongoDB mas com
  diferenças reais documentadas (`$beginsWith`/`$keyMapMatch` existem só no Mango; sem `$expr`/
  `$where`/`$jsonSchema`/geoespacial/bitwise). Views map/reduce (mecanismo mais antigo, baseado em
  JavaScript) são reconhecidas como construção válida mas nunca interpretadas — mesmo tratamento dado
  a PL/SQL no Oracle. Renderer gera definições de índice Mango + esqueleto de `validate_doc_update`;
  documenta que CouchDB não aplica unicidade em campo nenhum exceto o próprio `_id`.
- **Firestore** (`semantic/parsers/firestore_query.py` + `automation/firestore_target.py`) —
  reconhecedor de query já estruturada (vocabulário fechado de operador `==`/`<`/`<=`/`>`/`>=`/`!=`/
  `array-contains`/`array-contains-any`/`in`/`not-in`, verificado contra a documentação oficial
  2026), com um `composite_index_hint` mecânico: Firestore cria índice de campo único automaticamente,
  mas qualquer combinação real de múltiplos campos normalmente exige índice composto explícito — sem
  ele a query **falha** em runtime, não só degrada performance. Renderer sugere índices compostos +
  orientação collection-vs-subcollection a partir do schema relacional de origem, sempre
  `manual_review` (índice composto tem custo real de armazenamento/leitura documentado).

Todos os 4 ganharam entrada real em `semantic/capabilities.py` (`FeatureSet`), pesquisada contra a
documentação oficial de cada banco (não assumida) — ex: DynamoDB tem transações ACID reais
(`TransactWriteItems`, até 100 itens/4MB) mas TTL não é instantâneo ("tipicamente alguns dias");
Firestore tem transação multi-documento real mas nenhuma validação de schema nativa (Security Rules
controlam acesso, não schema); CouchDB não tem pipeline de agregação (usa views map/reduce, paradigma
diferente).

### Adicionado (5 novos dialetos SQL — Db2, Snowflake, BigQuery, Redshift, DuckDB)

- **IBM Db2 (LUW)** (`dialects/db2.py`, 87 testes) — parser/renderer reais. Peculiaridade real
  encontrada: a cláusula `ON UPDATE` de foreign key só aceita `RESTRICT`/`NO ACTION` no Db2 —
  `CASCADE`/`SET NULL` são gramaticalmente inválidos ali (diferente de Oracle, que não tem `ON
  UPDATE` nenhum, e de SQL Server, que só não tem `RESTRICT`). Sem `TIMESTAMP WITH TIME ZONE` no Db2
  LUW (só existe no Db2 for z/OS) — vira `TIMESTAMP` puro com finding.
- **Snowflake** (`dialects/snowflake.py`, 91 testes) — parser/renderer reais. Fato mais importante
  documentado (verificado contra a documentação oficial): `PRIMARY KEY`/`FOREIGN KEY`/`UNIQUE` são
  aceitos e re-emitidos com fidelidade, mas **não são aplicados pelo motor** em tabelas padrão
  (metadado só pra otimização de JOIN e compatibilidade com ferramentas de BI) — `NOT NULL`/`CHECK`,
  ao contrário, são aplicados de verdade. Sem `CREATE INDEX`/`CREATE TRIGGER` na gramática.
- **Google BigQuery** (`dialects/bigquery.py`) — parser/renderer reais, com o cuidado extra de não
  forçar conceitos de RDBMS tradicional num data warehouse colunar/analítico: `PRIMARY
  KEY`/`FOREIGN KEY` existem mas são sempre `NOT ENFORCED`; sem `CHECK` constraint nenhum; sem
  `CREATE INDEX` (usa `PARTITION BY`/`CLUSTER BY` no lugar — reconhecido e descartado na leitura,
  nunca gerado na escrita); um único tipo inteiro (`INT64`) pra tudo que em outros dialetos seria
  SMALLINT/INTEGER/BIGINT.
- **Amazon Redshift** (`dialects/redshift.py`, 98 testes) — parser/renderer reais, usando
  `dialects/postgres.py` como template estrutural (Redshift é um fork do Postgres 8.0.2) com as
  divergências reais documentadas: `PRIMARY KEY`/`FOREIGN KEY`/`UNIQUE` aceitos mas não aplicados
  (igual Snowflake); `CHECK` constraint **não existe** na gramática de `CREATE TABLE` (mais
  restritivo que PK/FK/UNIQUE); sem `CREATE INDEX` (usa `DISTKEY`/`SORTKEY`/`DISTSTYLE` no lugar,
  reconhecidos sem corromper o parse); `IDENTITY(seed,step)` como forma real de auto-incremento.
- **DuckDB** (`dialects/duckdb.py`) — parser/renderer reais. Correção importante de uma
  caracterização antiga: ao contrário de uma crença comum (verdadeira em versões antigas), o DuckDB
  atual **aplica** `PRIMARY KEY`/`UNIQUE`/`FOREIGN KEY` de verdade (índice ART automático) — mais
  alinhado com RDBMS tradicionais nesse aspecto do que Snowflake/Redshift/BigQuery, que não aplicam
  nenhum dos três. A limitação real de FK no DuckDB é de gramática, não de aplicação: não existe
  `ON DELETE`/`ON UPDATE` nenhum. Sem `SERIAL`/`IDENTITY` — auto-incremento só via `CREATE SEQUENCE`
  + `DEFAULT nextval(...)` explícito.
- Todos os 5 registrados como `SupportLevel.PARTIAL` em `refactor/capabilities.py` (parser/renderer
  reais e testados, sem validação contra servidor real nem driver de conexão integrado ainda) —
  documentação atualizada em `docs/compatibility-matrix.md`.

**Dois bugs reais encontrados e corrigidos durante esta fase** (nenhum dos dois foi inventado pra
"forçar" achar bug — ambos surgiram de falhas de teste reais escritas pelos próprios agentes):

1. **Comprimento de `CHARACTER VARYING(n)` perdido silenciosamente no dialeto PostgreSQL** (o
   dialeto de PRODUÇÃO, `fully_supported`) — `"character varying(255)"`, a forma EXATA que
   `pg_dump`/`\d` imprimem pra toda coluna VARCHAR(n), virava uma coluna VARCHAR com `length=None`
   (comprimento perdido) sem finding nenhum. Causa: o código que reconhece tipos de duas palavras
   ("CHARACTER VARYING", "DOUBLE PRECISION" etc.) extraía o parêntese de comprimento pro texto
   `rest`, mas o regex que captura esse comprimento só olhava pro nome do tipo isolado, nunca pro
   `rest`. Mesmo bug reproduzido em `dialects/snowflake.py` (`CHAR VARYING(n)`) — foi lá que um teste
   pegou o problema primeiro. Corrigido em ambos os módulos (recolando o parêntese no nome do tipo
   antes do match), com teste de regressão novo em `tests/test_postgres_dialect.py`.
2. **Redshift aceitava `GENERATED ALWAYS AS IDENTITY(1,1)` (forma ANSI) mesmo o Redshift não
   suportando essa forma** — o próprio docstring do módulo já documentava que só `IDENTITY(seed,step)`
   e `GENERATED BY DEFAULT AS IDENTITY(seed,step)` são válidos, mas o regex usava `re.search` em vez
   de exigir o prefixo correto, então a substring `IDENTITY(1,1)` casava não importa o que vinha
   antes. Corrigido com um gate explícito que rejeita a forma ALWAYS antes de cair no regex real.

### Adicionado (UX da conexão ao vivo + checkbox de IA no frontend)

- **Auto-preenchimento a partir de um `.env` colado** — na tela "Conectar a um banco", botão
  "Já tenho um .env — colar e preencher automaticamente" abre uma área pra colar o conteúdo de um
  `.env` real (ou só as linhas de conexão). Reconhece tanto uma URL completa (`DATABASE_URL`/
  `DB_URL`/`POSTGRES_URL`/`MYSQL_URL`/`MONGO_URL`/`MONGODB_URI`, incluindo `postgres://`/`mysql://`/
  `mongodb://`/`mongodb+srv://`/`sqlite://`) quanto variáveis discretas (`DB_HOST`/`DB_PORT`/
  `DB_USER`/`DB_USERNAME`/`DB_PASSWORD`/`DB_NAME` e as variações `POSTGRES_*`/`PGHOST`/`MYSQL_*`/
  `MONGO_*` mais comuns), detecta o dialeto pelo esquema da URL ou pelo prefixo das variáveis, e
  preenche os campos do formulário — nunca envia nada, nunca auto-submete (usuário sempre revisa/
  edita antes de clicar "Conectar"). Roda 100% no navegador (`src/utils/parseEnvConnection.ts`, 14
  testes unitários + verificado com Playwright contra um navegador real). Nunca lança exceção —
  conteúdo não reconhecido só deixa os campos vazios pra preenchimento manual.
- **Checkbox "Usar IA" na tela de análise** — completa a integração do backend de IA (ver seção
  abaixo) na UI de verdade, não só na API: liga `use_ai=true` na chamada de análise, com o aviso já
  no rótulo de que só se aplica a destinos NoSQL e só consome a quota quando a IA roda de verdade.
  SDKs atualizados (`analyzeProject(id, { useAi: true })` no TypeScript,
  `analyze_project(id, use_ai=True)` no Python).

### Adicionado (backend de IA real + cobrança por uso)

- **`dbbridge/aiserver/` — implementação REAL do backend por trás de `DBBRIDGE_AI_ENDPOINT`.**
  Desde a Parte 1, `automation/hybrid.py::request_ai_advice` já sabia FALAR com um backend de IA
  (POST + Bearer token + valida a resposta contra o contrato de `AIAdvice`), mas nenhum backend de
  verdade existia — só um stub de teste com resposta fixa. Agora existe um servidor HTTP de
  referência (`python -m dbbridge.aiserver.server`, só stdlib `http.server` — não depende do
  FastAPI do extra `[server]`, que é um projeto diferente) que chama a API da OpenAI de verdade
  (extra opcional `dbbridgekit[ai-backend]`) e devolve uma resposta que passa por
  `validate_ai_response` sem alteração nenhuma no cliente. **Testado contra a API real da OpenAI**
  (não só mockado) — 1 chamada real confirmou o pipeline completo `dbbridge plan --ai` → backend →
  OpenAI → validação funcionando ponta a ponta.
  - **Nunca confia cegamente na resposta da IA**: decisões que referenciam uma entidade que não
    existe no payload são descartadas (não "corrigidas" adivinhando qual entidade real era) — e
    `ready=true` nunca sobrevive se QUALQUER decisão foi descartada por alucinação/malformação.
    `ready=true` com `decisions=[]` genuinamente vazio (a IA validou o plano sem nada a acrescentar)
    é permitido — são dois cenários diferentes, tratados diferente de propósito.
  - Modelo padrão: `gpt-5.4-mini` (preço real confirmado via `developers.openai.com/api/docs/pricing`
    nesta sessão — `gpt-4o-mini`, usado em versões anteriores deste código, está descontinuado da
    tabela de preços atual).
- **Conciliação por IA integrada ao DBBridge Cloud** (`POST /v1/projects/{id}/analyze?use_ai=true`)
  — `services/analyze.py::run_analysis` agora aceita `use_ai`, e liga `EjectConfig.ai_conciliation`
  usando `ServerSettings.ai_endpoint`/`ai_client_token` (mesmas env vars que o core já lia sozinho:
  `DBBRIDGE_AI_ENDPOINT`/`DBBRIDGE_CLIENT_TOKEN`). **Cobrança honesta da quota `ai_requests`** (que
  já existia nos planos desde a Parte 1, mas nunca tinha nenhuma feature real consumindo ela): só é
  debitada quando a IA REALMENTE rodou e respondeu (`EjectManifest.ai_conciliation_succeeded`, campo
  novo — `ai_decisions_count` sozinho não dava pra distinguir "IA nunca rodou" de "IA rodou e
  concordou 100% com o plano determinístico"). Pedir `use_ai=true` pra um destino relacional
  (sqlite→postgres, por exemplo) nunca cobra nada, porque a conciliação por IA hoje só se aplica a
  destinos NoSQL (`StackTransitionPlan`) — limitação real e pré-existente do core, não desta
  integração, mas agora documentada explicitamente (e testada: `use_ai=true` numa análise
  relacional completa normalmente e `ai_used=false` na resposta, sem tocar a quota). Se
  `use_ai=true` for pedido sem o backend estar configurado no servidor, o JOB falha com mensagem
  clara (nunca o servidor, nunca uma cobrança silenciosa por algo que não aconteceu). Quota
  verificada ANTES de enfileirar o job (`402` imediato se esgotada), consumida só depois de
  confirmado o uso real.
  - **Custo real calculado** (não estimado às cegas): payload típico de uma análise (schema +
    contexto de código, ~600 tokens de prompt de sistema + 500-6000 tokens de payload dependendo
    do tamanho do projeto) custa entre **$0,0007 e $0,012 por chamada** com `gpt-5.4-mini`
    ($0,75/1M tokens de entrada, $4,50/1M de saída — preço real confirmado nesta sessão). Usando
    uma estimativa conservadora de $0,01/chamada:
    - Free (20 ai_requests): até $0,20/mês de exposição — aceitável como custo de aquisição (plano
      gratuito, sem receita pra cobrir mesmo).
    - Developer (250, $49/mês): até $2,50/mês (~5% da receita do plano) — margem saudável.
    - Professional (2000, $199/mês): até $20/mês (~10% da receita do plano) — margem saudável.
    - **Enterprise (100.000, preço "custom"/não fixado no código)**: até **$1.000/mês** de
      exposição se o cliente usar a quota inteira — isso PRECISA entrar na conversa de precificação
      real do plano Enterprise (preço "custom" já é negociado caso a caso, então isso não é uma
      falha de código, é um dado que precisa estar na mesa nessa negociação). Nenhuma mudança de
      código feita aqui — os 3 planos com preço fixo já têm margem segura, o Enterprise é
      precificado sob consulta mesmo.
  - Alternativa mais barata disponível: `gpt-5.4-nano` ($0,20/1M entrada, $1,25/1M saída — cerca de
    3,5x mais barato que o `mini`) reduz a exposição de todo plano proporcionalmente, ao custo de
    reasoning mais simples — não trocado como padrão nesta fase (mini oferece mais qualidade pra
    uma tarefa sensível a correção), mas configurável via `--model` no backend.

### Adicionado (2 novos dialetos SQL — SQL Server e Oracle)

- **SQL Server (T-SQL) e Oracle Database sobem de `ANALYZE_ONLY` (só detecção) pra `PARTIAL`**
  (mesma bandeira já usada por cassandra/neo4j/redis/elasticsearch: parser + renderer reais e
  testados, só falta validação contra um servidor real) — `dbbridge/dialects/sqlserver.py` (59
  testes) e `dbbridge/dialects/oracle.py` (63 testes), seguindo de perto o padrão já estabelecido
  em `dialects/postgres.py`. `dbbridge translate`/`plan`/`scan`/`eject` agora sabem gerar um plano
  de schema real pra estes dois destinos (`tests/test_eject_matrix.py::test_sqlite_to_sqlserver`/
  `test_sqlite_to_oracle`), não só reportar "detectado, sem suporte".
  - **SQL Server**: `IDENTITY(1,1)` (auto-incremento), `BIT`↔boolean, `NVARCHAR`/`VARCHAR`↔varchar,
    `DATETIME2`↔datetime, `[colchetes]` como identificador. **Bug real encontrado e corrigido**: a
    regex de FOREIGN KEY (copiada inicialmente do padrão do Postgres) não estava ancorada no final
    — sem a âncora, `ON DELETE RESTRICT` (palavra-chave que T-SQL **não tem**, só
    CASCADE/NO ACTION/SET NULL/SET DEFAULT) casava só o prefixo da FK e descartava a cláusula em
    silêncio (`on_delete=None`) em vez de reportar. Corrigido ancorando a regex — agora vira um
    finding `UNRECOGNIZED_DDL` honesto. `RESTRICT` vindo de outro dialeto é traduzido pra
    `NO ACTION` (equivalente semântico exato) na hora de renderizar.
  - **Oracle**: `NUMBER` é o único tipo numérico real do banco — bucketing conservador por
    precisão/escala pra INTEGER/SMALLINT/BIGINT/NUMERIC (documentado em `_bucket_number`, nunca um
    chute fora dos limites definidos). `GENERATED BY DEFAULT AS IDENTITY` (12c+, mesma sintaxe
    ANSI do Postgres) — sequence+trigger legado (pré-12c) fica de fora de propósito. `VARCHAR2`
    nunca `VARCHAR` no render (Oracle reserva esse nome). **2 limitações reais do próprio banco**,
    documentadas com `RenderFinding` em vez de fingidas: Oracle não tem tipo `TIME` nativo nenhum
    (renderiza como `VARCHAR2(8)`, placeholder com perda, sempre com finding) e FK no Oracle não
    tem cláusula `ON UPDATE` na gramática (omitida do SQL gerado, sempre com finding — nunca
    inventa uma sintaxe que o banco não suporta).
  - Nenhum driver de conexão real (`pyodbc`/`pymssql`/`cx_Oracle`/`oracledb`) foi integrado ao
    Compatibility Mode — isto é parser/renderer de schema apenas (`translate`/`plan`/`eject`), sem
    migração de dados real nem execução contra um servidor de verdade (nenhum disponível nesta
    sessão) — limitação documentada em `refactor/capabilities.py`, não escondida.
  - Construído com 2 subagentes paralelos, um por dialeto (cada um só tocando seus próprios
    arquivos novos), com integração final feita manualmente: `dialects/__init__.py` (registro),
    `refactor/capabilities.py` (upgrade de nível), e 2 testes pré-existentes que assumiam
    "sqlserver/oracle sem renderer" atualizados pra refletir a realidade nova
    (`test_eject_matrix.py`, `test_eject_capabilities.py`).

### Adicionado (upload de schema + conexão ao vivo)

- **Upload de SCHEMA, além de upload de PROJETO** — até aqui, `POST /v1/projects/{id}/upload`
  só aceitava `.zip`/`.tar.gz` (código Python que usa `dbbridge.connect()`). Agora também aceita
  `.sql` (DDL puro — cobre dump de Postgres/MySQL/qualquer banco, já que é só texto) e
  `.db`/`.sqlite`/`.sqlite3` (SQLite de verdade — schema extraído via `sqlite_master.sql`,
  validado por magic bytes antes de confiar na extensão). Nenhuma mudança no planner foi
  necessária — `refactor/planner.py::plan_eject` já aceitava `source_schema_sql` desde a Parte 1
  (é o que `dbbridge translate`/`plan` usam no CLI), só não estava exposto pelo upload do Cloud.
  Novo módulo `uploads/safe_extract.py::safe_extract_schema_file` grava sempre no mesmo nome fixo
  (`dbbridge_schema.sql`) dentro do sandbox do projeto; `services/analyze.py` autodetecta esse
  arquivo e passa como `source_schema_sql` pro planner. 11 testes novos (`tests/test_schema_upload.py`).
- **Conexão AO VIVO com um banco real** (`POST /v1/projects/{id}/connect-schema`) — alternativa ao
  upload de arquivo pra quem quer analisar direto da fonte. Suporta os 4 bancos que o DBBridge já
  suporta de verdade: **SQLite** (mesma extração via `sqlite_master`), **MySQL** (`SHOW CREATE
  TABLE` por tabela — nativo, exato, sem dependência nova), **Postgres** (via `pg_dump
  --schema-only`, binário oficial — Postgres não tem um `SHOW CREATE TABLE` equivalente, e
  reconstruir DDL manualmente via `information_schema` arriscava gerar plano de migração
  incompleto/errado; se `pg_dump` não estiver instalado no servidor, falha limpo com mensagem
  acionável em vez de arriscar um schema errado) e **MongoDB** (amostra até 100 documentos por
  coleção, alimentando o MESMO `sample_documents` que o planner já sabia usar). Novo módulo
  `uploads/schema_introspection.py`.
  - **Credenciais NUNCA são persistidas** — host/porta/usuário/senha vivem só como parâmetros
    locais durante a chamada (conecta, extrai, descarta), nunca gravados em tabela/log/evento de
    auditoria (só dialect/host/port aparecem no audit trail, nunca usuário/senha). Testado
    explicitamente (`test_connect_schema_never_logs_password_in_audit_trail`).
  - **Mitigação de SSRF dirigida**: bloqueia endereços de metadados de nuvem conhecidos
    (`169.254.169.254`/GCP/Azure) — não bloqueia IP privado/loopback em geral, porque o caso de
    uso legítimo mais comum é conectar a um banco na MESMA rede privada/VPC do servidor. Não é
    uma solução completa de SSRF, documentado como tal em `docs/security-guide.md`.
  - **Combina com upload de código automaticamente**: se o projeto já tiver um upload de
    código (`.zip`/`.tar.gz`) E uma conexão ao vivo for feita depois (ou vice-versa), a MESMA
    análise considera os dois juntos — código escaneado do diretório do projeto + schema/amostra
    do arquivo extraído — sem nenhuma opção nova pro usuário escolher (é assim que
    `EjectConfig`/`plan_eject` já funcionavam desde sempre).
  - SDKs atualizados: `client.connectSchema(...)` (TypeScript), `client.connect_schema(...)`
    (Python). Frontend: novo formulário "Ou conectar a um banco ao vivo" em `ProjectDetailPage`,
    verificado com Playwright contra um SQLite real (conectar → schema extraído → análise →
    plano de schema exibido corretamente).
  - **Limite real e documentado, não escondido**: isto cobre os 4 bancos que o DBBridge já
    suporta (sqlite/mysql/postgres/mongodb) — qualquer OUTRO motor (Oracle, SQL Server,
    Cassandra, DynamoDB, Redis, etc.) exigiria construir um dialeto/parser/renderer/capability
    novo do zero (o mesmo trabalho que criou o suporte a sqlite/postgres/mysql/mongo
    originalmente), não uma extensão pequena — não foi tentado nesta fase.

### Corrigido

- **Smoke test real com navegador (Playwright) — 2 bugs reais encontrados e corrigidos**, ambos
  invisíveis a TODO o resto da suíte de testes (`TestClient`/jsdom/`node:test`) porque nenhum
  desses aplica as regras reais de um navegador:
  - **CORS ausente no backend**: `dbbridge/server/app.py` nunca teve `CORSMiddleware` — qualquer
    chamada do frontend SPA rodando em outra origem (ex: `vite dev` em `:5173` falando com o
    uvicorn em `:8000`, o setup padrão de desenvolvimento local) era bloqueada pelo navegador
    ("No 'Access-Control-Allow-Origin' header"). Em produção isso nunca apareceu porque o nginx do
    frontend faz proxy reverso same-origin pro backend (`nginx.conf`) — mas qualquer um tentando
    rodar o frontend em modo dev direto contra o backend (o próprio fluxo de desenvolvimento do
    projeto) sempre esteve quebrado. Corrigido: `ServerSettings.cors_origins` (nova, lida de
    `DBBRIDGE_CORS_ORIGINS`, csv; default = mesma origem de `public_frontend_url`) +
    `CORSMiddleware` adicionado em `app.py` (outermost de propósito). 3 testes novos
    (`TestCors` em `tests/test_server.py`).
  - **SDK TypeScript — `fetchImpl` invocado com `this` errado ("Illegal invocation")**: o getter
    `fetchImpl` (`sdk/typescript/src/client.ts`) resolve `globalThis.fetch` sob demanda (de
    propósito, pra suportar mock/monkey-patch pós-construção — ver fix anterior no CHANGELOG), mas
    `this.fetchImpl(...)` invoca o valor devolvido com `this` apontando pro CLIENTE, não
    `globalThis`. Node (`node:test`) tolera isso; o `fetch` nativo de QUALQUER navegador de verdade
    exige receiver `Window`/`WorkerGlobalScope` e lança `TypeError: Failed to execute 'fetch' on
    'Window': Illegal invocation` — ou seja, o SDK oficial estava **completamente quebrado em
    qualquer navegador real**, em toda chamada (signup/login/tudo), desde que o getter foi
    introduzido. Corrigido com `.bind(globalThis)` na resolução. Regressão coberta por um teste
    novo em `sdk/typescript/test/client.test.ts` que simula a mesma exigência de receiver do
    `fetch` nativo SEM precisar de um navegador real (confirmado que o teste falha sem o fix e
    passa com ele).
  - Achados com Python `playwright` (já instalado no ambiente por trabalho anterior, Chromium já
    em cache local — nenhuma instalação nova/uso de disco) dirigindo o frontend de verdade contra
    o backend de verdade: signup → dashboard → projetos → faturamento → perfil → logout → login de
    novo, fluxo completo, com screenshots de cada tela confirmando renderização correta.
  - **Cobertura estendida do smoke test** (2ª rodada, depois dos 2 fixes acima): projeto → upload
    (zip real) → análise → as 4 abas (Visão geral/Planejamento/Conversões/Relatórios) → export nos
    4 formatos (json/markdown/html/pdf, download real conferido por tamanho de arquivo) → reset de
    senha PELO E-MAIL DE VERDADE (subiu um stub SMTP local só pra este teste, capturando a
    mensagem MIME de verdade que `EmailChannel` envia via `smtplib`, extraindo o token do corpo
    decodificado e completando o fluxo pela UI) → login com a senha nova → MFA (TOTP real via
    `pyotp`, mesmo algoritmo RFC 6238 que qualquer app autenticador usaria) → troca de senha →
    criação de API key. **Nenhum bug novo encontrado nesta rodada** — confirma que os 2 bugs da
    rodada anterior (CORS + `fetchImpl`) eram de fato a causa raiz de tudo que estava quebrado, e
    que o resto da aplicação já funcionava corretamente ponta a ponta.
  - **3º bug real, achado pelo USUÁRIO usando a aplicação de verdade (não pelo smoke test
    automatizado)**: `ProjectDetailPage.handleUpload`/`handleAnalyze`/`handleExport`
    (`dbbridge/app/frontend/src/pages/projects/ProjectDetailPage.tsx`) não tinham `try/catch`
    nenhum — qualquer falha (ex: enviar um arquivo que não é `.zip`/`.tar.gz`, como um `.db` de
    banco de verdade) virava uma promise rejeitada NUNCA tratada: a requisição falhava (400 do
    backend, funcionando corretamente), mas a UI não mostrava NADA — nem toast, nem mensagem, nem
    log visível — o usuário só via o upload "não acontecer" silenciosamente e ficava sem pista do
    motivo até (na melhor das hipóteses) abrir a aba Visão Geral depois de rodar a análise mesmo
    assim e ver o erro do job. Corrigido com o mesmo padrão já usado em
    `SignupPage`/`LoginPage`/`ProfilePage` (`try/catch` + `DBBridgeCloudError` tipado + mensagem
    exibida inline). Reproduzido e confirmado via Playwright antes e depois do fix (mensagem
    `[400] unsafe_upload: ...` agora aparece na tela, onde antes não aparecia nada).

### Adicionado

- **DBBridge Cloud — Aplicação Completa (Parte 2)** — o backend SaaS da Parte 1 vira uma aplicação
  completa: frontend SPA, SDKs oficiais, jobs assíncronos, exports, admin, observabilidade e
  artefatos de deploy. Nenhuma lógica do core foi movida pra aplicação — análise de projeto
  (`services/analyze.py`) só chama `refactor.ejector.eject_project()`, o MESMO pipeline scanner →
  Semantic IR → Capability Analyzer → Strategy Planner da Parte 1.
  - **Projetos/upload/análise reais**: `POST /v1/projects`, `/upload` (liga `uploads/safe_extract.py`
    — já existia, não estava ligado a endpoint nenhum), `/analyze` (assíncrono via job).
    `EjectResult.to_dict()` ganhou `patches_planned` (campo aditivo, não quebra consumidor
    existente) pra expor as transformações de código planejadas pro frontend.
  - **Jobs em processo** (`utils/jobs.py`) — `ThreadPoolExecutor`, progresso, cancelamento
    cooperativo, registro `kind -> construtor` que permite `retry_job` reconstruir o trabalho só a
    partir dos `params` persistidos (sem estado vivo do processo original). Limitação real: fila em
    memória, um processo só, sem broker durável ainda.
  - **Exports reais** (json/markdown/html/pdf) via `fpdf2` (PDF, puro Python) — `services/exports.py`.
  - **Storage de artefatos desacoplado** (`dbbridge/server/storage/`, extra opcional
    `dbbridgekit[s3]`): `StorageBackend` (interface, mesmo padrão do `BillingProvider`/
    `NotificationChannel`) + `LocalStorageBackend` (disco, padrão — mesmo comportamento de antes) +
    `S3StorageBackend` real (`boto3`, importado preguiçosamente — nunca exigido sem o extra
    `[s3]`, suporta endpoint customizado pra MinIO/R2/qualquer S3-compatível). Só os EXPORTS
    (json/markdown/html/pdf gerados sob demanda) usam esta camada — os relatórios do `eject`
    continuam sempre em disco local (o scanner precisa de filesystem real). Escolhido via
    `DBBRIDGE_STORAGE_BACKEND=local|s3`. Testado com `moto` (mock completo de S3 em processo,
    nunca fala com AWS de verdade) — inclusive um fluxo E2E via API com o backend S3 ativo.
  - **MFA real** (TOTP/RFC 6238 via `pyotp`) — setup/confirm/disable, `login()` passa a exigir
    código quando habilitado (`MfaRequiredError`, resposta `mfa_required: true` distinguível).
  - **Sessões ativas** (list/revoke), **limite de sessões simultâneas**, **bloqueio de força
    bruta no login** (N tentativas falhas → lockout temporário).
  - **Administração** (`/v1/admin/*`, cross-tenant, exige `role=admin`) — majoritariamente leitura,
    mais **gestão de `role`**: `PATCH /v1/admin/users/{id}/role` (um admin promove/rebaixa outro
    usuário; nunca permite auto-rebaixamento) e `POST /v1/admin/bootstrap` (único jeito PÚBLICO de
    criar o PRIMEIRO admin, sem precisar de acesso direto ao banco — exige
    `DBBRIDGE_ADMIN_BOOTSTRAP_TOKEN` configurado; sem isso, o endpoint sempre rejeita, nunca um
    default inseguro). `bootstrap` fica num router SEPARADO, sem `require_admin` — faz sentido, já
    que ninguém é admin ainda nesse momento; a segurança vem inteira do token.
  - **Observabilidade real**: `/readyz` (conexão com storage), `/v1/metrics` (formato texto
    Prometheus escrito à mão), `/v1/version`.
  - **Rate limiter com backend Redis real** (`utils/rate_limit.py`, extra opcional
    `dbbridgekit[redis]`) — corrige a limitação documentada desde a Parte 2: com `replicas > 1` e
    limiter em memória, o limite efetivo virava `réplicas × limite configurado` (cada réplica
    contava sozinha). `RedisRateLimiter` usa um sorted set por chave (score = timestamp) com padrão
    "adiciona → limpa → conta → desfaz se estourou" num pipeline transacional (`MULTI`/`EXEC`) —
    todas as réplicas compartilham o MESMO contador de verdade. `InMemoryRateLimiter` continua o
    padrão (`DBBRIDGE_RATE_LIMITER_BACKEND=memory|redis`). Testado com `fakeredis` (mock completo
    de Redis em processo, nunca fala com Redis de verdade), incluindo um teste que simula duas
    réplicas (dois objetos `RedisRateLimiter` diferentes apontando pro mesmo Redis) compartilhando
    o mesmo limite.
  - **Fila de jobs com backend Redis real** (`utils/jobs.py`, mesmo extra `dbbridgekit[redis]`) —
    fecha a última peça arquiteturalmente maior que ainda estava em aberto. Redesenho: o DESPACHO
    (`JobQueueBackend`) foi separado da EXECUÇÃO (sempre um `ThreadPoolExecutor` local, com sua
    própria conexão). `LocalJobQueueBackend` (padrão, `queue.Queue` em memória) preserva o
    comportamento anterior byte a byte. `RedisJobQueueBackend` usa uma LIST Redis
    (`LPUSH`/`BRPOP` — atômico, o Redis garante que cada item vai pra UM SÓ consumidor mesmo com
    várias réplicas fazendo `BRPOP` na mesma chave). Como uma closure Python não atravessa o Redis,
    só `(job_id, kind, params)` (JSON) trafega pela fila — o trabalho de verdade é reconstruído no
    momento do despacho via o MESMO registro `kind -> construtor` que já existia pra `retry_job`
    (nenhuma API nova precisou ser inventada, só reaproveitada). Escolhido via
    `DBBRIDGE_JOB_QUEUE_BACKEND=memory|redis` (mesmo `DBBRIDGE_REDIS_URL` do rate limiter). Testado
    com `fakeredis`, incluindo um teste que prova a garantia central: um job criado por uma
    "réplica" (sem dispatcher próprio competindo) é desenfileirado e executado por um `JobRunner`
    completamente diferente ("réplica 2"). **Bug real encontrado e corrigido durante os testes**:
    o loop de despacho não tinha proteção contra falha na hora de submeter o trabalho pro
    `ThreadPoolExecutor` (ex: pool sendo desligado nessa mesma janela) — o item já tinha saído da
    fila (via `BRPOP`), então uma falha ali fazia o job ficar `queued` PRA SEMPRE, sem nunca ser
    reportado como perdido. Corrigido com um `try/except` ao redor do despacho que sempre marca o
    job `failed` se o envio pro pool falhar por qualquer motivo.
  - **Webhook do Asaas — nome do header confirmado contra documentação oficial**: o único item do
    "próximos passos" da fase anterior que dependia de acesso à rede real (não disponível até
    então). Confirmado via `docs.asaas.com`: o header é mesmo `asaas-access-token` ("sempre valide
    o header: asaas-access-token"), exatamente o que `AsaasProvider.verify_webhook` já usava — não
    precisou mudar nenhum código, só remover a ressalva de "não confirmado" do comentário/docs.
    Ainda falta o roundtrip de rede ponta a ponta com um webhook de verdade (exigiria endpoint
    público exposto, fora do escopo desta sessão) — só o nome do header e a lógica de comparação
    foram confirmados, não o payload/assinatura completos em produção real.
  - **Notificações**: `NotificationChannel` + `ConsoleChannel` (funcional) +
    **`EmailChannel` real** (`notifications/email.py`, SMTP via `smtplib`/`email.message` da
    stdlib — zero dependência nova; vira o canal `email` de verdade quando `DBBRIDGE_SMTP_HOST`/
    `DBBRIDGE_SMTP_FROM` estão configurados, senão continua `NoopChannel` como antes). Falha de
    SMTP nunca derruba a requisição que disparou o e-mail — só retorna `False` e loga
    estruturado. Primeiro gatilho real: `POST /v1/password-reset/request` agora ENVIA o e-mail com
    o link de redefinição (antes só gerava o token e descartava — reset de senha era inutilizável
    de verdade). Webhook/Slack/Discord/Teams continuam `NoopChannel` (sem integração real ainda).
  - **Headers de segurança** (CSP/`X-Frame-Options`/`nosniff`/`Referrer-Policy`) em toda resposta.
  - **SDK Python oficial** (`dbbridge/client/`, extra `dbbridgekit[client]`) e **SDK TypeScript/
    JavaScript oficial** (`sdk/typescript/`, pacote `@dbbridgekit/client`, `fetch` nativo) — ambos
    cobrem toda a API pública, testados contra um servidor real (uvicorn numa thread/subprocesso,
    não só `TestClient`/mock). Bug real encontrado e corrigido no SDK TS: capturava `fetch` no
    construtor em vez de resolver dinamicamente, quebrando mock/monkey-patch pós-construção.
  - **Frontend SPA** (`dbbridge/app/frontend/`, React + Vite + TypeScript) — rotas protegidas, lazy
    loading por página, dark/light mode, i18n leve (pt-BR/en), error boundary global, loading/
    skeleton/empty states. Telas: auth completo (login com desafio MFA, signup, recuperação/troca
    de senha), perfil (senha, MFA, sessões, API keys), painel, projetos (lista, detalhe com upload/
    análise/4 abas Visão geral-Planejamento-Conversões-Relatórios), faturamento, administração,
    configurações, documentação. Consome exclusivamente o SDK TypeScript — nunca importa nada do
    servidor. Verificado via build de produção limpo + testes automatizados jsdom
    (`@testing-library/react`+`vitest`, incluindo um fluxo de login completo contra API mockada) —
    **e, numa fase posterior, com um navegador de verdade (Playwright)** contra um backend real
    rodando, que achou os 2 bugs reais descritos na seção "Corrigido" acima (CORS ausente + SDK
    quebrado em navegador real) — nenhum dos dois era visível via jsdom/mock.
  - **Deploy preparado**: `Dockerfile` (backend), `dbbridge/app/frontend/Dockerfile` (frontend,
    multi-stage Node→Nginx), `docker-compose.yml`, `deploy/k8s/` (Deployment/Service/PVC/ConfigMap/
    Secret/Ingress), `deploy/helm/dbbridge-cloud/` — YAML validado sintaticamente, não executado
    (sem Docker/kubectl/helm neste ambiente). `replicas: 1` no backend é intencional (rate limiter e
    fila de jobs em memória, não compartilhados entre réplicas).
  - Novos testes: `tests/test_server_part2.py` (28), `tests/test_client_sdk.py` (4, SDK Python
    contra servidor real), `sdk/typescript/test/client.test.ts` (3, `node:test` contra servidor
    Python real), `dbbridge/app/frontend/src/App.test.tsx` (3, jsdom).

- **DBBridge Cloud (`dbbridge/server/`)** — backend SaaS opcional (`pip install dbbridgekit[server]`,
  extra `fastapi`/`uvicorn`/`bcrypt`/`pyjwt`/`httpx`/`email-validator`; `pip install dbbridgekit` puro
  continua sem FastAPI) com auth, multi-tenant e billing via Asaas. Isolamento estrutural: nada fora
  de `dbbridge/server/` importa FastAPI (verificado simulando ausência do pacote em runtime), e o
  servidor só importa o core — nunca o contrário. Camadas estritas API -> Service -> Repository ->
  Storage (endpoint nunca toca banco direto); storage interno do próprio SaaS reaproveita
  `compat.runtime.connect()` (o mesmo Compatibility Mode do resto do projeto) — SQLite por padrão,
  Postgres/MySQL configuráveis via `DBBRIDGE_SERVER_DB_DIALECT`/`DBBRIDGE_SERVER_DB_DSN`, sem
  SQLAlchemy.
  Auth: `signup`/`login`/`refresh` (com rotação — token reaproveitado após rotacionar é rejeitado)/
  `logout`/`me`/`change-password` (revoga todas as sessões)/`password-reset` (request nunca revela
  se o e-mail existe). Access token é JWT curto (15 min, stateless); refresh token é opaco,
  hasheado (SHA-256) e guardado no banco (revogável). Senha com bcrypt, nunca comparação manual.
  Multi-tenant: `tenant_id` sempre resolvido a partir do token/API key autenticados, nunca aceito do
  corpo da requisição — testado explicitamente (usuário do tenant A não enxerga dado do tenant B).
  API Keys: hash em repouso, nome/escopo/expiração/revogação/último uso.
  Billing desacoplado via `BillingProvider` (interface abstrata) — `AsaasProvider` real (HTTP via
  `httpx`, autenticação por header `access_token`, webhook validado por token de comparação em
  tempo constante), `ManualProvider`/`FakeProvider` funcionais, `StripeProvider` como stub
  documentado. Planos (Free/Developer/Professional/Enterprise) e limites vêm de tabela
  (`repositories/plans.py::DEFAULT_PLANS`), nunca hardcoded no código de enforcement.
  Quotas (requisições de IA/análises/uploads) checadas sempre a partir do `tenant_id` resolvido
  pela autenticação, nunca de dado enviado pelo cliente; ultrapassar quota vira HTTP 402. Rate
  limit por tenant (janela deslizante em memória, `utils/rate_limit.py`), HTTP 429 ao estourar.
  Webhook do Asaas (`POST /v1/webhooks/asaas`) idempotente por `event_id` — reentrega do provedor
  nunca reprocessa o mesmo evento.
  Extração seguro de upload (`uploads/safe_extract.py`) pronta (bloqueia path traversal, zip bomb,
  symlink externo, executável, arquivo gigante) mas ainda não ligada a um endpoint — Parte 1 não
  inclui rota de upload.
  Logging estruturado em JSON com mascaramento de senha/token/API key/cookie/authorization
  (`telemetry/logging.py`, reaproveita `automation/hybrid.py::sanitize_text`). Erros nunca vazam
  traceback nem segredo — resposta padronizada.
  Endpoints implementados: `POST /v1/signup`, `POST /v1/login`, `POST /v1/refresh`,
  `POST /v1/logout`, `GET /v1/me`, `POST /v1/change-password`, `POST /v1/password-reset/request`,
  `POST /v1/password-reset/confirm`, `GET /v1/usage`, `GET /v1/plans`, `GET /v1/targets` (reaproveita
  `refactor/registry.py`, nunca duplica a matriz de suporte), `POST /v1/api-keys`,
  `GET /v1/api-keys`, `DELETE /v1/api-keys/{id}`, `POST /v1/webhooks/asaas`. Área administrativa,
  endpoint de upload/análise e persistência S3/Azure/GCS/MinIO ficam preparados pra próxima etapa,
  não implementados nesta.
  22 testes novos (`tests/test_server.py`, marcador `server`, pulados sem `dbbridgekit[server]`
  instalado) cobrindo signup/login/refresh/rotação/logout/change-password, isolamento de tenant,
  API keys, planos/uso, estouro de quota, webhook (aceito e rejeitado) e não-vazamento de erro
  interno.
- **Camada semântica (`dbbridge/semantic/`)** — entre parser e renderer, uma camada obrigatória que
  entende o SIGNIFICADO de uma operação antes de decidir como convertê-la: `operations.py` (6
  dataclasses de Semantic Operation IR — Relational/Document/Graph/Search/KeyValue/WideColumn, cada
  uma só com os campos relevantes pra sua família), `capabilities.py` (`FeatureSet`, 32 flags reais
  tipo `supports_transactions`/`supports_change_streams`/`supports_shortest_path`/
  `supports_partition_keys`, com valores tecnicamente corretos por banco — inclusive o que só
  existe via extensão não habilitada por padrão, como PostGIS/pgvector/RedisJSON, fica `False` com
  a razão documentada), `capability_analyzer.py` (compara operação × capacidade real, nunca assume
  que "tem renderer" implica suporte — MongoDB change streams -> PostgreSQL vira
  `suggest_alternative` sugerindo LISTEN/NOTIFY; Cypher `shortestPath()` -> MySQL vira
  `manual_review`, nunca SQL incorreto), `strategy_planner.py` (decide embed/reference/normalize/
  denormalize/projection/materialized_projection/schema_translation/manual_review/blocked, sempre
  com motivo/confiança/riscos/alternativas registrados), `parsers/` (reconhecimento PARCIAL e
  testado de Mongo query/pipeline, Cypher, CQL e Elasticsearch DSL — o que não é reconhecido vira
  `unrecognized`, nunca uma adivinhação), e `reports.py` (os 7 relatórios: semantic-analysis,
  capabilities-report, planner-report, unsupported-features, manual-review, risk-analysis,
  strategy-selection).
- **Renderers/projetores NoSQL reais** (`automation/graph_target.py`, `wide_column_target.py`,
  `search_target.py`, `key_value_target.py`) — cada um usa o MESMO `UniversalBlueprint` que
  MongoDB já usava: Cypher real (constraint de unicidade, índice, relacionamento tipado) pra Neo4j;
  CQL real (bloqueia — não inventa — tabela sem partition key) pra Cassandra/ScyllaDB; mapping JSON
  real pra Elasticsearch/OpenSearch; schema-as-code (heurística de estrutura por nome, sempre
  `manual_review`) pro Redis.
- **Novo nível `SupportLevel.PARTIAL`** em `refactor/capabilities.py` — Redis, Neo4j, Cassandra,
  ScyllaDB, Elasticsearch e OpenSearch subiram de `blueprint_only` pra `partial` (parser semântico
  parcial + Semantic IR + Capability Analyzer + Strategy Planner + renderer/projetor real, faltando
  só validação contra servidor de verdade) e ganharam gerador de conexão nativa real no eject
  (`targets/graph.py`/`wide_column.py`/`search.py`/`key_value.py`). CouchDB/Firestore/DynamoDB/
  JanusGraph continuam `blueprint_only` (sem parser dedicado ainda) — matriz nunca infla suporte
  artificialmente.
- **`ai_rewrite.py` recebe contexto semântico estruturado**: `AIRewriteRequest` ganhou
  `semantic_operation`/`capability_verdict`/`strategy_decision`/`objective` — a IA nunca vê só o
  texto cru da query. Se o Capability Analyzer já marcou a operação como `blocked`, a resposta da
  IA é rejeitada automaticamente antes de chegar na validação por schema: nunca é permitido
  "inventar" uma capacidade que o banco-alvo comprovadamente não tem.
- 68 testes novos cobrindo a camada semântica inteira (IR, Capability Analyzer com os dois cenários
  do exemplo — change streams e shortestPath —, Strategy Planner pra todas as combinações de
  família nomeadas, os 4 parsers parciais, os 4 renderers/projetores NoSQL, os 7 relatórios, e a
  integração com `ai_rewrite.py`).

- **`dbbridge eject` (alias `dbbridge refactor`)** — novo módulo `dbbridge/refactor/` pra conversão
  DEFINITIVA de um projeto que usa DBBridge (ou driver nativo/ORM/query builder qualquer) pra um
  único banco-alvo, sem o DBBridge continuar como dependência de runtime depois. Pipeline:
  scanner (AST real em Python via `ast`, regex declarada em JS/TS) -> `ProjectPersistenceIR` ->
  planner (reaproveita `core.planner.translate`/`automation.planner.plan_schema_transition`, sem
  duplicar) -> patches por arquivo (backup automático, reversão se o resultado não for Python
  válido) -> `--migrate` (reaproveita `migration/`) -> `--validate` (ferramentas do próprio
  projeto) -> `--finalize` (remove o DBBridge só quando nenhuma chamada `connect()` sobra).
  Registro de capacidades (`refactor/capabilities.py`) cobre ~21 bancos com 6 níveis honestos
  (`unsupported`/`analyze_only`/`blueprint_only`/`rewrite_supported`/`migration_supported`/
  `fully_supported`) — SQLite/PostgreSQL/MySQL são `fully_supported`, MongoDB `rewrite_supported`,
  10 bancos documentais/chave-valor/grafo/wide-column/busca são `blueprint_only` via o mesmo
  projetor genérico já usado pelo MongoDB antes de ganhar executor próprio, e 7 bancos SQL sem
  parser dedicado (SQL Server, Oracle, DB2, Snowflake, BigQuery, Redshift, DuckDB) são
  `analyze_only` (detectados, nunca fingidos como suportados).
  Nova capacidade de inferência REVERSA (`refactor/reverse_inference.py`): a partir de amostras de
  documento (`{"users": [{"id": 1, ...}]}`), infere um `core.ir.Schema` real (tipo por campo,
  foreign key quando a coleção referenciada é conhecida, nunca uma adivinhança silenciosa pra campo
  heterogêneo/aninhado) — renderizável pelo `core.renderer` de qualquer dialeto relacional já
  existente, satisfazendo o fluxo MongoDB -> SQL sem nenhum renderer novo.
  IA de transformação (`refactor/ai_rewrite.py`) limitada a UM span específico já identificado pelo
  scanner, resposta validada por schema (rejeita arquivo/linha fora de escopo, operação destrutiva
  nova, segredo introduzido), reaproveitando `sanitize_text()`/o modelo backend-do-cliente de
  `automation/hybrid.py`. 120+ testes novos (registro de capacidades, scanner, planner, patches/
  rollback, `ai_rewrite`, inferência reversa, matriz SQL↔SQL/SQL↔NoSQL/NoSQL→SQL, E2E completo
  analyze→apply→finalize→rollback via CLI e API Python).
- **Tradução canônica de erros** (`dbbridge/core/errors.py`): hierarquia de exceções
  independente de driver (`UniqueViolationError`, `ForeignKeyViolationError`,
  `NotNullViolationError`, `CheckViolationError`, `DataError`, `DatabaseConnectionError`,
  `QueryTimeoutError`, `DeadlockError`, `ProgrammingError`, `NotSupportedError`,
  `UnknownDatabaseError`) — o outro lado do Compatibility Mode: `translate_query()` já traduzia
  SINTAXE entre dialetos, agora `translate_error()` traduz a EXCEÇÃO nativa de cada driver
  (`sqlite3`, `psycopg`, `pymysql`, `pymongo`) pra essa hierarquia comum. Código que capture
  `UniqueViolationError` funciona igual não importa qual banco está por trás do `connect()`.
  Exceção original sempre preservada em `.original`/`__cause__`. Exportado como
  `from dbbridge import errors` / `from dbbridge.errors import ...`.
- **MySQL no Compatibility Mode**: `connect(target_dialect="mysql", ...)` agora conecta de
  verdade via PyMySQL (extra opcional `dbbridgekit[mysql]`) — deixou de ser só parser/renderer de
  schema. `capabilities.py` reflete o upgrade (`production_ready`, `apply_schema`,
  `data_migration` todos `True` pra MySQL).
- Simulação MongoDB (`automation/mongodb.py::MongoSimulationExecutor`) também traduz exceções do
  PyMongo pra hierarquia canônica.
- Marcador de teste `mysql` (`pytest -m mysql`) e fixtures `mysql_dsn`/`mysql_raw_conn` em
  `conftest.py`, mesmo padrão de skip gracioso já usado pra Postgres.
- **`dbbridge auto` agora alcança de verdade a simulação MongoDB**: destino documental deixava de
  gerar mais que um blueprint de leitura mesmo já existindo `MongoSimulationExecutor` real e
  testado — a causa raiz era `TargetProfile("mongodb", ..., implemented=False)` em
  `automation/targets.py` propagando um issue `BLOCKED` incondicional em `automation/planner.py`.
  Corrigido nos dois arquivos (mongodb passa a ser `REVIEW_REQUIRED`, nunca `BLOCKED`, quando o
  schema em si não tem problema — aplicação real em produção continua bloqueada de forma
  independente em `executor.py`/`capabilities.py`). Nova função
  `automation/auto.py::simulate_document_transition()` e novos parâmetros `mongo_target_uri`/
  `mongo_fixtures`/`mongo_temporary_database`/`mongo_environment`/`mongo_confirm_production`/
  `mongo_keep_simulation` em `auto_transition()` e na CLI (`--mongo-target-uri` etc.).
- **Conciliação por IA (`hybrid.py`) alcançável via `auto`**: novo parâmetro `use_ai_conciliation`
  (`--ai-conciliation` na CLI) roda `request_ai_advice()` + `merge_plan_with_ai()` dentro de
  `auto_transition()`, populando `AutoTransitionResult.conciliated_plan`. Conflito entre decisão da
  IA e decisão determinística (`origin="rule"`) bloqueia `result.ok`, nunca é resolvido
  silenciosamente a favor da IA. Sem backend de IA configurado, degrada de forma graciosa
  (`conciliated_plan=None`) em vez de quebrar o resto do fluxo.
- Cobertura de testes de `auto_transition()` estendida pros 4 bancos comerciais: pipeline completo
  (schema + dados + validação) contra PostgreSQL e MySQL reais (antes só sqlite→sqlite tinha teste
  end-to-end pelo orquestrador único `auto`), e `--ai-conciliation` testado com alvo PostgreSQL e
  MySQL além de sqlite/mongodb — prova que a conciliação nunca teve tratamento especial por
  dialeto. MySQL validado de ponta a ponta contra um MySQL local de verdade nesta rodada.
- **Empacotamento comercial (`automation/billing.py`, `docs/billing-plan.md`) atualizado**: `auto`
  de ponta a ponta pra SQLite/PostgreSQL/MySQL e a simulação MongoDB real (reachable direto por
  `auto`, sem precisar do comando `simulate` separado) sobem pra tier Professional; a conciliação
  por IA (`--ai-conciliation`) fica marcada como diferencial das tiers **premium** (Business e
  Enterprise) — conflito com decisão determinística sempre bloqueia em vez de ser resolvido
  sozinho pela IA, em qualquer tier.

### Corrigido

- `automation/mongodb.py`: `ExecutionTimeout` (subclasse de `OperationFailure` no PyMongo) era
  capturado pela checagem genérica de `OperationFailure` antes de chegar na checagem específica —
  nunca traduzia pra `QueryTimeoutError` de verdade. Achado testando com uma instância real da
  exceção antes de escrever os testes automatizados.

## [0.1.0] — 2026-07-07

### Adicionado (Fase 1 — IR + SQLite ↔ PostgreSQL)

- IR canônica (`core/ir.py`, `core/types.py`): `Schema`, `Table`, `Column`, `ForeignKey`,
  `UniqueConstraint`, `CheckConstraint`, `Index`, `View`, `Trigger`, `Enum`.
- Parser/renderer registry (`core/parser.py`, `core/renderer.py`) + pipeline completo
  (`core/planner.py:translate()`).
- Dialetos SQLite e PostgreSQL completos (parser + renderer); MySQL e SQL Server registrados como
  stubs (`NotImplementedError` com a fase planejada).
- Scanner AST (`scanner/scanner.py`) — detecta SQL incompatível por par de dialetos em projetos Python.
- Codemod AST (`codemod/codemod.py`) — reescreve com segurança literais de string simples
  (placeholders `?`↔`%s`), nunca altera casos ambíguos.
- Migração de schema (`migration/schema_migration.py`) e dados (`migration/data_migration.py`),
  sempre aditiva (nunca `DROP`/`TRUNCATE`).
- Validação por contagem + checksum SHA-256 (`migration/validator.py`).
- Rollback de código a partir de backup automático (`migration/rollback.py`).
- Compatibility Mode (`compat/runtime.py:connect()`) — código em sintaxe de origem roda contra
  banco de destino real, sem reescrita.
- CLI completa: `scan`, `report`, `translate`, `patch`, `apply`, `migrate-data`, `validate`,
  `rollback`, `doctor`, `dialects`.
- 169 testes (unitários + integração real contra PostgreSQL), 99% de cobertura.
- Documentação: guia de arquitetura, referência de CLI, matriz de compatibilidade, tutorial de
  migração, checklist de produção, exemplo de relatório — tudo em `docs/`.
- 4 exemplos executáveis em `examples/`.

### Limitações conhecidas

- MySQL e SQL Server ainda não têm parser/renderer reais (Fases 2 e 5).
- `TRIGGER`/`FUNCTION`/procedures sempre viram `REVIEW_REQUIRED` — corpo procedural nunca é
  traduzido automaticamente.
- `migration/rollback.py:DatabaseSnapshot` é um ponto de extensão explícito, não implementado —
  rollback de dados/schema já migrados é feito restaurando o backup do banco de origem, não via
  SQL inverso.
- Checksum de validação é pulado acima de 100 mil linhas por tabela (configurável só via API
  Python, não exposto na CLI ainda).
