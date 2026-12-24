# 080 — Plano

## Fases
- **Fase 1 — o recebimento** (T-080-01..07): registro único por transação, identificação em camadas explicada,
  situações e motivos com a ação na linha, associação do pagador que vira regra, reprocessamento por evento, tela
  "Recebimentos" rápida, registro da execução (spec 079). Fontes: webhook do gateway, extrato (API, CSV, OFX,
  CNAB 240) e lançamento manual.
- **Fase 2 — as outras formas e as saídas** (T-080-08..11): arquivo de retorno de boleto (nosso número), cartão
  (autorização), pagamentos feitos pela empresa (RF-080-08), seleção em massa com ensaio, navegação título ↔
  recebimento nos dois sentidos (spec 035).

## Fase 2 — etapas (uma PR cada)
1. **Retorno de boletos** (T-080-08, parte 1; migração 114): `finance.return_files` lê o CNAB 240 de cobrança
   (segmento T: movimento 16-17, nosso número 38-57, seu número 59-73, pagador 133-188, tarifa 199-213; segmento U:
   juros 18-32, desconto e abatimento 33-62, pago 78-92, líquido 93-107, outras despesas 108-122, data do pagamento
   138-145, data do crédito 146-153); só os movimentos de liquidação (06, 17) são dinheiro, os outros são contados.
   `finance.import_return` grava um recebimento por boleto (`boleto:<conta>:<nosso número>`, com seu número,
   tarifa, juros, desconto, líquido e data do crédito), identifica (camada nova: o título em aberto com o documento
   igual ao seu número, qualquer valor) e baixa pela conta de trânsito `collection_receivable` (1.1.11): D trânsito
   (líquido) + D tarifas + D descontos concedidos / C título + C juros recebidos. `finance.statement.collection_payouts`
   reconhece o crédito do banco — todos os pendentes da data da linha, um pendente com aquele líquido, ou os
   pendentes seguidos mais antigos — e roda na conciliação antes dos candidatos e na importação do retorno (extrato
   que chegou antes); a entrada avulsa que o extrato tinha criado para aquela linha some (é movimento). O
   `finance.import_statement` manda para o retorno o CNAB 240 com segmento T (pasta e API do banco). Cenário da
   simulação: parte das vendas é paga por boleto (retorno e crédito do dia).
   **1b. Controles** (migração 115, L-080): `finance.receipt_bill` registra quanto de cada título o recebimento baixou sem linha de extrato (a conferência M-01 e a navegação da etapa 5 leem); as contas de trânsito `collection_receivable` e `card_receivable` entram em `finance.reconciliation()`, com detalhe; desfazer a conciliação de uma linha de crédito solta o vínculo da cobrança, do recebimento e da parcela, e a conciliação seguinte o reconhece de novo.
2. **Arquivo do cartão** (T-080-08b; migração 116): cada credenciadora exporta o próprio CSV. `finance.card_acquirer`
   guarda a conta onde ela credita e o leiaute (só o que difere do padrão: separador, decimal, formato da data,
   situações que não são dinheiro e, por campo, o nome da coluna no cabeçalho ou o número dela), conferido ao salvar
   (`finance.save_card_acquirer`). `finance.return_files.parse_card_csv` lê uma linha por parcela (ou por venda à
   vista); as linhas da mesma venda (identificador e data) são um recebimento (`card:<credenciadora>:<data>:<venda>`,
   bruto, taxa, líquido, pedido) com um crédito por parcela em `finance.receipt_credit`. `finance.import_card_file`
   grava, identifica (pedido = documento do título; senão valor e data) e baixa contra `card_receivable` (1.1.12):
   D trânsito (líquido) + D taxas de cartão (5.2.2) / C título. `finance.statement.card_payouts` reconhece o crédito
   da credenciadora (regra `card`, a mesma escolha do boleto: as parcelas da data da linha, uma com aquele líquido, ou
   as mais antigas seguidas), na conciliação e na importação do arquivo. O `finance.import_statement` manda para o
   cartão o CSV cujo cabeçalho é o leiaute de uma credenciadora ativa daquela conta. Cenário: parte das vendas é paga
   no cartão (arquivo e crédito do dia). Fora desta etapa: antecipação de recebíveis e cancelamento depois da baixa.
