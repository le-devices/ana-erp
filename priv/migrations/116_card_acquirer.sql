-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 080 fase 2, etapa 2 (T-080-08b, D6, RF-080-09): the acquirer's file of card sales. Each acquirer exports its
-- own CSV: its layout (which column is the sale, the installment, gross, fee, net, the expected credit date, the
-- company's order) is saved once with the acquirer and the bank account it credits; the file — imported, dropped in
-- the statements' folder or brought by the bank's API — is read by it with no question. The sale settles the bill
-- against "cartões a receber" (1.1.12, migração 115) with the acquirer's fee; each installment the acquirer credits
-- in the statement clears it (rule 'card').
CREATE TABLE finance.card_acquirer (
    code         text PRIMARY KEY CHECK (code ~ '^[A-Z0-9_-]{1,20}$'),
    name         text NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
    bank_account text NOT NULL REFERENCES finance.bank_account(code) ON UPDATE CASCADE,
    layout       jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(layout) = 'object'),
    active       boolean NOT NULL DEFAULT true,
    updated_by   text NOT NULL,
    updated_at   timestamptz NOT NULL DEFAULT now()
);
-- Whole, not partial: the foreign key's check on finance.bank_account uses it (L-026).
CREATE INDEX card_acquirer_bank_idx ON finance.card_acquirer (bank_account);
COMMENT ON TABLE finance.card_acquirer IS
    'Spec 080: credenciadora de cartão — conta onde credita e leiaute do arquivo de vendas (só o que difere do padrão)';
GRANT SELECT, INSERT, UPDATE ON finance.card_acquirer TO ana_exec;
GRANT SELECT ON finance.card_acquirer TO ana_read;

-- The acquirer's credit (rule 'card') is a movement like the bank's credit of boletos (L-079: the same list in
-- finance.receipt_rules.MOVEMENT_RULES, kept equal by a test).
CREATE OR REPLACE FUNCTION finance.receipt_follow_line() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    IF NEW.status = 'matched' AND NEW.rule IS NOT NULL
       AND (NEW.rule IN ('gateway', 'transfer', 'collection', 'card') OR NEW.rule LIKE 'rule:%') THEN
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
