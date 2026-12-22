-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 059 fase 1, etapa 5a (T-059-09, parte NFS-e; RF-059-07, D7): the authorized note is delivered by itself.
--   * the DANFSE (PDF) and the authorized XML go to the customer's folder (portal, navigation) and by e-mail to the
--     taker; the note keeps which files they are and when it was delivered;
--   * the authorization wakes the delivery (topic "fiscal", ana_fiscal_delivery) after the COMMIT that records it — no
--     polling; a partial index answers "anything left to deliver?" for the safety timer;
--   * a delivery that fails is tried again by the safety timer, up to DELIVERY_ATTEMPTS (3, fiscal.deliver); the last
--     failure becomes a task for group fiscal whose action delivers it again (no note stays undelivered unseen).
ALTER TABLE fiscal.document
    ADD COLUMN danfse_file  bigint REFERENCES files.file(id),
    ADD COLUMN xml_file     bigint REFERENCES files.file(id),
    ADD COLUMN delivered_at timestamptz,
    ADD COLUMN delivery_attempts smallint NOT NULL DEFAULT 0 CHECK (delivery_attempts >= 0),
    ADD COLUMN delivery_error text;
CREATE INDEX document_danfse_idx ON fiscal.document (danfse_file) WHERE danfse_file IS NOT NULL;
CREATE INDEX document_xml_idx ON fiscal.document (xml_file) WHERE xml_file IS NOT NULL;
CREATE INDEX document_to_deliver_idx ON fiscal.document (id)
    WHERE status = 'authorized' AND delivered_at IS NULL AND delivery_attempts < 3;
COMMENT ON COLUMN fiscal.document.delivered_at IS
    'Spec 059 (D7): quando o DANFSE e o XML foram guardados na pasta do cliente e enviados ao tomador';

CREATE FUNCTION fiscal.wake_delivery() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    PERFORM pg_notify('ana_wake', 'fiscal');
    RETURN NULL;
END $$;
CREATE TRIGGER document_wake_delivery AFTER UPDATE OF status ON fiscal.document
    FOR EACH ROW WHEN (NEW.status = 'authorized' AND OLD.status IS DISTINCT FROM 'authorized')
    EXECUTE FUNCTION fiscal.wake_delivery();

-- The task of a delivery that failed (fiscal.deliver, the last attempt) closes by itself when the note is delivered.
CREATE FUNCTION fiscal.close_delivery_task() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    UPDATE bpm.task SET status = 'done', how = 'auto', done_by = COALESCE(NULLIF(current_setting('ana.username', true), ''), session_user),
                        outcome = 'delivered', finished_at = now()
     WHERE id = NEW.task_id AND status IN ('ready', 'waiting');
    RETURN NULL;
END $$;
CREATE TRIGGER document_close_delivery_task AFTER UPDATE OF delivered_at ON fiscal.document
    FOR EACH ROW WHEN (OLD.delivered_at IS NULL AND NEW.delivered_at IS NOT NULL AND NEW.task_id IS NOT NULL)
    EXECUTE FUNCTION fiscal.close_delivery_task();

GRANT UPDATE (danfse_file, xml_file, delivered_at, delivery_attempts, delivery_error) ON fiscal.document TO ana_exec;