3. **Saídas** (T-080-09; migração 117): pagamentos feitos pela empresa no mesmo registro, `direction = 'out'`; as
   colunas `payer_*` guardam o favorecido (o extrato e a API trazem `payee_document`, `payee_name`, `payee_bank`). O
   `finance.import_statement` chama `receipt_rules.from_lines` duas vezes, uma por sentido, depois da conciliação; a
   chave de um PIX de saída é `out:pix:<fim a fim>` (entre duas contas próprias o mesmo PIX tem os dois lados).
   `identify` lê o contexto de cada sentido em conjunto (`_context`): na saída não há cobrança, "seu número" nem
   bloqueio de crédito; as associações são `finance.payee_link` (documento → fornecedor), separadas de
   `finance.payer_link`; a camada "valor e data" nunca baixa uma saída sozinha (sugere o título). Camada nova
   `refund`: o recebimento `returned` cuja linha segue em aberto, com o mesmo valor e a mesma pessoa (sem documento,
   só se nada mais tem o valor), é devolvido pela saída — um lançamento (D conta que recebeu / C conta que pagou), as
   duas linhas conciliadas com a regra `refund`; `finance.unmatch_statement_line` desfaz o par inteiro (também a
   transferência entre contas, que já tinha o mesmo defeito), e o trabalhador identifica de novo. Marcar um
   recebimento como devolvido procura na hora a saída que já chegou. Gatilhos de reprocessamento por sentido (título a
   pagar acorda pagamentos; título a receber, recebimentos); a linha ignorada apaga o registro parado dela. Tela:
   `finance.receipts` com a aba Recebimentos | Pagamentos (`direction`), coluna do histórico do extrato e as ações da
   saída; `finance.receipt_action` com `supplier` (associar), `credit` vira adiantamento ao fornecedor. L-083: a
   diferença dentro da tolerância num título a pagar desbalanceava o lançamento; agora vai para `interest_paid`
   (5.2.3) ou `discounts_obtained` (4.2.2). Cenário: o mês financeiro manda um PIX sem título e o lança numa conta.
4. **Seleção em massa com ensaio** (T-080-10, spec 056): `finance.receipts_bulk` aplica uma ação aos parados de um
   filtro (sentido, motivo, forma, conta, período, texto do histórico ou do documento da linha, ou ids; no máximo 1.000;
   a seleção lê só o conjunto de trabalho, parados e identificados pelo índice deles e linhas em aberto, nunca o
   histórico, L-106): identificar de novo,
   marcar como devolvidos (só recebimentos) ou lançar numa conta (as linhas do extrato da seleção, num lote:
   `finance.statement.post_lines`). Sempre com ensaio (D4): o ensaio da spec 056 roda a ação e desfaz, mostra o efeito,
   a seleção e o **código** dela (hash da ação, do destino e dos ids) com o botão "Executar"; fora do ensaio, sem
   código a ação é recusada (`REHEARSAL_REQUIRED`) e com o código de outra seleção também (`SELECTION_CHANGED`) — o que
   roda é o que foi visto. A tela "Recebimentos" oferece "Ação em massa nesta seleção" com o filtro dela.
5. **Título ↔ recebimento navegável** (T-080-11, spec 035): o visualizador de documentos ganha o tipo `payment`
   (recebimento ou pagamento: valor, forma, situação e motivo, pagador mascarado para quem não age sobre recebimentos
   — D8 —, como foi identificado, os títulos com quanto este baixou, e a linha do extrato, o lançamento e o crédito da
   operadora). O título mostra os recebimentos (ou pagamentos) dele; a linha do extrato e o lançamento, os seus; cada
   linha da lista "Recebimentos" abre o seu. A ligação é lida dos dois registros, nunca copiada: os títulos do
   recebimento (`bill_ids`, índice GIN da migração 118) e a conciliação da linha dele (`bank_match`) — a linha que a
   conciliação baixou antes de o recebimento existir também navega, e desfazer a conciliação tira a ligação sozinho,
   sem gravação a mais (P15). As linhas de recebimento no ensaio (spec 056) abrem no visualizador.

