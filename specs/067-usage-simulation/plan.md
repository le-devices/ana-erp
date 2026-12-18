# 067 — Plano

## Fase 1 — simular e achar (T-067-01..05, 05b)

### Personas (T-067-01, D1)
- Migração 074: `ana_system.sim_persona` (nome, rótulo, papel, grupos, taxa de erro humano) com oito personas — vendedor,
  comprador, almoxarife, financeiro, técnico de campo, gestor de projetos, aprovador de compras, planejador da produção.
- Cada uma roda como o usuário robô `sim_<nome>` (criado ou reativado na rodada, sem senha, nunca administrador): esbarra
  nas mesmas permissões, escopos e regras que uma pessoa. O aprovador entra no grupo `sim_aprovadores`, que recebe a
  alçada de compra no preparo da rodada.

### Cenários com semente (T-067-02, D2, RNF-067-02)
- O programa `simulation.scenario` (somente leitura) decide o próximo passo de um cenário a partir do estado (semente,
  instância, passo, resultados até aqui): venda (com serviço, cancelamento, entrega, devolução, pagamento pelo extrato),
  compra (aprovação, ordem — automática quando a esteira está ligada —, recebimento parcial, pagamento, devolução ao
  fornecedor), serviço em campo, produção, projeto e estoque — as mesmas rotinas das trilhas da spec 042, com variação.
- Erros humanos: com a taxa da persona, antes de um passo a persona erra (quantidade negativa, pedido sem itens). A rotina
  precisa recusar com mensagem de negócio; aceitar ou responder com erro técnico é achado.
- O dia é sorteado pela semente (mistura venda 4, compra 2, campo, produção, projeto e estoque 1 cada). Mesma semente,
  mesmos dados de partida, mesma versão: os mesmos passos — testado.

### Executor (T-067-03, D5)
- `ana_simulation` (núcleo): uma rodada por vez; recusa na produção; cada passo é uma execução da persona (o próprio
  COMMIT — as esteiras andam como no uso real); `simulation.probe` espera a automação (esteira) chegar ao estado, com
  prazo. Preparo da rodada (clientes, itens, estoques, técnico, alçada) como quem começou, com nomes da rodada
  (`SIM<nº>…`): nada da empresa é tocado. Opcionalmente liga os passos automáticos das esteiras de compra, campo e produção
  durante a rodada e restaura a configuração no fim.

### Oráculos (T-067-04, D4)
- Por passo: passo que uma pessoa faria recusado, erro técnico, acesso negado à persona, erro humano aceito ou respondido
  com erro técnico, esteira que não andou sozinha no prazo.
- No fim (`simulation.oracles`, somente leitura): conciliações de controle que mudaram (spec 042), lançamento
  desbalanceado, saldo de estoque negativo, etapa de esteira com falha ou automática parada; e, pelo núcleo (os programas
  não veem essas filas), mensagens a conectores esgotadas e rotinas agendadas com erro.
- Cada achado tem impressão digital (categoria + chave): o mesmo furo na rodada seguinte é "persistente"; o que sumiu,
  "resolvido".

### Rotina, relatório e aviso (T-067-05, D6)
- Rotina agendada `uso.simulado` (programa `simulation.start`, só administrador), desligada de fábrica: liga-se na
  instância de testes. Administração → Uso simulado: rodar agora (dias, cenários por dia, semente, esteiras), rodadas,
  relatório por categoria com tendência e os passos que reproduzem cada achado, personas. Achado novo vira aviso no sino.

### GitHub Actions (T-067-05b, D6a)
- `.github/workflows/simulation.yml`: toda noite (02:00 de Brasília) e à mão (com semente): sobe a pilha só com dados de
  demonstração, roda 3 dias × 12 cenários com as esteiras ligadas, publica o resumo e o relatório (artefato) e mantém uma
  issue por achado (`.github/simulation.py`, rótulo `uso-simulado`, impressão digital no título): abre as novas (no
  máximo 20 por noite), comenta as que persistem e fecha as que sumiram.

### O que a primeira rodada já mostrou
- `projects.save_project` é só do administrador: a persona gestor não cria projeto — regra do produto; o cenário passou a
  criar o projeto como administrador, e o gestor faz o resto.

## Fase 2 — cobertura (T-067-09..14, 08/12/2026)
- Guarda (feita em 11/12/2026): `TestSimulationCoverage`, na suíte de integração, compara as rotinas que os
  cenários rodam (o programa de cada passo `run(...)` de `simulation.scenario`) com o catálogo do próprio núcleo
  (rotina no menu e rotina que grava, pelo detector de escrita da spec 056, servido na coleta de desempenho). Assim
  o catálogo é exato, sem um segundo detector. A diferença tem que estar em `tests/fixtures/simulation_exceptions.json`
  com o motivo; entrada que sobra (rotina que não existe, que já tem cenário ou que não está no menu nem grava)
  também reprova, como na guarda da L-026. A suíte de integração roda em todo PR que mexe em programas, então
  rotina nova sem cenário nem motivo reprova o PR. `TestExceptionsFile` confere o arquivo sem núcleo, e todo motivo
  "cenário planejado" aponta para uma tarefa aberta.
- Noite: o resumo mostra quantas rotinas estão num cenário ou numa exceção e quantas só numa exceção; a noite
  reprova quando a cobertura executada fica abaixo da noite anterior (D14).
