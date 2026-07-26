# Referência da CLI

Todo comando que recebe `--from`/`--to` valida os valores contra `available_parsers()`/
`available_renderers()` — passar um dialeto desconhecido (`--from informix`) falha na hora, com a
lista de dialetos válidos no próprio erro do argparse.

## `dbbridge scan --from <origem> --to <destino> <path> [--json]`

Varre recursivamente `<path>` (arquivos `.py`) procurando chamadas `execute()`/`executemany()` com
SQL potencialmente incompatível entre os dois dialetos. Só lê e relata — nunca altera nada.

```bash
dbbridge scan --from sqlite --to postgres ./meu_projeto
dbbridge scan --from sqlite --to postgres ./meu_projeto --json > scan.json
```

Categorias detectadas: `PLACEHOLDER`, `AUTOINCREMENT`, `INSERT_OR_IGNORE`, `INSERT_OR_REPLACE`,
`SQLITE_MASTER`, `PRAGMA`, `LIKE_CASE_SENSITIVITY` — cada achado carrega um nível de risco
(`LOW`/`MEDIUM`/`HIGH`) que depende do PAR de dialetos, não só da origem (ex: `?` não é achado
nenhum entre Postgres/MySQL, que compartilham `%s`).

**Saída**: relatório de texto (ou JSON com `--json`) no stdout. Código de saída sempre `0` — scan
nunca falha o processo, é só diagnóstico.

## `dbbridge report <path> [--from <origem> --to <destino>] [--json] [--out <arquivo>]`

Mesmo scanner de `scan`, mas pensado pra virar artefato (arquivo salvo com `--out`, sem precisar
redirecionar stdout). `--from`/`--to` são opcionais aqui (default `sqlite`→`postgres`).

```bash
dbbridge report ./meu_projeto --out relatorio_scan.txt
```

## `dbbridge translate --from <origem> --to <destino> <schema.sql> [--out <arquivo>]`

Traduz um arquivo `.sql` (DDL: `CREATE TABLE`/`CREATE INDEX`/`CREATE VIEW`) do dialeto de origem
pro de destino via o pipeline IR completo.

```bash
dbbridge translate --from sqlite --to postgres schema.sql
dbbridge translate --from sqlite --to postgres schema.sql --out schema.postgres.sql
```

**Saída**: SQL traduzido no stdout (ou arquivo com `--out`). Se algum statement não foi reconhecido
com segurança, imprime `--- REVIEW_REQUIRED ---` no **stderr** com o motivo de cada caso — o SQL
traduzido no stdout continua sendo o melhor esforço pro resto do schema, nunca trava tudo por causa
de um statement problemático.

## `dbbridge patch --from <origem> --to <destino> <path>`

Dry-run do codemod: mostra o que **seria** alterado em cada arquivo `.py` de `<path>`, sem escrever
nada em disco.

```bash
dbbridge patch --from sqlite --to postgres ./meu_projeto
```

**Saída**: lista de mudanças planejadas por arquivo, com status (`APPLIED`/`REVIEW_REQUIRED`/
`SKIPPED_COMPLEX_EXPRESSION`) e o motivo. Termina com o total planejado.

## `dbbridge apply --from <origem> --to <destino> <path>`

Aplica de verdade só as mudanças `APPLIED` (literais de string simples, sem ambiguidade) —
`REVIEW_REQUIRED`/`SKIPPED_COMPLEX_EXPRESSION` nunca são tocados automaticamente. Gera backup de
cada arquivo alterado em `<path>/.dbbridge_backups/` antes de escrever, e verifica que o resultado
ainda é Python válido (`ast.parse`) — se não for, reverte sozinho a partir do backup.

```bash
dbbridge apply --from sqlite --to postgres ./meu_projeto
```

Ignora `venv/`, `.venv/`, `__pycache__/` e o próprio `.dbbridge_backups/` ao percorrer o projeto.

## `dbbridge rollback <path>`

Restaura os arquivos de `<path>` a partir do backup **mais antigo** de cada um (ou seja, o estado
anterior à primeira mudança aplicada) — não é um "desfazer o último apply", é "voltar pro início".

