-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 080 fase 2, etapa 3 (T-080-09, RF-080-08): the payments the company makes, in the same record of the receipts
-- (finance.receipt, direction 'out'; the payer_* columns hold who received the money).
--   * payee_link: "who receives with this document is this supplier" — apart from payer_link: who pays for a customer
--     is not who receives for a supplier;
--   * the reprocessing by event (D4) looks at the direction: a bill to pay unblocks payments, a bill to receive,
--     receipts;
--   * a line a person ignores in the statement is no longer a stopped receipt or payment;
--   * what was paid beyond or below a bill to pay, within the tolerance, has its own accounts (L-083).
INSERT INTO finance.account (code, description, nature, postable, cost_center_policy) VALUES
    ('5.2.3', 'Juros e multas pagos', 'expense', true, 'optional'),
    ('4.2.2', 'Descontos obtidos', 'revenue', true, 'optional')
ON CONFLICT (code) DO NOTHING;
INSERT INTO finance.default_account (key, account, description) VALUES
    ('interest_paid', '5.2.3', 'Diferença a mais paga ao fornecedor, dentro da tolerância (juros e multas)'),
    ('discounts_obtained', '4.2.2', 'Diferença a menos paga ao fornecedor, dentro da tolerância (descontos)')
ON CONFLICT (key) DO NOTHING;

COMMENT ON COLUMN finance.receipt.payer_document IS
    'Spec 080: documento de quem pagou; num pagamento da empresa (direction = out), de quem recebeu';
COMMENT ON COLUMN finance.receipt.payer_name IS
    'Spec 080: nome de quem pagou; num pagamento da empresa (direction = out), de quem recebeu';

-- A payment that gives back a receipt marked "returned" is identified by it.
ALTER TABLE finance.receipt DROP CONSTRAINT receipt_layer_check;
ALTER TABLE finance.receipt ADD CONSTRAINT receipt_layer_check
    CHECK (layer IN ('charge', 'payer', 'document', 'amount_date', 'manual', 'refund'));
CREATE INDEX receipt_returned_idx ON finance.receipt (amount) WHERE status = 'returned';
-- The open bills to pay of a supplier (the ones to receive have bill_overdue_idx).
CREATE INDEX bill_payable_open_idx ON finance.bill (party_id, due_date) WHERE status = 'open' AND kind = 'payable';

CREATE TABLE finance.payee_link (
    payee_document  text PRIMARY KEY CHECK (payee_document = finance.doc_key(payee_document)),
    party_id        integer NOT NULL REFERENCES base.party(id),
    created_by      text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX payee_link_party_idx ON finance.payee_link (party_id);
COMMENT ON TABLE finance.payee_link IS 'Spec 080: quem recebe com este documento é este fornecedor (pagamentos da empresa)';
GRANT SELECT, INSERT, UPDATE ON finance.payee_link TO ana_exec;
GRANT SELECT ON finance.payee_link TO ana_read;

-- ---------------------------------------------------------------- reprocessing by event (D4), by direction
CREATE OR REPLACE FUNCTION finance.receipt_recheck_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_links l
     WHERE r.status = 'stopped' AND r.direction = 'in' AND r.payer_document = l.payer_document AND NOT r.recheck;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;

CREATE FUNCTION finance.receipt_recheck_payee() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_links l
     WHERE r.status = 'stopped' AND r.direction = 'out' AND r.payer_document = l.payee_document AND NOT r.recheck;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;
REVOKE ALL ON FUNCTION finance.receipt_recheck_payee() FROM PUBLIC;
CREATE TRIGGER payee_link_recheck_ins AFTER INSERT ON finance.payee_link
    REFERENCING NEW TABLE AS new_links FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_payee();
CREATE TRIGGER payee_link_recheck_upd AFTER UPDATE ON finance.payee_link
    REFERENCING NEW TABLE AS new_links FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_payee();

-- A bill issued unblocks the stopped ones of its own direction: to receive → receipts, to pay → payments.
CREATE OR REPLACE FUNCTION finance.receipt_recheck_bill() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_bills b
     WHERE b.status = 'open' AND r.status = 'stopped' AND NOT r.recheck
       AND r.direction = CASE b.kind WHEN 'receivable' THEN 'in' ELSE 'out' END
       AND ((r.reason IN ('no_bill', 'amount_differs', 'ambiguous') AND r.party_id = b.party_id)
            OR (r.reason = 'payer_unknown' AND r.amount = b.amount));
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;

-- The receipt (or the payment) follows its statement line. New here: a line ignored by a person — "it is not a bill" —
-- takes its stopped record with it, as a movement does; before, it stayed stopped with actions that no longer worked.
CREATE OR REPLACE FUNCTION finance.receipt_follow_line() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    IF NEW.status = 'ignored' OR (NEW.status = 'matched' AND NEW.rule IS NOT NULL
       AND (NEW.rule IN ('gateway', 'transfer', 'collection', 'card') OR NEW.rule LIKE 'rule:%')) THEN
        DELETE FROM finance.receipt WHERE line_id = NEW.id AND sources = ARRAY['statement'] AND status IN ('stopped', 'identified');
    ELSIF NEW.status = 'matched' THEN
        UPDATE finance.receipt SET status = 'posted', reason = NULL, entry_id = NEW.entry_id, recheck = false,
               layer = COALESCE(layer, CASE WHEN NEW.rule IN ('charge', 'document', 'amount_date') THEN NEW.rule ELSE 'manual' END),
               explanation = CASE WHEN status = 'stopped' OR explanation IS NULL
                                  THEN 'baixado pela conciliação (' || COALESCE(NEW.rule, 'manual') || ')' ELSE explanation END,
               updated_at = now()
         WHERE line_id = NEW.id AND status IN ('stopped', 'identified');
    ELSIF NEW.status = 'open' AND OLD.status = 'matched' THEN
        UPDATE finance.receipt SET status = 'stopped', reason = 'payer_unknown', entry_id = NULL, recheck = true,
               explanation = 'a baixa foi desfeita: identificando de novo', updated_at = now()
         WHERE line_id = NEW.id AND status = 'posted';
        GET DIAGNOSTICS n = ROW_COUNT;
        PERFORM finance.receipts_wake(n);
    END IF;
    RETURN NULL;
END $$;
