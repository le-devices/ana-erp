-- 099 — Legislação vigiada (spec 070, fase 1: T-070-01..06 e 10).
--
-- Sources are data (D1), delivered in the fiscal packages like rules. A new publication is one row; a discarded one
-- keeps only its identifier and the reason (D8, RNF-070-02). A relevant one becomes a proposal over draft rules of
-- spec 049 (D3) — the calculation never changes before a second person approves (RNF-070-01).
CREATE SCHEMA legislation;

CREATE TABLE legislation.source (
    code           text PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_]{1,40}$'),
    name           text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 120),
    connector      text NOT NULL CHECK (connector ~ '^[a-z][a-z0-9_]{1,62}$'),
    path           text NOT NULL DEFAULT '' CHECK (length(path) <= 500),
    adapter        text NOT NULL CHECK (adapter IN ('rss', 'json', 'html_links')),
    adapter_config jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(adapter_config) = 'object'),
    scope          text NOT NULL CHECK (scope IN ('federal', 'state', 'city')),
    uf             text CHECK (uf ~ '^[A-Z]{2}$'),
    city           text CHECK (length(city) BETWEEN 2 AND 80),
    topics         text[] NOT NULL DEFAULT '{}',
    domains        text[] NOT NULL CHECK (cardinality(domains) BETWEEN 1 AND 10),
    every_minutes  integer NOT NULL DEFAULT 360 CHECK (every_minutes BETWEEN 15 AND 10080),
    max_items      integer NOT NULL DEFAULT 50 CHECK (max_items BETWEEN 1 AND 500),
    package        text,
    active         boolean NOT NULL DEFAULT true,
    -- Collection state, written only when it changes (a read with nothing new writes nothing).
    last_seen      text,
    last_run       timestamptz,
    last_ok        timestamptz,
    last_error     text,
    failures       integer NOT NULL DEFAULT 0,
    CHECK (scope <> 'state' OR uf IS NOT NULL),
    CHECK (scope <> 'city' OR (uf IS NOT NULL AND city IS NOT NULL))
);
COMMENT ON TABLE legislation.source IS 'Fontes oficiais vigiadas (catálogo vindo dos pacotes fiscais)';

-- The words that name each tax in a publication (D2): data of the packages too.
CREATE TABLE legislation.term (
    tax     text NOT NULL,
    term    text NOT NULL CHECK (length(btrim(term)) BETWEEN 2 AND 80),
    package text,
    PRIMARY KEY (tax, term)
);

CREATE TABLE legislation.publication (
    id           bigserial PRIMARY KEY,
    source       text NOT NULL REFERENCES legislation.source(code) ON UPDATE CASCADE,
    external_id  text NOT NULL CHECK (length(external_id) BETWEEN 1 AND 300),
    published_on date,
    title        text NOT NULL CHECK (length(title) BETWEEN 1 AND 500),
    link         text CHECK (length(link) <= 1000),
    relevant     boolean NOT NULL,
    reason       text NOT NULL CHECK (length(reason) BETWEEN 2 AND 300),
    -- Proof (D6), only when it became a proposal: the file kept in the repository and its SHA-256.
    file_id      bigint,
    sha256       text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    collected_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (source, external_id)
);
CREATE INDEX publication_relevant_idx ON legislation.publication (collected_at DESC) WHERE relevant;
CREATE INDEX publication_collected_brin ON legislation.publication USING brin (collected_at);

CREATE TABLE legislation.proposal (
    id              bigserial PRIMARY KEY,
    publication     bigint REFERENCES legislation.publication(id),
    title           text NOT NULL CHECK (length(btrim(title)) BETWEEN 3 AND 300),
    excerpt         text NOT NULL DEFAULT '' CHECK (length(excerpt) <= 4000),
    link            text CHECK (length(link) <= 1000),
    valid_from      date,
    confidence      text NOT NULL DEFAULT 'manual' CHECK (confidence IN ('manual', 'low', 'medium', 'high')),
    extracted_by    text NOT NULL DEFAULT 'manual' CHECK (length(extracted_by) BETWEEN 2 AND 80),
    status          text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'submitted', 'approved', 'rejected')),
    -- {"rules": [draft rule ids], "tables": [{table_name, key, valid_from, valid_to, value, data}]}
    changes         jsonb NOT NULL DEFAULT '{"rules": [], "tables": []}' CHECK (jsonb_typeof(changes) = 'object'),
    cases           jsonb CHECK (cases IS NULL OR jsonb_typeof(cases) = 'object'),
    impact          jsonb CHECK (impact IS NULL OR jsonb_typeof(impact) = 'object'),
    created_at      timestamptz NOT NULL DEFAULT now(),
    created_by      text NOT NULL,
    filled_by       text,
    submitted_at    timestamptz,
    submitted_by    text,
    decided_at      timestamptz,
    decided_by      text,
    decision_reason text CHECK (length(decision_reason) <= 1000),
    CHECK (status = 'draft' OR (submitted_by IS NOT NULL AND valid_from IS NOT NULL)),
    CHECK (status NOT IN ('approved', 'rejected') OR decided_by IS NOT NULL),
    -- Four eyes (RNF-070-01, CA-070-04): whoever submitted or filled it does not approve it.
    CHECK (status <> 'approved' OR (decided_by <> submitted_by AND decided_by IS DISTINCT FROM filled_by))
);
CREATE INDEX proposal_open_idx ON legislation.proposal (valid_from) WHERE status IN ('draft', 'submitted');
CREATE UNIQUE INDEX proposal_publication_uk ON legislation.proposal (publication) WHERE publication IS NOT NULL;
COMMENT ON TABLE legislation.proposal IS 'Propostas de mudança de regra fiscal a partir de uma norma (quatro olhos)';

