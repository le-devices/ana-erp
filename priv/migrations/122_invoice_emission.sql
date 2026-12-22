-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 059 fase 1, etapa 4a (T-059-03, RF-059-03, D3, RNF-059-02): invoicing issues the note in the same step.
--   * fiscal.policy: per kind of invoice, the series it numbers in and the channel obligation it goes by; without an
--     active policy invoicing stays as it was;
--   * the bills of an invoice whose note is on its way are held (finance.bill.fiscal_hold): they are not settled, no
--     charge is issued for them, and only an authorized note releases them;
--   * the authority's answer reaches the note and the bills through the database, in the transaction that records it
--     (gov.transmission → fiscal.document → finance.bill), never by a later reconciliation (D3, P17).
CREATE TABLE fiscal.policy (
    origin_kind text PRIMARY KEY CHECK (origin_kind ~ '^[a-z_]{2,40}$'),
    series_id   integer NOT NULL REFERENCES fiscal.series(id),
    obligation  text NOT NULL CHECK (length(obligation) BETWEEN 1 AND 40),
    service     text REFERENCES gov.service(code) ON UPDATE CASCADE,
    active      boolean NOT NULL DEFAULT true,
    updated_by  text NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX policy_series_idx ON fiscal.policy (series_id);
CREATE INDEX policy_service_idx ON fiscal.policy (service) WHERE service IS NOT NULL;
COMMENT ON TABLE fiscal.policy IS 'Spec 059 (D3): faturar emite — a série e a obrigação do canal de cada tipo de fatura';

ALTER TABLE finance.bill
    ADD COLUMN fiscal_document_id bigint REFERENCES fiscal.document(id),
    ADD COLUMN fiscal_hold boolean NOT NULL DEFAULT false,
    ADD CONSTRAINT bill_fiscal_hold_check CHECK (NOT fiscal_hold OR fiscal_document_id IS NOT NULL);
-- The task of a rejected note (who invoiced fixes the registry and sends again): closed by the database when the note
-- leaves "rejected" (sent again, or voided with its invoice).
ALTER TABLE fiscal.document ADD COLUMN task_id bigint REFERENCES bpm.task(id);
CREATE INDEX document_task_idx ON fiscal.document (task_id) WHERE task_id IS NOT NULL;

CREATE INDEX bill_fiscal_document_idx ON finance.bill (fiscal_document_id) WHERE fiscal_document_id IS NOT NULL;
COMMENT ON COLUMN finance.bill.fiscal_hold IS
    'Spec 059 (D3): título retido até a nota fiscal ser autorizada — não é baixado nem cobrado';

-- RNF-059-02, in the database for every path: a held bill is not settled; it is released only by its authorized note
-- (or when it is cancelled); an invoice whose note is on its way or authorized is not cancelled by the bill.
CREATE FUNCTION finance.bill_fiscal_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_status text;
BEGIN
    IF OLD.fiscal_hold AND NEW.status = 'settled' AND OLD.status <> 'settled' THEN
        RAISE EXCEPTION 'FISCAL_HOLD: o título % aguarda a autorização da nota fiscal: não é baixado antes', OLD.document
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.fiscal_hold AND NOT NEW.fiscal_hold AND NEW.status <> 'cancelled' THEN
        SELECT status INTO v_status FROM fiscal.document WHERE id = OLD.fiscal_document_id;
        IF v_status IS DISTINCT FROM 'authorized' THEN
            RAISE EXCEPTION 'FISCAL_HOLD: o título % só é liberado pela nota fiscal autorizada', OLD.document
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    IF NEW.fiscal_document_id IS DISTINCT FROM OLD.fiscal_document_id AND OLD.fiscal_document_id IS NOT NULL THEN
        RAISE EXCEPTION 'FISCAL_HOLD: o título % já pertence a uma nota fiscal', OLD.document USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'cancelled' AND OLD.status <> 'cancelled' AND OLD.fiscal_document_id IS NOT NULL THEN
        SELECT status INTO v_status FROM fiscal.document WHERE id = OLD.fiscal_document_id;
        IF v_status IN ('queued', 'authorized') THEN
            RAISE EXCEPTION 'FISCAL_DOCUMENT_LIVE: a nota fiscal do título % está %: cancele a nota antes da fatura', OLD.document,
                CASE v_status WHEN 'queued' THEN 'no órgão' ELSE 'autorizada' END USING ERRCODE = 'check_violation';
        END IF;
        -- A rejected note whose invoice is given up: its number is voided with the invoice (never left open).
        UPDATE fiscal.document SET status = 'voided', code = NULL, message = 'fatura cancelada: número inutilizado'
         WHERE id = OLD.fiscal_document_id AND status IN ('draft', 'rejected');
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER bill_fiscal_guard BEFORE UPDATE OF status, fiscal_hold, fiscal_document_id ON finance.bill
    FOR EACH ROW WHEN (OLD.fiscal_document_id IS NOT NULL OR NEW.fiscal_document_id IS NOT NULL)
    EXECUTE FUNCTION finance.bill_fiscal_guard();

-- No charge (boleto, PIX, card link) for a held bill: the customer is charged after the note.
CREATE FUNCTION finance.charge_fiscal_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM finance.bill WHERE id = NEW.bill_id AND fiscal_hold) THEN
        RAISE EXCEPTION 'FISCAL_HOLD: o título % aguarda a autorização da nota fiscal: a cobrança sai depois', NEW.bill_id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER charge_fiscal_guard BEFORE INSERT ON finance.charge FOR EACH ROW EXECUTE FUNCTION finance.charge_fiscal_guard();