```bash
dbbridge rollback ./meu_projeto
```

Ver [Checklist de produção](production-checklist.md) antes de rodar `apply` contra um projeto sem
backup próprio.

## `dbbridge migrate-data --from <origem> --to <destino> --source-dsn <dsn> --target-dsn <dsn> --tables <t1> [t2 ...]`

Conecta nos dois bancos de verdade (via `dbbridge.compat.runtime.connect`) e copia os dados das
tabelas listadas, em lotes, sempre **acrescentando** (nunca `DROP`/`TRUNCATE`).

```bash
dbbridge migrate-data --from sqlite --to postgres \
    --source-dsn ./app.db \
    --target-dsn "host=localhost dbname=app_new user=app" \
    --tables users leads properties
```

**Saída**: relatório com linhas copiadas e contagem origem/destino por tabela. **Código de saída
`1`** se alguma tabela terminar com contagens divergentes (`all_counts_match is False`) — pensado
pra travar um pipeline de CI/deploy automaticamente nesse caso.

## `dbbridge validate --from <origem> --to <destino> --source-dsn <dsn> --target-dsn <dsn> --tables <t1> [t2 ...]`

Roda depois de `migrate-data` pra confirmar que os dados batem: contagem de linhas sempre, e
checksum SHA-256 linha a linha quando a tabela tem até 100 mil linhas (configurável via a API
Python, não exposto na CLI ainda).

```bash
dbbridge validate --from sqlite --to postgres \
    --source-dsn ./app.db --target-dsn "host=localhost dbname=app_new" --tables users leads
```

**Código de saída `1`** se `all_ok` for `False` — mesmo padrão de `migrate-data`, pra travar
automação.

## `dbbridge execute-plan --from <origem> --to <destino> <schema.sql> [--apply-schema --target-dsn <dsn>] [--source-dsn <dsn> --tables <t1> [t2 ...]]`

Gera o plano semântico completo (mesmo pipeline de `dbbridge plan`, cobre destinos relacionais e
não-relacionais) e, opcionalmente, executa ele. Sem `--apply-schema`, é dry-run puro — só mostra o
plano. Com `--apply-schema --target-dsn`, aplica o DDL de verdade no destino. Se `--source-dsn` e
`--tables` também forem passados, migra os dados e valida contagens/checksum na mesma chamada —
preview, aplicar schema, migrar dados e validar, tudo num comando só, sem precisar encadear
`execute-plan` + `migrate-data` + `validate` manualmente.

```bash
dbbridge execute-plan --from sqlite --to postgres schema.sql --json                    # so preview
dbbridge execute-plan --from sqlite --to postgres schema.sql \
    --apply-schema --target-dsn "host=localhost dbname=app"                            # so schema
dbbridge execute-plan --from sqlite --to postgres schema.sql \
    --apply-schema --target-dsn "host=localhost dbname=app" \
    --source-dsn ./app.db --tables users leads --json                                  # schema + dados + validacao
```

**Saída**: relatório do plano (JSON com `--json`) seguido, se dados foram migrados, do relatório de
`migrate-data` e de `validate` na mesma execução. **Código de saída `1`** se o schema falhar ao
aplicar, ou se a migração/validação de dados encontrar alguma divergência.

## `dbbridge doctor`

Diagnóstico rápido do ambiente: quais dialetos têm parser/renderer registrados, se o driver
`psycopg` (Postgres) está instalado, confirma `sqlite3` da stdlib.

```bash
dbbridge doctor
```

## `dbbridge dialects`

Lista os dialetos conhecidos, com e sem implementação real (os stubs de Fase 2/5 aparecem aqui
também, deixando claro que já são "conhecidos" pela ferramenta).

```bash
dbbridge dialects
```

## Convenção geral de saída

- Sucesso silencioso: código de saída `0`.
- Algo precisa de atenção humana (REVIEW_REQUIRED, contagens divergentes): informação vai pro
  stdout/stderr apropriado, processo sai com `1` quando faz sentido travar automação
  (`migrate-data`, `validate`) — comandos só-leitura (`scan`, `patch`, `doctor`, `dialects`) nunca
  saem com erro, são sempre diagnóstico.
