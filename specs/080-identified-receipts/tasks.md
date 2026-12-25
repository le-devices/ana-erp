# 080 — Tarefas

Plano em plan.md (fase 1: T-080-01..07; fase 2: T-080-08..11).

- [x] T-080-01 Migração: `finance.receipt` (único por transação), `finance.payer_link`, índices parciais, gatilhos de reprocessamento que só gravam quando há parado afetado e acordam `receipts` (D1, D4, RF-080-01, RF-080-04)
- [x] T-080-02 Biblioteca `finance.receipts`: registrar (chegar de novo só completa, sem escrita quando nada muda), identificar em camadas com explicação, lançar pela baixa existente (D1–D3, RF-080-01..03, CA-080-01, CA-080-03)
- [x] T-080-03 Fontes: webhook do gateway e extrato (API com pagador e fim a fim, CSV com colunas do pagador, OFX, CNAB 240) criam ou completam o recebimento; a conciliação automática respeita a situação (RF-080-01)
- [x] T-080-04 Núcleo: `ana_receipts` acorda pelo evento e pelo temporizador de segurança e roda `finance.identify_receipts` como `system`, sem dois nós no mesmo recebimento (D4, RF-080-05, CA-080-02)
- [x] T-080-05 Ações por motivo: associar pagador (regra + reprocessamento já), cadastrar cliente, pedir liberação, escolher título, baixar com diferença, crédito ou devolução (D2, RF-080-03, RF-080-04, CA-080-05)
- [x] T-080-06 Tela "Recebimentos": contadores por situação e motivo que filtram, filtros, lista lida da situação gravada, pagador mascarado para quem não é do financeiro; registro da execução (D5, D7, D8, RF-080-06, CA-080-04)
- [x] T-080-07 Medição: 10 mil recebimentos na lista dentro da meta; webhook repetido sem escrita; orçamento de escrita (CA-080-04, P15)
- [x] T-080-08a Arquivo de retorno de boleto (CNAB 240, nosso número e seu número), baixa por trânsito e crédito do banco (D6; etapa 1, PR #163, 21/12/2026, L-079)
- [x] T-080-08a2 Controles do retorno: baixa registrada por título, trânsito na conferência, desfazer solta o vínculo do crédito (etapa 1b, PR #164, 21/12/2026, L-080)
- [x] T-080-08b Arquivo do cartão (leiaute por credenciadora, parcelas, taxa, líquido) no mesmo modelo (D6; etapa 2, PR #165, 21/12/2026, L-081, L-082)
- [x] T-080-09 Pagamentos feitos pela empresa (saídas) no mesmo registro (RF-080-08, CA-080-08; etapa 3, PR #166, 21/12/2026, L-083)
- [x] T-080-10 Seleção em massa com ensaio para casos excepcionais (D4, spec 056, CA-080-09; etapa 4, PR #167, 22/12/2026, L-084; lê só o conjunto de trabalho, nunca o histórico: issue #172, PR #183, 25/12/2026, L-106)
- [x] T-080-11 Título ↔ recebimento navegável nos dois sentidos (RF-080-07, spec 035, CA-080-10; etapa 5, PR #168, 22/12/2026)