-- The authority's answer, as the channel records it, moves the note (D3, D11: the communication is read from
-- gov.transmission; the note keeps only the authority's situation). NFS-e: the access key is the protocol (50
-- positions); NF-e: the document's key (44).
--   A rejected note becomes a task, here and not in a program run afterwards: it never depends on the groups of who
-- invoiced, and never misses a rejection. The task goes to who invoiced and to the group "fiscal", with the
-- authority's reason and the action that sends the same note again once the registry is fixed.
CREATE FUNCTION fiscal.follow_transmission() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_doc record; v_task bigint; v_origin text;
BEGIN
    UPDATE fiscal.document d
       SET status = CASE WHEN NEW.status = 'authorized' THEN 'authorized' ELSE 'rejected' END,
           code = left(NEW.code, 20),
           message = left(COALESCE(NULLIF(btrim(NEW.message), ''),
                                   CASE WHEN NEW.status = 'authorized' THEN 'autorizada' WHEN NEW.status = 'failed'
                                        THEN 'o envio falhou' ELSE 'rejeitada' END), 500),
           protocol = CASE WHEN NEW.status = 'authorized' THEN left(NEW.protocol, 60) ELSE d.protocol END,
           access_key = CASE WHEN NEW.status <> 'authorized' THEN d.access_key
                             WHEN NEW.protocol ~ '^[0-9A-Z]{50}$' THEN NEW.protocol
                             WHEN NEW.doc_key ~ '^[0-9]{44}$' THEN NEW.doc_key
                             ELSE d.access_key END
     WHERE d.transmission_id = NEW.id AND d.status = 'queued'
    RETURNING d.id, d.number, d.status, d.message, d.origin_kind, d.origin_key, d.created_by INTO v_doc;
    IF FOUND AND v_doc.status = 'rejected' THEN
        v_origin := CASE v_doc.origin_kind WHEN 'project_invoice' THEN 'fatura de projeto' WHEN 'field_invoice' THEN 'fatura de OS'
                                       WHEN 'sales_invoice' THEN 'fatura de venda' ELSE v_doc.origin_kind END;
        v_task := automation.create_task(
            'Nota fiscal ' || v_doc.number || ' rejeitada — ' || v_origin || ' ' || v_doc.origin_key, 'human', 'fiscal_document',
            v_doc.id::text, v_doc.created_by, NULL, 'fiscal',
            'O órgão recusou a nota: ' || v_doc.message || '. Os títulos da fatura seguem retidos. Corrija o cadastro '
            || '(a conferência mostra cada pendência e onde corrigir) e reenvie: a mesma nota, com o mesmo número, vai de '
            || 'novo. Para desistir, cancele a fatura: o número é inutilizado.',
            'fiscal.resend', jsonb_build_object('document', v_doc.id),
            jsonb_build_object('document', v_doc.id, 'number', v_doc.number, 'origin', v_doc.origin_kind, 'key', v_doc.origin_key,
                               'code', NEW.code, 'message', v_doc.message),
            jsonb_build_array(
                jsonb_build_object('label', 'Conferir a nota', 'program', 'fiscal.dps_check',
                                   'params', jsonb_build_object('origin', v_doc.origin_kind, 'key', v_doc.origin_key)),
                jsonb_build_object('label', 'Reenviar', 'program', 'fiscal.resend',
                                   'params', jsonb_build_object('document', v_doc.id))),
            NULL, 1, COALESCE(NULLIF(current_setting('ana.username', true), ''), session_user));
        UPDATE fiscal.document SET task_id = v_task WHERE id = v_doc.id;
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER transmission_fiscal_document AFTER UPDATE OF status ON gov.transmission
    FOR EACH ROW WHEN (NEW.status IS DISTINCT FROM OLD.status AND NEW.status IN ('authorized', 'rejected', 'failed'))
    EXECUTE FUNCTION fiscal.follow_transmission();

