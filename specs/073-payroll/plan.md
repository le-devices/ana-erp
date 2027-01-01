# 073 — Plano

A folha é um conjunto de programas Python (esquema `payroll`) sobre o mesmo motor de fórmulas, tabelas com vigência
e pacotes da spec 049. Este plano não cria outra linguagem nem outro mecanismo de pacote: uma rubrica é uma regra
com fórmulas fechadas, uma tabela do INSS é uma tabela com vigência, uma mudança da lei é um pacote com data, e os
casos de teste rodam antes de cada mudança valer, como no motor de impostos.

## Fases

| Fase | O quê | Tarefas | Depende de |
|---|---|---|---|
| **1** | Folha, pró-labore, autônomo, estágio, férias, 13º, rescisão, afastamentos, variáveis, provisões; fechamento guiado e saídas automáticas | T-073-01..16 | 049 fase 1 (feita), 039 BPM (feito), 080 (feita) |
| **1v** | Primeira instalação com empregados CLT | — | casos conferidos por um especialista (RNF-073-03), validação registrada |
| **2** | Ponto, benefícios, consignado, PLR, 12×36, banco de horas | T-073-17 | fase 1 |
| **3** | Saúde e segurança do trabalho para o eSocial | T-073-18 | 074 |

Os eventos do eSocial (S-2200, S-2299, S-1200…) e as guias com código de barras (DCTFWeb, FGTS Digital) são da
spec 074. A fase 1 desta spec deixa tudo pronto para eles: os títulos das guias saem com valor e vencimento, e a
074 só completa o documento de pagamento.

**Trava da fase 1v.** Uma categoria marcada no pacote como "exige conferência" (empregado CLT, aprendiz) não fecha
folha enquanto a versão do pacote não tiver a conferência registrada em `payroll.package_review`: quem conferiu,
registro profissional (CRC ou OAB), data e observações. Essa conferência é feita pelo dono, nunca pelo código. Sócio
com pró-labore, autônomo e estagiário fecham sem essa trava, porque o caso do primeiro cliente é uma empresa do
Simples só com sócios. O teste cobre as duas pontas: a folha CLT recusada sem a conferência e aceita com ela.

## O que a fonte oficial diz (a conferir na etapa 2, na publicação oficial)

- **INSS 2026.** A Portaria Interministerial MPS/MF nº 13, de 9/1/2026, fixa a tabela progressiva do empregado a
  partir da competência janeiro de 2026: 7,5% até R$ 1.621,00 (o salário mínimo), 9%, 12% e 14% até o teto de
  R$ 8.475,55. Cada alíquota vale só sobre a parte da faixa. A tabela entra como faixas com alíquota e parcela a
  deduzir, o que dá o mesmo valor da soma faixa a faixa e cabe na função `bracket` que já existe.
- **IRRF 2026.** A Lei 15.270/2025 mantém a tabela progressiva mensal e cria uma redução: renda tributável até
  R$ 5.000 fica sem imposto; entre R$ 5.000 e R$ 7.350 a redução é R$ 978,62 − 0,133145 × renda; acima disso não há
  redução. O desconto simplificado mensal continua como alternativa às deduções legais (o maior dos dois). A tabela
  e a redução são dados; a fórmula da redução é uma rubrica do pacote.
- **Fontes usadas para o levantamento:** resumos de fornecedores de folha e de associações (Senior, APET, Debit),
  não o Diário Oficial. Os números só entram no pacote depois de conferidos no texto oficial (DOU e Receita), e a
  etapa 2 registra no pacote a fonte de cada tabela (`SOURCES`, como na spec 070).

## O modelo

### Pessoa e vínculo (etapa 1)

- **Colaborador continua sendo `projects.employee`** (D2). Nada é cadastrado duas vezes: apontamentos, ausências,
  agenda de campo e acesso continuam ligados ao mesmo `id`.
- **O participante do colaborador fica para a etapa 6.** O título a pagar do líquido exige um participante
  (`base.party`), e a conta bancária mora em `base.party_bank`. Pôr "colaborador" como tipo de participante agora
  faria os colaboradores aparecerem em "Clientes e fornecedores" e na busca de quem não é de Pessoal. A etapa 6
  decide como o título chega à pessoa sem expô-la, quando os títulos nascem.
