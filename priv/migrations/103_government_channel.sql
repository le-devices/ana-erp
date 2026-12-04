-- 103 — Canal com o governo (spec 072, fase 1: T-072-01, 02, 03, 06, 07, 10, 12).
--
-- A service of the core: programs build the document and call ana.gov.submit (a row here, in their own transaction);
-- the core signs with the company's A1 certificate, sends over HTTPS with the client certificate, consults before
-- retrying anything sent without an answer, archives the signed document and the answer, and calls back the
-- obligation's program. The certificate file and its password are encrypted by the vault (AES-256-GCM with the master
-- key) and no role of the programs can read those columns (RNF-072-01).
CREATE SCHEMA gov;

-- The government services (phase 2 brings the real ones in packages; phase 1 tests against the simulator).
CREATE TABLE gov.service (
    code           text PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_.-]{1,62}$'),
    description    text NOT NULL DEFAULT '',
    obligation     text NOT NULL CHECK (obligation ~ '^[a-z][a-z0-9_]{1,40}$'),     -- nfe, nfse, esocial, reinf…
    authority      text NOT NULL DEFAULT '',                                         -- the government body (SEFAZ-SP…)
    state          char(2),
    environment    text NOT NULL CHECK (environment IN ('production', 'homologation')),
    profile        text NOT NULL DEFAULT 'nfe_soap' CHECK (profile IN ('nfe_soap')),
    sign_alg       text NOT NULL DEFAULT 'sha1' CHECK (sign_alg IN ('sha1', 'sha256')),
    sign_placement text NOT NULL DEFAULT 'sibling' CHECK (sign_placement IN ('sibling', 'child')),
    status_url     text NOT NULL CHECK (status_url ~ '^https://[^/?#@\s]+(/[^?#\s]*)?$'),
    submit_url     text NOT NULL CHECK (submit_url ~ '^https://[^/?#@\s]+(/[^?#\s]*)?$'),
    consult_url    text NOT NULL CHECK (consult_url ~ '^https://[^/?#@\s]+(/[^?#\s]*)?$'),
    -- PEM roots that validate the server. A root of its own is only accepted for a test environment (homologation);
    -- production uses the ICP-Brasil chain of the packages (phase 2).
    trust_roots    text CHECK (trust_roots IS NULL OR environment = 'homologation'),
    rate_per_min   integer NOT NULL DEFAULT 120 CHECK (rate_per_min BETWEEN 1 AND 6000),
    timeout_ms     integer NOT NULL DEFAULT 30000 CHECK (timeout_ms BETWEEN 1000 AND 120000),
    retention_years integer NOT NULL DEFAULT 5 CHECK (retention_years BETWEEN 1 AND 30),
    options        jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(options) = 'object'),
    active         boolean NOT NULL DEFAULT true,
    updated_at     timestamptz NOT NULL DEFAULT now(),
    updated_by     text NOT NULL
);
-- The service that answers for an obligation: one active per obligation and state (state NULL: national services).
CREATE UNIQUE INDEX service_obligation_uk ON gov.service (obligation, COALESCE(state, '--')) WHERE active;

-- T-072-01: the A1 certificates. Open metadata; the file and the password only encrypted (AAD "gov-cert:<id>:file" and
-- "gov-cert:<id>:password"), read only by the core.
CREATE TABLE gov.certificate (
    id            serial PRIMARY KEY,
    holder        text NOT NULL,
    document      text NOT NULL CHECK (document ~ '^([0-9]{11}|[0-9]{14})$'),
    document_kind text NOT NULL CHECK (document_kind IN ('cnpj', 'cpf')),
    issuer        text NOT NULL,
    serial        text NOT NULL,
    not_before    timestamptz NOT NULL,
    not_after     timestamptz NOT NULL,
    sha256        text NOT NULL UNIQUE CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    chain_size    integer NOT NULL DEFAULT 0,
    obligations   text[] NOT NULL DEFAULT '{}',            -- empty: every obligation
    status        text NOT NULL DEFAULT 'testing' CHECK (status IN ('testing', 'active', 'replaced', 'revoked')),
    status_reason text,
    warned_days   integer[] NOT NULL DEFAULT '{}',          -- T-072-02: the warning steps already given
    file_cipher   bytea NOT NULL,
    file_nonce    bytea NOT NULL CHECK (length(file_nonce) = 12),
    file_tag      bytea NOT NULL CHECK (length(file_tag) = 16),
    pass_cipher   bytea NOT NULL,
    pass_nonce    bytea NOT NULL CHECK (length(pass_nonce) = 12),
    pass_tag      bytea NOT NULL CHECK (length(pass_tag) = 16),
    loaded_by     text NOT NULL,
    loaded_at     timestamptz NOT NULL DEFAULT now(),
    tested_at     timestamptz,
    activated_at  timestamptz,
    replaced_at   timestamptz,
    CHECK (not_after > not_before)
);
-- One active certificate per holder document.
CREATE UNIQUE INDEX certificate_active_uk ON gov.certificate (document) WHERE status = 'active';

