# 083 — Vigia de desempenho: a medição do banco vira trabalho na fila

Situação: planejada (08/12/2026, pedido do dono do produto); fase 0 (regra de chave estrangeira do motor de
dicas) no item 21c5 da fila, fase 1 no item 21c6.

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
  final, sem gravar no banco simulado (P15).

## Requisitos
- **RF-083-01** Regra de chave estrangeira do motor de dicas corrigida (D5), com teste. As outras regras ganham
  casos de teste.
- **RF-083-02** Coleta ao fim da simulação noturna (D1): `perf.json` com comandos (por impressão do comando:
  chamadas, total, médio, máximo, linhas por chamada, tipo de plano), dicas, tamanho das tabelas e tempos das
  operações críticas. Guardado como artefato por 90 dias.
- **RF-083-03** Comparação com as últimas 7 noites e com a última noite da versão anterior (D2): plano trocado,
  linhas por chamada (+50 %), chamadas por execução (+100 %), tempo médio (+30 % em 2 noites seguidas), dica nova.
- **RF-083-04** Issues abertas e fechadas como na spec 067 (D3), com o rótulo `desempenho`.
- **RF-083-05** Metas das operações críticas (D4) num arquivo `tests/fixtures/performance_budget.json`, medidas na
  bateria com volume fixo. A tela de desempenho da instalação mostra a mesma meta.
- **RF-083-06** A fila (`scripts/pending-work.prompt.md`) recebe uma linha por issue de desempenho aberta, para
  ser decidida como qualquer outro item.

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
