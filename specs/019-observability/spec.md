# 019 — Observabilidade e dicas de otimização

Situação: implementada; faltam regras de alerta configuráveis (T-019-08b) e OpenTelemetry (T-019-09b)

## Problema
Quando algo fica lento ou falha, é preciso responder rápido: o que está
doente, desde quando, em qual programa, em qual linha, em qual SQL — e o que
fazer. O monitor atual (spec 011) mostra só o estado instantâneo.

## Histórias
- **H1** Como administrador, vejo a saúde de cada componente (núcleo, pools de
  banco, processos Python, PostgreSQL, disco, filas, agendador, integrações)
  com estado verde/amarelo/vermelho e histórico.
- **H2** Como desenvolvedor, abro uma execução e vejo a **linha do tempo**:
  cada SQL (texto, parâmetros mascarados, duração, linhas), chamadas
  aninhadas, chamadas remotas, saída, e o **stack trace completo** em caso de
  erro (quadros do programa e das bibliotecas ANA, com variáveis locais do
  quadro do erro).
- **H3** Como desenvolvedor, ligo o **perfilamento** de um programa e vejo onde
  o tempo é gasto (funções Python e SQL), por linha.
- **H4** Como administrador, recebo **dicas de otimização** priorizadas:
  consultas lentas sem índice, N+1 (mesma consulta repetida em laço), lotes
  que deveriam usar `sql_batch`, programas perto dos limites, timeouts
  recorrentes, pools saturados, índices não usados, tabelas inchadas.
- **H5** Como operador, integro com ferramentas externas (métricas no formato
  Prometheus, logs estruturados JSON, rastros OpenTelemetry).
- **H6** Como administrador, defino alertas (limiar, duração, destino) e vejo
  incidentes abertos.

## Requisitos funcionais
- **RF-019-01** Verificações de saúde por componente, periódicas, com estado,
  mensagem, latência e histórico de 30 dias; `GET /health` (resumo público) e
  `GET /api/admin/health` (detalhe).
- **RF-019-02** Métricas: execuções por programa/status, duração (histograma),
  CPU, memória, SQL por execução, erros por código, filas e pools, uso do
  PostgreSQL (conexões, cache hit, bloqueios, replicação), métricas do BEAM
  (memória, processos, filas de mensagens, reduções). Exposição em
  `/metrics` (formato Prometheus, autenticado) e armazenamento resumido para
  gráficos no Estúdio.
- **RF-019-03** Rastreamento de execução (`ana_system.execution_trace`):
  eventos com tempo relativo — `sql` (texto normalizado, parâmetros
  mascarados, duração, linhas), `call`, `remote`, `library_load`, `output`,
  `error` — amostragem configurável (sempre em erro e em execuções lentas;
  percentual nas demais) e retenção configurável.
- **RF-019-04** Stack trace detalhado em erros: todos os quadros de programas
  e bibliotecas ANA (arquivo, linha, função, código), com variáveis locais do
  quadro do erro (repr truncado, campos sensíveis mascarados); visível só para
  `developer`+ (chamadores externos continuam sem rastro, RF-003-04).
- **RF-019-05** Perfilamento sob demanda por programa/execução: tempo por
  função e por linha (amostragem estatística de baixa sobrecarga) e tempo em
  SQL × Python; resultado navegável no Estúdio (tabela e gráfico de chama).
- **RF-019-06** Consultas lentas: registro das que passam do limiar com
  `EXPLAIN` (sem executar de novo quando possível; `pg_stat_statements` quando
  disponível), plano resumido e destaque de varreduras sequenciais em tabelas
  grandes.
- **RF-019-07** Motor de dicas (`ana_advisor`) com regras e evidências:
  N+1 (mesma consulta ≥ N vezes por execução), consulta lenta com seq scan
  em coluna filtrada (sugere índice com DDL proposto), FK sem índice,
  programa com p95 > 80 % do limite, timeouts recorrentes, saída grande,
  pool com espera, índice não usado, tabela com muito espaço morto. Cada dica:
  severidade, impacto estimado, evidência (execuções/consultas), ação sugerida,
  dispensar/adiar.
- **RF-019-07a** Desempenho do SQL (pedido do dono do produto): cada comando
  SQL de cada execução é medido (duração, linhas, linha do programa que o
  chamou) e agregado por comando normalizado (chamadas, tempo total, médio e
  máximo, linhas, programas, primeira e última vez). Tela com os comandos que
  mais consomem tempo, os lentos com plano resumido e a sugestão de
  otimização (ex.: `CREATE INDEX CONCURRENTLY …`), em gráfico e tabela.
- **RF-019-07b** Análise estática do SQL dos programas (problemas futuros):
  ao salvar (e na partida, para os já salvos), o ERP examina as consultas do
  código e aponta, com a linha: `SELECT *`, `LIKE '%…'` (não usa índice),
  função sobre coluna no filtro (pede índice de expressão), `UPDATE`/`DELETE`
  sem `WHERE`, paginação por `OFFSET`, `NOT IN (SELECT …)`,
  `ORDER BY random()`, atualização em lote juntada a `unnest` só pela
  chave, sem a chave também em `= ANY(…)` (L-110), SQL montado com
  f-string/concatenação (risco de injeção e sem reaproveitar plano) e SQL
  dentro de laço (N+1 provável), com a sugestão de correção.
