# Tutorial: migrando uma aplicação de SQLite pra PostgreSQL

Passo a passo completo — schema, código-fonte e dados — usando um app fictício com duas tabelas
(`sites`, `leads`) como exemplo. Os mesmos comandos valem pra qualquer par já suportado (Fase 1:
SQLite ↔ PostgreSQL).

## 0. Antes de começar

- **Backup do banco de origem.** DBBridge nunca faz `DROP`/`TRUNCATE`, mas nenhuma ferramenta
  substitui um backup de verdade antes de mexer em produção.
- Rode `dbbridge doctor` pra confirmar que o driver do destino (`psycopg` pro Postgres) está
  instalado.

```bash
dbbridge doctor
```

## 1. Escanear o código em busca de SQL incompatível

```bash
dbbridge scan --from sqlite --to postgres ./meu_app
```

Isso não muda nada — só lista onde o código usa `?` (vira `%s`), `sqlite_master`, `PRAGMA`,
`INSERT OR IGNORE`/`OR REPLACE`, etc. Use pra ter uma ideia do tamanho do trabalho antes de
prosseguir. Salve como artefato se quiser comparar depois do `apply`:

```bash
dbbridge report ./meu_app --out relatorio_antes.txt
```

## 2. Traduzir o schema

```bash
dbbridge translate --from sqlite --to postgres schema.sql --out schema.postgres.sql
```

Abra `schema.postgres.sql` e revise. Se o comando imprimiu algo em `--- REVIEW_REQUIRED ---` no
stderr, esses statements específicos (normalmente `TRIGGER`/`FUNCTION`/DDL fora do subconjunto
reconhecido) precisam de tradução manual antes de aplicar — o resto do arquivo já está traduzido.

## 3. Ver o plano de mudanças de código (dry-run)

```bash
dbbridge patch --from sqlite --to postgres ./meu_app
```

Nada é escrito ainda. Cada mudança aparece como `APPLIED` (será trocada automaticamente),
`REVIEW_REQUIRED` (ambígua — vai precisar de edição manual) ou `SKIPPED_COMPLEX_EXPRESSION`
(f-string/concatenação/expressão dinâmica — o codemod nunca mexe nesses).

## 4. Aplicar as mudanças seguras

```bash
dbbridge apply --from sqlite --to postgres ./meu_app
```

Cada arquivo alterado ganha um backup em `./meu_app/.dbbridge_backups/` antes de ser sobrescrito.
Rode a suíte de testes do SEU projeto agora — DBBridge garante que o resultado é Python
sintaticamente válido, não que a lógica de negócio continua correta.

Se algo quebrar, `dbbridge rollback ./meu_app` desfaz tudo a partir do backup.

## 5. Criar o banco Postgres e aplicar o schema traduzido

Usando a API Python (a CLI ainda não expõe `migrate-schema` como comando próprio — use
`migrate-data`, que já cria o schema como parte do fluxo, ou aplique `schema.postgres.sql`
diretamente com seu cliente de banco preferido):

```python
from dbbridge.compat.runtime import connect
from dbbridge.migration.schema_migration import migrate_schema

target = connect("sqlite", "postgres", "host=localhost dbname=meu_app_novo user=app")
with open("schema.sql") as f:
    result = migrate_schema(f.read(), "sqlite", "postgres", target_connection=target)
print(result.sql, result.findings)
```

## 6. Migrar os dados

```bash
dbbridge migrate-data --from sqlite --to postgres \
    --source-dsn ./meu_app.db \
    --target-dsn "host=localhost dbname=meu_app_novo user=app" \
    --tables sites leads
```

Copia em lotes de 500 linhas por padrão, sempre **acrescentando** — rodar de novo sobre um destino
que já tem dados duplica linhas, não sobrescreve. Se `all_counts_match` vier falso, o comando sai
com código `1` (para automação/CI travarem aqui).

## 7. Validar

```bash
dbbridge validate --from sqlite --to postgres \
    --source-dsn ./meu_app.db \
    --target-dsn "host=localhost dbname=meu_app_novo user=app" \
    --tables sites leads
```

Compara contagens sempre, e checksum SHA-256 linha a linha quando a tabela é pequena o bastante
(até 100 mil linhas, por padrão). Sai com código `1` se algo não bater.

## 8. Cutover

Só depois dos passos 6-7 confirmados: aponte a aplicação pro `dsn` do Postgres (via
`connect(target_dialect="postgres", ...)` do Compatibility Mode, ou trocando de vez a
configuração de conexão do app). Recomenda-se manter o Compatibility Mode ativo por um período —
o código já convertido no passo 4 continua funcionando igual contra o banco novo.

## Se algo der errado depois do cutover

- **Código**: `dbbridge rollback ./meu_app` — sempre disponível, restaura a partir do backup mais
  antigo.
- **Dados/schema já migrados**: a forma correta é restaurar o **backup do banco de origem** feito
  no passo 0 e refazer o cutover depois de corrigir o problema — DBBridge deliberadamente não tenta
  reverter escritas já commitadas no destino via SQL inverso (ver `migration/rollback.py:
  DatabaseSnapshot`, um ponto de extensão explícito, não implementado por padrão).

Ver também: [Checklist de produção](production-checklist.md) antes do passo 8.
