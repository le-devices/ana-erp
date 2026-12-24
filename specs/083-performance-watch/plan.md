# 083 — Plano

## Fase 0 — regra de chave estrangeira (T-083-01, fila 21c5)
- `ana_advisor:fk_rule/0`: o `NOT EXISTS` passa a exigir `i.indpred IS NULL` ou um predicado igual a
  `col IS NOT NULL` (`pg_get_expr(i.indpred, i.indrelid)`), além de `i.indkey[0] = conkey[1]`. É a mesma condição
  de `test_l026_foreign_keys_have_usable_index`.
- Teste de integração: tabela temporária no esquema de teste com 1 000 linhas e índice parcial → dica; com o
  índice trocado → sem dica. Limite de linhas (`reltuples >= 1000`) respeitado com `ANALYZE`.
- Casos das outras regras (`slow_seq_scan`, `unused_index`, `bloat`) num teste por regra.

## Fase 1 — vigia noturna e metas (T-083-02..06, fila 21c6)
- Núcleo: `GET /api/admin/observability/perf` (`ana_observability:perf_snapshot/1`), só leitura:
  - todos os comandos de `ana_system.sql_stat` (chamadas, total, médio, máximo, linhas por chamada, programas e as
    varreduras completas do plano);
  - execuções por programa (quantas, falhas, p50, p95, média), dicas abertas, as 100 maiores tabelas e as metas.
- `.github/simulation.py perf --out perf.json`, ao fim da simulação: grava as estatísticas do último minuto e roda o
  motor de dicas (tabelas do núcleo), lê a rota acima uma vez e acrescenta versão, commit e o tempo da coleta.
- Comparação: o workflow baixa os artefatos `desempenho-<execução>` das últimas 30 noites que deram certo
  (`gh run download`, permissão `actions: read`); `simulation.py perf-compare` usa as últimas 7 e a última da versão
  anterior e aplica RF-083-03:
  - plano trocado: varredura completa nova de tabela com 1 000 linhas ou mais;
  - linhas por chamada +50 % e ao menos 100 a mais; chamadas por execução +100 % e ao menos 5 a mais (só comando de
    um programa); mínimo de 20 chamadas;
  - tempo médio +30 % sobre a mediana das noites anteriores, na noite anterior e nesta, com pelo menos 5 ms e código
    mudado (CA-083-04);
  - dica nova de severidade `warning` ou maior.
- Issues: o abrir/fechar da spec 067 vira `sync_issues`, usado pelos dois; rótulo `desempenho`, impressão por tipo e
  comando; sem noite anterior, nenhuma issue é fechada. Resumo do job com as operações críticas e os 10 comandos de
  mais tempo. Testes de unidade em `tests/runtime/test_perf_watch.py` (o job "static" roda quando o script muda).
- Metas: `priv/performance_budget.json` (operação, programa, volume, medido, tempo máximo, linhas lidas máximas).
  - `TestPerformanceBudget` mede cada operação com o volume que cria: tempo pela mediana da ida e volta, linhas
    lidas contadas pelo núcleo na própria transação de cada chamada (opção `measure_reads` da execução, papel
    developer: `seq_tup_read + idx_tup_fetch` de `pg_stat_xact_user_tables`, com base tomada ao abrir a transação;
    sai em `usage.rows_scanned`, com `usage.reads_by_table` — varreduras e leituras pelo índice de cada tabela — e a
    conexão), o menor de 2 ensaios. As estatísticas são lidas duas vezes por transação (na abertura e no fim): lê-las
    depois de cada comando, para dar a parte de cada um, triplicava o tempo medido (L-105). Por isso a parte de cada
    comando (`usage.top_reads`) só sai com `measure_reads: "statements"`, que o teste pede só ao medir de novo uma
    operação acima da meta, para o diagnóstico. O contador do banco inteiro (`pg_stat_user_tables`) só é
    impresso, como pista: ele inclui o trabalho de fundo do núcleo e oscilava de 1,6 mil a 11 mil linhas na mesma
    operação (L-056, L-102). `ANA_PERF_BUDGET=write` regrava medido e meta (2 × medido, ou medido + folga).
  - A tela "Desempenho do SQL" mostra as metas ao lado do p95 da instalação nos últimos 7 dias
    (`GET /api/admin/observability/budget`).
- Fila: o `pending-work.prompt.md` manda listar as issues `desempenho` abertas antes de propor o próximo item; a
  revisão dos limiares (RNF-083-02) fica marcada para 05/01/2027.

## Fase 2 — planos velhos (T-083-07..09, fila 21c6b)
- `ana_db`: quando o contador da conexão (21c4b) passou de 5 000 linhas na transação, antes do commit lê
  `pg_stat_xact_user_tables` (`n_tup_ins + n_tup_upd + n_tup_del` por tabela). Depois do commit, roda `ANALYZE`
  das tabelas acima de 5 000 linhas, fora do caminho da resposta, uma de cada vez, com `statement_timeout` próprio.
  - Registra no log técnico; o custo entra no orçamento de escrita da spec 063.
  - Transação desfeita: não analisa nada.
- Teste de CA-083-05: duas conexões de programa com `EXPLAIN` da mesma leitura, antes e depois da gravação.
- Varredura (D9):
  - consulta ao catálogo: funções em PL/pgSQL e SQL cujo código tem `INSERT`, `UPDATE` ou `DELETE`;
  - comparada com `priv/bulk_writing_functions.json`, como `fk_without_index.json` (lista sem itens velhos), no
    estático (pelas migrações) e na bateria (pelo catálogo);
  - `ana_db` marca o empréstimo quando o comando chama uma função "volume" (nome seguido de "(", padrão compilado
    uma vez) e o commit usa a leitura de `pg_stat_xact_user_tables` da etapa 1; `analytics.refresh` passa a rodar
    numa transação para isso.
- Vigia (D10):
  - a simulação noturna sobe o banco com `ANA_PG_EXPLAIN_MS=200`, `ANA_PG_EXPLAIN_FORMAT=json` e `log_timing=off`
    (como a bateria, 21c4b); `perf` lê o log do banco (`PG_LOG`), separa os planos pela impressão do núcleo (SHA-1
    do texto com os espaços juntados) e guarda os 3 mais lentos de cada comando com as etapas de estimativa errada;
  - `perf-compare` marca "plano" (`plan_jump`) com o mesmo commit da noite anterior: linhas por chamada que saltam
    dela; tempo que sobe com plano registrado e chamada mais lenta 5 vezes maior; e, com qualquer commit, estimativa
    errada nova contra as noites da base que registraram planos (a primeira noite só registra);
  - a issue traz o plano registrado, com as linhas estimadas e reais de cada etapa.
- Notas de L-070 e L-071 (etapa 3):
  - `carry`: os achados de comando da noite anterior (e os mantidos) seguem achados enquanto a piora persiste contra
    a referência guardada neles; sem medida nesta noite, a issue fica aberta sem comentário por até 7 noites;
  - verificador de programas: aceitação `ana:lint-ok` que não aceita nada vira o achado `orphan_acceptance`
    (aviso); `write_in_loop` passa a aceitar a gravação em laço, como `sql_in_loop`.

## Lições aplicadas (P22)
- L-026: a regra de chave estrangeira e o teste da bateria usam a mesma condição.
- L-024: nada roda na máquina local além do banco; tudo no CI.
- L-030: o plano velho só aparece em quem o fez; medir pela conexão que está lenta, não pela consulta isolada.