- **`payroll.person`** (1:1 com o colaborador): nascimento, documentos (NIS, CTPS, RG), endereço, escolaridade e os
  outros campos que o S-2200 pede. Quais campos cada categoria exige é dado da categoria.
- **`payroll.dependent`**: nome, CPF, nascimento, parentesco (tabela do eSocial), se conta para IRRF e para
  salário-família, com vigência.
- **`payroll.contract`** (histórico contratual com vigência):
  - colaborador, categoria, matrícula, admissão e desligamento;
  - cargo e CBO, jornada semanal, salário e unidade (mês, hora, dia);
  - sindicato, estabelecimento, centro de custo e motivo da mudança;
  - `valid_from` e `valid_to`, sem sobreposição por colaborador (`EXCLUDE USING gist`, como `tax.table_row`).

  Um reajuste não altera a linha vigente: é uma linha nova a partir da data. A linha antiga fica como histórico.
- **`payroll.category`** (D1): código do eSocial, nome, tipo (empregado, diretor ou sócio, contribuinte
  individual, estagiário, aprendiz), incidências, rubricas padrão, campos exigidos e "exige conferência". Vem do
  pacote.

### Rubricas, tabelas e convenções (etapa 2)

- **`payroll.item`** (rubrica). Tem código, nome, tipo (provento, desconto, base ou informativa), natureza (tabela
  de rubricas do eSocial), ordem de cálculo, incidências (INSS, IRRF, FGTS, sindical), critérios (categorias, sindicato)
  e fórmulas. O ciclo de vida é o mesmo de `tax.rule`:
  - situação rascunho → ativa → retirada;
  - ativa é imutável no banco; mudar é copiar com data nova;
  - nunca apagada;
  - guarda versão, pacote e chave no pacote.
- **Tabelas: `tax.table_row`, sem tabela nova.** INSS, IRRF, redução do IRRF, salário mínimo, teto,
  salário-família, FGTS, RAT, FAP e terceiros pelo FPAS ficam lá. Os nomes de tabela começam por `payroll_`. A
  vigência sem sobreposição e o pacote de origem já existem.
- **Convenções coletivas** (T-073-03). Ficam em `tax.table_row` com `table_name = 'payroll_agreement'` e a chave
  do sindicato. O `data` guarda piso por CBO, reajuste, percentuais de hora extra e adicional noturno, auxílios. A
  vigência versiona: uma convenção nova é uma linha nova a partir da data.
- **Pacote trabalhista.** O módulo `payroll.package_br` tem a mesma forma dos pacotes de imposto: `NAME`,
  `VERSION`, `TITLE`, `SOURCES`, `CATEGORIES`, `ITEMS`, `TABLES` e `CASES`. Ele é aplicado por `payroll.admin`, que
  reaproveita de `tax.admin` o registro em `tax.package` e `tax.change` e a regra de rodar os casos antes e depois.
  Diferença nos casos exige confirmação. Um mecanismo de pacote só serve aos dois motores e à vigia de legislação da
  spec 070.

### Linguagem de fórmulas (etapa 2)

`tax.formula` já é a linguagem fechada da D3. A etapa 2 a abre por parâmetro, mantendo os valores de hoje como
padrão, para que nada do motor de impostos mude (P23):
- `validate(formulas, paths, roots, outputs, required, functions, short, literal)`:
  - `outputs`: os nomes de saída;
  - `required`: o que a regra tem de produzir. Hoje é fixo em "amount, withheld, credit ou charged"; na folha é
    `amount`;
  - `functions`: o conjunto inteiro de funções que o motor oferece. A folha não recebe as do motor de impostos
    (`tax`, `indicator`, `company_value`);
  - `literal`: as funções cujo primeiro argumento vai entre aspas, com a mensagem que diz como.
- **Raízes da folha:** `employee`, `contract`, `period` (competência, dias, horas, dias úteis e DSR) e `variable`
  (lançamentos do mês).
