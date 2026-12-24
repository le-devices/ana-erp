# 083 — Vigia de desempenho: a medição do banco vira trabalho na fila

Situação: concluída (20/12/2026; pedido do dono do produto em 08/12/2026); fase 0 (regra de chave estrangeira do motor de
dicas) concluída (PR #68, 08/12/2026); fase 1 (vigia noturna e metas) concluída (PR #69, 09/12/2026); ruído das dicas repetidas corrigido (L-070, PR #154,
19/12/2026); fase 2 no item 21c6b da fila, em três etapas: etapa 1 (análise logo depois do commit
que gravou em volume, T-083-07) concluída (PR #158, 20/12/2026); etapa 2 (funções que gravam em volume listadas
com motivo, marcação no núcleo e varredura na bateria, T-083-08) concluída (PR #159, 20/12/2026); etapa 3 (vigia
classifica o salto sem mudança de código como "plano", com o `auto_explain` na noite, T-083-09, e as notas da
L-070 e da L-071) concluída (PR #161, 20/12/2026); orçamento de desempenho determinístico (item 21e0,
T-083-10: as linhas lidas pela transação da operação decidem; planos velhos entre transações pequenas, L-102..L-105)
concluído (PR #180, 24/12/2026).

## Problema
O ERP já mede muito, e mede sozinho:

- cada comando SQL de cada execução (`ana_sql_stats`, RF-019-07a);
- o motor de dicas (`ana_advisor`): varredura completa lenta, chave estrangeira sem índice, índice não usado,
  espaço morto, crescimento projetado;
- a análise estática do SQL dos programas;
- os comandos acima de 1 s no log do banco;
- o tempo de abertura das telas;
- o orçamento de escrita em disco, as transações longas e as classes de custo conhecidas, a cada PR;
- uso simulado de vários dias, toda noite (spec 067).

Mas nada disso chega ao desenvolvimento de forma periódica. As dicas ficam na instalação, a simulação noturna
não guarda o desempenho, e a bateria só diz verde ou vermelho: uma operação que fica 30 % mais lenta a cada
versão passa despercebida até estourar um tempo limite. Foi o que aconteceu na 21c4 (L-026): a limpeza de
clientes levava 35–61 s, e só se notou porque a bateria ficou lenta.

A regra de chave estrangeira sem índice do motor de dicas tem a mesma falha que causou a L-026: aceita um
índice parcial, que a conferência da chave estrangeira não usa, e por isso nunca apontou
`finance.receipt.party_id`.

## Decisões
- **D1 — Toda noite, medida e comparada.** A simulação noturna (spec 067), ao terminar, coleta o desempenho:
  comandos SQL agregados, dicas do motor, tamanho das tabelas e tempos das operações críticas. Compara com as
  noites anteriores e com a versão anterior do produto.
- **D2 — Sinais estáveis antes do relógio.** O tempo de parede varia muito entre máquinas do CI, então pesam mais
  os sinais que não dependem da máquina: plano trocado (índice → varredura completa), linhas lidas por chamada,
  chamadas por execução (N+1) e dica nova. O tempo só conta quando a piora se repete em 2 noites seguidas e passa
  de um limiar.
- **D3 — Achado vira issue, com evidência.** Como já faz a simulação: piora ou dica nova de severidade média ou
  maior abre uma issue com o comando, os programas que o chamam, o plano antes e depois e o que fazer. Achado que
  some fecha a própria issue. Os números vão para o resumo do job e para um artefato.
  Revisão de 19/12/2026 (L-070): dica é "nova" quando não aparece em nenhuma noite da base de comparação (as 7
  últimas e a última da versão anterior), não só na noite anterior; a issue de uma dica só fecha depois de 7 noites
  seguidas sem ela (a dica só aparece nas noites em que um cenário sorteado roda o programa). Achado que volta
  reabre a mesma issue; issue fechada por uma pessoa como "não planejado" fica fechada.
  Revisão de 20/12/2026 (etapa 3 da fase 2, L-070 "onde mais", L-076): os achados de comando (plano trocado, linhas,
  chamadas, tempo, plano) continuam achados enquanto a piora persiste contra a referência medida antes dela, guardada
  no achado da noite anterior — não contra a mediana das 7 noites, que absorvia a piora em ~4 noites (o plano trocado
  já sumia na noite seguinte). Noite em que o comando não rodou mantém a issue aberta sem comentário, por até 7 noites.
- **D4 — Metas para as operações críticas.** Criar pedido, faturar, importar extrato, identificar recebimentos,
  baixar títulos, fechar período e abrir o visualizador de documentos têm meta de tempo e de linhas lidas com
  volume conhecido. A meta fica num arquivo do repositório e é medida na bateria. Passar da meta reprova o PR;
  mudar a meta é uma decisão registrada no próprio PR.
- **D5 — Regras do motor de dicas conferidas como código.** Cada regra tem teste com um caso que deve apontar e
  outro que não deve. A regra de chave estrangeira só aceita índice que a conferência usa: índice sem predicado,
  ou com predicado `coluna IS NOT NULL`, com a coluna na primeira posição (L-026).
- **D6 — Nada de dado de cliente.** O repositório é público: a medição usa só a simulação com dados de
  demonstração e a bateria. As instalações continuam com a sua tela de desempenho, sem enviar nada para fora.
- **D7 — Custo da vigia medido.** A coleta não pode mudar o que mede: lê as tabelas de estatística uma vez, ao
  final, sem gravar no banco simulado (P15). Antes de ler, grava só nas tabelas do próprio núcleo o que já gravaria
  sozinho: as estatísticas do último minuto e a passada do motor de dicas.
- **D8 — Planos velhos em todas as conexões (L-030).** Desde o 21c4b, o núcleo refaz os planos da conexão que
  gravou 5 000 linhas. As outras conexões do pool continuam com os planos feitos quando a tabela era pequena, até
  o autovacuum analisá-la. Por isso a análise acontece no fim da própria transação que gravou em volume. Antes do
  commit, o núcleo lê em `pg_stat_xact_user_tables` as tabelas que ela alterou. Depois do commit, roda `ANALYZE`
  só nas que passaram de 5 000 linhas alteradas. Não há leitura periódica: um limiar fixo maior que o do
  autovacuum (50 linhas + 10 %) quase nunca agiria, e um menor faria trabalho em dobro. O `ANALYZE` invalida os
  planos de todas as conexões e renova a distribuição dos valores. Ele não bloqueia leitura nem gravação, só outra
  análise ou a criação de índice na mesma tabela. A escrita em disco que ele faz é medida no orçamento da spec 063
  (P15).
- **D9 — Gravação em volume dentro do banco.** Uma função ou gatilho que grava muitas linhas numa só chamada
  (`SELECT fn()`) não aparece no contador do núcleo. Essas funções são varridas uma vez e ficam numa lista com o
  motivo: "volume" ou "limitada" (grava pouco por chamada, ou na proporção do comando que o núcleo já conta). Na
  chamada de uma função de volume, o núcleo marca a conexão e, no commit, lê do próprio banco quantas linhas cada
  tabela teve (D8) — a contagem exata, sem mudar a função (decidido na etapa 2, em vez de cada função devolver a
  contagem). Uma função que chama outra de volume é de volume também. Uma função nova que grava sem estar na lista
  falha a bateria, como já acontece com as chaves estrangeiras sem índice.
- **D10 — Salto sem mudança de código.** Se um comando piora de uma noite para outra sem mudança de versão, ou
  piora numa mesma noite, a causa provável é o plano: um plano genérico ruim para valores desiguais, ou uma
  estatística velha. A vigia aponta isso como "plano". A simulação noturna roda com `auto_explain` sem cronometrar
  cada etapa (`log_timing=off`, como a bateria): cronometrar tudo mudaria o que a vigia mede (D7). A issue traz o
  plano registrado, com as linhas reais de cada etapa.
  Detalhe (etapa 3, 20/12/2026): o relógio sozinho nunca diz "plano" (CA-083-04). A vigia classifica como "plano":
  (a) linhas por chamada que saltam da noite anterior para esta com o mesmo commit; (b) tempo médio que sobe 30 %
  com o mesmo commit só quando há plano registrado nesta noite e a chamada mais lenta é 5 vezes a da noite anterior
  (as máquinas variam ~2 vezes); (c) plano registrado com uma etapa que lê tabela e errou a estimativa 100 vezes, com
  10 000 linhas ou mais de um dos lados — o retrato do plano genérico ruim e da estatística velha — e que nenhuma noite
  da base com planos registrados teve. O `auto_explain` grava em JSON (limite de 200 ms) só na simulação noturna.

## Requisitos
- **RF-083-01** Regra de chave estrangeira do motor de dicas corrigida (D5), com teste. As outras regras ganham
  casos de teste.
- **RF-083-02** Coleta ao fim da simulação noturna (D1): `perf.json` com comandos (por impressão do comando:
  chamadas, total, médio, máximo, linhas por chamada, tipo de plano), dicas, tamanho das tabelas e tempos das
  operações críticas. Guardado como artefato por 90 dias.
- **RF-083-03** Comparação com as últimas 7 noites e com a última noite da versão anterior (D2): plano trocado,
  linhas por chamada (+50 %), chamadas por execução (+100 %), tempo médio (+30 % em 2 noites seguidas), dica nova.
- **RF-083-04** Issues abertas e fechadas como na spec 067 (D3), com o rótulo `desempenho`.
- **RF-083-05** Metas das operações críticas (D4) num arquivo `priv/performance_budget.json`, medidas na
  bateria com volume fixo; as linhas lidas são as da transação da própria operação, contadas pelo núcleo (L-102),
  nunca o contador do banco inteiro. A tela de desempenho da instalação mostra a mesma meta (por isso o arquivo vai no pacote,
  como `priv/disk_budget.json`).
- **RF-083-06** A fila (`scripts/pending-work.prompt.md`) recebe uma linha por issue de desempenho aberta, para
  ser decidida como qualquer outro item.
- **RF-083-07** Análise, no fim da transação, das tabelas que ela alterou em volume (D8), com o custo medido. Também (L-104, 23/12/2026) das tabelas em que uma transação de pelo menos 100 linhas gravadas inseriu e cujo arquivo já tem o dobro das páginas que o planejador viu na última análise (4 páginas a mais, no mínimo): crescer em muitas transações pequenas, uma logo depois da outra, também deixava planos velhos, porque um plano só é refeito quando a estatística muda.
- **RF-083-08** Varredura das funções e gatilhos que gravam (D9): lista `priv/bulk_writing_functions.json` (vai no
  pacote: o núcleo lê dela as funções de volume), com o tipo e o motivo de cada uma, e o teste da bateria.
- **RF-083-09** A vigia classifica como "plano" o salto sem mudança de código (D10) e anexa o plano do
  `auto_explain` (os 3 mais lentos de cada comando, até 200 comandos, em `perf.json`).

## Requisitos não funcionais
- **RNF-083-01** A coleta leva menos de 30 s e não grava no banco simulado.
- **RNF-083-02** Falso alarme: no máximo 1 issue por semana que se revele ruído. Se passar disso, os limiares
  são revistos na própria spec.

## Critérios de aceite
- **CA-083-01** Uma chave estrangeira com só índice parcial (`WHERE status = 'x'`) gera a dica; com índice
  `WHERE col IS NOT NULL` ou sem predicado, não gera.
- **CA-083-02** Um programa de teste que troca um índice por varredura completa, rodado na simulação, gera uma
  issue com o plano antes e depois. Desfeita a mudança, a issue se fecha.
- **CA-083-03** Uma operação crítica acima da meta reprova a bateria com o nome da operação, a meta e o medido.
- **CA-083-04** Duas noites sem mudança de código não abrem issue por tempo.
- **CA-083-05** Uma conexão grava 20 000 linhas numa tabela pequena. Uma segunda conexão, com o plano feito
  antes, faz a mesma leitura por chave. Logo depois do commit da primeira, ela já lê pelo índice.
- **CA-083-06** Uma função nova que grava em laço, fora da lista e sem devolver a contagem, reprova a bateria.
- **CA-083-07** Um comando com plano genérico ruim, montado na simulação, gera uma issue classificada como
  "plano", com o plano registrado.
