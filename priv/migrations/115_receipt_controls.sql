-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 080 fase 2 (T-080-08): what the return file's settlement left out of the controls, and the card's accounts.
--   * receipt_bill: how much of each bill a receipt settled (the statement's settlement has bank_match): the
--     "settled without a settlement on record" check (spec 042, M-01) and the bill ↔ receipt navigation read it;
--   * the transit accounts — boletos to be credited (1.1.11) and cards to be received (1.1.12) — in the automatic
--     reconciliation of each subledger against the ledger (spec 038);
--   * receipt_credit: each installment the acquirer will credit (a card sale in 3 installments is one receipt and
--     three credits), cleared one by one by the statement.
INSERT INTO finance.account (code, description, nature, postable, cost_center_policy) VALUES
    ('1.1.12', 'Cartões a receber da credenciadora', 'asset', true, 'none'),
    ('5.2.2', 'Taxas de cartão (credenciadora)', 'expense', true, 'none')
ON CONFLICT (code) DO NOTHING;
INSERT INTO finance.default_account (key, account, description) VALUES
    ('card_receivable', '1.1.12', 'Vendas no cartão no arquivo da credenciadora, ainda não creditadas na conta'),
    ('card_fees', '5.2.2', 'Taxa de desconto (MDR) e de antecipação cobradas pela credenciadora')
ON CONFLICT (key) DO NOTHING;

CREATE TABLE finance.receipt_bill (
    receipt_id bigint NOT NULL REFERENCES finance.receipt(id) ON DELETE CASCADE,
    bill_id    bigint NOT NULL REFERENCES finance.bill(id),
    amount     numeric(14,2) NOT NULL CHECK (amount > 0),
    PRIMARY KEY (receipt_id, bill_id)
);
CREATE INDEX receipt_bill_bill_idx ON finance.receipt_bill (bill_id);
COMMENT ON TABLE finance.receipt_bill IS
    'Spec 080: quanto de cada título o recebimento baixou sem linha de extrato (retorno de boleto, arquivo do cartão)';

CREATE TABLE finance.receipt_credit (
    receipt_id     bigint NOT NULL REFERENCES finance.receipt(id) ON DELETE CASCADE,
    installment    smallint NOT NULL CHECK (installment BETWEEN 1 AND 99),
    net            numeric(14,2) NOT NULL CHECK (net > 0),
    credit_date    date NOT NULL,
    payout_line_id bigint REFERENCES finance.bank_statement_line(id) ON DELETE SET NULL,
    PRIMARY KEY (receipt_id, installment)
);
CREATE INDEX receipt_credit_pending_idx ON finance.receipt_credit (credit_date) WHERE payout_line_id IS NULL;
CREATE INDEX receipt_credit_line_idx ON finance.receipt_credit (payout_line_id) WHERE payout_line_id IS NOT NULL;
COMMENT ON TABLE finance.receipt_credit IS
    'Spec 080: cada parcela que a credenciadora vai creditar (líquido e data prevista); com a linha nula, a receber';
GRANT SELECT, INSERT ON finance.receipt_bill TO ana_exec;
GRANT SELECT, INSERT, UPDATE ON finance.receipt_credit TO ana_exec;
GRANT SELECT ON finance.receipt_bill, finance.receipt_credit TO ana_read;

CREATE OR REPLACE FUNCTION finance.reconciliation()
RETURNS TABLE (key text, label text, account text, subledger numeric, ledger numeric, difference numeric, items bigint)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    WITH bal AS (
        SELECT l.account, sum(l.debit - l.credit) AS d FROM finance.journal_line l GROUP BY l.account
    ), ctl AS (
        SELECT b.account, sum(b.amount) AS open_amount, count(*) AS n FROM finance.bill b WHERE b.status = 'open' GROUP BY b.account
    ), keys AS (
        SELECT d.key, d.account, a.nature FROM finance.default_account d JOIN finance.account a ON a.code = d.account
         WHERE d.key IN ('customers', 'suppliers', 'customer_credits', 'supplier_credits', 'supplier_advances')
    ), wip AS (
        SELECT COALESCE(sum(-m.value), 0) AS issued
          FROM inventory.stock_movement m JOIN production.work_order o ON m.document = 'OP-' || o.number
         WHERE m.reason = 'production_issue' AND o.status <> 'closed'
    ), wip_hours AS (
        SELECT COALESCE(sum(r.cost), 0) AS hours
          FROM production.operation_report r JOIN production.work_order o ON o.id = r.order_id WHERE o.status <> 'closed'
    ), wip_out AS (
        SELECT COALESCE(sum(m.value), 0) AS delivered
          FROM inventory.stock_movement m JOIN production.work_order o ON m.document = 'OP-' || o.number
         WHERE m.reason = 'production_receipt' AND o.status <> 'closed'
    ), banks AS (
        SELECT ba.code, ba.name, ba.account, s.closing_balance, s.closing_date
          FROM finance.bank_account ba
          JOIN LATERAL (SELECT closing_balance, closing_date FROM finance.bank_statement st
                         WHERE st.bank_account = ba.code AND st.closing_balance IS NOT NULL
                         ORDER BY st.closing_date DESC, st.id DESC LIMIT 1) s ON true
         -- Only a ledger account of its own can be compared with one statement.
         WHERE ba.active AND NOT EXISTS (SELECT 1 FROM finance.bank_account o WHERE o.account = ba.account AND o.code <> ba.code AND o.active)
    )
    SELECT k.key,
           CASE k.key WHEN 'customers' THEN 'Clientes (títulos a receber)' WHEN 'suppliers' THEN 'Fornecedores (títulos a pagar)'
                      WHEN 'customer_credits' THEN 'Créditos de clientes' WHEN 'supplier_credits' THEN 'Créditos com fornecedores'
                      ELSE 'Adiantamentos a fornecedores' END,
           k.account, COALESCE(c.open_amount, 0),
           COALESCE(CASE WHEN k.nature = 'asset' THEN b.d ELSE -b.d END, 0),
           COALESCE(c.open_amount, 0) - COALESCE(CASE WHEN k.nature = 'asset' THEN b.d ELSE -b.d END, 0),
           COALESCE(c.n, 0)
      FROM keys k LEFT JOIN ctl c ON c.account = k.account LEFT JOIN bal b ON b.account = k.account
    UNION ALL
    SELECT 'inventory', 'Estoque (valor × conta)', finance.account_for('inventory'),
           (SELECT COALESCE(sum(value), 0) FROM inventory.item_cost),
           COALESCE((SELECT d FROM bal WHERE account = finance.account_for('inventory')), 0),
           (SELECT COALESCE(sum(value), 0) FROM inventory.item_cost)
             - COALESCE((SELECT d FROM bal WHERE account = finance.account_for('inventory')), 0),
           (SELECT count(*) FROM inventory.item_cost WHERE quantity <> 0)
    UNION ALL
    SELECT 'goods_received', 'Recebimentos a faturar', finance.account_for('goods_received'),
           x.v, COALESCE(-(SELECT d FROM bal WHERE account = finance.account_for('goods_received')), 0),
           x.v - COALESCE(-(SELECT d FROM bal WHERE account = finance.account_for('goods_received')), 0), x.n
      FROM (SELECT COALESCE(sum(r.total), 0) AS v, count(*) AS n FROM supply.receipt r
             WHERE r.bill_id IS NULL AND r.total > 0) x      -- a pending invoice still owes it
    UNION ALL
    SELECT 'gateway_receivable', 'Valores a receber do gateway', finance.account_for('gateway_receivable'),
           x.v, COALESCE((SELECT d FROM bal WHERE account = finance.account_for('gateway_receivable')), 0),
           x.v - COALESCE((SELECT d FROM bal WHERE account = finance.account_for('gateway_receivable')), 0), x.n
      FROM (SELECT COALESCE(sum(net), 0) AS v, count(*) AS n FROM finance.charge
             WHERE status = 'paid' AND net IS NOT NULL AND payout_line_id IS NULL AND entry_id IS NOT NULL) x
    UNION ALL
    -- Spec 080 fase 2: boletos paid in the bank's return file, still to be credited in the account.
    SELECT 'collection_receivable', 'Boletos liquidados a creditar pelo banco', finance.account_for('collection_receivable'),
           x.v, COALESCE((SELECT d FROM bal WHERE account = finance.account_for('collection_receivable')), 0),
           x.v - COALESCE((SELECT d FROM bal WHERE account = finance.account_for('collection_receivable')), 0), x.n
      FROM (SELECT COALESCE(sum(net), 0) AS v, count(*) AS n FROM finance.receipt
             WHERE method = 'boleto' AND status = 'posted' AND line_id IS NULL AND net IS NOT NULL AND payout_line_id IS NULL
               AND entry_id IS NOT NULL) x
    UNION ALL
    -- Spec 080 fase 2: card sales in the acquirer's file, each installment still to be credited.
    SELECT 'card_receivable', 'Cartões a receber da credenciadora', finance.account_for('card_receivable'),
           x.v, COALESCE((SELECT d FROM bal WHERE account = finance.account_for('card_receivable')), 0),
           x.v - COALESCE((SELECT d FROM bal WHERE account = finance.account_for('card_receivable')), 0), x.n
      FROM (SELECT COALESCE(sum(c.net), 0) AS v, count(*) AS n FROM finance.receipt_credit c
              JOIN finance.receipt r ON r.id = c.receipt_id
             WHERE r.status = 'posted' AND r.entry_id IS NOT NULL AND c.payout_line_id IS NULL) x
    UNION ALL
    SELECT 'work_in_process', 'Produtos em elaboração (ordens abertas)', finance.account_for('work_in_process'),
           wip.issued + wip_hours.hours - wip_out.delivered,
           COALESCE((SELECT d FROM bal WHERE account = finance.account_for('work_in_process')), 0),
           wip.issued + wip_hours.hours - wip_out.delivered
             - COALESCE((SELECT d FROM bal WHERE account = finance.account_for('work_in_process')), 0),
           (SELECT count(*) FROM production.work_order WHERE status NOT IN ('closed', 'cancelled', 'planned'))
      FROM wip, wip_hours, wip_out
    UNION ALL
    -- Bank: the statement's balance minus what is still open in it, against the ledger on the same date.
    SELECT 'bank:' || bk.code, 'Banco ' || bk.name || ' (extrato em ' || to_char(bk.closing_date, 'DD/MM/YYYY') || ')', bk.account,
           bk.closing_balance - COALESCE((SELECT sum(l.amount) FROM finance.bank_statement_line l WHERE l.bank_account = bk.code
                                           AND l.status = 'open' AND l.posted_on <= bk.closing_date), 0),
           COALESCE((SELECT sum(jl.debit - jl.credit) FROM finance.journal_line jl JOIN finance.journal_entry je ON je.id = jl.entry_id
                      WHERE jl.account = bk.account AND je.entry_date <= bk.closing_date), 0),
           bk.closing_balance - COALESCE((SELECT sum(l.amount) FROM finance.bank_statement_line l WHERE l.bank_account = bk.code
                                           AND l.status = 'open' AND l.posted_on <= bk.closing_date), 0)
             - COALESCE((SELECT sum(jl.debit - jl.credit) FROM finance.journal_line jl JOIN finance.journal_entry je ON je.id = jl.entry_id
                         WHERE jl.account = bk.account AND je.entry_date <= bk.closing_date), 0),
           (SELECT count(*) FROM finance.bank_statement_line l WHERE l.bank_account = bk.code AND l.status = 'open')
      FROM banks bk
    UNION ALL
    SELECT 'bills_without_entry', 'Títulos sem lançamento', NULL, NULL, NULL, COALESCE(sum(amount), 0), count(*)
      FROM finance.bill WHERE entry_id IS NULL AND status <> 'cancelled'
    UNION ALL
    SELECT 'movements_without_entry', 'Movimentações de estoque valorizadas sem lançamento', NULL, NULL, NULL,
           COALESCE(sum(m.value), 0), count(*)
      FROM inventory.stock_movement m JOIN inventory.posting_rule r ON r.reason = m.reason
     WHERE r.counter_key IS NOT NULL AND m.entry_id IS NULL AND m.value <> 0
       AND m.created_at > (SELECT COALESCE(max(applied_at), now()) FROM ana_system.migration WHERE name = '037_inventory_valuation')
    UNION ALL
    SELECT 'freight_without_bill', 'Fretes de expedição sem título da transportadora', NULL, NULL, NULL,
           COALESCE(sum(s.freight_cost), 0), count(*)
      FROM logistics.shipment s
     WHERE s.freight_cost > 0 AND s.freight_bill_id IS NULL AND s.status NOT IN ('cancelled')
       AND s.created_at > (SELECT COALESCE(max(applied_at), now()) FROM ana_system.migration WHERE name = '037_inventory_valuation')
$$;