- **Funções novas, só na folha:**
  - `item(code[, field])`: o valor de uma rubrica já calculada;
  - `base_of(name)`: os proventos menos os descontos já calculados que entram naquela base (`inss`, `irrf`,
    `fgts` ou `union`). Não se chama `base` porque `base` é uma das saídas da rubrica (a base de cálculo dela);
  - `dependents(kind)`: quantos dependentes contam para IRRF ou salário-família.

  As funções que já existem (`table`, `bracket`, `round`, `min`, `max`, `has`) valem igual. A ordem é a do campo de
  ordem da rubrica, como a `sequence` dos impostos.
- **Arredondamento.** Cada valor é arredondado como a regra legal manda (RNF-073-03), escrito na fórmula com
  `round`, `floor` ou `ceil`. Nada é arredondado escondido no código.

### Cálculo (etapas 2a, 2b e 3)

- **`payroll.engine.compute(facts, period, data)` é pura (etapa 2a).** Recebe os fatos do colaborador na competência
  (contrato vigente, dependentes, variáveis, ausências) e devolve rubricas, bases, líquido e explicação.
  - A explicação de cada valor diz rubrica, fórmula, tabela e vigência, base, dias e horas (D4).
  - Os mesmos fatos dão o mesmo resultado (determinismo), e o teste confere.
- **`payroll.run`**: uma por competência e tipo (mensal, adiantamento, férias, 13º 1ª e 2ª parcelas, rescisão),
  com a situação aberta → calculada → fechada e quem calculou, quem fechou e quando.
- **`payroll.result`**: uma linha por colaborador × rubrica × folha, com quantidade, base, alíquota, valor,
  explicação e versão dos dados usados.
  - Recalcular apaga e regrava só as linhas daquele colaborador naquela folha aberta, na mesma transação
    (idempotente, RNF-073-02).
  - Uma folha fechada é imutável por gatilho; só a reabertura (etapa 11) muda.
- **Paralelo.** A folha inteira usa `ana.map_` com `mode="independent"`: cada colaborador é uma parte, com
  processo e transação próprios (spec 022). Uma queda no meio deixa colaboradores calculados ou não calculados,
  nunca pela metade. O fechamento confere que todos estão calculados.
- **Casos de teste** (`payroll.test_case`, etapa 2b): fatos fixos, competência e o esperado por rubrica. Rodam a cada pacote e
  a cada mudança de rubrica antes de valer, como `tax.run_cases`, e mostram o que mudou.
- **Medição na etapa 3:**
  - o cálculo de um colaborador na tela leva ≤ 300 ms no p95;
  - 1.000 colaboradores levam ≤ 60 s;
  - o ensaio da folha (prévia) leva o mesmo tempo. A etapa 3 confere que as partes paralelas funcionam dentro do
    ensaio; se não funcionarem, o ensaio calcula em sequência e mede.

## Fase 1 em etapas (uma PR cada)