- Etapas do 21c7 (um PR cada, na ordem): guarda e inventário (T-067-09); visita de consultas (T-067-16); mês
  financeiro (T-067-10); fiscal, governo, legislação e BPM (T-067-11); ficha, preço e fornecedor (T-067-12); esteiras
  existentes por inteiro (T-067-17); rodada semanal (T-067-13); erros humanos e concorrência (T-067-14).
- Inventário inicial: cada rotina fora dos cenários recebe um motivo (relatório só de leitura já coberto pela tela,
  configuração do administrador, cenário planejado com a tarefa que o traz). As de "cenário planejado" saem do
  arquivo quando a tarefa entra.
- Cenários novos em `simulation.scenario` (`BUILDERS`), na ordem de D10. Cada um tem o seu oráculo em
  `simulation.oracles`.
- Rodada de 35 dias (D11, relógio simulado decidido em 18/12/2026): workflow próprio `simulation-week.yml`, no
  domingo fora da hora cheia, com disparo de reserva e a mesma porta (uma rodada por semana em Brasília), `DAYS=35`.
  - Relógio: `docker/sim-clock.yml` sobrepõe o compose só nesse job: libfaketime (pacote do Debian, a mesma base das
    duas imagens) por `LD_PRELOAD` no banco e no núcleo, arquivo de relógio num diretório compartilhado, relógio
    monotônico verdadeiro (`FAKETIME_DONT_FAKE_MONOTONIC`) e o Erlang em `+C multi_time_warp` para seguir o relógio
    do sistema. `ANA_SIM_CLOCK_FILE` diz ao núcleo onde fica o arquivo.
  - Núcleo: `ana_sim_clock` escreve o deslocamento (`+Nd`, troca atômica do arquivo) no começo de cada dia simulado e
    espera o banco, o Erlang e os programas verem a data nova. A opção `clock` da rodada é recusada
    (`CLOCK_UNAVAILABLE`) sem o arquivo ou na produção. `ana_py` repassa as variáveis do relógio aos programas só
    quando o relógio está disponível (o ambiente dos programas continua limpo no resto).
  - Fim da rodada com relógio: cenário `fechamento` — conciliações, fechamento do mês anterior à data simulada, um
    lançamento no período fechado como erro humano (deve ser recusado com `PERIOD_CLOSED`) e a data fechada conferida;
    o oráculo de conciliações confere que terminam como começaram (CA-067-09).
  - Relatório: issues com o rótulo `uso-simulado-semana` (a noite não fecha os achados da semana, nem o contrário);
    a semana não entra no histórico de desempenho da noite; o resumo mostra a duração contra a meta de 3 h. `PER_DAY`
    começa em 30 e é ajustado pela primeira rodada medida.
- Erros humanos (T-067-14, D12): catálogo `KINDS` em `simulation.scenario` — valor fora do limite, campo obrigatório
  vazio, data invertida, cliente bloqueado, documento em duplicidade, documento já faturado, permissão que falta e
  lançamento em período fechado —, cada um com a recusa esperada (código; o valor fora do limite aceita qualquer recusa
  de negócio, porque cada rotina tem a sua).
  - Do dia a dia, em qualquer passo, pela taxa de erro da persona (`EVERYDAY`): valor fora do limite e campo
    obrigatório vazio. O campo vazio é escolhido pelo núcleo na declaração da própria rotina (o primeiro parâmetro
    obrigatório presente: lista sem item, texto em branco ou ausente — L-045); rotina sem obrigatório no passo não tem
    o que esquecer.
  - No seu momento: o cenário `erros` roda toda noite (como `ficha` e `mes`) e faz cada erro uma vez, com a persona que
    o faria — vendedor vende ao cliente bloqueado (o preparo da rodada bloqueia um cliente seu) e esquece o cliente;
    comprador pede quantidade negativa e salva a mesma exigência de novo; produção põe o início depois do término;
    financeiro tenta bloquear um cliente (rotina do gestor) e fatura de novo o pedido já faturado ou cancelado. O
    período fechado fica na semana (cenário `fechamento`, precisa do relógio).
  - Oráculo (CA-067-11): aceito ou erro técnico é achado sério; recusado por outro código é achado de atenção
    ("recusou por outro motivo"); recusa sem mensagem é achado de usabilidade.
- Concorrência (CA-067-10): passo `{"action": "race", "mode", "steps": [a, b]}`. O núcleo roda os dois ao mesmo
  tempo, cada um na sua execução e no seu COMMIT, e espera os dois.
  - `one` (faturar × cancelar o mesmo pedido): um passa e o outro é recusado com mensagem. Os dois aceitos é achado de
    contas; nenhum, de atenção; erro técnico, crítico.
  - `once` (o mesmo extrato importado duas vezes ao mesmo tempo): a importação é idempotente (spec 038, linha repetida
    ignorada), então as duas passam. Quem garante "receber uma vez" é a conferência seguinte.
  - Depois de cada corrida, um passo `check` do cenário lê o banco. O pedido tem de estar faturado com título ou
    cancelado sem título. Cada linha do extrato aparece uma vez, e nenhum título do documento fica aberto. Senão é
    achado de contas: estado intermediário.
- Relatório: o resumo da noite e da semana e a tela da rodada mostram os erros do catálogo feitos (quantas vezes cada
  um), os que faltaram e as corridas. Os nomes do catálogo são os mesmos no programa, no núcleo, no resumo e na tela,
  e um teste confere.
- Lições aplicadas: L-024 (nada disso roda na máquina local; tudo no CI) e L-026 (guarda com arquivo de
  exceções e motivo).
