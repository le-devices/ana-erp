# 071 — Plano

A fase 1 (fornecedores certificados) liga mecanismos que o ANA já tem: o cadastro do fornecedor (spec 040), o
repositório de arquivos e o portal (specs 016 e 037), as tarefas da automação (spec 051), o e-mail (spec 044) e os
conectores (spec 017). O que é novo é o **bloqueio no banco**: hoje o bloqueio de crédito é conferido pelos
programas (`finance.credit_status` chamado em Python). A spec pede que nenhuma rotina, API ou integração crie pedido ou
recebimento bloqueado (RNF-071-03), então a conferência da 071 é um gatilho no banco. O bloqueio de crédito continua
como está, e passar o crédito para o mesmo caminho fica registrado como possibilidade, fora desta spec.

A fase 2 (carbono) vem depois, num item próprio da fila; o modelo dos fatores está no fim deste plano, porque as
tarefas pedem que ele exista antes do código.

## O que se reaproveita

| Precisa | Já existe |
|---|---|
| Documento da certificação, com versão e permissão | `ana.files.put` e a pasta do parceiro (`files.folder` com `entity_kind = 'party'`) |
| Envio pelo fornecedor | Contas de portal ligadas ao parceiro (`ana.context.party`), pasta externa com permissão de envio (`external_folder` em `ana_files`), envio de arquivo por `/api/files/upload` |
| Tarefa para Compras que se conclui sozinha | `automation.create_task` com `p_resolve` (spec 051) |
| Pedido de renovação por e-mail | `ana.send_email` na transação (spec 044) |
| Consulta externa só para hosts permitidos | `ana.http(conector, …)` (spec 017); a situação cadastral na Receita usa o conector de consulta de CNPJ da spec 043 (`options.purpose = 'tax_id_lookup'`) |
| Catálogo de fontes como dado | O mesmo desenho de `legislation.source` (spec 070) |
| Quatro olhos no banco | `CHECK (approved_by <> requested_by)`, como em `master.change_request` e `company_value` |
| Rotina agendada | `ana_seeds:ensure_schedules` (como `legislacao.coleta`) |

## Modelo de dados (migração 101, esquema `supplier`)

- **`supplier.cert_type`** — os tipos de certificação (D6), como dado de pacote (P21): `code`, `name`, `kind`
  (`license`, `clearance`, `certificate`, `seal`), `issuer_hint`, `warn_days` (padrão `{60,30,7}`), `package`.
  O produto traz os comuns: licença ambiental de operação, CND federal, CRF do FGTS, CNDT, ISO 14001, DOF e FSC.
- **`supplier.certification`** — uma linha por documento:
  - `party_id`, `cert_type`, `number`, `issuer`, `issued_on`, `valid_until`;
  - `status`: `pending_review` (enviada pelo portal, ainda não vale), `valid`, `revoked` (cassada) ou `replaced`;
  - `file_id` (o documento no repositório), `submitted_via` (`internal` ou `portal`), `submitted_by`;
  - `reviewed_by`, `reviewed_at`, `review_note`;
  - `warned` (smallint[]: os avisos de vencimento já dados, para não repetir).

  Vale quem tem `status = 'valid'` e `valid_until >= current_date`. Vencer não exige escrita: a data basta.
- **`supplier.requirement`** — a política (D6): `cert_type` e o alcance: `all`, `item_group` (de `base.product`),
  `product` ou `supplier_group`, com `scope_value`. Também `stage` (`purchase`, `receipt` ou `both`), `active`, `reason`,
  `created_by` e `created_at`. Exemplo: "fornecedor de madeira exige DOF válido" = `DOF` / `item_group = MADEIRA` / `both`.
- **`base.party.supplier_group`** — coluna nova (texto, mesmo formato de `item_group`), para a política por grupo de
  fornecedor.
