# 067 — Uso simulado contínuo: usuários sintéticos percorrendo esteiras inteiras

Situação: fase 1 implementada (nov/2026), a pedido do dono do produto em 21/11/2026: personas robô percorrendo esteiras inteiras pela API com semente, erros humanos, oráculos de automação e de contas, relatório com tendência, rotina agendada fora da produção e workflow noturno no GitHub Actions com uma issue por achado. Fase 2 (cobertura: todas as rotinas num cenário ou com motivo, cenários novos, mês inteiro, mais erros humanos e concorrência) planejada em 08/12/2026, a pedido do dono do produto, depois da 083 fase 1. A antiga fase 2 (telas, perfil real, trilhas) passa a ser a fase 3. Em 11/12/2026 o dono do produto pediu uma suíte noturna que garanta robustez e cobertura real (a noite rodava 36 cenários e tocava ~43 de ~310 rotinas): noite maior já (item 21c6f, concluído no PR #72 em 11/12/2026) e as metas da D14 para a fase 2. Fase 2, etapa 1 (T-067-09, PR #86, 12/12/2026): guarda de cobertura na bateria — toda rotina do produto que aparece no menu ou grava está num cenário ou em `tests/fixtures/simulation_exceptions.json` com motivo que cita uma tarefa aberta — e o resumo da noite reprova quando a cobertura cai. Etapa 2 (T-067-16, PR #87, 12/12/2026): visita de consultas — uma vez por noite, depois do último dia, cada persona abre as 75 consultas só de leitura do menu da sua área com os dados da rodada; consulta recusada vira achado e a visita segue. Etapa 3 (T-067-10, PR #88, 12/12/2026): mês financeiro — uma vez por noite, antes da visita, o administrador prepara conta, centros, rateio, orçamento, condição, regra e pasta de extratos da rodada; venda faturada e cobrada; PIX de pagador desconhecido associado, deixado como crédito e compensado; TED baixada à mão, desfeita e baixada de novo; a persona nova contador lança a folha e bloqueia e libera o cliente; rateio, conciliação geral e período antigo fechado e reaberto. A cobrança pelo gateway fica fora (sistema externo, RNF-067-01). Etapa 4 (T-067-11, PR #90, 12/12/2026): o mês do fiscal, com a persona nova fiscal — tributo, atributos, tabela, regra com caso de teste, nova vigência, cálculo e simulação da própria rodada; norma à mão preenchida, medida, enviada, retirada, reenviada e aprovada por outra pessoa; tudo retirado no fim — e um processo com aprovação (aprovado, devolvido e recusado, cancelado), com a sonda que acha tarefa de processo parada. Coleta de fontes, leitura pelo modelo de linguagem, início por mensagem e pacote do produto ficam como exceção com motivo (sistema externo ou impostos da empresa inteira). O portal do cliente e do fornecedor não tem rotina própria no catálogo (é servido por rotas): nada a cobrir pela guarda. Etapa 5 (T-067-12, PR #105, 13/12/2026): a ficha de cadastro — item e fornecedor novos, importação com prévia e confirmação, junção de duplicados, exclusão, inativação e reativação, campo sensível sob aprovação (o preço pedido pela persona nova precos e aprovado por outra pessoa, política da empresa restaurada no fim) e campos da empresa ligados, preenchidos e desligados —; o preço com regra, caso de teste, cálculo explicado, reajuste em lote aprovado e importação de preços; e o fornecedor certificado, com exigência, certificado, revogação, exceção decidida, lista de verificação inativa e vigia de vencimentos. Envio e revisão de certificado pelo portal (anexo) e consulta a listas externas ficam como exceção com motivo. Etapa 6 (T-067-17) em três partes; parte a (PR #107, 13/12/2026): venda além do caminho feliz (exceções da política de atendimento só do cliente da rodada, pedido retido liberado, pedido com falta suprido, cancelado e reaberto, preço abaixo do limite do vendedor aprovado pela persona precos, fatura cancelada e emitida de novo no pedido e na OS, checklist e rota do técnico), compras e estoque (reposição num depósito da rodada, nota do fornecedor acima da tolerância aceita por outra pessoa com a configuração da empresa restaurada, ordem cancelada, quarentena, contagem) e fábrica (recurso, roteiro, previsão, planejamento num cenário da rodada, apontamento, entrega e encerramento, previsão apagada no fim). O vendedor simulado tem limite de desconto de 10 % (migração 113). Parte b (PR #109, 13/12/2026): um projeto do começo ao fim — perfil e modelo da rodada, política gravada como estava, alocação semana a semana, despesa prevista, risco, cenário "e se", marcos (um concluído pelo aceite do cliente), mudança de escopo até a aprovação do cliente, fatura cancelada e emitida de novo, relatório de situação, ausência, apropriação da mão de obra em prévia; o projeto do dia volta a aprovar e faturar as horas lançadas (L-057). Faturar todos os projetos de uma vez fica como exceção com motivo. Parte c (PR #110, 14/12/2026): os recursos transversais — campo da empresa ligado, preenchido no pedido da rodada e desligado; PDF e link de download do pedido; fatores de carbono gravado e importado, totais atualizados e recálculo em prévia; distâncias gravadas como estavam; dados bancários do fornecedor pelo administrador; esteira de vendas consultada e condição de etapa simulada; cenário "e se" com choques incluídos e tirados, vigiado e desvigiado, e pergunta como o assistente faria, tudo apagado no fim. Exceções de 40 para 22, nenhuma mais "planejada": geocodificação, conectores e a ação da automação (sistemas externos ou chamados pelo núcleo) e a intervenção à mão numa etapa parada. A simulação achou dois defeitos do produto, corrigidos: a equipe não criava o link de download (L-058) e todo choque por item quebrava (L-060); e a importação de extrato voltou abaixo da meta (causa da L-056). Etapa 7 (PR #134, 18/12/2026): rodada semanal de 35 dias com relógio simulado só na pilha do job semanal — um dia de calendário por dia simulado — e o fechamento do mês que terminou na rodada; correção do relógio na PR #135 (L-064); a primeira semana inteira (run 50322600422, 18/12/2026) foi de 18/12/2026 a 21/01/2027 pelo relógio simulado — virada do mês e do ano —, 1.061 cenários em 36 min (meta: 3 h), fechamento do mês executado e um achado, o mesmo intermitente da noite (#133). Etapa 8 (T-067-14, PR #137, 18/12/2026): catálogo de erros humanos por persona, cada erro com a recusa esperada (valor fora do limite, campo obrigatório vazio, data invertida, cliente bloqueado, documento em duplicidade, documento já faturado, permissão que falta e lançamento em período fechado); o cenário noturno `erros` faz cada um no seu momento e as corridas no mesmo documento — faturar × cancelar (um passa, o outro é recusado) e o mesmo extrato importado duas vezes (recebido uma vez) —, cada uma conferida sem estado intermediário; resumo e tela mostram os erros feitos, os que faltaram e as corridas. Lint novo `check_signature` (L-066). Com ela, a fase 2 está concluída.

## Problema
Há defeitos que só aparecem usando o ERP com frequência, como gente de verdade: o passo de uma esteira que não dispara
o seguinte quando o pedido é parcial, o documento que fica no limbo depois de uma devolução, a conciliação que só fecha
quando nada é cancelado, a tela que pede cinco cliques para algo diário, o aviso que nunca chega, a lentidão que cresce
com o volume de um mês. As trilhas de processo (spec 042) seguem roteiros fixos; a regressão antes de atualizar (spec
053) repete o que o cliente gravou. Falta **uso contínuo e variado**, que ninguém roteirizou, procurando furos de
usabilidade e de automação — todo dia, sem gente.

## Decisões
- **D1 — Personas com acesso real.** Perfis de uso simulados — vendedor, comprador, almoxarife, financeiro, técnico de
  campo, gestor de projeto, aprovador, cliente no portal — cada um como **usuário robô** com papel e grupos de verdade
  (spec 011): esbarra nas mesmas permissões, escopos de dados e quatro olhos que uma pessoa. Cada persona tem um
  **dia de trabalho**: o que faz, com que frequência, e uma taxa de "erros humanos" (digitar errado, desistir no meio,
  cancelar, voltar, repetir).
- **D2 — Esteiras inteiras, com variação.** Cenários de ponta a ponta sobre as esteiras (spec 030) e os processos BPM
  (spec 039): venda (pedido → atendimento → compra ou produção → recebimento → expedição → fatura → cobrança → baixa →
  conciliação), serviço em campo, projeto (horas → aprovação → fatura), compras com alçada, fechamento do mês. Com
  variação gerada — itens, quantidades, clientes, entregas parciais, atrasos, cancelamentos, devoluções, condições de
  pagamento, filiais — por **semente registrada**: todo achado se reproduz.
- **D3 — Pelas mesmas portas que as pessoas.** Rotinas pela API e telas pelo Estúdio num navegador sem tela, com as
  variantes (spec 045), a paleta (spec 050), o assistente (spec 052, onde ligado) e o ensaio (spec 056). Assim mede-se a
  usabilidade de verdade: passos e cliques até concluir uma tarefa, telas visitadas, mensagens de erro vistas, estados
  vazios sem ação, próxima ação ausente (spec 020), tempo de tela acima do orçamento (spec 050).
- **D4 — Oráculos: o que é um furo.** Verificados durante e ao fim de cada simulação:
  - *automação*: esteira parada (passo concluído sem o seguinte disparar no prazo), documento sem estado final depois do
    prazo (limbo), tarefa de processo sem dono, agendamento que não rodou, mensagem de conector esgotada, aviso não
    entregue;
  - *contas*: conciliações de controle diferentes de zero (spec 042), título sem lançamento, saldo de estoque negativo,
    custo sem origem;
  - *usabilidade*: tarefa diária acima do número de passos de referência, erro sem orientação (spec 050), tela sem
    próxima ação, desistências por persona;
  - *desempenho e robustez*: tela ou rotina acima do orçamento, piora com o volume acumulado, erro novo (grupos de
    erro, spec 046), escrita de disco acima do orçamento (spec 063).
- **D5 — Só fora da produção.** Roda na instância de testes (spec 034), sobre cópia mascarada ou dados sintéticos;
  chamadas externas bloqueadas e efeitos retidos; nunca na produção (recusado). Dias de trabalho comprimidos: onde a
  rotina aceita data, a simulação passa a data simulada; o que depende do relógio do sistema é verificado pelo prazo
  real.
- **D6 — Periódica e com relatório.** Uma **rotina agendada** (spec 018) roda a simulação — por padrão toda noite, com
  duração e carga limitadas (para não competir com quem testa de dia). O relatório traz os achados por categoria, cada
  um com a semente, a persona, a sequência de passos, os documentos e as execuções ligadas, e a tendência entre
  simulações (novo, persistente, resolvido). Achado novo vira aviso ao responsável e, se for de um programa, achado da
  tela Qualidade (spec 064).
- **D6a — No desenvolvimento do produto: GitHub Actions agendado** (decisão do dono do produto em 21/11/2026). Um
  workflow com `schedule` (cron, toda noite) sobe a pilha num executor padrão — gratuito para o repositório público —,
  carrega dados de demonstração e **sintéticos**, roda a simulação dentro do tempo do executor (até 6 horas por job) e:
  - publica o relatório como artefato da execução e como resumo do job;
  - abre (ou atualiza) uma *issue* por achado novo, com a semente e os passos para reproduzir, e fecha a do achado
    resolvido;
  - pode ser disparado à mão com uma semente (reproduzir um achado) e em pull requests para `qa`/`master`.
  Como o repositório é público, **logs, artefatos e issues são públicos**: só dados sintéticos e de demonstração, nunca
  cópia de dados de cliente, nunca segredo. A máquina de desenvolvimento não precisa ficar ligada.
  Nas instalações dos clientes, a mesma simulação roda como rotina agendada da instância de testes (D6), com a cópia
  mascarada deles — lá os dados não saem da casa do cliente.
- **D7 — Parecida com o uso real.** As frequências das personas podem vir do **perfil de uso da produção** (quantas
  vezes cada rotina, área e esteira roda por dia), agregado e sem dados pessoais (P14), para a simulação exercitar o
  que a empresa de fato faz — e também o que quase nunca faz (cauda).
- **D8 — Aproveitar o que achar.** Um cenário que encontrou um furo vira, com um clique, trilha de regressão (spec 053)
  — o furo consertado nunca volta sem ser visto; os furos de automação alimentam as sugestões de automação (spec 051).

- **D9 — Cobertura conferida, não lembrada (fase 2, 08/12/2026).** A fase 1 cobre 7 cenários e 43 das cerca de 310
  rotinas do produto. Ficam de fora áreas inteiras: financeiro além de faturar e importar extrato, fiscal, BPM,
  fornecedores, preços, a ficha padrão de cadastros, o portal e os recursos novos. E nada avisa quando uma rotina
  nova nasce sem cenário. Uma guarda na bateria exige que toda rotina que aparece no menu ou grava esteja num
  cenário, ou num arquivo de exceções com o motivo, no mesmo padrão da L-026. Rotina nova sem um dos dois
  reprova o PR.
- **D10 — Cenários por prioridade comercial.** Entram nesta ordem: mês financeiro (cobrança, recebimentos
  identificados, conciliação, rateio e fechamento do período), fiscal, portal do cliente e do fornecedor,
  processo BPM com aprovação, cadastro pela ficha (com importação e aprovação de campo sensível), preço com
  aprovação, fornecedor certificado, e campos da empresa nos documentos e telas declarativas (081). Personas
  novas onde for preciso: contador, cliente do portal, fornecedor do portal.
- **D11 — Tempo longo.** Além da rodada noturna de 3 dias, uma rodada semanal de 35 dias simulados passa pela
  virada do mês, pelos vencimentos, pela cobrança e pelo fechamento do período. Os oráculos de contas conferem o
  fechamento. Relógio simulado (18/12/2026, dono do produto): só o job semanal roda a pilha descartável com o relógio
  do sistema adiantado por libfaketime — um dia de calendário por dia simulado, no núcleo, no banco e nos programas —,
  e no fim fecha de verdade o mês que terminou durante a rodada; nenhuma mudança no produto fora da simulação, e o
  relógio é recusado na produção e onde a pilha não foi preparada para ele.
- **D12 — Erros humanos e concorrência.** Um catálogo de erros por persona: data invertida, cliente bloqueado,
  documento em duplicidade, documento já faturado, permissão que falta, campo obrigatório vazio e valor fora do
  limite. Cada erro tem a recusa esperada, com a mensagem dizendo o que fazer. Dois robôs agem no mesmo
  documento ao mesmo tempo (faturar e cancelar, receber duas vezes): uma das ações passa e a outra é recusada com
  mensagem, sem estado intermediário. Receber duas vezes o mesmo extrato é idempotente (spec 038): as duas importações
  passam e o dinheiro entra uma vez só, o que é conferido depois da corrida.
- **D13 — Desempenho junto.** Os cenários novos alimentam a vigia de desempenho da spec 083: a mesma rodada mede
  e compara.
- **D14 — Metas de cobertura e de tempo (11/12/2026, dono do produto).** 100 % das rotinas do menu e das que gravam
  num cenário ou numa exceção com motivo; a cobertura de uma noite nunca fica abaixo da anterior (queda reprova a
  noite); a noite roda em até 45 min e a semana em até 3 h, medidos no resumo. O volume noturno sobe já para
  10 dias × 40 cenários, com o agendamento fora da hora cheia e um disparo de reserva (o GitHub atrasa e descarta
  agendamentos na hora cheia).

## Requisitos funcionais
- **RF-067-01** Personas (D1): usuários robô com papel e grupos, dia de trabalho, frequências e taxa de erro;
  cadastro e edição na Administração.
- **RF-067-02** Gerador de cenários das esteiras e processos com variação e semente reproduzível (D2).
- **RF-067-03** Executor pelas rotinas (API) e pelas telas (navegador sem tela), com medida de passos, cliques, telas,
  erros e tempo (D3).
- **RF-067-04** Oráculos de automação, contas, usabilidade, desempenho e robustez (D4), extensíveis por programa da
  instalação.
- **RF-067-05** Rotina agendada com duração e carga limitadas; recusa na produção (D5, D6).
- **RF-067-06** Relatório por simulação e tendência; aviso de achado novo; ligação com a tela Qualidade (D6).
- **RF-067-07** Perfil de uso real agregado da produção para calibrar as personas (D7).
- **RF-067-08** Achado → trilha de regressão (spec 053) e sugestão de automação (spec 051) (D8).
- **RF-067-09** Workflow agendado do GitHub Actions para o produto: pilha com dados sintéticos, simulação, relatório
  como artefato, issue por achado novo e fechamento do resolvido, disparo manual com semente (D6a).

- **RF-067-10** (fase 2) Guarda de cobertura na bateria e arquivo `tests/fixtures/simulation_exceptions.json`
  (rotina → motivo) (D9).
- **RF-067-11** (fase 2) Cenários novos e personas novas na ordem de D10, cada um com os seus oráculos
  (conciliação, título aberto que deveria fechar, documento fiscal sem retorno, tarefa de processo parada).
- **RF-067-12** (fase 2) Rodada semanal de 35 dias simulados no GitHub Actions, com o relógio adiantando um dia por
  dia simulado, o fechamento do mês que terminou na rodada e um lançamento no período fechado recusado (D11).
- **RF-067-13** (fase 2) Catálogo de erros humanos por persona e concorrência no mesmo documento (D12).
- **RF-067-14** (fase 2) O relatório mostra a cobertura: rotinas cobertas, rotinas em exceção e a evolução entre
  rodadas.

## Requisitos não funcionais
- **RNF-067-01** Nunca roda na produção nem chama sistemas externos (spec 034); dados pessoais nunca saem da produção.
- **RNF-067-02** Reproduzível: a mesma semente, os mesmos dados de partida e a mesma versão dão a mesma sequência.
- **RNF-067-03** Carga limitada (CPU, conexões, escrita de disco — P15) e duração máxima configurável.
- **RNF-067-04** Uma simulação de um "mês" de 8 personas termina numa noite (menos de 4 horas) na instância de testes
  dimensionada como a produção.

## Critérios de aceite
- **CA-067-01** A simulação agendada roda 8 personas por uma semana simulada e entrega o relatório com os achados e a
  tendência.
- **CA-067-02** Uma esteira com um passo automático desligado de propósito aparece como "esteira parada", com o
  documento, o passo e a semente.
- **CA-067-03** Uma tela com estado vazio sem ação, ou uma tarefa diária que exige mais passos que a referência,
  aparece como achado de usabilidade.
- **CA-067-04** Rodar de novo com a semente de um achado reproduz o mesmo achado.
- **CA-067-05** Na produção, a rotina é recusada.
- **CA-067-06** Um achado vira trilha de regressão com um clique, e a trilha falha enquanto o furo não for consertado.
- **CA-067-07** O workflow noturno do repositório roda sem a máquina de desenvolvimento, abre uma issue para um achado
  novo (com semente e passos) e a fecha quando o achado some; nenhum dado que não seja sintético aparece nos logs.

- **CA-067-08** (fase 2) Uma rotina nova que grava, fora de qualquer cenário e sem exceção, reprova a bateria com o
  nome da rotina e o que fazer.
- **CA-067-09** (fase 2) A rodada de 35 dias fecha o período, e as conciliações de controle terminam como
  começaram.
- **CA-067-10** (fase 2) Faturar e cancelar o mesmo pedido ao mesmo tempo: uma ação passa, a outra é recusada com
  mensagem, e as contas fecham.
- **CA-067-11** (fase 2) Cada erro do catálogo é recusado com a mensagem que diz o que fazer. Aceitar o erro, ou
  falhar com erro técnico, vira achado.

## Relação com outras specs
- **042 (trilhas)**: roteiros fixos com conciliações; aqui, uso variado e contínuo — os oráculos de contas reaproveitam
  as conciliações de controle.
- **053 (regressão do cliente)**: ensaio antes de atualizar; aqui, uso todo dia — os achados viram trilhas da 053.
- **051 (automação por padrão)**: a 067 encontra onde a automação falha ou falta.
- **083 (vigia de desempenho)**: a mesma rodada noturna mede e compara o desempenho dos cenários.
- **034 (instância de testes)**, **050** (orçamentos de tela), **056** (ensaio), **063** (disco), **064** (Qualidade).
