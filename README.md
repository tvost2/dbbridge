# DBBridge

[![PyPI](https://img.shields.io/pypi/v/dbbridgekit)](https://pypi.org/project/dbbridgekit/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Tests](https://img.shields.io/badge/tests-1550%2B%20passing-brightgreen)]()

Plataforma genérica de conversão, análise e migração entre bancos de dados, baseada numa
**Intermediate Representation (IR)** canônica — não um conversor pareado por combinação de bancos.

```txt
Banco origem → Parser do dialeto origem → IR canônica → Renderer do dialeto destino → Banco destino
```

Qualquer par de dialetos suportados passa pelo mesmo pipeline — inclusive entre paradigmas
(SQL → documento, SQL → grafo, SQL → wide-column).

```bash
pip install dbbridgekit
dbbridge scan --from sqlite --to postgres ./meu-projeto     # o que quebra no destino?
dbbridge translate --from sqlite --to postgres schema.sql   # traduz o schema
dbbridge auto --from sqlite --to postgres schema.sql        # plano + migração + validação
```

Guia rápido com todos os fluxos: [QUICK_START.md](QUICK_START.md). Prefere interface web com
IA e relatórios? Veja o [DBBridge Cloud](https://dbbridge.mytheria.com.br) — mesma engine,
zero infraestrutura.

## Status

| Dialeto | Parser | Renderer | Compatibility Mode (`connect()`) | Tradução de erro |
|---|---|---|---|---|
| SQLite | ✅ | ✅ | ✅ | ✅ |
| PostgreSQL | ✅ | ✅ | ✅ | ✅ |
| MySQL | ✅ | ✅ | ✅ (via `pymysql`, extra `[mysql]`) | ✅ |
| DuckDB | ✅ | ✅ | ✅ (arquivo `.duckdb` real) | ✅ |
| Snowflake | ✅ | ✅ | ✅ (conta real, extra `[snowflake]`) | ✅ |
| SQL Server | ✅ | ✅ | ✅ (placeholder `?`/pyodbc) | ✅ |
| Oracle / DB2 | ✅ | ✅ | integração em progresso | ✅ |
| MongoDB | blueprint + simulação | blueprint + simulação | simulação real via PyMongo | ✅ |
| Neo4j / Cassandra / OpenSearch | semântico | Cypher / CQL / mapping | execução real validada por checksum | ✅ |

`dbbridge.dialects.mysql` segue o mesmo contrato dos dialetos SQLite/PostgreSQL:
parseia/renderiza o subconjunto seguro de DDL comum e marca código procedural ou ambíguo como
`REVIEW_REQUIRED`, em vez de tentar uma tradução perigosa. Compatibility Mode com MySQL como
destino usa PyMySQL por baixo (`connect(source_dialect=..., target_dialect="mysql", dsn=...)`).

**Tradução de erro** (novo): além de traduzir a SINTAXE da query entre dialetos, o Compatibility
Mode agora também traduz a EXCEÇÃO nativa de cada driver (`sqlite3.IntegrityError`,
`psycopg.errors.UniqueViolation`, `pymysql.err.IntegrityError`, `pymongo.errors.DuplicateKeyError`,
...) pra uma hierarquia canônica (`dbbridge.errors`) — código que capture
`UniqueViolationError`/`ForeignKeyViolationError`/`DeadlockError`/etc. continua funcionando
IGUAL não importa qual banco está por trás do `connect()`. Ver [docs/guide.md](docs/guide.md#tradução-de-erros)
pro mapeamento completo por dialeto.

1.550+ testes, 88%+ de cobertura (`pytest --cov=dbbridge`). Os poucos pontos não cobertos são
código genuinamente inalcançável (stubs de método abstrato, guard `if __name__ == "__main__"`) —
ver [docs/guide.md](docs/guide.md#cobertura-de-testes).

## Conversão definitiva (`eject`)

`connect()`/`auto` fazem a aplicação rodar com o DBBridge no meio. `dbbridge eject` faz o oposto:
analisa um projeto que hoje usa DBBridge (ou driver nativo/ORM/query builder qualquer) e reescreve
o CÓDIGO da aplicação pra usar só o banco-alvo — ao final, o DBBridge deixa de ser dependência de
runtime.

```bash
dbbridge eject ./meu-projeto --target postgres                                          # so analyze+dry-run
dbbridge eject ./meu-projeto --target postgres --schema-file schema.sql --source-dialect sqlite --apply
dbbridge eject ./meu-projeto --target postgres --schema-file schema.sql --source-dialect sqlite --finalize
dbbridge eject ./meu-projeto --rollback
```

SQLite, PostgreSQL, MySQL, DuckDB, Snowflake, SQL Server, Oracle, DB2, MongoDB, Neo4j, Cassandra
e OpenSearch são `fully_supported` (12 bancos — rewrite/migração/validação, com execução real
testada contra instâncias de verdade nos NoSQL); Redis/ScyllaDB/Elasticsearch são `partial`
(parser semântico parcial + Semantic Operation IR + Capability Analyzer + Strategy Planner +
renderer/projetor real); CouchDB/Firestore/DynamoDB/JanusGraph têm blueprint semântico genérico;
BigQuery/Redshift são `partial` (data warehouses — padrão de migração diferente, fora do escopo
atual). Ver
[docs/guide.md](docs/guide.md#conversão-definitiva-e-remoção-do-dbbridge-eject) pro fluxo completo
e [docs/guide.md](docs/guide.md#camada-semântica-dbbridgesemantic) pra arquitetura semântica
(Semantic IR -> Capability Analyzer -> Strategy Planner -> Renderer -> Validator), matriz de
suporte por banco, segurança, rollback e limitações reais.

## Instalação

```bash
pip install -e .
# ou, pra rodar contra PostgreSQL de verdade:
pip install -e ".[dev]"
# para Compatibility Mode/migração contra MySQL de verdade:
pip install -e ".[mysql]"
# para simulação MongoDB contra serviço real:
pip install -e ".[mongodb]"
# para o backend SaaS opcional (DBBridge Cloud, ver seção abaixo):
pip install -e ".[server]"
```

## DBBridge Cloud (serviço hospedado)

Este repositório contém a **biblioteca open source completa** — tudo que ela faz é grátis, MIT,
para sempre, rodando 100% na sua máquina.

O [DBBridge Cloud](https://dbbridge.mytheria.com.br) é o serviço hospedado construído sobre esta
mesma engine, para quem quer o resultado sem operar ferramenta: interface web, análise assistida
por IA (com preço por request público), projetos por equipe, relatórios executivos exportáveis,
API keys e SDKs oficiais. O código da plataforma vive em repositório separado — este repo é, e
continuará sendo, só a biblioteca.

## Uso rápido

### Traduzir um schema

```bash
dbbridge translate --from sqlite --to postgres schema.sql
```

Casos que o parser/renderer não reconhecem com segurança viram `REVIEW_REQUIRED` no stderr — nunca
uma tradução inventada.

### Escanear um projeto Python

```bash
dbbridge scan --from sqlite --to postgres ./meu_projeto
```

Encontra `execute()`/`executemany()` com SQL potencialmente incompatível entre os dois dialetos:
placeholders (`?` vs `%s`), `sqlite_master`, `PRAGMA`, `INSERT OR IGNORE`/`OR REPLACE`,
case-sensitivity de `LIKE`, autoincrement, e mais.

### Migrar código-fonte automaticamente

```bash
dbbridge patch --from sqlite --to postgres ./meu_projeto   # dry-run, mostra o plano
dbbridge apply --from sqlite --to postgres ./meu_projeto   # aplica com backup automático
dbbridge rollback ./meu_projeto                            # desfaz, restaura do backup
```

Reescreve só literais de string simples sem ambiguidade (troca de placeholder). `f-strings`,
concatenação e casos ambíguos (aspas duplas, `INSERT OR REPLACE`, etc.) nunca são alterados
automaticamente — viram `REVIEW_REQUIRED`/`SKIPPED_COMPLEX_EXPRESSION` no plano.

### Migrar dados entre bancos de verdade

```bash
dbbridge migrate-data --from sqlite --to postgres \
    --source-dsn ./app.db --target-dsn "host=localhost dbname=app" --tables users leads
dbbridge validate --from sqlite --to postgres \
    --source-dsn ./app.db --target-dsn "host=localhost dbname=app" --tables users leads
```

Copia em lotes, nunca faz `DROP`/`TRUNCATE`, sempre acrescenta. `validate` compara contagens e
checksum (SHA-256) linha a linha quando a tabela é pequena o bastante.

### Planejar uma transição de stack

```bash
dbbridge auto --from sqlite --to postgres schema.sql --target-dsn "host=localhost dbname=app"
dbbridge auto --from sqlite --to postgres schema.sql \
    --source-dsn ./app.db --target-dsn "host=localhost dbname=app" --tables users leads
dbbridge auto --from sqlite --to postgres schema.sql \
    --code-path ./meu_projeto --ai \
    --ai-endpoint https://seu-backend.example.com/dbbridge/advise \
    --client-token "$DBBRIDGE_CLIENT_TOKEN"
dbbridge auto --from sqlite --to postgres schema.sql \
    --code-path ./meu_projeto --authorize-code --target-dsn "host=localhost dbname=app"
dbbridge auto --from sqlite --to mongodb schema.sql \
    --mongo-target-uri mongodb://localhost:27017 --mongo-temporary-database dbbridge_simulation
dbbridge auto --from sqlite --to mongodb schema.sql --ai-conciliation \
    --ai-endpoint https://seu-backend.example.com/dbbridge/advise \
    --client-token "$DBBRIDGE_CLIENT_TOKEN"
dbbridge targets --json
dbbridge billing-plan --json
dbbridge plan --from sqlite --to mysql schema.sql --json
dbbridge plan --from sqlite --to mongodb schema.sql
dbbridge simulate --from postgres --to mongodb \
    --plan migration-plan.json \
    --target-uri mongodb://localhost:27017 \
    --temporary-database dbbridge_simulation
dbbridge execute-plan --from sqlite --to sqlite schema.sql --json
dbbridge execute-plan --from sqlite --to sqlite schema.sql --apply-schema --target-dsn ./target.db
```

`auto` é o caminho principal: planeja, aplica schema quando `--target-dsn` é passado, migra dados
quando `--source-dsn --tables` também são passados e valida contagens. Sem `--target-dsn`, ele vira
dry-run. Com `--code-path`, ele detecta conflitos no código Python; com `--ai`, pede sugestões ao
seu backend de IA usando `--ai-endpoint`/`--client-token`; com `--authorize-code`, aplica só
codemods seguros com backup. `OPENAI_API_KEY` é aceito apenas como modo desenvolvimento local; em
cliente/produção, a chave secreta deve ficar no seu backend.

Para destino documental (`--to mongodb`), passar `--mongo-target-uri` aciona a simulação REAL
(PyMongo, ou `memory://` sem precisar do driver instalado) em vez de só devolver o blueprint —
`--mongo-temporary-database`/`--mongo-environment`/`--mongo-keep-simulation`/
`--mongo-confirm-production` controlam o mesmo comportamento que o comando `simulate` já expõe.
`--ai-conciliation` é mais granular que `--ai`: concilia decisão por decisão (embed/reference,
particionamento) com o `hybrid.py`, e qualquer conflito entre a IA e uma decisão determinística
(`origin="rule"`) já tomada pelo planner bloqueia o resultado (`result.ok=False`) em vez de ser
resolvido sozinho. Os dois gates de segurança que impedem aplicação real em produção (schema
`BLOCKED` e o hard-block relacional em `executor.py`) continuam intactos e independentes disso.

O catálogo comercial é intencionalmente enxuto: SQLite, PostgreSQL, MySQL e MongoDB. Targets fora
desse conjunto podem ser planejados manualmente como blueprint experimental, mas não aparecem como
produto suportado até terem adaptador e teste de integração.

MongoDB é o primeiro adaptador NoSQL materializável: o blueprint vira especificação de coleções,
`$jsonSchema`, índices e plano de carga idempotente. `simulate` (ou `auto --mongo-target-uri`)
valida documentos em banco temporário ou em memória (`memory://`). Com `dbbridgekit[mongodb]`
instalado e uma URI real, ele conecta via PyMongo, cria o database temporário, carrega amostras, cria índices,
confere contagens e remove o database no final, exceto quando `--keep-simulation` é usado.
`apply` NoSQL continua bloqueado nesta fase.

O empacotamento comercial do modo `auto` está em [docs/billing-plan.md](docs/billing-plan.md).

### Compatibility Mode (código antigo continua rodando)

```python
from dbbridge import connect

db = connect(source_dialect="sqlite", target_dialect="postgres", dsn="host=localhost dbname=app")
db.execute("SELECT * FROM users WHERE id=?", (1,))  # vira %s por baixo, roda no Postgres de verdade
```

Permite migrar a aplicação por partes: o código continua escrito na sintaxe de origem enquanto o
banco de verdade já é o destino — e não é só a sintaxe da query: o tratamento de erro também
continua igual, não importa qual banco está por trás:

```python
from dbbridge.errors import UniqueViolationError

try:
    db.execute("INSERT INTO users(email) VALUES (?)", (email,))
except UniqueViolationError:
    ...  # mesmo código pra sqlite, postgres, mysql ou mongodb — troca de banco sem atrito
```

`target_dialect` aceita `"sqlite"`, `"postgres"` ou `"mysql"` hoje (o mesmo `connect()`, só
trocando essa string, sem mudar mais nada no resto do código de cima).

## Exemplos executáveis

```bash
python examples/translate_schema.py         # traduz um schema via API Python
python examples/scan_and_patch_project.py    # scan -> patch -> apply -> rollback num mini-app
python examples/compat_mode.py                # Compatibility Mode de ponta a ponta
DBBRIDGE_EXAMPLE_PG_DSN="host=localhost dbname=..." python examples/full_data_migration.py
```

Todos os quatro rodam de verdade (não são pseudocódigo) — os três primeiros só precisam do SQLite
da stdlib; o último precisa de um PostgreSQL acessível via a variável de ambiente indicada.

## Arquitetura

```txt
dbbridge/
  cli.py                   # scan|report|translate|patch|apply|migrate-data|validate|rollback|doctor|dialects
  core/
    ir.py                  # Schema, Table, Column, ForeignKey, UniqueConstraint, CheckConstraint, Index, View, Trigger, Enum
    types.py                # CanonicalType, Ambiguity
    parser.py / renderer.py # contratos + registry (register_parser/get_parser/available_parsers, idem renderer)
    planner.py              # translate(sql, source, target) — o pipeline completo numa função
  dialects/
    sqlite.py, postgres.py  # implementados
    mysql.py               # dialeto SQL comercial adicional
  scanner/scanner.py        # AST — encontra SQL arriscado por par de dialetos
  codemod/codemod.py         # AST — reescreve só literais simples sem ambiguidade
  migration/
    schema_migration.py     # traduz + aplica DDL (aditivo, nunca DROP/TRUNCATE)
    data_migration.py        # copia dados em lotes
    validator.py              # contagens + checksum
    rollback.py                # restaura código a partir de backup
  compat/runtime.py          # connect() — Compatibility Mode
  reports/report.py           # normaliza qualquer resultado pra texto/JSON
  automation/planner.py       # plano semântico SQL->SQL e blueprints SQL->NoSQL
  automation/executor.py      # executor seguro: dry-run, gates de revisão e aplicação controlada
  automation/auto.py          # fluxo único: planejar -> aplicar schema -> migrar dados -> validar
  automation/advisor.py       # readiness report + sugestões opcionais via OpenAI
```

Por que IR em vez de conversores pareados: com N dialetos, um conversor direto por par cresce O(N²)
e duplica a mesma lógica de tipos/constraints em cada combinação. Com um modelo canônico no meio,
cada dialeto novo precisa de só 1 parser + 1 renderer (O(N)) pra já converter de/para todos os
outros já implementados.

## Segurança

- A biblioteca do cliente usa token próprio (`DBBRIDGE_CLIENT_TOKEN`) contra o seu backend; a chave
  OpenAI fica só no servidor (`OPENAI_API_KEY`), nunca distribuída junto da lib.
- Toda alteração de código gera backup antes de escrever, e pode ser revertida via `dbbridge rollback`.
- Migração de schema/dados é sempre aditiva — nunca `DROP`/`TRUNCATE`/`DELETE`.
- Casos ambíguos (aspas duplas em literal, `INSERT OR REPLACE`, f-strings, expressões dinâmicas)
  nunca são "adivinhados" — viram `REVIEW_REQUIRED` pra revisão manual.
- `apply_changes` verifica `ast.parse()` do arquivo resultante antes de considerar sucesso; se o
  resultado tiver `SyntaxError`, reverte sozinho a partir do backup.

## Fases

1. **IR + SQLite/PostgreSQL/MySQL** — atual: parser/renderer dos três dialetos,
   scanner, codemod, migração de schema/dados, validação por checksum, rollback, CLI,
   Compatibility Mode para SQLite/PostgreSQL/MySQL, tradução de erro canônica pros quatro
   dialetos comerciais (ver [docs/guide.md](docs/guide.md#tradução-de-erros)).
2. Ampliar a IR semântica para mais recursos SQL: schemas/namespaces, sequences, computed columns,
   partial indexes, collations, policies, stored procedures como artefatos de revisão e metadados
   físicos preserváveis.
3. Codemod genérico validado contra os dialetos comerciais.
4. Data migration validada nos pares centrais SQLite/Postgres/MySQL.
5. ~~Adaptador de execução real para MySQL no Compatibility Mode~~ — **feito** (`connect()` via
   PyMySQL, extra `[mysql]`).
6. **Fases futuras (levantadas, ainda não priorizadas):** shadow migration (rodar origem e destino
   em paralelo comparando resultados antes do cutover final), query replay (reproduzir tráfego real
   de produção contra o destino como teste de carga/compatibilidade), dashboard web, relatórios em
   HTML/PDF (hoje só texto/JSON via `reports/report.py`), mecanismo de plugin formal pra dialetos
   externos (hoje a extensão já é possível via `register_parser`/`register_renderer` — falta só
   empacotar como plugin instalável separadamente, ex. entry points do Python). Suporte NoSQL
   (MongoDB) já tem blueprint + simulação real via PyMongo em `automation/mongodb.py` — apply em
   produção continua bloqueado até existir cutover controlado (ver
   [docs/compatibility-matrix.md](docs/compatibility-matrix.md)).

Cada fase só avança depois da anterior validada — ver [docs/guide.md](docs/guide.md) para detalhes
de arquitetura e extensão pra novos dialetos, [docs/cli-reference.md](docs/cli-reference.md) pra
todos os comandos, [docs/compatibility-matrix.md](docs/compatibility-matrix.md) pro que já
funciona vs. planejado, [docs/migration-tutorial.md](docs/migration-tutorial.md) pro passo a passo
completo, e [docs/production-checklist.md](docs/production-checklist.md) antes de rodar contra
dados reais.
