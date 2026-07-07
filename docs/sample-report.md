# Exemplo de relatório

Saída real de `dbbridge scan --from sqlite --to postgres ./meu_projeto` (capturada rodando o
scanner contra o mini-app usado em [examples/scan_and_patch_project.py](../examples/scan_and_patch_project.py)) —
não é um exemplo inventado, é `render_report()` de verdade.

## Formato texto (padrão)

```txt
=== DBBridge scan (sqlite -> postgres) ===
Gerado em: 2026-07-07T07:55:23.428523+00:00

source: sqlite
target: postgres
total: 4
by_risk:
  LOW: 3
  MEDIUM: 0
  HIGH: 1
findings:
  file: /meu_projeto/app.py
  line: 3
  category: PLACEHOLDER
  risk: LOW
  snippet: ?
  suggestion: '?' -> '%s' — traduzido pelo compat runtime.

  file: /meu_projeto/app.py
  line: 6
  category: PLACEHOLDER
  risk: LOW
  snippet: ?
  suggestion: '?' -> '%s' — traduzido pelo compat runtime.

  file: /meu_projeto/app.py
  line: 6
  category: INSERT_OR_IGNORE
  risk: LOW
  snippet: INSERT OR IGNORE
  suggestion: ON CONFLICT DO NOTHING (Postgres/SQLite) — verificar equivalente pro destino.

  file: /meu_projeto/app.py
  line: 9
  category: SQLITE_MASTER
  risk: HIGH
  snippet: sqlite_master
  suggestion: Sem equivalente direto fora do SQLite — trocar por catálogo do destino (information_schema no Postgres/MySQL).
```

## Formato JSON (`--json`)

```json
{
  "title": "DBBridge scan (sqlite -> postgres)",
  "generated_at": "2026-07-07T07:55:23.428674+00:00",
  "data": {
    "source": "sqlite",
    "target": "postgres",
    "total": 4,
    "by_risk": { "LOW": 3, "MEDIUM": 0, "HIGH": 1 },
    "findings": [
      {
        "file": "/meu_projeto/app.py",
        "line": 3,
        "category": "PLACEHOLDER",
        "risk": "LOW",
        "snippet": "?",
        "suggestion": "'?' -> '%s' — traduzido pelo compat runtime."
      },
      {
        "file": "/meu_projeto/app.py",
        "line": 6,
        "category": "INSERT_OR_IGNORE",
        "risk": "LOW",
        "snippet": "INSERT OR IGNORE",
        "suggestion": "ON CONFLICT DO NOTHING (Postgres/SQLite) — verificar equivalente pro destino."
      },
      {
        "file": "/meu_projeto/app.py",
        "line": 9,
        "category": "SQLITE_MASTER",
        "risk": "HIGH",
        "snippet": "sqlite_master",
        "suggestion": "Sem equivalente direto fora do SQLite — trocar por catálogo do destino (information_schema no Postgres/MySQL)."
      }
    ]
  }
}
```

## Como ler

- `by_risk` dá a visão geral rápida — priorize os `HIGH` primeiro (aqui, o único é `sqlite_master`,
  que não tem equivalente direto fora do SQLite).
- Cada `finding` tem `file`+`line` exatos (via posição real do AST, não busca de texto) — dá pra
  abrir direto no editor.
- `LOW` risk não significa "ignorar": `PLACEHOLDER`/`INSERT_OR_IGNORE` aqui já têm tradução
  automática disponível (via `apply`/Compatibility Mode) — o risco baixo é porque a ferramenta
  resolve sozinha, não porque não importa.

O mesmo relatório, gerado a partir de `render_report()`, é usado por `migrate-data`/`validate`
(troca só o payload — `DataMigrationResult`/`ValidationReport` em vez de `ScanReport`).