-- Traceability (RNF-070-04): a rule that came from a proposal points to it, and from it to the publication and proof.
ALTER TABLE tax.rule ADD COLUMN proposal bigint REFERENCES legislation.proposal(id);
CREATE INDEX rule_proposal_idx ON tax.rule (proposal) WHERE proposal IS NOT NULL;
ALTER TABLE tax.table_row ADD COLUMN proposal bigint REFERENCES legislation.proposal(id);
ALTER TABLE tax.change DROP CONSTRAINT change_kind_check;
ALTER TABLE tax.change ADD CONSTRAINT change_kind_check CHECK (kind IN ('activate', 'retire', 'package', 'copy', 'proposal'));

-- Programs never write integration.connector (P10). A source of a package needs one: this creates it when missing —
-- outbound HTTP, no credentials, the official domains as allowed hosts — and never changes an existing connector.
CREATE FUNCTION legislation.ensure_connector(p_name text, p_base_url text, p_domains text[], p_user text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE host text := lower(substring(p_base_url FROM '^https?://([^/:?#]+)'));
BEGIN
    IF p_name !~ '^[a-z][a-z0-9_]{1,62}$' OR host IS NULL OR NOT (host = ANY (p_domains)) THEN
        RAISE EXCEPTION 'LEGISLATION_SOURCE: endereço % fora dos domínios da fonte', p_base_url USING ERRCODE = 'P0001';
    END IF;
    IF p_base_url !~ '^https://' AND host NOT IN ('localhost', '127.0.0.1') THEN
        RAISE EXCEPTION 'LEGISLATION_SOURCE: fonte oficial só por https (%)', p_base_url USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO integration.connector (name, description, kind, base_url, auth, allowed_hosts, timeout_ms, rate_per_min, updated_by)
    VALUES (p_name, 'Fonte de legislação vigiada (spec 070)', 'http_api', p_base_url, 'none', p_domains, 20000, 20, p_user)
    ON CONFLICT (name) DO NOTHING;
    RETURN FOUND;
END $$;
-- The address of a source's connector, to check it against the source's domains before each read.
CREATE FUNCTION legislation.connector_url(p_name text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT base_url FROM integration.connector WHERE name = p_name AND kind = 'http_api'
$$;
REVOKE ALL ON FUNCTION legislation.ensure_connector(text, text, text[], text), legislation.connector_url(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION legislation.ensure_connector(text, text, text[], text), legislation.connector_url(text) TO ana_exec;

GRANT USAGE ON SCHEMA legislation TO ana_exec, ana_read;
GRANT SELECT ON ALL TABLES IN SCHEMA legislation TO ana_exec, ana_read;
GRANT INSERT, UPDATE, DELETE ON legislation.source, legislation.term TO ana_exec;
GRANT INSERT, UPDATE ON legislation.publication, legislation.proposal TO ana_exec;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA legislation TO ana_exec;
GRANT UPDATE (proposal) ON tax.rule TO ana_exec;

-- The impact of a proposal (T-070-05): a shock of spec 069 that puts its draft rules and table rows in force from
-- the date of the norm, only in the scenario.
INSERT INTO scenario.shock_kind (code, name, description, params, function, sequence) VALUES
('tax_proposal', 'Proposta de legislação', 'As regras e tabelas de uma proposta da legislação vigiada passam a valer na data da norma, só neste cenário',
 '[{"name":"proposal","type":"tax_proposal","label":"proposta","required":true}]', 'tax_proposal', 95);

-- The tax area also decides on legislation proposals (RF-070-04).
UPDATE ana_system.access_group SET program_patterns = array_append(program_patterns, 'legislation.*')
 WHERE name = 'tax' AND NOT ('legislation.*' = ANY (program_patterns));
