-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 080 (T-080-01): identified receipts — one record per transaction, the payer and the transaction's identifiers,
-- the situation with its reason, and the rule "this document belongs to this customer". Reprocessing is driven by the
-- facts that unblock a stopped receipt (narrow triggers that write only when a stopped receipt is affected, then wake
-- the core by NOTIFY "ana_wake/receipts", sent only after COMMIT).

-- The key of a CPF/CNPJ (numeric or alphanumeric CNPJ): only letters and digits, upper case.
CREATE FUNCTION finance.doc_key(d text) RETURNS text
    LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
    AS $$ SELECT NULLIF(upper(regexp_replace(d, '[^0-9A-Za-z]', '', 'g')), '') $$;
CREATE INDEX party_doc_key_idx ON base.party (finance.doc_key(tax_id)) WHERE tax_id IS NOT NULL;

CREATE TABLE finance.receipt (
    id              bigserial PRIMARY KEY,
    direction       text NOT NULL DEFAULT 'in' CHECK (direction IN ('in', 'out')),
    method          text NOT NULL CHECK (method IN ('pix', 'boleto', 'card', 'transfer', 'deposit', 'other')),
    txn_key         text NOT NULL UNIQUE CHECK (length(txn_key) BETWEEN 3 AND 200),
    occurred_at     timestamptz NOT NULL,
    amount          numeric(14,2) NOT NULL CHECK (amount > 0),
    bank_account    text REFERENCES finance.bank_account(code) ON UPDATE CASCADE,
    payer_document  text CHECK (payer_document = finance.doc_key(payer_document)),
    payer_name      text CHECK (length(payer_name) <= 200),
    payer_bank      text CHECK (length(payer_bank) <= 100),
    end_to_end_id   text CHECK (length(end_to_end_id) <= 100),
    charge_ref      text CHECK (length(charge_ref) <= 100),
    our_number      text CHECK (length(our_number) <= 50),
    auth_code       text CHECK (length(auth_code) <= 50),
    sources         text[] NOT NULL CHECK (sources <@ ARRAY['gateway', 'statement', 'return_file', 'manual'] AND cardinality(sources) > 0),
    status          text NOT NULL DEFAULT 'stopped' CHECK (status IN ('identified', 'posted', 'stopped', 'returned')),
    reason          text CHECK (reason IN ('payer_unknown', 'customer_blocked', 'no_bill', 'ambiguous', 'amount_differs', 'already_paid')),
    layer           text CHECK (layer IN ('charge', 'payer', 'document', 'amount_date', 'manual')),
    explanation     text CHECK (length(explanation) <= 500),
    party_id        integer REFERENCES base.party(id),
    bill_ids        bigint[],
    line_id         bigint REFERENCES finance.bank_statement_line(id) ON DELETE SET NULL,
    charge_id       bigint REFERENCES finance.charge(id),
    entry_id        bigint REFERENCES finance.journal_entry(id),
    recheck         boolean NOT NULL DEFAULT false,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    CHECK ((status = 'stopped') = (reason IS NOT NULL))
);
COMMENT ON TABLE finance.receipt IS
    'Spec 080: um recebimento (ou pagamento) por transação; chegar de novo completa o mesmo registro (txn_key)';
CREATE INDEX receipt_list_idx ON finance.receipt (occurred_at DESC);
CREATE INDEX receipt_stopped_idx ON finance.receipt (reason, occurred_at DESC) WHERE status = 'stopped';
CREATE INDEX receipt_payer_stopped_idx ON finance.receipt (payer_document) WHERE status = 'stopped';
CREATE INDEX receipt_party_stopped_idx ON finance.receipt (party_id) WHERE status = 'stopped';
CREATE INDEX receipt_recheck_idx ON finance.receipt (id) WHERE recheck;
CREATE UNIQUE INDEX receipt_line_uk ON finance.receipt (line_id) WHERE line_id IS NOT NULL;
CREATE INDEX receipt_charge_idx ON finance.receipt (charge_id) WHERE charge_id IS NOT NULL;
CREATE INDEX receipt_entry_idx ON finance.receipt (entry_id) WHERE entry_id IS NOT NULL;