## Lições aplicadas (P22)
- L-011: `auth_code`, não `authorization` (palavra reservada); as migrações são aplicadas do zero antes do envio.
- L-002: as regras do banco usam "CÓDIGO: mensagem" com `check_violation`.
- L-005: a tela lê a forma real das respostas; o smoke usa a resposta real.
- L-008: os filtros opcionais sobre índice parcial vão como predicado literal.
- L-001: `occurred_at` é `timestamptz`; data e hora sem fuso vêm no fuso da instalação.

## Modelo (migração 105)
`finance.receipt` — um por transação (D1):

| coluna | conteúdo |
|---|---|
| `id` | bigserial |
| `direction` | `in` (fase 1); `out` na fase 2 |
| `method` | `pix`, `boleto`, `card`, `transfer`, `deposit`, `other` |
| `txn_key` | chave da transação, **única**: `pix:<fim a fim>`, `charge:<conector>:<id externo>`, `boleto:<nosso número>`, `card:<autorização>`, e, só sem identificador, `line:<conta>:<chave do extrato>` |
| `occurred_at`, `amount`, `bank_account` | data e hora, valor (> 0), conta |
| `payer_document`, `payer_name`, `payer_bank` | do pagador (D8: dado pessoal quando CPF) |
| `end_to_end_id`, `charge_ref`, `our_number`, `auth_code` | identificadores da transação |
| `sources` | `text[]` de onde já chegou: `gateway`, `statement`, `return_file`, `manual` |
| `status` | `identified`, `posted`, `stopped`, `returned` |
| `reason` | quando `stopped`: `payer_unknown`, `customer_blocked`, `no_bill`, `ambiguous`, `amount_differs`, `already_paid` |
| `layer`, `explanation` | qual camada identificou e por quê (D3), em português |
| `party_id`, `bill_ids` | pagador e títulos identificados (ou candidatos, quando `ambiguous`) |
| `line_id`, `charge_id`, `entry_id` | linha do extrato, cobrança, lançamento da baixa |
| `recheck` | marcado por evento (D4); o reprocessamento limpa |
| `updated_at` | |

`finance.payer_link` — "este documento é deste cliente" (RF-080-04): `payer_document` (único), `party_id`,
`created_by`, `created_at`. O documento do próprio cadastro (`base.party.tax_id`) vale sem associação.

Índices: `receipt_stopped_idx (reason, occurred_at DESC) WHERE status = 'stopped'`;
`receipt_payer_stopped_idx (payer_document) WHERE status = 'stopped'`; `receipt_list_idx (occurred_at DESC)`;
`receipt_line_idx (line_id)`; `receipt_recheck_idx (id) WHERE recheck`.

**Chegar de novo** (CA-080-01): `INSERT … ON CONFLICT (txn_key) DO UPDATE` só preenche o que faltava (pagador,
linha, cobrança, fonte nova) e **só quando algo muda** (`WHERE … IS DISTINCT FROM …`) — webhook repetido não escreve
nada (P15). O extrato liga a linha ao recebimento que o gateway já criou pela mesma chave (fim a fim ou id externo da
cobrança); sem identificador, a chave é a da linha.

## Identificação em camadas (D3, RF-080-02)
Uma função de conjunto (`finance.receipts.identify(ids)`, biblioteca), nunca linha a linha:
1. **cobrança** emitida pelo ERP (`charge_ref`/id externo) → título da cobrança. Certeza.
2. **pagador**: `payer_document` = `tax_id` de um cadastro ou um `payer_link` → cliente; o título é o único em aberto
   desse cliente com o valor; mais de um → `ambiguous` (o de vencimento mais próximo primeiro); nenhum com o valor →
   `amount_differs` se há títulos em aberto, `no_bill` se não há.