- **`supplier.exception`** — a exceção pontual (D7):
  - `party_id`, `cert_type` (vazio = qualquer), `product_id` (vazio = todos), `reason`, `valid_until` (até 90 dias);
  - `requested_by`, `requested_at`, `approved_by`, `approved_at`;
  - `status`: `pending`, `approved`, `rejected` ou `revoked`;
  - `CHECK (approved_by IS NULL OR approved_by <> requested_by)`.

  Vale só aprovada e antes do prazo. Vencido o prazo, o bloqueio volta sem escrita (CA-071-04).
- **`supplier.list_source`** — catálogo das listas públicas (D9), como `legislation.source`: `code`, `name`,
  `connector`, `domains`, `package`, `active`, `every_minutes`. O `mode` diz como consultar:
  - `per_tax_id`: uma consulta por CNPJ, com `path` contendo `{cnpj}` e `found` (caminho na resposta que, verdadeiro,
    indica presença na lista). Vale para a situação cadastral (o conector de CNPJ da spec 043, com "ATIVA" como
    situação regular).
  - `bulk`: a lista inteira é baixada e comparada aqui com os CNPJs dos fornecedores. Nenhum CNPJ sai da empresa.
    Serve para o cadastro de empregadores e para as áreas embargadas.

  Estado da coleta: `last_hash` (a lista só é comparada de novo quando muda), `last_run`, `last_ok`, `last_error` e
  `failures`. Gravado só quando muda (P15).
- **`supplier.list_hit`** — o achado (D9): `party_id`, `source`, `found_at`, `detail` (o que a lista diz),
  `sha256` e `file_id` (a prova, quando há), `status` (`open`, `cleared` ou `confirmed`), `reviewed_by`, `reviewed_at`
  e `review_reason`. Um achado `open` ou `confirmed` bloqueia o fornecedor inteiro. `cleared` exige uma pessoa e um
  motivo (CA-071-06). O mesmo achado não é aberto de novo enquanto houver um aberto ou confirmado da mesma fonte.
- **`supplier.check_state`** — por fornecedor e fonte `per_tax_id`: `party_id`, `source`, `checked_at` e
  `result_hash`. Gravado só quando o resultado muda ou quando passa o intervalo da fonte.

## O bloqueio no banco (T-071-02, RNF-071-03)

`supplier.block_reason(p_party, p_product, p_stage)` devolve o motivo ou `NULL`:

1. achado de lista pública aberto ou confirmado → "lista pública <nome> (<data>): <detalhe>";
2. para cada exigência ativa que alcança o item ou o fornecedor no estágio pedido, sem certificação válida do tipo e
   sem exceção aprovada e vigente → "<tipo> vencida em <data>", "<tipo> ausente" ou "<tipo> cassada".

O caminho rápido vem primeiro: sem nenhuma exigência ativa e sem achado aberto (duas consultas por índice parcial), a
função devolve `NULL` sem ler mais nada.

Gatilhos `BEFORE INSERT OR UPDATE OF product_id`:

- em `supply.purchase_order_line`, com estágio `purchase`. O fornecedor vem da ordem.
- em `supply.receipt_line`, com estágio `receipt`. O item vem da linha da ordem.

Ambos levantam `SUPPLIER_BLOCKED: <motivo>` com `check_violation`. A tela, a API, o agendador e as integrações passam
pelo mesmo banco. Antes de gravar, os programas `supply.create_orders` e `supply.receive` chamam a mesma função para
mostrar o motivo de cada linha e a ação de pedir exceção. O gatilho é a garantia; a conferência no programa é só a
experiência.

A ordem em rascunho que ganhou bloqueio depois de criada não é alterada. Ela vira tarefa (abaixo), e o recebimento
continua barrado pelo gatilho do recebimento.

### Pedidos abertos viram tarefa (D7, CA-071-03)

Quando um fornecedor passa a ter bloqueio, a rotina diária e a revisão de achado abrem uma tarefa por ordem aberta
afetada. A passagem a bloqueado acontece por:

- certificação que venceu ontem;
- certificação cassada;
- achado novo;
- exigência nova.

A tarefa é do grupo de Compras (`supply`), com o programa `supplier.blocked_order`. As ações são cancelar a ordem,
pedir exceção ou abrir o fornecedor. A regra de conclusão é a própria função: a tarefa se conclui sozinha quando o
bloqueio acaba ou a ordem fecha.