-- RF-080-04: "this document belongs to this customer" — the association becomes a rule.
CREATE TABLE finance.payer_link (
    payer_document  text PRIMARY KEY CHECK (payer_document = finance.doc_key(payer_document)),
    party_id        integer NOT NULL REFERENCES base.party(id),
    created_by      text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX payer_link_party_idx ON finance.payer_link (party_id);

-- ---------------------------------------------------------------- reprocessing by event (D4, RF-080-05)
-- Each trigger marks only the stopped receipts the fact can unblock, and wakes the core only when it marked some:
-- with no stopped receipt, a change costs one index probe and writes nothing (P15).
CREATE FUNCTION finance.receipts_wake(n bigint) RETURNS void LANGUAGE plpgsql AS $$
BEGIN
    IF n > 0 THEN
        PERFORM pg_notify('ana_wake', 'receipts');
    END IF;
END $$;

CREATE FUNCTION finance.receipt_recheck_link() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_links l
     WHERE r.status = 'stopped' AND r.payer_document = l.payer_document AND NOT r.recheck;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;
CREATE TRIGGER payer_link_recheck_ins AFTER INSERT ON finance.payer_link
    REFERENCING NEW TABLE AS new_links FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_link();
CREATE TRIGGER payer_link_recheck_upd AFTER UPDATE ON finance.payer_link
    REFERENCING NEW TABLE AS new_links FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_link();

-- A customer registered (or its CPF/CNPJ corrected) with the payer's document. Statement-level: an import of 10,000
-- customers runs one UPDATE, not 10,000.
CREATE FUNCTION finance.receipt_recheck_party_ins() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_parties p
     WHERE p.tax_id IS NOT NULL AND r.status = 'stopped' AND r.payer_document = finance.doc_key(p.tax_id) AND NOT r.recheck;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;
CREATE TRIGGER party_receipt_recheck_ins AFTER INSERT ON base.party
    REFERENCING NEW TABLE AS new_parties FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_party_ins();

CREATE FUNCTION finance.receipt_recheck_party_upd() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_parties p JOIN old_parties o ON o.id = p.id
     WHERE p.tax_id IS NOT NULL AND p.tax_id IS DISTINCT FROM o.tax_id
       AND r.status = 'stopped' AND r.payer_document = finance.doc_key(p.tax_id) AND NOT r.recheck;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;
CREATE TRIGGER party_receipt_recheck_upd AFTER UPDATE ON base.party
    REFERENCING NEW TABLE AS new_parties OLD TABLE AS old_parties
    FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_party_upd();

-- A credit block released (spec 031): the customer's receipts stopped for it.
CREATE FUNCTION finance.receipt_recheck_release() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_blocks b JOIN old_blocks o ON o.id = b.id
     WHERE b.released_at IS NOT NULL AND o.released_at IS NULL
       AND r.status = 'stopped' AND r.reason = 'customer_blocked' AND r.party_id = b.party_id AND NOT r.recheck;
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;
CREATE TRIGGER credit_block_receipt_recheck AFTER UPDATE ON finance.credit_block
    REFERENCING NEW TABLE AS new_blocks OLD TABLE AS old_blocks
    FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_release();

-- A bill to receive issued: the customer's receipts stopped without a bill (or with another amount), and the
-- receipts of unknown payers with that amount.
CREATE FUNCTION finance.receipt_recheck_bill() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM new_bills b
     WHERE b.kind = 'receivable' AND b.status = 'open' AND r.status = 'stopped' AND NOT r.recheck
       AND ((r.reason IN ('no_bill', 'amount_differs', 'ambiguous') AND r.party_id = b.party_id)
            OR (r.reason = 'payer_unknown' AND r.amount = b.amount));
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
    RETURN NULL;
END $$;
CREATE TRIGGER bill_receipt_recheck AFTER INSERT ON finance.bill
    REFERENCING NEW TABLE AS new_bills FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_recheck_bill();

-- The receipt follows its statement line, whatever settles it (automatic reconciliation, the workbench, a document
-- reconciliation, undoing a match): one place, not each program (lessons register, P22). A line consumed as a
-- movement (gateway payout, own transfer, posting rule) was never a customer's receipt: its record goes away.
CREATE FUNCTION finance.receipt_follow_line() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    IF NEW.status = 'matched' AND NEW.rule IS NOT NULL
       AND (NEW.rule IN ('gateway', 'transfer') OR NEW.rule LIKE 'rule:%') THEN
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
CREATE TRIGGER statement_line_receipt AFTER UPDATE OF status ON finance.bank_statement_line
    FOR EACH ROW WHEN (NEW.status IS DISTINCT FROM OLD.status) EXECUTE FUNCTION finance.receipt_follow_line();

-- Open lines deleted (an import undone): the receipts that existed only because of them go too, by their own key
-- (one statement, through the unique index); a receipt the gateway also brought stays, without the line.
CREATE FUNCTION finance.receipt_forget_lines() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    DELETE FROM finance.receipt r USING old_lines l
     WHERE r.txn_key = 'line:' || l.bank_account || ':' || l.dedup_key AND r.line_id IS NULL AND r.status <> 'posted';
    RETURN NULL;
END $$;
CREATE TRIGGER statement_line_receipt_forget AFTER DELETE ON finance.bank_statement_line
    REFERENCING OLD TABLE AS old_lines FOR EACH STATEMENT EXECUTE FUNCTION finance.receipt_forget_lines();

-- The triggers run as the owner (they write receipts the user's role may not); nobody calls them directly.
REVOKE ALL ON FUNCTION finance.receipts_wake(bigint), finance.receipt_recheck_link(), finance.receipt_recheck_party_ins(),
    finance.receipt_recheck_party_upd(), finance.receipt_recheck_release(), finance.receipt_recheck_bill(),
    finance.receipt_follow_line(), finance.receipt_forget_lines() FROM PUBLIC;

GRANT SELECT, INSERT, UPDATE ON finance.receipt, finance.payer_link TO ana_exec;
GRANT USAGE, SELECT ON SEQUENCE finance.receipt_id_seq TO ana_exec;
GRANT SELECT ON finance.receipt, finance.payer_link TO ana_read;
GRANT EXECUTE ON FUNCTION finance.doc_key(text) TO PUBLIC;