-- Events of a certificate (load, test, activation, replacement, refused read). The use in each document is recorded
-- in the transmission itself (certificate_id, signed_at): one write per document, not two (RNF-072-03, spec 063).
CREATE TABLE gov.certificate_use (
    id             bigserial PRIMARY KEY,
    certificate_id integer REFERENCES gov.certificate(id),
    kind           text NOT NULL CHECK (kind IN ('load', 'load_refused', 'test', 'activate', 'replace', 'revoke',
                                                 'read_refused', 'warn')),
    username       text NOT NULL,
    detail         jsonb NOT NULL DEFAULT '{}',
    at             timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX certificate_use_cert_idx ON gov.certificate_use (certificate_id, at);

-- T-072-06: one row per document. status: queued → signed → sent → authorized | rejected | processing (with a receipt)
-- | unknown (sent with no answer: consulted before anything is sent again, CA-072-01) | unavailable (waiting for the
-- service) | failed (cannot go: no certificate, invalid document — a person decides).
CREATE TABLE gov.transmission (
    id             bigserial PRIMARY KEY,
    obligation     text NOT NULL,
    service        text NOT NULL REFERENCES gov.service(code) ON UPDATE CASCADE,
    doc_key        text NOT NULL CHECK (length(doc_key) BETWEEN 1 AND 100),
    ref_id         text CHECK (ref_id IS NULL OR ref_id ~ '^[A-Za-z_][A-Za-z0-9_.-]{0,99}$'),
    ordering_key   text,
    status         text NOT NULL DEFAULT 'queued'
                   CHECK (status IN ('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable',
                                     'authorized', 'rejected', 'failed')),
    document       text,                     -- the unsigned XML until it is signed and archived (then cleared)
    attempts       integer NOT NULL DEFAULT 0,
    next_at        timestamptz NOT NULL DEFAULT now(),
    lease_until    timestamptz,
    node           text,
    certificate_id integer REFERENCES gov.certificate(id),
    signed_at      timestamptz,
    sent_at        timestamptz,
    receipt        text,
    protocol       text,
    code           text,
    message        text,
    signed_file    bigint REFERENCES files.file(id),
    response_file  bigint REFERENCES files.file(id),
    sha256         text,
    on_result      text REFERENCES ana_system.program(name) ON UPDATE CASCADE ON DELETE SET NULL,
    created_by     text NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    done_at        timestamptz
);
-- A document goes once: the same key again is refused while the previous one is alive (a rejected one may be fixed
-- and sent again).
CREATE UNIQUE INDEX transmission_doc_uk ON gov.transmission (obligation, doc_key) WHERE status NOT IN ('rejected', 'failed');
CREATE INDEX transmission_due_idx ON gov.transmission (service, next_at)
    WHERE status IN ('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable');
CREATE INDEX transmission_order_idx ON gov.transmission (service, ordering_key, id)
    WHERE ordering_key IS NOT NULL AND status IN ('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable');
CREATE INDEX transmission_status_idx ON gov.transmission (status, created_at);
CREATE INDEX transmission_created_brin ON gov.transmission USING brin (created_at);

-- T-072-07: the state of each service, written only when it changes (the nodes keep it in memory).
CREATE TABLE gov.service_state (
    service    text PRIMARY KEY REFERENCES gov.service(code) ON UPDATE CASCADE ON DELETE CASCADE,
    state      text NOT NULL CHECK (state IN ('up', 'slow', 'down')),
    since      timestamptz NOT NULL DEFAULT now(),
    detail     text
);

-- T-072-10: the legal archive — the signed document and the answer, in the file repository, kept until retain_until.
CREATE TABLE gov.archive (
    id              bigserial PRIMARY KEY,
    transmission_id bigint NOT NULL REFERENCES gov.transmission(id),
    kind            text NOT NULL CHECK (kind IN ('signed', 'response')),
    file_id         bigint NOT NULL REFERENCES files.file(id),
    sha256          text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    size            integer NOT NULL,
    retain_until    date NOT NULL,
    created_at      timestamptz NOT NULL DEFAULT now(),
    UNIQUE (transmission_id, kind)
);
CREATE INDEX archive_file_idx ON gov.archive (file_id);

-- Nothing of the archive is deleted before its time, by anyone (also the administrator, also by SQL).
CREATE FUNCTION gov.archive_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_until date;
BEGIN
    IF TG_TABLE_NAME = 'archive' THEN
        v_until := OLD.retain_until;
    ELSIF TG_OP = 'DELETE' OR NEW.status = 'deleted' THEN
        SELECT max(retain_until) INTO v_until FROM gov.archive WHERE file_id = OLD.id;
    END IF;
    IF v_until IS NOT NULL AND v_until >= current_date THEN
        RAISE EXCEPTION 'GOV_ARCHIVE: documento fiscal guardado até %; não pode ser apagado antes', to_char(v_until, 'DD/MM/YYYY')
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE TRIGGER archive_keep BEFORE DELETE OR UPDATE ON gov.archive FOR EACH ROW EXECUTE FUNCTION gov.archive_guard();
CREATE TRIGGER gov_archive_keep BEFORE DELETE OR UPDATE OF status ON files.file
    FOR EACH ROW EXECUTE FUNCTION gov.archive_guard();

-- A committed transmission wakes the coordinator of every node (spec 062, D2).
CREATE FUNCTION gov.wake() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('ana_wake', 'gov');
    RETURN NULL;
END $$;
CREATE TRIGGER transmission_wake AFTER INSERT ON gov.transmission FOR EACH STATEMENT EXECUTE FUNCTION gov.wake();

-- ana.gov.submit: the document enters the queue in the program's own transaction (nothing goes if it rolls back).
CREATE FUNCTION gov.submit(p_obligation text, p_doc_key text, p_xml text, p_ref text, p_ordering_key text,
                           p_on_result text, p_service text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_service text; v_id bigint; v_user text := current_setting('ana.username', true);
BEGIN
    IF v_user IS NULL OR v_user = '' THEN
        RAISE EXCEPTION 'FORBIDDEN: só um programa do ANA envia ao governo' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF p_xml IS NULL OR length(p_xml) = 0 OR octet_length(p_xml) > 5 * 1024 * 1024 THEN
        RAISE EXCEPTION 'GOV_DOCUMENT: documento vazio ou acima de 5 MB' USING ERRCODE = 'check_violation';
    END IF;
    IF p_service IS NOT NULL THEN
        SELECT code INTO v_service FROM gov.service WHERE code = p_service AND obligation = p_obligation AND active;
    ELSE
        SELECT min(code) INTO v_service FROM gov.service WHERE obligation = p_obligation AND active
         HAVING count(*) = 1;
    END IF;
    IF v_service IS NULL THEN
        RAISE EXCEPTION 'GOV_SERVICE: nenhum serviço ativo (ou mais de um) para a obrigação %; informe o serviço', p_obligation
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM gov.transmission WHERE obligation = p_obligation AND doc_key = p_doc_key
                AND status NOT IN ('rejected', 'failed')) THEN
        RAISE EXCEPTION 'GOV_DUPLICATE: o documento % já foi enviado (ou está na fila)', p_doc_key USING ERRCODE = 'check_violation';
    END IF;
    -- Two programs sending the same document at once: the unique index decides, with the same message
    -- (check_violation, so the runtime turns it into the code GOV_DUPLICATE and not an internal error).
    BEGIN
        INSERT INTO gov.transmission (obligation, service, doc_key, ref_id, ordering_key, document, on_result, created_by)
        VALUES (p_obligation, v_service, p_doc_key, p_ref, p_ordering_key, p_xml, p_on_result, v_user)
        RETURNING id INTO v_id;
    EXCEPTION WHEN unique_violation THEN
        RAISE EXCEPTION 'GOV_DUPLICATE: o documento % já foi enviado (ou está na fila)', p_doc_key USING ERRCODE = 'check_violation';
    END;
    RETURN v_id;
END $$;
REVOKE ALL ON FUNCTION gov.submit(text, text, text, text, text, text, text) FROM PUBLIC;

INSERT INTO ana_system.access_group (name, description, program_patterns)
VALUES ('gov', 'Governo: certificado digital, transmissões, guarda legal e o estado dos serviços', ARRAY['gov.*'])
ON CONFLICT (name) DO NOTHING;

GRANT USAGE ON SCHEMA gov TO ana_exec, ana_read;
GRANT SELECT ON gov.service, gov.transmission, gov.service_state, gov.archive, gov.certificate_use TO ana_exec, ana_read;
-- The certificate: only the open metadata; the encrypted columns have no grant (CA-072-05).
GRANT SELECT (id, holder, document, document_kind, issuer, serial, not_before, not_after, sha256, chain_size, obligations,
              status, status_reason, warned_days, loaded_by, loaded_at, tested_at, activated_at, replaced_at)
    ON gov.certificate TO ana_exec, ana_read;
GRANT UPDATE (warned_days) ON gov.certificate TO ana_exec;
GRANT INSERT ON gov.certificate_use TO ana_exec;
GRANT USAGE ON SEQUENCE gov.certificate_use_id_seq TO ana_exec;
GRANT EXECUTE ON FUNCTION gov.submit(text, text, text, text, text, text, text) TO ana_exec;