## Avisos e renovação (T-071-03, D8)

A rotina `supplier.cert_watch` roda todo dia às 06:00. Ela pega as certificações válidas que cruzaram um degrau de
`warn_days` (60, 30, 7) ainda não registrado em `warned`. Para cada uma:

- tarefa para Compras;
- pedido de renovação ao fornecedor por e-mail (`base.party.email`), com o link do portal;
- o degrau entra em `warned`.

Ela só escreve quando um degrau é cruzado (P15). A mesma rotina abre as tarefas dos pedidos abertos de quem venceu
(acima).

No portal:

- **`supplier.my_certifications`** (`ana:portal yes`): o que a empresa exige do fornecedor, o que vence e o que está
  pendente.
- **`supplier.submit_certification`** (portal): recebe tipo, número, validade e o arquivo já enviado para a pasta
  externa "Certificações" do fornecedor. Confere que o arquivo está nessa pasta e grava `pending_review`.

Do lado de Compras, `supplier.review_certification` aprova ou recusa. Aprovar torna a certificação `valid` e a
anterior do mesmo tipo `replaced`. Com isso o bloqueio acaba e as tarefas se concluem sozinhas (CA-071-05).

## Listas públicas (T-071-04, D9)

A rotina `supplier.list_check` roda a cada 15 minutos, mas cada fonte só é lida no próprio prazo (como na spec 070):

- **`bulk`**: lê a lista; se o hash não mudou, não grava nada. Se mudou, compara as raízes de CNPJ com os fornecedores
  ativos.
- **`per_tax_id`**: consulta os fornecedores cujo `checked_at` passou do intervalo, no máximo N por execução.

Cada achado novo abre `supplier.list_hit` com a prova guardada (SHA-256) e uma tarefa de revisão para Compras.

Na criação do fornecedor, o programa de cadastro chama `supplier.list_check(party=…)` depois do COMMIT (como
`ana.set_value`). Assim, o fornecedor novo é conferido na hora sem gatilho HTTP no banco.

A consulta envia só o CNPJ, e as listas `bulk` não enviam nada (RNF-071-03). Uma fonte com falha vira apontamento
(spec 033), como as fontes da 070.

## Telas e permissões

- Aba "Certificações" na ficha do fornecedor (`supplier.certifications`): documentos, situação, o que falta pela
  política e as ações de anexar, cassar e pedir exceção.
- `supplier.requirements`: a política.
- `supplier.exceptions`: pedir, aprovar (outra pessoa), recusar e revogar.
- `supplier.overview`: fornecedores regulares, a vencer e bloqueados, com o motivo (parte de D10 que pertence à
  fase 1).
- `supplier.list_hits`: revisão dos achados.

Grupo de acesso novo `supply` (padrões `supply.*` e `supplier.*`), que é também o grupo das tarefas de Compras. Os documentos seguem as permissões
do repositório.

## Orçamento medido (RNF-071-02, spec 063)

- **Escrita.** O bloqueio não escreve. Os avisos escrevem um degrau por certificação. As listas só escrevem quando a
  lista ou o resultado muda. O orçamento por operação na bateria `baseline` ganha o caso "ordem e recebimento com
  política ligada", com o mesmo número de escritas de antes.
- **Tempo.** O teste de desempenho mede `supply.create_orders` e `supply.receive` com 0 e com 20 exigências ativas. A
  diferença precisa ficar abaixo de 5%.

## Testes (rastreados)

- `tests/integration`, classe `TestCertifiedSuppliers`:
  - CA-071-03: licença vencida bloqueia a ordem pelo programa e por SQL direto como `ana_exec` (a API); as ordens
    abertas viram tarefa;
  - CA-071-04: exceção pedida e aprovada pela mesma pessoa é recusada pelo banco; aprovada por outra, vale; vencido
    o prazo, o bloqueio volta;
  - CA-071-05: certificação a 30 dias gera tarefa e e-mail; o envio pelo portal, aprovado, desbloqueia;
  - CA-071-06: lista `bulk` falsa com o CNPJ do fornecedor bloqueia com fonte, data e motivo, e só a revisão libera;
    uma consulta `per_tax_id` envia só o CNPJ.