- **RF-019-07c** Crescimento: o ERP registra diariamente o tamanho das tabelas
  e projeta 90/180 dias; consulta que hoje faz varredura completa numa tabela
  que cresce gera dica preventiva ("hoje 12 ms; com o crescimento, ~200 ms em
  6 meses"), antes de virar problema.
- **RF-019-08** Alertas: regras sobre métricas/saúde (limiar, janela,
  severidade), destinos (e-mail, webhook, Estúdio), silenciamento e incidentes
  com início/fim.
- **RF-019-09** Logs estruturados (JSON) com correlação: `execution_id`,
  usuário, programa, requisição; consulta e filtro no Estúdio.
- **RF-019-10** Exportação OpenTelemetry (rastros e métricas) opcional por
  configuração.

## Requisitos não funcionais
- **RNF-019-01** (performance) Sobrecarga do rastreamento < 5 % no p95 com
  amostragem padrão; perfilamento desligado por padrão.
- **RNF-019-02** (segurança) Parâmetros SQL e variáveis com nomes sensíveis
  (`password`, `token`, `secret`, `cpf`…) mascarados; métricas e detalhes só
  para `admin`/`developer`.
- **RNF-019-03** (robustez) Observabilidade nunca derruba o negócio: buffers
  limitados, descarte com contagem quando sobrecarregado, gravação assíncrona.
- **RNF-019-04** Retenção e particionamento por tempo (traces, métricas,
  logs), com limpeza automática.

## Critérios de aceite
- **CA-019-01** Derrubar o banco deixa `database` vermelho em ≤ 10 s e abre
  incidente; voltar fecha o incidente.
- **CA-019-02** Execução com erro mostra stack trace com linha e variáveis
  locais do quadro do erro; chamada remota do mesmo erro não mostra.
- **CA-019-03** Programa que faz a mesma consulta 500 vezes em laço gera dica
  N+1 com sugestão de `sql_batch`/JOIN e a evidência.
- **CA-019-04** Consulta lenta por coluna sem índice gera dica com
  `CREATE INDEX` sugerido.
- **CA-019-05** Perfilamento mostra a função mais custosa de um programa de
  teste.
- **CA-019-06** `/metrics` exige autenticação e expõe as métricas de execução.
- **CA-019-07** Comando SQL lento aparece na tela de desempenho com chamadas,
  tempo total/máximo, programa e plano resumido.
- **CA-019-08** Programa com `SELECT *`, `LIKE '%x'`, SQL em f-string e SQL
  dentro de laço recebe os apontamentos estáticos com as linhas corretas.
- **CA-019-09** Varredura completa em tabela que cresce gera dica preventiva
  com a projeção.
- **CA-019-10** Regra de alerta sobre métrica com janela de 20 s só abre o
  incidente depois que a condição dura a janela inteira; o aviso chega ao
  Estúdio e ao conector escolhido (com os e-mails destinatários), e o
  encerramento também chega ao conector quando a condição passa ou a regra é
  desativada. Silêncio em vigor registra o incidente sem avisar ninguém; ao
  encerrar o silêncio, o incidente ainda aberto avisa. Remover a regra encerra
  os incidentes dela e mantém o histórico (T-019-08b).

## Alertas configuráveis (T-019-08b)
- Regra: nome, origem (saúde de componente — qualquer um ou um específico, a
  partir de amarelo ou de vermelho — ou métrica do nó: execuções em andamento,
  falhas por minuto, memória do núcleo, processos Erlang, espera por conexão
  com o banco, processos Python prontos), comparação e limiar, janela
  (0 a 86.400 s), gravidade (informação, atenção, sério, crítico) e destinos.
- Destinos: aviso no Estúdio; mensagem `alert.opened`/`alert.closed` na fila de
  saída de um conector de integração (spec 017: novas tentativas, assinatura,
  hosts permitidos), que entrega por webhook ou por gateway de e-mail aos
  destinatários informados. A variável `ANA_ALERT_WEBHOOK` continua valendo
  como destino de contingência, chamado na hora.
- Avaliação a cada 10 s em cada nó; incidente por regra, alvo e nó. Com o
  banco fora do ar, as regras já lidas continuam valendo e as gravações
  esperam em memória, na ordem. O comportamento anterior (componente vermelho
  abre incidente crítico) virou a regra inicial "Componente em falha".
- Silêncio: por regra, alvo e nó (vazio = todos), de 1 minuto a 30 dias, com
  motivo; é encerrado, nunca apagado. Vale desde o instante em que é criado:
  a avaliação usa o relógio do nó com frações de segundo e conta o início e o
  fim a partir do relógio do banco, então um silêncio criado logo antes de
  ativar a regra já segura o primeiro aviso. Regras e silêncios ficam no
  registro de administração.