-- Which stopped receipts (or payments) a bill to settle may explain: one rule, in one place (L-091). It was written in
-- the trigger of a new bill (migrations 105, 117); the release of a held bill needs the same, and a copy would miss the
-- next change (it did: the direction came in 117). Both call this, with the bills they already have in hand (no read).
CREATE FUNCTION finance.receipt_recheck_for(p_kind text[], p_party integer[], p_amount numeric[]) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE n bigint;
BEGIN
    UPDATE finance.receipt r SET recheck = true
      FROM unnest(p_kind, p_party, p_amount) AS b(kind, party_id, amount)
     WHERE r.status = 'stopped' AND NOT r.recheck
       AND r.direction = CASE b.kind WHEN 'receivable' THEN 'in' ELSE 'out' END
       AND ((r.reason IN ('no_bill', 'amount_differs', 'ambiguous') AND r.party_id = b.party_id)
            OR (r.reason = 'payer_unknown' AND r.amount = b.amount));
    GET DIAGNOSTICS n = ROW_COUNT;
    PERFORM finance.receipts_wake(n);
END $$;

CREATE OR REPLACE FUNCTION finance.receipt_recheck_bill() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_kind text[]; v_party integer[]; v_amount numeric[];
BEGIN
    SELECT array_agg(kind), array_agg(party_id), array_agg(amount) INTO v_kind, v_party, v_amount
      FROM new_bills WHERE status = 'open';
    IF v_kind IS NOT NULL THEN
        PERFORM finance.receipt_recheck_for(v_kind, v_party, v_amount);
    END IF;
    RETURN NULL;
END $$;

-- The authorized note releases its bills, in the same transaction. A held bill was invisible to the identification
-- of receipts (spec 080): a payment that arrived meanwhile is looked at again, as when a bill is issued.
CREATE FUNCTION fiscal.release_bills() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_kind text[]; v_party integer[]; v_amount numeric[];
BEGIN
    WITH released AS (
        UPDATE finance.bill SET fiscal_hold = false WHERE fiscal_document_id = NEW.id AND fiscal_hold
        RETURNING kind, status, party_id, amount)
    SELECT array_agg(kind), array_agg(party_id), array_agg(amount) INTO v_kind, v_party, v_amount
      FROM released WHERE status = 'open';
    IF v_kind IS NOT NULL THEN
        PERFORM finance.receipt_recheck_for(v_kind, v_party, v_amount);
    END IF;
    RETURN NULL;
END $$;
CREATE TRIGGER document_release_bills AFTER UPDATE OF status ON fiscal.document
    FOR EACH ROW WHEN (NEW.status = 'authorized' AND OLD.status IS DISTINCT FROM 'authorized')
    EXECUTE FUNCTION fiscal.release_bills();

-- The note leaves "rejected": its correction task is done.
CREATE FUNCTION fiscal.close_task() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE bpm.task SET status = 'done', how = 'auto', done_by = COALESCE(NULLIF(current_setting('ana.username', true), ''), session_user),
                        outcome = NEW.status, finished_at = now()
     WHERE id = OLD.task_id AND status IN ('ready', 'waiting');
    RETURN NULL;
END $$;
CREATE TRIGGER document_close_task AFTER UPDATE OF status ON fiscal.document
    FOR EACH ROW WHEN (OLD.status = 'rejected' AND NEW.status <> 'rejected' AND OLD.task_id IS NOT NULL)
    EXECUTE FUNCTION fiscal.close_task();

GRANT UPDATE (task_id) ON fiscal.document TO ana_exec;
GRANT SELECT ON fiscal.policy TO ana_exec, ana_read;
GRANT INSERT, UPDATE (series_id, obligation, service, active, updated_by, updated_at) ON fiscal.policy TO ana_exec;
