# Checklist antes de usar em produção

## Antes de rodar qualquer comando contra dados reais

- [ ] Backup do banco de origem feito e testado (restaurável), não só "existe um arquivo .bak".
- [ ] `dbbridge doctor` confirma que o driver do destino está instalado (`psycopg` pro Postgres).
- [ ] `dbbridge scan --from <origem> --to <destino> ./app` rodado e o relatório revisado por um
      humano — especialmente qualquer achado `HIGH` risk.
- [ ] Ambiente de teste/staging com uma cópia do banco real, pra rodar o fluxo completo (schema +
      dados + validação) ANTES de tocar em produção.

## Ao traduzir schema (`dbbridge translate`)

- [ ] Todo `REVIEW_REQUIRED` impresso no stderr foi revisado manualmente — DBBridge nunca inventa
      tradução pra esses casos (`TRIGGER`/`FUNCTION`/DDL não reconhecido).
- [ ] O SQL traduzido foi lido de ponta a ponta por alguém que conhece o schema, não só executado
      às cegas.

## Ao alterar código (`dbbridge patch`/`apply`)

- [ ] `dbbridge patch` (dry-run) revisado antes de `apply` — confirme que os `APPLIED` fazem
      sentido pro seu código real, não só pro caso genérico.
- [ ] Todo `REVIEW_REQUIRED`/`SKIPPED_COMPLEX_EXPRESSION` do plano foi tratado manualmente (o
      codemod nunca toca nesses de propósito).
- [ ] O projeto tem controle de versão (git) com working tree limpo antes do `apply` — o backup em
      `.dbbridge_backups/` é uma rede de segurança adicional, não substitui git.
- [ ] Suíte de testes do PRÓPRIO projeto rodada depois do `apply` — DBBridge garante Python
      sintaticamente válido, não que a lógica de negócio continua correta.
- [ ] `.dbbridge_backups/` está no `.gitignore` (ou explicitamente decidido versionar, com
      consciência de que cresce a cada `apply`).

## Ao migrar dados (`dbbridge migrate-data`)

- [ ] Testado primeiro contra uma cópia/staging do banco de origem, não direto em produção.
- [ ] Volume de dados avaliado: tabelas grandes (>100 mil linhas) não recebem checksum automático
      no `validate` — considere amostragem manual ou rodar fora do horário de pico.
- [ ] Código de saída do comando (`0`/`1`) integrado no pipeline de CI/deploy, não só lido
      visualmente — `migrate-data`/`validate` saem com `1` quando algo não bate.
- [ ] Confirmado que o destino está vazio ou que dados pré-existentes lá são intencionais —
      `migrate_data` sempre ACRESCENTA, nunca sobrescreve; rodar duas vezes duplica linhas.

## Ao validar (`dbbridge validate`)

- [ ] `all_ok is True` confirmado antes de qualquer cutover — não só "contagens bateram", checksum
      também (quando aplicável ao tamanho da tabela).
- [ ] Divergências investigadas e resolvidas, não ignoradas — um `all_ok is False` é sinal de que
      algo no schema/dados não migrou como esperado.

## No cutover

- [ ] Janela de manutenção ou estratégia de Compatibility Mode definida (código aponta pro destino
      novo via `connect(target_dialect=...)`, sem precisar reescrever a aplicação inteira de uma vez).
- [ ] Plano de rollback do NEGÓCIO (não só de código) documentado: se o cutover falhar, qual é o
      caminho de volta? (Ver [tutorial de migração](migration-tutorial.md#se-algo-der-errado-depois-do-cutover).)
- [ ] Monitoramento pós-cutover: alguém observando erros/latência do banco novo nas primeiras horas.

## Depois do cutover

- [ ] Backup do banco de origem mantido por um período de segurança antes de descartar (é o único
      caminho de rollback de dados — DBBridge não reverte escritas já commitadas no destino).
- [ ] `.dbbridge_backups/` do código pode ser limpo depois que o time confirmar estabilidade — não
      precisa manter pra sempre, é uma rede de segurança de curto prazo do `apply`, não um
      histórico de versões (isso é papel do git).
