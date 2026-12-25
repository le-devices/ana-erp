# 080 — Recebimentos identificados

Situação: fase 1 implementada (PR #63, 05/12/2026); fase 2 (T-080-08..11: arquivo de retorno de boleto e cartão, saídas, seleção em massa, navegação título ↔ recebimento) em andamento, em etapas (uma PR cada), adiantada em 21/12/2026 enquanto o e-CPF da 072 fase 2 não existe; etapa 1 (retorno de boletos, T-080-08a) implementada (PR #163, 21/12/2026) e seus controles (etapa 1b, PR #164, 21/12/2026); etapa 2 (arquivo do cartão, T-080-08b) implementada (PR #165, 21/12/2026); etapa 3 (saídas, T-080-09) implementada (PR #166, 21/12/2026); etapa 4 (seleção em massa com ensaio, T-080-10) implementada (PR #167, 22/12/2026); etapa 5 (navegação título ↔ recebimento, T-080-11) implementada (PR #168, 22/12/2026) — fase 2 concluída; a seleção em massa lê só o conjunto de trabalho, parados e identificados, nunca o histórico (issue #172, PR #183, 25/12/2026, L-106).

## Problema
A bancada de conciliação (specs 017 e 038, `finance.reconciliation`) parte
das linhas do extrato e sugere o título que cada uma paga por valor, data e
descrição. A linha guarda só data, valor, descrição e um número de
documento, e tem três situações: em aberto, conciliada ou ignorada.

Isso deixa de fora o que mais identifica um recebimento:

- **quem pagou.** Um PIX traz o CPF/CNPJ e o nome do pagador, o
  identificador fim a fim da transação e, quando veio de uma cobrança emitida
  pelo ERP, o identificador da cobrança. Boleto e cartão trazem o nosso
  número e a autorização. Sem isso, dois clientes que pagam o mesmo valor no
  mesmo dia viram um palpite;
- **por que um recebimento parou.** "Em aberto" não diz se o pagador não foi
  encontrado, se o cliente está bloqueado, se o valor não bate com nenhum
  título ou se há mais de um título possível — nem o que fazer em cada caso;
- **o reprocessamento sozinho.** Depois que alguém cadastra o cliente ou
  associa o CPF/CNPJ do pagador, os recebimentos parados daquele pagador
  deveriam seguir sem ninguém marcar linha a linha.

Telas de mercado para isso costumam errar de três jeitos que o ANA deve
evitar: o mesmo pagamento aparece várias vezes, uma por tentativa; o
reprocessamento é manual, linha marcada a linha marcada; e a lista é
recalculada ao abrir, levando dezenas de segundos para poucas linhas.

## Decisões
- **D1 — O recebimento é um registro próprio, um por transação.** Cada
  entrada de dinheiro (PIX, boleto, cartão, TED/DOC, depósito) vira um
  **recebimento** com forma, data e hora, valor, conta, dados do pagador
  (documento, nome, banco), identificadores da transação (fim a fim, cobrança,
  nosso número, autorização) e a origem (webhook do gateway, extrato, arquivo
  de retorno). A chave de unicidade é o identificador da transação: chegar de
  novo **atualiza o mesmo recebimento**, nunca cria outro. A linha do extrato
  liga-se ao recebimento.
- **D2 — Situação com motivo e próximo passo.** Situações: `identificado`
  (pagador e título conhecidos), `lançado` (baixa feita), `parado` com um
  **motivo** de uma lista fechada — pagador não encontrado, cliente
  bloqueado, nenhum título com esse valor, mais de um título possível, valor
  diferente do título, título já pago — e `devolvido`. Cada motivo traz a ação
  que o resolve, na própria linha:
  - pagador não encontrado → associar a um cliente existente ou cadastrar um
    novo; a associação vira regra ("este documento é deste cliente");
  - cliente bloqueado → pedir liberação a quem aprova (spec 031);
  - mais de um título possível → escolher, com o mais provável primeiro;
  - valor diferente → baixa parcial, juros/multa ou desconto conforme a
    condição de pagamento, ou diferença para análise;
  - título já pago → devolver ou deixar como crédito do cliente.
- **D3 — Identificação em camadas, explicada.** Ordem: identificador da
  cobrança emitida pelo ERP (certeza) → documento do pagador cadastrado ou
  associado → regras do extrato (spec 017) → valor e data. A linha mostra qual
  camada identificou e por quê.
- **D4 — Reprocessamento por evento, não por clique.** Cadastrar ou alterar
  um cliente, associar um documento, liberar um bloqueio ou emitir um título
  reprocessa **só os recebimentos parados afetados** (mudanças vigiadas, spec
  068). Seleção em massa continua existindo para casos excepcionais, sempre
  com ensaio (spec 056).
- **D5 — Lista rápida.** A lista lê a situação já gravada; nenhum cálculo de
  identificação ao abrir a tela. Meta medida na bateria para 10 mil
  recebimentos.
- **D6 — Toda forma de pagamento no mesmo modelo.** PIX, boleto, cartão,
  TED/DOC e depósito usam as mesmas situações e a mesma tela; só muda como o
  pagador é identificado. Pagamentos feitos pela empresa (saídas) usam o mesmo
  registro com o sentido invertido.
  Detalhe (fase 2, 21/12/2026): o arquivo de retorno do boleto e o arquivo do cartão trazem o pagamento antes do
  dinheiro, e o banco credita depois — em geral uma linha por dia com a soma dos líquidos. O recebimento identificado
  baixa o título contra uma conta de trânsito ("boletos liquidados a creditar", "cartões a receber"), com a tarifa
  em despesa e os juros e o desconto que o banco informou nas contas deles (o título baixa pelo valor dele); o crédito
  do banco no extrato zera o trânsito, como o repasse do gateway (spec 038). Vale em qualquer ordem: extrato antes
  ou depois do arquivo. O "seu número" (o documento que a empresa deu à cobrança) identifica o título.
  Detalhe (fase 2, etapa 3, 21/12/2026): cada saída do extrato é um pagamento no mesmo registro (sentido "saída"), com
  o favorecido no lugar do pagador e os títulos a pagar no lugar dos títulos a receber. As camadas são as mesmas
  (documento do título no histórico, documento do favorecido — do cadastro ou associado a um fornecedor, numa
  associação própria das saídas —, valor e data), mas uma saída **nunca é baixada só por valor e data**: salário,
  imposto e retirada saem sem título, e o palpite vira sugestão de um clique. A saída parada mostra o histórico do
  extrato e as ações: baixar o título sugerido, associar a um fornecedor, cadastrar o fornecedor, deixar como
  adiantamento, lançar numa conta (sem título) ou criar a regra do extrato para as próximas. A devolução de um
  recebimento marcado como devolvido é reconhecida na saída (mesmo valor e mesma pessoa): as duas linhas são
  conciliadas num lançamento só, e desfazer reabre as duas. Uma linha ignorada no extrato deixa de ser recebimento ou
  pagamento parado. Pago a mais ou a menos dentro da tolerância, num título a pagar, vai para juros pagos ou
  descontos obtidos.
- **D7 — Registro da execução.** Cada identificação, parada e
  reprocessamento fica no registro da execução (spec 079), ligado ao
  recebimento.
- **D8 — Dados pessoais.** O documento e o nome do pagador pessoa física são
  dado pessoal: aparecem mascarados para quem não trata do financeiro e
  seguem a retenção do financeiro.

## Requisitos
- **RF-080-01** — Registro de recebimento único por transação, alimentado por
  webhook do gateway, extrato e arquivo de retorno, ligado à linha do extrato.
- **RF-080-02** — Identificação em camadas com a explicação gravada.
- **RF-080-03** — Situações e motivos de parada de lista fechada, cada um com
  a ação que o resolve.
- **RF-080-04** — Associação documento do pagador → cliente que vira regra.
- **RF-080-05** — Reprocessamento automático dos recebimentos parados
  afetados por uma mudança de cadastro, associação, liberação ou título novo.
- **RF-080-06** — Tela "Recebimentos" com filtros por situação, motivo,
  forma, conta e período; contagens por situação que filtram; ação na linha.
- **RF-080-07** — Baixa do título com o recebimento como origem, navegável
  nos dois sentidos (spec 035).
- **RF-080-08** — Pagamentos (saídas) no mesmo modelo.
- **RF-080-09** — Arquivo de retorno de boletos (CNAB 240 da FEBRABAN, segmentos T e U) e arquivo do cartão:
  um recebimento por boleto ou venda, baixa pela conta de trânsito, crédito do banco reconhecido no extrato;
  o retorno deixado onde chegam os extratos (pasta, API do banco) vai para a importação certa pelo conteúdo.

## Critérios de aceite
- **CA-080-01** — O mesmo PIX recebido três vezes (webhook repetido e
  extrato) gera um único recebimento.
- **CA-080-02** — Um PIX de um pagador desconhecido para com o motivo
  "pagador não encontrado"; ao associar o documento a um cliente, ele e os
  demais recebimentos parados do mesmo pagador são lançados sem outra ação.
- **CA-080-03** — Um PIX de uma cobrança emitida pelo ERP é lançado no título
  certo mesmo quando outro cliente pagou o mesmo valor no mesmo dia.
- **CA-080-04** — A lista com 10 mil recebimentos abre dentro da meta medida.
- **CA-080-05** — Cada recebimento mostra como foi identificado ou por que
  parou, e a ação que resolve.
- **CA-080-06** — Um retorno com três boletos pagos (um em dia, um com juros, um de pagador desconhecido) baixa
  os dois títulos pelo seu número, com a tarifa e os juros nas contas deles, e para o terceiro com o motivo;
  importado de novo, não grava nada; o crédito do banco com a soma dos líquidos zera o trânsito, chegue antes ou
  depois do arquivo.
- **CA-080-07** — O arquivo de vendas da credenciadora, lido pelo leiaute salvo com ela (nomes de coluna próprios),
  baixa a venda em 3 parcelas pelo pedido, com a taxa na conta dela, e para a venda de pedido desconhecido; a linha
  cancelada não vira recebimento; importado de novo, não grava nada; o crédito do dia baixa só a parcela do dia, e as
  outras esperam as datas delas; desfeita a conciliação, a conciliação seguinte a acha de novo; o arquivo deixado com
  os extratos da conta vai para a importação do cartão.
- **CA-080-08** — Um extrato com cinco saídas: o pagamento com o documento do título no histórico é baixado; um PIX a um
  favorecido sem cadastro para com o motivo "favorecido não encontrado" e, associado a um fornecedor, baixa o título
  dele sem outra ação; uma saída sem título para e vai para uma conta pela ação da própria linha; a devolução de um
  recebimento marcado como devolvido concilia as duas linhas num lançamento, e desfeita, reabre as duas e é
  reconhecida de novo; pago R$ 0,50 a mais que o título, a diferença vai para juros pagos. A conferência dos
  fornecedores não muda.
- **CA-080-09** — A ação em massa sobre os parados de um filtro (lançar numa conta, marcar como devolvidos, identificar
  de novo) é recusada sem o ensaio; o ensaio mostra o efeito, o código da seleção e não grava nada; chegou um parado
  novo depois do ensaio, o código antigo é recusado; com o código do ensaio da seleção atual, executa.
- **CA-080-10** — O título abre o recebimento (ou o pagamento) que o baixou, e o recebimento abre o título, a linha do
  extrato e o lançamento; também quando a conciliação baixou a linha antes de o recebimento existir. A linha do extrato
  e a lista "Recebimentos" abrem o recebimento.