### Etapa 1 — Pessoa, vínculo e contrato com vigência (T-073-01, RF-073-02, parte da RF-073-09)
Feito (PR #179, 23/12/2026). As rotinas da folha declaram `# ana:restricted yes` (L-097): sem isso, o grupo não restringia
rotina do produto. A cópia mascarada mantém o fecho das tabelas apontadas de fora (L-098).
- **Banco:** migração 124, esquema `payroll`: `code` (listas do eSocial), `category`, `person`, `dependent`,
  `bond` (vínculo) e `contract` (condições com vigência). As categorias 101, 103, 701, 723 e 901 nascem com o mínimo;
  o pacote da etapa 2 as assume.
- **Gravação:** `payroll.save_contract` cria o vínculo com as primeiras condições ou grava condições novas a partir
  da data: a anterior termina na véspera; a mesma data corrige a última; data anterior à última é recusada. O banco
  só deixa mudar o fim de uma linha e só deixa apagar a última (a correção). Os dados pessoais
  (`payroll.save_person`) e os dependentes (`payroll.save_dependent`) ficam em rotinas do grupo `pessoal`, não nas
  abas do cadastro de colaborador: o cadastro é visto por qualquer usuário, e esses dados são sigilosos.
- **Ficha:** `payroll.employee` mostra os colaboradores com o vínculo atual ou a ficha de um: o que falta para a
  folha primeiro, o vínculo com o histórico das condições, os dados pessoais e os dependentes (CPF mascarado).
- **O sigilo nasce aqui:**
  - as tabelas de pessoa, dependentes, vínculo e condições ficam fora de `ana_read` (console SQL);
  - o histórico do colaborador registra cada mudança e mascara os valores sigilosos (`master.log_changes`);
  - só o grupo `pessoal` roda `payroll.*`; o próprio colaborador ganha as suas rotinas na etapa 12;
  - um grupo de Pessoal limitado a centros de custo vê só as condições (o salário) dos seus centros (spec 009).
- **Teste:**
  - o contrato com vigência, sem sobreposição;
  - o reajuste vira uma linha nova;
  - um vendedor não lê o salário de ninguém (parte do CA-073-05).

### Etapa 2 — Categorias, rubricas, tabelas, convenções e pacote (T-073-02, T-073-03, CA-073-02)
Dividida em três partes, uma PR cada (01/01/2027). Os casos do pacote só mostram "o que mudou" se alguma coisa
calcula as rubricas, e o plano punha o cálculo na etapa 3; o cálculo puro vem para a 2a, e a etapa 3 fica com a
folha gravada.
- **2a — Linguagem, rubricas e cálculo puro.**
  - `tax.formula` aberto por parâmetro; o motor de impostos lê as fórmulas como antes (P23).
  - Migração 129: `payroll.item` com o ciclo de vida de `tax.rule` no banco. Rubrica ativa não muda, rubrica que já
    foi ativa não é apagada, duas ativas com o mesmo código não se sobrepõem no tempo, e só provento ou desconto entra
    numa base.
  - `payroll.engine`: `check` (o que uma rubrica precisa ser antes de gravar) e `compute`, puro. Rubricas vigentes
    da categoria e do sindicato, em ordem. Cada valor vem com as fórmulas, os valores e as linhas de tabela lidas
    (nome, chave e vigência). Valor com mais de dois decimais é recusado, e a fórmula diz como arredondar.
  - A categoria não guarda lista de rubricas padrão: a rubrica diz a que categorias se aplica (critério), um lugar
    só.
  - **Teste:**
    - o cálculo de um mês feito à mão;
    - o mesmo fato dá o mesmo resultado, em qualquer ordem dos dados;
    - a parte do motor no CA-073-02: uma tabela do ano seguinte não muda dezembro e vale em janeiro;
    - o motor de impostos continua igual: os casos dele passam sem mudança;
    - o ciclo de vida da rubrica no banco.
- **2b — Pacote trabalhista.**
  - `payroll.package_br`:
    - as categorias 101 (CLT), 103 (aprendiz), 723 (contribuinte individual, sócio com pró-labore), 701
      (autônomo) e 901 (estagiário);
    - as rubricas padrão da fase 1;
    - as tabelas de 2026 conferidas na fonte oficial, com `SOURCES`;
    - os casos de teste.
  - `payroll.admin`: aplica o pacote com os casos antes × depois e registra em `tax.package` e `tax.change`.
  - `payroll.test_case`, `payroll.run_cases` e `payroll.package_review`.
  - **Teste:** o CA-073-02 inteiro — os casos mostram a diferença antes de aceitar o pacote.
- **2c — Convenções coletivas (T-073-03).** Linhas `payroll_agreement` em `tax.table_row` com o `data` conferido
  (piso por CBO, reajuste, adicionais, auxílios), rotina para registrar uma convenção com vigência, e o piso lido
  pelas fórmulas.

### Etapa 3 — Folha gravada (T-073-04, RNF-073-01, RNF-073-03)
- `payroll.run` e `payroll.result`: o cálculo da 2a gravado por colaborador, em partes paralelas, com a versão
  dos dados usados.
- **Teste:**
  - recalcular substitui só as linhas daquele colaborador;
  - a medição das três metas de tempo.

### Etapa 4 — Folha mensal, adiantamento, pró-labore, autônomo e estágio; holerite (T-073-05, parte da T-073-15)
- `payroll.calculate` (uma pessoa ou a folha inteira, em partes paralelas) e `payroll.payslip`.
  - O holerite na tela é o mesmo que o portal mostrará, com o "por quê" de cada valor, como a prévia da nota
    (059 etapa 5b).
  - O recibo do autônomo (RPA) sai da mesma rotina.
- **Teste:** os casos do CA-073-01, com dois sócios com pró-labore e um empregado CLT. O INSS e o IRRF de cada um
  são comparados com o caso de teste.

### Etapa 5 — Fechamento guiado (T-073-09, RF-073-06, RNF-073-02, CA-073-04)
- **Competência como processo do BPM** (`bpm.document` com a folha). Os passos são variáveis → prévia →
  conferência → fechamento.
- **Prévia.** É o ensaio do cálculo (spec 056), com a comparação com o mês anterior por pessoa e rubrica.
  Diferenças acima do limite configurado ficam destacadas, com o motivo.
- **Conferência:**
  - os casos de teste;
  - líquido negativo;
  - salário abaixo do piso da convenção;
  - férias vencendo o período concessivo.
- **Quatro olhos.** A tarefa de fechar sai com `not_by` = quem calculou, pelo gatilho que já existe (spec 082).
  Uma regra no banco (`closed_by <> calculated_by`) garante o mesmo fora da tarefa.
- **Trava da fase 1v** (categorias que exigem conferência).
- **Teste:** o CA-073-04; a folha fechada imutável no banco; a queda no meio do cálculo.

### Etapa 6 — Saídas do fechamento (T-073-10 parte, T-073-11, CA-073-01)
Na mesma transação do fechamento (P17):
- **Participante do colaborador** para o título do líquido e a conta de pagamento, sem pô-lo nas listas de clientes e
  fornecedores (decisão adiada da etapa 1).
- **Lançamentos contábeis** por centro de custo e projeto, nas contas padrão (`payroll` 5.5.1,
  `owner_compensation` 5.5.2; encargos e provisões ganham chaves novas).
- **Títulos a pagar** do líquido de cada pessoa e das guias (INSS e IRRF pela DCTFWeb, FGTS), com o vencimento
  legal. No Simples, a contribuição patronal sai pelo DAS, menos no Anexo IV. A regra é do pacote.
- **Custo real por hora.** É salário, encargos e provisões do mês divididos pelas horas. A diferença entre o custo
  estimado e o real é apropriada aos projetos pelo mesmo lançamento de `projects.appropriate_labor`.
- **Fator R.** Não precisa de código novo: o indicador `payroll12` já soma as contas 5.5, e os lançamentos da folha
  o alimentam.
- **Teste:** o CA-073-01 inteiro, sem digitação fora das variáveis.

### Etapa 7 — Arquivo de pagamento ao banco (T-073-10, resto)
- Hoje não há remessa de pagamentos: a spec 080 só reconhece as saídas pelo extrato. Esta etapa cria a **remessa
  de pagamentos CNAB 240** (salário e fornecedor) como leiaute de dado, como o retorno de boleto da 080.
- **Ciclo fechado:** a conciliação pelo extrato baixa o título sem conferência manual.
- **PIX em lote:** entra pelo conector bancário quando houver um banco com essa API (spec 022).

### Etapa 8 — Férias e 13º (T-073-06)
- **Férias:** período aquisitivo e concessivo, programação, aviso, abono, um terço, pagamento até 2 dias antes. O
  vencimento do período concessivo vira tarefa com data.
- **13º:** duas parcelas, com média de variáveis.

### Etapa 9 — Rescisão guiada (T-073-07, CA-073-03)
- **Antes de confirmar**, a rescisão mostra:
  - o valor: saldo, aviso trabalhado ou indenizado, proporcionais, multa do FGTS;
  - o que será pago e quando;
  - o prazo legal (10 dias).
- O título vence dentro do prazo.
- O S-2299 é da 074, que lê a rescisão fechada.

### Etapa 10 — Afastamentos, variáveis e provisões (T-073-08)
- **Afastamentos:** `projects.absence` ganha os tipos de afastamento do eSocial. A ausência aprovada vira dias na
  competência.
- **Variáveis:**
  - horas extras e adicional noturno do apontamento;
  - comissões das vendas;
  - lançamentos à mão, com o que falta como pendência.
- **Provisões mensais** de férias e 13º com encargos.

### Etapa 11 — Retroativos e reabertura (T-073-12, CA-073-06)
- **Retroativo.** Uma mudança com data passada recalcula, em ensaio, os meses fechados com os dados de hoje. A
  diferença de cada mês entra na folha aberta com a explicação daquele mês. O resultado fechado não muda.
- **Reabertura:** exige motivo e quatro olhos. A retificação no eSocial fica para a 074.

### Etapa 12 — Autoatendimento do colaborador (T-073-13)
- O colaborador é usuário interno, não do portal de clientes. As rotinas são do tipo `projects.my_week`, ligadas
  pelo `username`:
  - holerite;
  - informe de rendimentos anual;
  - férias programadas;
  - pedidos de férias e de adiantamento, que viram tarefa de aprovação;
  - atualização de dados com comprovante, com aprovação de Pessoal.
- O aplicativo fica para quando a spec 060 existir.

### Etapa 13 — Sigilo consolidado (T-073-14, RNF-073-04, CA-073-05)
- Cada consulta a uma folha individual entra na trilha (spec 024).
- Retenção pelo prazo trabalhista, como regra de dados.
- O assistente e as simulações não mostram valores individuais a quem não pode.
- **Teste de vazamento:** valores de salário semeados são procurados em log, rastreio de execução, alerta e mensagem
  de erro.

### Etapa 14 — Admissão guiada e simulações de custo (T-073-15, resto)
- **Admissão:** pede só o que a categoria exige; o S-2200 sai pela 074.
- **Simulações:**
  - "quanto custa contratar R$ 6.000 em CLT, como PJ ou como estagiário";
  - "e se reajustarmos 6%";
  - ligadas aos cenários da spec 069;
  - o verificador da spec 050.

### Etapa 15 — Uso simulado (T-073-16)
- Personas de Pessoal fecham folhas de meses seguidos, com férias, rescisões e retroativos, na semana simulada
  (spec 067).
- Um oráculo dos valores compara com os casos de teste.

## Desempenho e escrita (RNF-073-01, RNF-073-05, spec 063)

| Operação | Meta | Medida em |
|---|---|---|
| Cálculo de um colaborador na tela | ≤ 300 ms no p95 | etapa 3 |
| Folha de 1.000 colaboradores, em paralelo | ≤ 60 s, sem segurar quem está usando | etapa 3; a de 10.000 (≤ 10 min) na carga noturna |
| Prévia em ensaio | o mesmo tempo, nenhuma escrita que fique | etapa 5 |
| Escritas por colaborador e competência | 1 linha por rubrica em `payroll.result`, uma vez; recalcular troca só as do colaborador | etapa 3, no orçamento por operação da spec 063 |
| Fechamento | 1 lançamento por centro de custo, 1 título por pessoa e por guia, 1 atualização da folha | etapa 6 |
| Folha parada | nenhuma escrita | etapa 3 |

## Segurança

- **Grupo `pessoal`.** Os programas `payroll.*` ficam nele. Ler o próprio holerite não dá acesso à folha.
- **Colunas sigilosas** fora de `ana_read` e mascaradas no histórico, desde a etapa 1. Nunca em log, rastreio,
  alerta ou erro (RNF-073-04), com teste na etapa 13.
- **Quatro olhos** no fechamento e na reabertura, por regra do banco e pela tarefa.
- **Rotinas.** As novas entram no inventário de segurança (spec 084) e no contrato (spec 085).
- **CPF** dos colaboradores e dependentes com a máscara da spec 080 (D8) nas listas.

## Lições aplicadas (P22)

- **L-084 e L-096.** Toda rotina nova do menu ou que grava entra num cenário da simulação ou nas exceções com
  motivo, na mesma PR. Os guardas locais já acusam as duas.
- **L-091.** A regra que existe no banco e no código fica numa função só. Exemplo: quem calculou não fecha.
- **L-079.** As regras que existem no gatilho e no código são comparadas por teste.
- **L-095.** Os testes leem linhas do tempo e trilhas pelo tipo do passo.
- **L-001.** Datas de competência são `date` (primeiro dia do mês); horários são `timestamptz`.