- `tests/runtime`: a comparação da lista (raiz do CNPJ, CNPJ alfanumérico) e os degraus de aviso.
- `baseline`: escrita e tempo acima.

## Fase 2 — carbono (modelo dos fatores, para o item seguinte)

- **`carbon.factor`**: `basis` (`ncm`, `item_group`, `product`, `transport_mode`, `energy`, `fuel`), `key`, `value`,
  `unit` e `per` (`kg`, `unit`, `brl`, `t_km`, `kwh`, `l`), `region`, `valid_from`, `source`, `package`, `adjusted_by` e
  `reason`. Vigência e escolha pela mesma especificidade das regras da spec 049: produto > NCM > grupo.
- **Conversões.** `kg CO₂e/kg` pede o peso do item. `base.product` ainda não tem peso, então a fase 2 acrescenta `net_weight_kg`. `kg CO₂e/unidade` usa a quantidade.
  `kg CO₂e/R$` usa o valor da linha. Sem a grandeza necessária, a emissão não é calculada e o motivo aparece no
  relatório; nunca é inventada.
- **Gravação no fato** (D5): `emission_kg` e `factor_id` na linha do recebimento, no frete e na ordem de produção, no
  mesmo comando. Os totais por item, lote, período e escopo são agregados incrementais da spec 007.
- **Declaração do fornecedor** (D2): `supplier.certification` com o tipo `carbon_declaration` e o valor declarado, que
  prevalece enquanto válida.

## Notas da implementação da fase 1

- **Tarefas que se concluem sozinhas.** A conclusão automática das tarefas da spec 051 (`resolve`) só existe para as
  esteiras. Quem fecha as tarefas das ordens é `supplier.policy.order_tasks`, chamada por toda mudança que pode encerrar
  um bloqueio:
  - certificação registrada, aprovada ou cassada;
  - exceção decidida;
  - achado revisado;
  - exigência mudada;
  - a rotina diária.

  A tabela `supplier.order_task` guarda a tarefa de cada ordem.
- **Pasta de envio no portal.** O núcleo ganhou a ação de arquivos `partner_folder` (`ana.files.partner_folder`). Ela
  cria a pasta "Certificações" do fornecedor como pasta para parceiros, com permissão de envio só para as contas daquele
  fornecedor. As outras pastas de parceiro continuam só de download.
- **Data do negócio.** Os programas usam `current_date` do banco, no fuso do cliente, que é a mesma data usada pelo
  bloqueio. Não usam a data do processo Python.
- **Desempenho medido.** O teste `test_rnf_071_01_02` mede 2.000 chamadas da função com 20 exigências ativas e as
  compara com o tempo de um recebimento real. Ele exige que a conferência, paga duas vezes por linha, fique abaixo de
  5% do recebimento. O teste também confere que a função é `STABLE`, isto é, que não escreve.

## Fase 2 — carbono (plano, 4/12/2026)

O desenho segue uma ideia só: **a emissão anda com o custo**. O ANA já valoriza cada movimento de estoque pela média
ponderada (`inventory.value_movements`, spec 038), com uma escrita por item e uma por lote de movimentos. A pegada usa
o mesmo caminho e as mesmas escritas: duas colunas a mais nas linhas que já são gravadas. Assim a pegada da compra
entra no estoque, sai na requisição de produção, volta no produto acabado com a energia da ordem e sai na venda. Nada é
digitado, e nenhum comando novo é feito por fato (RNF-071-01).

### Duas contas que não se misturam

- **Inventário da empresa, por escopo e período** (D4). É o que a empresa emitiu ou comprou no período:
  - escopo 3, bens comprados: o recebimento;
  - escopo 2, energia comprada: o apontamento de horas;
  - escopo 1, combustível próprio: o apontamento de horas de recurso a combustível;
  - escopo 3, transporte contratado: a expedição.

  Cada número fica no próprio fato, com o fator usado.
