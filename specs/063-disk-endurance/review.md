# 063 — Revisão de escrita desnecessária (fase 2, RF-063-06, D9)

Cada funcionalidade já implementada foi revista procurando o que D9 descreve: reescrita de linhas que não mudaram,
"visto em" gravado a cada ciclo, contadores gravados em vez de mantidos em memória, expurgo linha a linha em vez de
partição, índices que não pagam a escrita, cópias que repetem o que não mudou. Muda só o que se mede; o que já está
certo fica como está (CA-063-05: cada achado com a escrita antes e depois).

**Como se mediu.** A suíte `baseline` da bateria (spec 062) mede a mudança e a base do pull request uma depois da
outra no mesmo runner e passou a mostrar o **perfil ocioso** (`tests/load/core_baseline.py`): transações e WAL por
hora com ninguém usando o sistema, as tabelas gravadas (linhas inseridas, alteradas, apagadas) e um censo de todos
os comandos que o banco executou na janela (`log_statement = 'all'` só durante ela). A janela começa 3 min depois
da partida do núcleo e 65 s depois da carga — a partida (inventário, conselheiro) e as descargas por minuto do que a
carga deixou não são o que um sistema ocioso faz.

## T-063-06 — Ciclos ociosos

| Achado | Antes | Agora |
|---|---|---|
| Voltas automáticas dos parâmetros técnicos (spec 077) consultavam o banco 20 vezes por segundo | Sem nenhuma mudança temporária pendente, `min(until)` é NULL e `GREATEST(0, NULL)` é **0**: o temporizador era armado em 50 ms para sempre — um `UPDATE` e um `SELECT` em `technical.parameter_version` a cada 50 ms, ~40 das ~44 transações/s do banco ocioso (2.375 de cada em 120 s) | NULL quando nada está pendente: nenhum temporizador; com algo pendente, arma na data (`ceil`, nunca antes). **Banco ocioso: 42,8 → 3,8 transações/s (−91%)**, mesmo runner. Teste: `test_t_063_06_nothing_pending_nothing_polled` |

Revisto, sem mudança (o censo mostra o que sobra):
- **Agendador, integração e alertas**: uma volta de segurança a cada 10 s (spec 062, fase 3) — leituras, nenhuma
  escrita; o resto chega por evento e temporizador na data.
- **Motor de processos (BPM) e esteiras**: um ciclo a cada 5 s com a varredura de fatos do ERP a cada
  `ANA_BPM_SWEEP_MS` (5 s em desenvolvimento, 30 s em produção). Os `UPDATE … RETURNING` não acham linha e não
  gravam. Os fatos do ERP (documentos mudando) não têm evento próprio: a varredura fica.
- **Saúde**: uma amostra de métricas por nó a cada 5 min (`metric_sample`) — é o histórico dos gráficos e das
  regras de alerta.
- **Verificações, conselheiro, estatísticas de SQL, desempenho das telas**: 5 min, 15 min e descargas de 60 s, já
  em lote; o conselheiro só regrava um achado quando ele muda (ou uma vez por dia).
- **Tarefas internas** (`task_run`) e **verificação de integridade dos arquivos**: corrigidos antes desta fase
  (item 7a da fila; ver `tasks.md`).
- **Estatísticas de SQL no ocioso**: a única tabela gravada na janela (`sql_stat`, 18 linhas numa descarga) é a
  cauda das execuções da carga.

WAL do sistema ocioso no regime: **~262 KB/h** nos dois lados (orçamento da fase 1: 229 KB/h, tolerância 200%).
O que sobra é do próprio PostgreSQL (checkpoints, estatísticas, autovacuum).

## T-063-07 — Operação

| Achado | Antes | Agora |
|---|---|---|
| Preferência de tela igual regravava a linha | Reabrir uma tela com o mesmo arranjo (divisores, painéis, tabela) mandava o mesmo valor e regravava `ui_setting` (e o `updated_at`) | Só grava o que mudou e responde salvo do mesmo jeito; o limite de preferências continua valendo. Teste em `test_ca_020_12` |
| Olhada da licença regravava o estado a cada hora | `UPDATE license_state SET last_seen = greatest(...)` a cada hora, mesmo no mesmo dia — depois de cada checkpoint, uma página inteira (8 KB) no WAL | Uma vez por dia; a data anterior continua indo para a verificação do relógio |

Revisto, sem mudança:
- **Execuções**: execução curta não grava registro (`START_RECORD_MS`); o registro final é um só (spec 062).
- **API pública**: registro das chamadas em lote a cada segundo; uso diário somado em memória e gravado a cada 10 s
  por cliente com chamadas; "último uso" da chave de API no máximo uma vez por minuto.
- **Sessões**: validadas em memória; a sessão não grava "visto em" por pedido.
- **Chamadas de conector**: registro em lote (spec 062, T-062-11).
- **E-mail** (spec 044): vai pela fila de integração — uma mensagem por e-mail, marcada entregue uma vez.
- **Arquivos e envios em partes**: o conteúdo vai uma vez ao disco; as partes são apagadas ao terminar (spec 016).

## T-063-08 — Dados e manutenção

| Achado | Antes | Agora |
|---|---|---|
| Fato de vendas refeito a cada atualização | Qualquer mudança nas vendas fazia a atualização periódica (até a cada 5 min) esvaziar `analytics.sales_fact` e gravar de novo **todo o histórico faturado** — custo que crescia com o histórico | Acrescenta só os pedidos faturados desde a anterior. Refaz tudo só quando o carregado não fecha mais — fatura cancelada ou emitida de novo, pedido confirmado depois de um posterior — ou quando uma pessoa pede. A conferência é a contagem e a soma dos ids dos pedidos faturados, lidas no mesmo comando que acrescenta (uma fotografia só). Seis cenários validados num postgres descartável (o fato igual ao faturado em todos). Migração 098; teste `test_t_063_08_the_fact_grows_by_what_was_invoiced` |
| Arquivo de WAL copiava 16 MB por troca de segmento | Cada troca pelo `archive_timeout` copiava o segmento inteiro, mesmo quase vazio: com pouca atividade e a janela padrão de 5 min, ~4,6 GB/dia de cópia | O segmento vai comprimido, com o mesmo nome (gravado em `.part` e renomeado). Medido: **16 MB → ~25 KB** por segmento trocado antes de encher, inclusive os reciclados — 5 min ≈ 7 MB/dia com pouca atividade. A restauração (`restore-test.sh`, `ana-ctl`) lê os comprimidos e os antigos; ensaio de recuperação até o fim com um arquivo misto restaurou tudo; `pg_archivecleanup` segue pelo nome. Coberto pelo teste de recuperação da suíte de caos |

Revisto, sem mudança:
- **Retenção e expurgos**: os acessos (a maior tabela) já são particionados por dia e a partição vencida sai
  inteira (`DROP`); o resto sai em lotes pequenos uma vez por dia, volume que não justifica partição.
- **Visões materializadas do analítico**: atualizadas em modo concorrente — só a diferença vai para a visão; a
  atualização só roda quando as vendas ou o estoque mudaram.
- **Índices pouco usados**: o conselheiro já aponta, em cada cliente, índice sem uso que custa escrita
  (`unused_index`) — o uso real é que diz quais não se pagam.
- **Cópias de base** (`ana-ctl backup`, `backup.sh base`): diárias e comprimidas, com limpeza do WAL anterior à
  cópia mais antiga mantida. Uma cópia incremental só existe a partir do PostgreSQL 17.
- **Cópia entre ambientes** (spec 034): sem tabela de preparação desde o item 7a.
