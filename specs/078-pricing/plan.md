# 078 — Plano

Base: a spec (D1–D10). Este plano detalha a **fase 1** (venda, T-078-01..06) e fixa o que as fases 2 e 3 vão
respeitar.

## 1. O que já existe e é reaproveitado

| Peça | Onde | Uso aqui |
|---|---|---|
| Escolha de regra por critérios, especificidade, conflito, vigência | `tax.engine` (`criteria_match`, `specificity`, `compatible`, `overlaps`, `conflicts`, `choose`) | **Movida** para a biblioteca comum `rules.choice`; o motor de impostos e o de preço a importam. Uma implementação só (P5) |
| Linguagem de fórmulas fechada | `tax.formula` (`validate`, `evaluate`, caminhos permitidos como parâmetro) | O preço passa os seus caminhos (`doc`, `party`, `item`, `line`) e as funções `table`, `bracket`, `round`; nada de `tax()` |
| Tabelas e faixas com vigência | `tax.engine.Data.table` / `bracket` | Mesma forma de dado: o preço lê as próprias tabelas |
| Casos de teste antes de publicar | spec 049 (`tax.test_case`) | `pricing.test_case`, mesmo contrato |
| Condição de pagamento | `finance.terms` (`term_for`, `adjusted`, `schedule`) | A linha "acréscimo financeiro" é calculada por `terms.adjusted` (decisão 6) |
| Frete cobrado | `logistics.shipment.freight_charged` (spec 015) | Decisão 7 |
| Tarefas e aprovação | `automation.create_task` (spec 051), grupos de acesso | Aprovação de desconto acima do limite |
| Quatro olhos, histórico | spec 040, `ana_admin:log` | Reajuste e mudança de regra acima do limite |
| Ensaio | spec 056 | Reajuste em lote ensaiado |
| Valores da empresa | spec 065 | Margem mínima, limite de desconto padrão |

## 2. Modelo de dados (migração 094, esquema `pricing`)

- **`pricing.component`** — o que compõe o preço: código (`list_price`, `customer_discount`, `item_discount`,
  `quantity_discount`, `campaign`, `freight`, `financial`, `taxes`…), nome, tipo
  (`price`, `discount`, `surcharge`, `freight`, `financial`, `tax`), cálculo (`fixed`, `per_unit`, `percent`,
  `bracket`, `formula`, `external`), ordem de procura das regras (lista de conjuntos de critérios, do mais
  específico ao mais geral — o motor usa a especificidade e esta ordem só documenta a intenção na tela),
  arredondamento, papel contábil (`discount_given`, `freight_revenue`…).
- **`pricing.scheme`** — o esquema: código, versão, nome, lado (`sales`/`purchase`), critérios de escolha
  (operação, canal), vigência, situação (`draft`, `active`, `retired`) e as **linhas**:
  `[{step, component, base: "price" | "subtotal" | [steps], sign: "add" | "subtract" | "inform", required,
  editable, max_manual_pct}]`.
- **`pricing.rule`** — uma regra de preço: componente, critérios (`party.id`, `party.group`, `item.code`,
  `item.group`, `doc.region`, `doc.channel`, `line.quantity`…), vigência, situação, valor ou percentual,
  faixas (`[{from, value}]`), fórmula, moeda e unidade, versão, quem criou.
- **`pricing.price_list`** — a tabela de preço vista na grade é um **conjunto de regras** do componente
  `list_price` com o mesmo critério de lista (`doc.price_list`); não há segunda tabela de preços.
- **`pricing.test_case`** — documento de exemplo e resultado esperado.
- **`pricing.discount_limit`** — desconto manual máximo por grupo de acesso; sem grupo, o valor da empresa
  `comercial.desconto_maximo` (padrão 100: sem limite, para nada mudar para quem não configura; a empresa baixa o valor ou dá o limite por grupo quando quiser controlar o desconto).
- No pedido: `sales.sales_order_item.list_price` (preço de partida), `pricing` (jsonb: as linhas aplicadas com
  a regra e a versão de cada uma); `sales.sales_order.pricing_scheme`, `pricing_version` e `price_approval`
  (`none`, `pending`, `approved`, `rejected`).

`base.product.price` continua existindo: é o **preço de lista padrão** quando nenhuma regra de `list_price`
vale (a migração não muda nenhum pedido nem preço existente).

## 3. O serviço (T-078-02)

`pricing.engine.calculate(doc, data=None)` — puro, como `tax.engine.compute`:
1. escolhe o esquema vigente pelos critérios do documento;
2. para cada linha do documento, percorre as linhas do esquema na ordem; cada componente escolhe a regra pela
   especificidade (`rules.choice.choose`) na data do documento; calcula sobre a base pedida; arredonda;
3. devolve, por linha e no total, cada componente com valor, base, regra (id, versão) e a frase da explicação.

O resultado traz o **preço líquido por unidade** (subtotal ÷ quantidade, com o resto em centavos na última
unidade — sem perder centavo) e os totais por componente. `pricing.calculate` (rotina) expõe o serviço à tela,
à API e ao assistente; o registro do cálculo vai junto com o documento (RF-078-08).

