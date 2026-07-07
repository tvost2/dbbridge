# DBBridge v0.1.0 — Release Notes

## Resumo

DBBridge é uma plataforma genérica de conversão, análise e migração entre bancos de dados,
baseada numa **Intermediate Representation (IR) canônica** — em vez de um conversor pareado por
combinação de bancos (SQLite→Postgres, SQLite→MySQL, ...), qualquer par de dialetos suportados
passa pelo mesmo pipeline: `Banco origem → Parser → IR → Renderer → Banco destino`.

Esta é a Fase 1: IR completa + SQLite ↔ PostgreSQL funcionando de ponta a ponta (schema, dados,
código-fonte), com MySQL e SQL Server já registrados na arquitetura como "conhecidos, ainda não
implementados" (Fases 2 e 5).

## Recursos principais

- **IR canônica** — tabelas, colunas, tipos, PKs/FKs, unique/check constraints, índices, defaults,
  autoincrement, views, triggers, enums, tudo como dataclasses independentes de dialeto.
- **Scanner AST** — encontra SQL potencialmente incompatível em projetos Python, com risco
  calculado por PAR de dialetos (não só pela origem).
- **Codemod AST** — reescreve com segurança só literais de string simples sem ambiguidade; nunca
  faz replace bruto de arquivo; sempre gera backup e reverte sozinho se o resultado quebrar a
  sintaxe Python.
- **Migração de schema e dados** — sempre aditiva (nunca `DROP`/`TRUNCATE`), em lotes, com
  validação por contagem + checksum SHA-256.
- **Rollback de código** — `dbbridge rollback` restaura a partir do backup mais antigo.
- **Compatibility Mode** — `from dbbridge import connect` roda código escrito na sintaxe de um
  dialeto contra um banco de outro dialeto de verdade, sem reescrever a aplicação.
- **"Nunca inventar tradução perigosa"** — todo caso não reconhecido com segurança vira
  `REVIEW_REQUIRED`, nunca uma adivinhação.

## Comandos CLI

```
dbbridge scan --from <origem> --to <destino> <path> [--json]
dbbridge report <path> [--from <o> --to <d>] [--json] [--out <arquivo>]
dbbridge translate --from <origem> --to <destino> <schema.sql> [--out <arquivo>]
dbbridge patch --from <origem> --to <destino> <path>
dbbridge apply --from <origem> --to <destino> <path>
dbbridge migrate-data --from <o> --to <d> --source-dsn <dsn> --target-dsn <dsn> --tables <t...>
dbbridge validate --from <o> --to <d> --source-dsn <dsn> --target-dsn <dsn> --tables <t...>
dbbridge rollback <path>
dbbridge doctor
dbbridge dialects
```

Detalhes completos de cada comando: [docs/cli-reference.md](docs/cli-reference.md).

## Limitações conhecidas

- MySQL e SQL Server ainda não têm parser/renderer reais — chamá-los levanta `NotImplementedError`
  citando a fase planejada, nunca uma tradução inventada.
- `TRIGGER`/`FUNCTION`/procedures sempre viram `REVIEW_REQUIRED` (corpo procedural específico do
  dialeto de origem, nunca traduzido automaticamente).
- Rollback de dados/schema já migrados não é automático — a forma correta é restaurar o backup do
  banco de origem (ver `migration/rollback.py:DatabaseSnapshot`, um ponto de extensão explícito).
- Checksum de validação é pulado acima de 100 mil linhas por tabela.
- Shadow migration, query replay, dashboard web, relatórios HTML/PDF e um mecanismo de plugin
  formal pra dialetos externos ainda não existem (ver Roadmap).

## Roadmap

1. ~~IR + SQLite ↔ PostgreSQL~~ — **esta release**.
2. MySQL (parser + renderer reais).
3. Codemod genérico validado contra os 3 dialetos.
4. Data migration validada nos 4 pares centrais (SQLite/Postgres/MySQL cruzados).
5. SQL Server.
6. Itens levantados, ainda não priorizados: shadow migration, query replay, dashboard,
   relatórios HTML/PDF, plugin formal pra novos dialetos, e uma IR paralela pra bancos
   não-relacionais (MongoDB) — ver [docs/compatibility-matrix.md](docs/compatibility-matrix.md#roadmap-além-do-sql-relacional).

## Instalação

```bash
pip install dbbridge
```

(Publicado primeiro em TestPyPI pra validação — ver instruções de instalação de teste no README/PR
de release.)

## Testes e qualidade

169 testes (unitários + integração real contra PostgreSQL), 99% de cobertura. As poucas linhas não
cobertas são código genuinamente inalcançável (stubs abstratos, guard `__main__`) — justificado em
[docs/guide.md](docs/guide.md#cobertura-de-testes).