- **Pegada do produto** (D3, D5). É o que cada unidade carrega, pela média do estoque, como o custo. A requisição e a
  venda só **carregam** a pegada que já foi contada no recebimento e no apontamento. Elas não entram no inventário da
  empresa, porque isso contaria duas vezes.

### Modelo (migração 102, esquema `carbon`)

- **`carbon.factor`** (D1, RF-071-01):
  - `basis`: `product`, `ncm`, `item_group`, `transport_mode`, `energy` ou `fuel`;
  - `key` e `kg_co2e` (kg CO₂e por unidade de referência);
  - `per`: `kg`, `unit`, `brl`, `t_km`, `kwh` ou `l`;
  - `region` (vazio = nacional), `valid_from`, `valid_to`;
  - `source` (texto obrigatório) e `source_url`;
  - `package`, `created_by` e `reason` (obrigatório fora de pacote).

  Um fator usado por algum fato nunca é editado. Ajustar é encerrar a vigência e criar outro, com motivo. Assim, um
  fator mudado só vale para os fatos novos (CA-071-07).
- **Escolha do fator** (`carbon.product_factor(product, supplier, on)`): declaração do fornecedor válida, depois
  produto, NCM (atributo `item.ncm` da spec 049) e grupo de itens. A primeira com vigência na data vence, como na
  especificidade das regras de imposto.
- **Declaração do fornecedor** (D2, RF-071-02): o tipo de certificação `CARBON_DECL` (pacote `br_suppliers`), com
  colunas novas em `supplier.certification`: `product_id`, `declared_kg_co2e` e `declared_per`. Ela tem documento,
  validade, revisão e envio pelo portal (tudo da fase 1). Vale enquanto válida. Vencida, volta o fator genérico sem
  escrita (CA-071-02).
- **Conversões.**
  - `kg` usa `base.product.net_weight_kg` (coluna nova);
  - `unit` usa a quantidade;
  - `brl` usa o valor da linha.

  Sem a grandeza, a emissão fica vazia e o relatório diz por quê ("peso líquido não informado"). Nunca é inventada.
- **Recursos e transporte.** As colunas novas são:
  - `production.resource.power_kw`;
  - `production.resource.fuel` e `fuel_l_per_h`;
  - `logistics.carrier.transport_mode` (padrão `road`);
  - `logistics.shipment.distance_km`, gravada pela expedição, que já calcula a distância (spec 032).

### Onde a emissão é gravada (D3, D5)

| Fato | Colunas | Escopo | Como |
|---|---|---|---|
| `supply.receipt_line` | `co2e_kg`, `co2e_factor` | 3 (bens) | gatilho `BEFORE INSERT`: quantidade × fator do item e do fornecedor na data |
| `production.operation_report` | `energy_kg`, `energy_factor`, `fuel_kg`, `fuel_factor` | 2 e 1 | gatilho `BEFORE INSERT`: horas × kW × fator da rede; horas × l/h × fator do combustível |
| `logistics.shipment` | `co2e_kg`, `co2e_factor` | 3 (transporte) | gatilho `BEFORE INSERT OR UPDATE OF weight_kg, distance_km, carrier_id`: t × km × fator do modal |
| `inventory.stock_movement` | `unit_co2e`, `co2e_kg` | (carrega) | `value_movements`: entrada com pegada dada pelo programa, demais pela média |
| `inventory.item_cost` | `co2e_kg`, `avg_co2e` | (carrega) | `value_movements`, na mesma escrita do custo |

- **Gatilho, não programa.** O cálculo nos fatos de inventário está no banco: vale para a API e as integrações, e
  ninguém digita emissão.
- **Recebimento.** O programa passa `unit_co2e` no movimento de estoque, no mesmo `INSERT`, pela mesma função. Assim o
  estoque carrega a pegada da compra.
