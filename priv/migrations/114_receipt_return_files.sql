-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 080 fase 2, etapa 1 (T-080-08, D6, RF-080-09): the bank's return file of boletos (CNAB 240, segments T and U)
-- brings each paid boleto before the money: the receipt settles the bill against "boletos liquidados a creditar"
-- (net) and the bank's fee; the bank's credit in the statement — usually one line per day with the sum of the nets —
-- clears that account later, as the gateway's payout does (spec 038).
INSERT INTO finance.account (code, description, nature, postable, cost_center_policy) VALUES
    ('1.1.11', 'Boletos liquidados a creditar pelo banco', 'asset', true, 'none')
ON CONFLICT (code) DO NOTHING;
INSERT INTO finance.default_account (key, account, description) VALUES
    ('collection_receivable', '1.1.11', 'Boletos pagos no retorno do banco, ainda não creditados na conta')
ON CONFLICT (key) DO NOTHING;

ALTER TABLE finance.receipt
    ADD COLUMN reference      text CHECK (length(reference) <= 60),
    ADD COLUMN fee            numeric(14,2) CHECK (fee >= 0),
    ADD COLUMN interest       numeric(14,2) CHECK (interest >= 0),
    ADD COLUMN discount       numeric(14,2) CHECK (discount >= 0),
    ADD COLUMN net            numeric(14,2),
    ADD COLUMN credit_date    date,
    ADD COLUMN payout_line_id bigint REFERENCES finance.bank_statement_line(id) ON DELETE SET NULL;
COMMENT ON COLUMN finance.receipt.reference IS
    'Spec 080: o número do documento que a empresa deu à cobrança (seu número do boleto, pedido do cartão)';
COMMENT ON COLUMN finance.receipt.interest IS
    'Spec 080: juros e multa que o banco informou no retorno (vão para juros recebidos, o título baixa pelo valor dele)';
COMMENT ON COLUMN finance.receipt.discount IS
    'Spec 080: desconto e abatimento informados no retorno (descontos concedidos, sem deixar resíduo do título)';
COMMENT ON COLUMN finance.receipt.net IS
    'Spec 080: o que o banco credita (pago menos a tarifa); com payout_line_id nulo, ainda a creditar';
-- The receipts waiting for the bank's credit, by account and date (the statement's matching reads only these).
CREATE INDEX receipt_payout_pending_idx ON finance.receipt (bank_account, credit_date)
    WHERE status = 'posted' AND net IS NOT NULL AND payout_line_id IS NULL;
CREATE INDEX receipt_payout_line_idx ON finance.receipt (payout_line_id) WHERE payout_line_id IS NOT NULL;

-- The bank's credit of boletos (rule 'collection') is a movement like a gateway payout: the placeholder receipt the
-- statement made of that line goes away (L-079: the movement rules live here and in finance.receipt_rules.MOVEMENT_RULES,
-- kept equal by a test).
CREATE OR REPLACE FUNCTION finance.receipt_follow_line() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    IF NEW.status = 'matched' AND NEW.rule IS NOT NULL
       AND (NEW.rule IN ('gateway', 'transfer', 'collection') OR NEW.rule LIKE 'rule:%') THEN
        DELETE FROM finance.receipt WHERE line_id = NEW.id AND sources = ARRAY['statement'] AND status <> 'posted';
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
