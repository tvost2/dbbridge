# Changelog

Formato baseado em [Keep a Changelog](https://keepachangelog.com/), versionamento em
[SemVer](https://semver.org/).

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