3. **documento do título** no histórico + valor (regra que a conciliação já usa).
4. **valor e data** (± tolerância): só um título → identificado com confiança menor; mais → `ambiguous`.
Sem pagador conhecido e sem camada → `payer_unknown`. Cliente com bloqueio ativo (spec 031) → `customer_blocked`.
Título já baixado (cobrança paga por outro caminho) → `already_paid`. A explicação gravada diz a camada e o dado
("pelo CPF ***.456.789-** associado a Cliente X em 05/12/2026").

## Lançamento
- Com linha do extrato: a baixa usa `banking.settle_lines` (a mesma da conciliação), com a regra da camada — sem
  segundo caminho de baixa. A linha fica conciliada e o recebimento `posted` com o lançamento.
- Com cobrança do gateway: `finance.settle_charge` (já idempotente); o repasse no extrato continua como hoje.
- Sem linha e sem cobrança (aviso de PIX recebido pelo banco antes do extrato): fica `identified` e é lançado quando a
  linha chega (mesma chave).
- A conciliação automática (`finance.reconcile`) passa a consultar o recebimento da linha: identificado → lança; parado
  → mostra o motivo na bancada.

## Reprocessamento por evento (D4, RF-080-05)
Gatilhos no banco, estreitos e baratos (só gravam quando há recebimento parado afetado — P15):
- `payer_link` inserido; `base.party.tax_id` alterado → `recheck` dos parados desse documento;
- bloqueio liberado (`finance.credit_block.released_at` preenchido) → parados `customer_blocked` do cliente;
- título a receber criado (`finance.bill` `receivable` aberto) → parados `no_bill`/`amount_differs` do cliente e
  `payer_unknown` com o mesmo valor.
Quando marcam algo, emitem `pg_notify('ana_wake', 'receipts')` (enviado só após o COMMIT). Um processo do núcleo
(`ana_receipts`, árvore de finanças) assina o tópico `receipts` (spec 062), roda `finance.identify_receipts` como o robô
`system` (P14), com temporizador de segurança de 5 min para avisos perdidos; os recebimentos marcados são tomados com
`FOR UPDATE SKIP LOCKED`, então dois nós nunca processam o mesmo.

## Tela "Recebimentos" (RF-080-06, D5)
`finance.receipts`: contagens por situação e por motivo (contadores que filtram), filtros por forma, conta e período,
lista paginada lida da situação gravada (nenhuma identificação ao abrir). Cada linha: data e hora, forma, pagador
(mascarado para quem não é do financeiro — D8), valor, situação e motivo por extenso, explicação, e a ação do motivo:
- `payer_unknown` → "Associar a um cliente" (`finance.associate_payer`, que grava a regra e reprocessa já, na mesma
  transação, os parados do documento) ou "Cadastrar cliente" (cadastro com o documento e o nome já preenchidos);
- `customer_blocked` → "Pedir liberação" (spec 031);
- `ambiguous` → "Baixar <título>" para os candidatos, o mais provável primeiro;
- `amount_differs` → "Baixar com diferença" (juros/desconto pela política) ou "Deixar para análise";
- `already_paid` → "Deixar como crédito do cliente" ou "Devolver" (`returned`).

## Registro da execução (D7)
Cada identificação, parada e reprocessamento chama `ana.log(..., object="receipt", key=<id>)` com o nível certo e
termina com `ana.log_summary` (spec 079).

## Desempenho e escrita (CA-080-04, P15)
- Lista de 10 mil recebimentos: meta p95 < 300 ms (página de 100 com contagens), medida na bateria.
- Webhook repetido: 0 bytes de WAL a mais (sem mudança, sem escrita); recebimento novo: uma linha.
- Orçamento de escrita: operação `receipt_identified` entra em `priv/disk_budget.json`.

## Testes
- Integração: CA-080-01 (três chegadas → um registro; a repetida não escreve), CA-080-02 (associação lança este e os
  outros parados do pagador sem outra ação — pelo evento), CA-080-03 (cobrança vence o palpite por valor), CA-080-04
  (10 mil, tempo da lista), CA-080-05 (explicação e ação por motivo), bloqueio liberado reprocessa, título novo
  reprocessa, dados mascarados para quem não é do financeiro.
- EUnit do `ana_receipts` (acordar, temporizador); smoke do Estúdio da tela.