**Cache:** regras, esquemas e componentes ficam em memória por versão (como `tax.engine.load`), invalidados por
uma versão em `pricing.state` que cada mudança incrementa.

## 4. No pedido (T-078-05)

- `sales.create_order` chama o serviço para cada linha **sem preço digitado**: grava `list_price`, o preço
  líquido em `price` (a coluna gerada `amount` segue igual) e `pricing`.
- **Preço digitado** vira desconto ou acréscimo manual sobre o preço calculado: a diferença em % é comparada com
  o limite da pessoa (o maior dos grupos dela; administrador sem limite) e com `max_manual_pct` da linha do
  esquema. Acima do limite: o pedido é criado com `price_approval = 'pending'`, uma tarefa vai ao grupo
  aprovador (`comercial.aprovadores_desconto`, valor da empresa) com a margem, e **faturar e expedir recusam**
  até a aprovação (`sales.approve_price`, aprovar ou recusar com motivo).
- **Margem mínima** (`comercial.margem_minima`, %): calculada com o custo de `production.common.unit_costs`;
  abaixo dela, o pedido avisa (e, se a empresa quiser, `comercial.margem_minima_bloqueia` faz exigir aprovação).
- **Sigilo (D9):** custo e margem só voltam para quem pode vê-los (o mesmo teste de `projects.access`:
  administrador ou grupo com `sales.margin`); o vendedor vê preço e o próprio limite.

## 5. Tabelas, reajuste e casos de teste (T-078-03, T-078-04)

- Grade da tabela de preço pelo componente de grade da spec 020 (`ana.grid`): item × vigência, com
  importação e exportação CSV e "copiar com nova vigência".
- **Reajuste em lote** (`pricing.adjust`): grupo de itens ou lista, percentual, data de início e arredondamento;
  cria regras novas com a vigência pedida (nunca edita as antigas); ensaiável (spec 056) e, acima de
  `comercial.reajuste_quatro_olhos` itens ou %, passa a outra pessoa.
- **Casos de teste** (`pricing.save_test_case`, `pricing.run_tests`): rodam antes de publicar regra, esquema ou
  reajuste; diferença vira recusa com o caso e o valor esperado × calculado.
- **"Qual preço vale?"** (`pricing.explain`): um documento informado → cada linha, a regra e o porquê; também
  aponta conflito de regras igualmente específicas (CA-078-03).

## 6. Decisões

1. **Uma escolha de regra para impostos e preço:** as funções genéricas saem de `tax.engine` para
   `rules.choice`; `tax.engine` passa a importá-las (os nomes continuam exportados por ele, para nada quebrar).
2. **Preço líquido na linha:** `sales_order_item.price` guarda o líquido por unidade — tudo o que já lê o pedido
   (fatura, nota, cenários, uso simulado) continua certo sem mudar.
3. **Tabela de preço = regras:** a grade é uma vista das regras de `list_price`; não há segunda fonte.
4. **Nada muda para quem não configura:** sem esquema ativo, o serviço devolve o preço do cadastro com uma
   linha só, e o pedido funciona como hoje (CA de regressão).
5. **Impostos na fase 1 só informam:** a linha `taxes` mostra o que o motor da spec 049 calcula, sem mudar o
   total do pedido; a fatura segue o motor como hoje.
6. **Acréscimo financeiro uma vez só:** a linha `financial` é calculada por `terms.adjusted` e **informa** no
   pedido; a fatura continua aplicando a condição (hoje) — assim nunca é cobrado duas vezes. A condição de
   pagamento continua sendo onde a pessoa configura o percentual (D8).
7. **Frete:** a linha `freight` estima o frete no pedido (informa); na fatura vale o frete cobrado na expedição
   quando houver (spec 015), senão o estimado — a mudança na fatura entra na fase 3, com o CA-078-08.
8. **Compra (fase 2)** usa o mesmo serviço com `side = purchase`; nada da fase 1 depende dela.

## 7. Medições (RNF-078-01)

- Preço de um item: até 50 ms (p95) — o cálculo é em memória; a ida ao banco é só a leitura em cache.
- Pedido de 200 linhas: até 1 s.
- Reajuste ensaiado de 10 mil itens: até 10 s.

Medidas na bateria em T-078-10; os números entram aqui.

## 8. Ordem da fase 1

1. **T-078-01** Migração 094 e `rules.choice` (extraído de `tax.engine`, que passa a usá-lo; a bateria da 049
   prova que nada mudou).
2. **T-078-02** `pricing.engine` e `pricing.calculate`, com cache por versão.
3. **T-078-04** Casos de teste e "qual preço vale?".
4. **T-078-03** Grade, importação, reajuste ensaiado com quatro olhos.
5. **T-078-05** Pedido: preço automático, explicação, limite e aprovação, margem mínima, registro.
6. **T-078-06** Componentes financeiro e de frete informando; papéis contábeis declarados.
