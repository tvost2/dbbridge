"""Geradores de patch do `eject` — cada modulo aqui e uma funcao PURA (recebe texto/referencia,
devolve `Patch`, nunca escreve nada sozinho; `patches.py`/`ejector.py` decidem dry-run vs apply).

Escopo real desta versao (ver `docs/guide.md` pra detalhe e justificativa):
- `imports.py`: adiciona import nativo do banco-alvo, remove import do dbbridge (so na finalizacao).
- `connections.py`: reescreve a CHAMADA de conexao (dbbridge.connect()/driver nativo de origem ->
  driver nativo do alvo) — via `ast` real pra Python; JS/TS fica em `manual_review` (sem parser).

Reaproveitados de modulos JA existentes, sem duplicar:
- Reescrita de PLACEHOLDER de query (`?`/`%s`) reusa `codemod/codemod.py::plan_file`/`apply_changes`
  diretamente — mesmo motor que o `dbbridge apply` ja usa, generalizado pro `eject` sem mudanca.
- Adicao/remocao de dependencia (`requirements.txt`/`pyproject.toml`/`package.json`) mora em
  `refactor/dependencies.py` (nao um `transformations/dependencies.py` separado, pra nao duplicar
  a mesma deteccao usada por `scanner.py`).

Fora de escopo nesta versao (disclosed, nao fingido): rewrite de MODELOS de ORM (campos/tipos de
`models.py` Django, schema Prisma, entidades TypeORM/Sequelize), migrations geradas, fixtures de
teste e variaveis de configuracao (`ConfigurationReference` so e REPORTADO, nunca reescrito
automaticamente — nomenclatura de env var varia demais entre projetos pra ter regra deterministica
segura). Ver `docs/guide.md` secao "Conversao definitiva e remocao do DBBridge" > "Limitacoes".
"""
