# 083 — Tarefas

Plano em plan.md (fase 0: T-083-01; fase 1: T-083-02..06; fase 2: T-083-07..09; item 21e0 da fila: T-083-10).

- [x] T-083-01 Regra de chave estrangeira do motor de dicas só aceita índice utilizável; casos de teste das regras (RF-083-01, D5, CA-083-01)
- [x] T-083-02 Coleta `perf.json` ao fim da simulação noturna, sem gravar no banco (RF-083-02, D1, D7, RNF-083-01)
- [x] T-083-03 Comparação com as 7 noites anteriores e com a versão anterior, sinais estáveis primeiro (RF-083-03, D2, CA-083-04)
- [x] T-083-04 Issues de desempenho abertas e fechadas com evidência (RF-083-04, D3, CA-083-02)
- [x] T-083-05 Metas das operações críticas medidas na bateria (RF-083-05, D4, CA-083-03)
- [x] T-083-06 Issue de desempenho entra na fila; revisão dos limiares depois de 4 semanas (RF-083-06, RNF-083-02)
- [x] T-083-07 Análise no fim da transação das tabelas que ela alterou em volume, com o custo no orçamento de escrita (RF-083-07, D8, CA-083-05)
- [x] T-083-08 Varredura das funções e gatilhos que gravam em volume, com a lista e o teste da bateria (RF-083-08, D9, CA-083-06)
- [x] T-083-09 Vigia classifica o salto sem mudança de código como "plano", com o `auto_explain` na simulação (RF-083-09, D10, CA-083-07)
- [x] T-083-10 Orçamento determinístico: as linhas lidas pela transação da operação decidem (`measure_reads`), a tabela que dobrou entre transações pequenas é analisada depois do commit, o extrato é medido sobre ao menos 3 000 linhas (RF-083-05, RF-083-07, CA-083-03; L-102..L-105, PR #180); as tabelas medidas começam compactas — aspiradas, índices reconstruídos, analisadas — e chamadas desiguais imprimem a leitura por tabela de cada uma (L-106, L-107, PR #183)
