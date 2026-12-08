# 083 — Plano

## Fase 0 — regra de chave estrangeira (T-083-01, fila 21c5)
- `ana_advisor:fk_rule/0`: o `NOT EXISTS` passa a exigir `i.indpred IS NULL` ou um predicado igual a
  `col IS NOT NULL` (`pg_get_expr(i.indpred, i.indrelid)`), além de `i.indkey[0] = conkey[1]`. É a mesma condição
  de `test_l026_foreign_keys_have_usable_index`.
- Teste de integração: tabela temporária no esquema de teste com 1 000 linhas e índice parcial → dica; com o
  índice trocado → sem dica. Limite de linhas (`reltuples >= 1000`) respeitado com `ANALYZE`.
- Casos das outras regras (`slow_seq_scan`, `unused_index`, `bloat`) num teste por regra.

## Fase 1 — vigia noturna e metas (T-083-02..06, fila 21c6)
- `.github/simulation.py perf --out perf.json`, ao fim da simulação:
  - lê `ana_system.sql_stat`, `ana_system.advice` e o tamanho das tabelas pela API de diagnóstico (só leitura);
  - grava `perf.json`.
- Comparação: o workflow baixa os artefatos `desempenho-*` das últimas 7 noites (`gh run download`, permissão
  `actions: read`) e `simulation.py perf-compare` aplica as regras de RF-083-03.
- Issues: reaproveita o abrir/fechar da spec 067, com o rótulo `desempenho` e uma impressão por comando.
- Metas: `tests/fixtures/performance_budget.json` (operação, volume, tempo máximo, linhas lidas máximas). A classe
  `TestPerformanceBudget` da bateria mede cada operação com o volume fixo, lendo linhas e tempo do registro da
  execução (spec 079).
- Fila: a linha da issue entra no `pending-work.prompt.md` pelo processo normal (o assistente propõe; o dono
  autoriza).

## Fase 2 — planos velhos (T-083-07..09, fila 21c6b)
- `ana_replan` (gen_server do núcleo, sob o supervisor do banco), a cada 60 s:
  - uma leitura de `pg_stat_user_tables` (`n_mod_since_analyze`, `reltuples`, `last_analyze`, `last_autoanalyze`);
  - roda `ANALYZE` na tabela acima do limiar (D8), uma por vez, com `statement_timeout` próprio;
  - registra no log técnico.
  - Cada análise é medida no orçamento de escrita da spec 063.
- Teste de CA-083-05: duas conexões de programa com `EXPLAIN` da mesma leitura, antes e depois da gravação.
- Varredura (D9):
  - consulta ao catálogo: funções em PL/pgSQL e SQL cujo código tem `INSERT`, `UPDATE` ou `DELETE`;
  - comparada com `tests/fixtures/bulk_writing_functions.json`, como `fk_without_index.json` (lista sem itens velhos).
- Vigia (D10):
  - a simulação noturna sobe o banco com `ANA_PG_EXPLAIN_MS` (como a bateria, 21c4b);
  - `perf-compare` marca "plano" quando a versão não mudou e o tempo médio ou as linhas por chamada saltam;
  - a issue traz o trecho do log do `auto_explain` com aquela impressão.

## Lições aplicadas (P22)
- L-026: a regra de chave estrangeira e o teste da bateria usam a mesma condição.
- L-024: nada roda na máquina local além do banco; tudo no CI.
- L-030: o plano velho só aparece em quem o fez; medir pela conexão que está lenta, não pela consulta isolada.
