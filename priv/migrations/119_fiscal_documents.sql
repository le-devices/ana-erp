-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 059 fase 1, etapa 1 (T-059-01, RF-059-06, D6, D11, CA-059-06, CA-059-10): the electronic fiscal document of
-- the ANA — series, numbering by the database, the situation the authority answered and the timeline of each document.
--   * the number is reserved in the issuing transaction (fiscal.next_number): two nodes on the same series wait for the
--     series' row and never repeat a number; an issuing that rolls back gives the number back — no gap;
--   * a numbered document is never deleted: one given up becomes 'voided' (the NF-e's inutilização, fase 2);
--   * the situation changes only along the allowed paths (fiscal.document_guard), and every change writes the timeline
--     by itself; the timeline only grows — nothing of it is changed, and nothing is deleted within the legal keeping.
-- The communication with the authority (sent, waiting, no answer) is read from gov.transmission, never copied (D11).
CREATE SCHEMA fiscal;

CREATE TABLE fiscal.series (
    id              serial PRIMARY KEY,
    company_id      integer NOT NULL REFERENCES base.company(id),
    issuer_document text NOT NULL CHECK (issuer_document = base.tax_id_norm(issuer_document)
                                         AND (base.valid_cnpj(issuer_document) OR base.valid_cpf(issuer_document))),
    model           text NOT NULL CHECK (model IN ('nfse', 'nfe', 'nfce')),
    series          integer NOT NULL CHECK (series BETWEEN 0 AND 99999),
    environment     text NOT NULL DEFAULT 'test' CHECK (environment IN ('test', 'production')),
    municipality    text CHECK (municipality ~ '^[0-9]{7}$'),       -- IBGE code of the issuing municipality (NFS-e)
    next_number     bigint NOT NULL DEFAULT 1 CHECK (next_number BETWEEN 1 AND 999999999999999),
    retention_years integer NOT NULL DEFAULT 5 CHECK (retention_years BETWEEN 5 AND 30),
    active          boolean NOT NULL DEFAULT true,
    created_by      text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (issuer_document, model, series, environment),
    CHECK (model <> 'nfe' AND model <> 'nfce' OR series <= 999),
    CHECK (model <> 'nfse' OR municipality IS NOT NULL)
);
CREATE INDEX series_company_idx ON fiscal.series (company_id);
COMMENT ON TABLE fiscal.series IS 'Spec 059: série de documentos fiscais por emitente, modelo e ambiente; o próximo número é do banco';

CREATE TABLE fiscal.document (
    id              bigserial PRIMARY KEY,
    series_id       integer NOT NULL REFERENCES fiscal.series(id),
    number          bigint NOT NULL CHECK (number >= 1),
    party_id        integer REFERENCES base.party(id),
    origin_kind     text NOT NULL CHECK (origin_kind ~ '^[a-z_]{2,40}$'),       -- the docs.view kind of the origin (spec 035)
    origin_key      text NOT NULL CHECK (length(origin_key) BETWEEN 1 AND 60),
    amount          numeric(14,2) NOT NULL CHECK (amount >= 0),
    issued_on       date NOT NULL DEFAULT current_date,
    status          text NOT NULL DEFAULT 'draft'
                    CHECK (status IN ('draft', 'queued', 'authorized', 'rejected', 'denied', 'cancelled', 'voided')),
    code            text CHECK (length(code) <= 20),
    message         text CHECK (length(message) <= 500),
    access_key      text CHECK (access_key ~ '^[0-9A-Z]{44,50}$'),
    protocol        text CHECK (length(protocol) <= 60),
    transmission_id bigint REFERENCES gov.transmission(id),
    retain_until    date NOT NULL,
    created_by      text NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    updated_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (series_id, number)
);
-- One live document per origin and model: invoicing twice never issues twice.
CREATE UNIQUE INDEX document_origin_uk ON fiscal.document (origin_kind, origin_key, series_id)
    WHERE status NOT IN ('cancelled', 'voided');
CREATE UNIQUE INDEX document_access_key_uk ON fiscal.document (access_key) WHERE access_key IS NOT NULL;
CREATE INDEX document_party_idx ON fiscal.document (party_id);
CREATE INDEX document_transmission_idx ON fiscal.document (transmission_id) WHERE transmission_id IS NOT NULL;
CREATE INDEX document_pending_idx ON fiscal.document (status, issued_on) WHERE status IN ('draft', 'queued', 'rejected');
CREATE INDEX document_issued_brin ON fiscal.document USING brin (issued_on);
COMMENT ON TABLE fiscal.document IS 'Spec 059: documento fiscal eletrônico (NFS-e, NF-e, NFC-e): número da série, situação dada pelo órgão';

CREATE TABLE fiscal.document_event (
    id          bigserial PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES fiscal.document(id),
    at          timestamptz NOT NULL DEFAULT now(),
    kind        text NOT NULL CHECK (kind IN ('created', 'queued', 'authorized', 'rejected', 'denied', 'cancelled', 'voided',
                                              'consulted', 'corrected', 'note')),
    code        text CHECK (length(code) <= 20),
    description text NOT NULL CHECK (length(btrim(description)) BETWEEN 2 AND 500),
    by_user     text NOT NULL
);
CREATE INDEX document_event_doc_idx ON fiscal.document_event (document_id, id);
COMMENT ON TABLE fiscal.document_event IS 'Spec 059 (D11): linha do tempo do documento fiscal, em termos de negócio; só cresce';

-- The number, in the issuing transaction: the series' row is the lock (two nodes wait, never repeat).
CREATE FUNCTION fiscal.next_number(p_series integer) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v bigint;
BEGIN
    UPDATE fiscal.series SET next_number = next_number + 1 WHERE id = p_series AND active RETURNING next_number - 1 INTO v;
    IF v IS NULL THEN
        RAISE EXCEPTION 'FISCAL_SERIES: série % inexistente ou desativada', p_series USING ERRCODE = 'check_violation';
    END IF;
    RETURN v;
END $$;
REVOKE ALL ON FUNCTION fiscal.next_number(integer) FROM PUBLIC;

-- The allowed paths of the situation (FISCAL_TRANSITIONS in fiscal.documents mirrors them — L-079), the fields that
-- never change once numbered, the keeping date and the timeline written by itself.
CREATE FUNCTION fiscal.document_guard() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_user text := COALESCE(NULLIF(current_setting('ana.username', true), ''), session_user);
        v_years integer;
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'FISCAL_KEEP: documento fiscal numerado não é apagado; o abandonado é inutilizado'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF TG_OP = 'INSERT' THEN
        SELECT retention_years INTO v_years FROM fiscal.series WHERE id = NEW.series_id;
        NEW.retain_until := (NEW.issued_on + make_interval(years => v_years))::date;
        NEW.status := 'draft';
        RETURN NEW;
    END IF;
    IF (NEW.series_id, NEW.number, NEW.origin_kind, NEW.origin_key, NEW.issued_on, NEW.retain_until, NEW.created_by)
       IS DISTINCT FROM (OLD.series_id, OLD.number, OLD.origin_kind, OLD.origin_key, OLD.issued_on, OLD.retain_until, OLD.created_by) THEN
        RAISE EXCEPTION 'FISCAL_IMMUTABLE: série, número, origem e data do documento fiscal não mudam'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.status NOT IN ('draft', 'rejected') AND (NEW.party_id, NEW.amount) IS DISTINCT FROM (OLD.party_id, OLD.amount) THEN
        RAISE EXCEPTION 'FISCAL_IMMUTABLE: destinatário e valor só mudam antes do envio ou na correção de uma rejeição'
            USING ERRCODE = 'check_violation';
    END IF;
    IF OLD.access_key IS NOT NULL AND NEW.access_key IS DISTINCT FROM OLD.access_key THEN
        RAISE EXCEPTION 'FISCAL_IMMUTABLE: a chave de acesso não muda' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status IS DISTINCT FROM OLD.status THEN
        IF NOT (OLD.status, NEW.status) IN (('draft', 'queued'), ('draft', 'voided'), ('queued', 'authorized'),
                                            ('queued', 'rejected'), ('queued', 'denied'), ('rejected', 'queued'),
                                            ('rejected', 'voided'), ('authorized', 'cancelled')) THEN
            RAISE EXCEPTION 'FISCAL_STATUS: o documento fiscal não passa de % para %', OLD.status, NEW.status
                USING ERRCODE = 'check_violation';
        END IF;
        INSERT INTO fiscal.document_event (document_id, kind, code, description, by_user)
        VALUES (NEW.id, NEW.status, NEW.code,
                COALESCE(NULLIF(btrim(NEW.message), ''),
                         CASE NEW.status WHEN 'queued' THEN 'enviada ao órgão' WHEN 'authorized' THEN 'autorizada'
                              WHEN 'rejected' THEN 'rejeitada' WHEN 'denied' THEN 'denegada' WHEN 'cancelled' THEN 'cancelada'
                              ELSE 'numeração inutilizada' END)
                || CASE WHEN NEW.status = 'authorized' AND NEW.protocol IS NOT NULL THEN ': protocolo ' || NEW.protocol ELSE '' END,
                v_user);
    END IF;
    NEW.updated_at := now();
    RETURN NEW;
END $$;
CREATE TRIGGER document_guard BEFORE INSERT OR UPDATE OR DELETE ON fiscal.document
    FOR EACH ROW EXECUTE FUNCTION fiscal.document_guard();

CREATE FUNCTION fiscal.document_created() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    INSERT INTO fiscal.document_event (document_id, kind, description, by_user)
    VALUES (NEW.id, 'created', 'número ' || NEW.number || ' reservado para ' || NEW.origin_kind || ' ' || NEW.origin_key,
            NEW.created_by);
    RETURN NULL;
END $$;
CREATE TRIGGER document_created AFTER INSERT ON fiscal.document FOR EACH ROW EXECUTE FUNCTION fiscal.document_created();

-- The timeline only grows (CA-059-10): nothing is changed; nothing is deleted while the document is kept.
CREATE FUNCTION fiscal.event_guard() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_until date;
BEGIN
    IF TG_OP = 'UPDATE' THEN
        RAISE EXCEPTION 'FISCAL_KEEP: a linha do tempo do documento fiscal não é alterada' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT retain_until INTO v_until FROM fiscal.document WHERE id = OLD.document_id;
    IF v_until IS NOT NULL AND v_until >= current_date THEN
        RAISE EXCEPTION 'FISCAL_KEEP: histórico do documento fiscal guardado até %; não pode ser apagado antes',
            to_char(v_until, 'DD/MM/YYYY') USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN OLD;
END $$;
CREATE TRIGGER event_keep BEFORE UPDATE OR DELETE ON fiscal.document_event FOR EACH ROW EXECUTE FUNCTION fiscal.event_guard();

INSERT INTO ana_system.access_group (name, description, program_patterns)
VALUES ('fiscal', 'Documentos fiscais eletrônicos: séries, notas emitidas e recebidas', ARRAY['fiscal.*'])
ON CONFLICT (name) DO NOTHING;

GRANT USAGE ON SCHEMA fiscal TO ana_exec, ana_read;
GRANT SELECT ON fiscal.series, fiscal.document, fiscal.document_event TO ana_exec, ana_read;
GRANT INSERT, UPDATE (municipality, retention_years, active) ON fiscal.series TO ana_exec;
GRANT USAGE ON SEQUENCE fiscal.series_id_seq, fiscal.document_id_seq, fiscal.document_event_id_seq TO ana_exec;
GRANT INSERT ON fiscal.document TO ana_exec;
GRANT UPDATE (status, code, message, access_key, protocol, transmission_id, party_id, amount) ON fiscal.document TO ana_exec;
GRANT INSERT ON fiscal.document_event TO ana_exec;
GRANT EXECUTE ON FUNCTION fiscal.next_number(integer) TO ana_exec;

-- The usage simulation's tax officer (spec 067) looks at the series as the company's has the right to.
UPDATE ana_system.sim_persona SET groups = array_append(groups, 'fiscal') WHERE name = 'fiscal' AND NOT 'fiscal' = ANY(groups);