- **Entrega da produção.** `production.deliver` passa ao produto acabado a pegada acumulada da ordem e ainda não
  entregue (componentes requisitados + energia e combustível apontados), proporcional à quantidade boa. A coluna
  `production.work_order.co2e_delivered_kg` guarda o que já saiu.
- **Encerramento.** `production.close_order` soma o resto ao estoque do item, se houver estoque, como a variação de
  custo.
- **Caminho rápido.** Sem nenhum fator cadastrado, as funções devolvem vazio pela leitura de um índice, e nenhuma
  coluna é preenchida.

### Totais incrementais (RNF-071-02, D5)

`carbon.period_total` tem uma linha por mês, escopo, categoria e item. A rotina `carbon.refresh` (spec 007, mesmo
desenho do fato de vendas da migração 098) acrescenta só os fatos com id acima da marca de cada fonte e não grava
nada quando não há fato novo. O painel e os relatórios leem esses totais. O recálculo do passado refaz só os meses
afetados.

### Recálculo do passado (T-071-09, CA-071-07)

`carbon.recalculate(period, basis?)` tem dois modos:

- **prévia:** soma o antes e o depois por escopo e por item, sem gravar;
- **execução:** atualiza as colunas dos fatos do período num comando por fonte, refaz os totais dos meses e registra
  quem, quando e o efeito em `carbon.recalculation`.

Também pode ser ensaiada (spec 056). A pegada que o estoque carrega não é refeita, porque o que já saiu, saiu, e a
prévia diz isso.

### Lote e número de série

A spec 054 (lotes, números de série e genealogia, item 28 da fila) ainda não existe. Até lá, a "ficha do lote" é a
**ficha da ordem de produção**, com as duas parcelas e as fontes. A **pegada da venda** vem dos movimentos do pedido.
A ligação com lote e número de série fica na tarefa T-071-08b, que vem junto com a 054.

### Fatores do produto

O pacote `br_carbon` traz o catálogo: as chaves (modais, rede elétrica, diesel, gasolina, GLP) e as fontes oficiais
(fator médio anual do SIN publicado pelo MCTI; ferramenta do Programa Brasileiro GHG Protocol). Os valores são
publicados todo ano e não são inventados aqui. A empresa importa os valores do ano por `carbon.import_factors`
(planilha), com fonte e vigência, e cada importação é registrada. Um fator sem valor não calcula nada, e o painel
mostra o que falta.

### Telas (D10, RF-071-09)

- `carbon.factors`: fatores, com ajuste por motivo e importação;
- `carbon.footprint`: pegada por item, cliente, período e escopo, com as fontes;
- `carbon.order_card`: a ficha da ordem de produção, com componentes, energia, combustível e fontes;
- documento "Pegada de carbono do pedido" (`docs.pdf`, tipo `footprint`): o PDF que acompanha a venda ou a exportação,
  publicado na pasta do cliente como os outros documentos (spec 037);
- `carbon.recalculate`;
- espaço "Emissões" do painel inicial, para o grupo de acesso novo `carbon` (padrão `carbon.*`): emissões do mês e
  variação; o bloco abre a pegada com a tendência dos 12 meses e o que mais emite.

### Orçamento e testes

- **Escrita:**
  - zero comandos novos por fato;
  - o caso "recebimento, requisição, apontamento, entrega e venda com fatores ligados" entra no orçamento da spec 063
    com o mesmo número de comandos de antes;
  - sem fatores, nenhuma coluna é preenchida.
- **Tempo.** O teste de desempenho mede o recebimento e o apontamento com e sem fatores. A diferença precisa ficar
  abaixo de 5%.
- **Integração (classe `TestCarbon`):**
  - CA-071-01: 100 kg × 2 = 200 no escopo 3; a ordem com o insumo e 2 h × 5 kW mostra as duas parcelas e as fontes;
  - CA-071-02: declaração de 1,5 vale; vencida, volta o genérico;
  - CA-071-07: fator novo não muda o passado; o recálculo mostra a prévia e grava em lote;
  - a pegada carregada até a venda e até o frete.
- **Runtime:** a escolha e a conversão do fator.
