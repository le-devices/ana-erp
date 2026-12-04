-- 101 — Fornecedores certificados (spec 071, fase 1: T-071-01..04).
--
-- Certifications and licenses of suppliers with validity and document (D6); the company's requirements as policy; a
-- block that lives in the database, so no routine, API or integration creates a purchase order line or a receipt line
-- for a supplier missing what the policy requires (D7, RNF-071-03); an exception approved by a second person with a
-- deadline; public restrictive lists read by connector (D9), as a catalog like the sources of spec 070.
CREATE SCHEMA supplier;

-- The kinds of certification (D6): data of the packages (P21); the company adds its own.
CREATE TABLE supplier.cert_type (
    code        text PRIMARY KEY CHECK (code ~ '^[A-Z][A-Z0-9_]{1,30}$'),
    name        text NOT NULL CHECK (length(btrim(name)) BETWEEN 2 AND 120),
    kind        text NOT NULL CHECK (kind IN ('license', 'clearance', 'certificate', 'seal')),
    issuer_hint text,
    warn_days   integer[] NOT NULL DEFAULT '{60,30,7}' CHECK (cardinality(warn_days) BETWEEN 1 AND 6),
    package     text,
    active      boolean NOT NULL DEFAULT true
);
COMMENT ON TABLE supplier.cert_type IS 'Tipos de certificação e licença de fornecedor (spec 071, D6)';
INSERT INTO supplier.cert_type (code, name, kind, issuer_hint, package) VALUES
('LICENCA_AMBIENTAL', 'Licença ambiental de operação', 'license', 'órgão ambiental estadual ou municipal', 'br_suppliers'),
('CND_FEDERAL', 'Certidão negativa de débitos federais', 'clearance', 'Receita Federal / PGFN', 'br_suppliers'),
('CRF_FGTS', 'Certificado de regularidade do FGTS', 'clearance', 'Caixa', 'br_suppliers'),
('CNDT', 'Certidão negativa de débitos trabalhistas', 'clearance', 'Justiça do Trabalho', 'br_suppliers'),
('ISO_14001', 'ISO 14001 (gestão ambiental)', 'certificate', 'organismo certificador acreditado', 'br_suppliers'),
('DOF', 'Documento de origem florestal', 'license', 'IBAMA', 'br_suppliers'),
('FSC', 'Selo FSC (cadeia de custódia)', 'seal', 'organismo certificador FSC', 'br_suppliers')
ON CONFLICT (code) DO NOTHING;

-- One row per document. Only "valid" with valid_until on or after today counts: expiring needs no write (P15).
CREATE TABLE supplier.certification (
    id            bigserial PRIMARY KEY,
    party_id      integer NOT NULL REFERENCES base.party(id),
    cert_type     text NOT NULL REFERENCES supplier.cert_type(code) ON UPDATE CASCADE,
    number        text CHECK (length(number) <= 80),
    issuer        text CHECK (length(issuer) <= 200),
    issued_on     date,
    valid_until   date NOT NULL,
    status        text NOT NULL CHECK (status IN ('pending_review', 'valid', 'rejected', 'revoked', 'replaced')),
    file_id       bigint,
    submitted_via text NOT NULL DEFAULT 'internal' CHECK (submitted_via IN ('internal', 'portal')),
    submitted_by  text NOT NULL,
    submitted_at  timestamptz NOT NULL DEFAULT now(),
    reviewed_by   text,
    reviewed_at   timestamptz,
    review_note   text CHECK (length(review_note) <= 500),
    warned        integer[] NOT NULL DEFAULT '{}',              -- the steps of warn_days already warned (D8)
    renewal_asked timestamptz,                                  -- last renewal request sent to the supplier
    CHECK (issued_on IS NULL OR issued_on <= valid_until),
    CHECK (status IN ('pending_review') OR reviewed_by IS NOT NULL OR submitted_via = 'internal')
);
CREATE INDEX certification_party_idx ON supplier.certification (party_id, cert_type) WHERE status = 'valid';
CREATE INDEX certification_pending_idx ON supplier.certification (party_id) WHERE status = 'pending_review';
CREATE INDEX certification_until_idx ON supplier.certification (valid_until) WHERE status = 'valid';
COMMENT ON TABLE supplier.certification IS 'Certificações e licenças dos fornecedores, com validade e documento (spec 071)';

-- The supplier's group, for "every supplier of wood needs a DOF" (D6), like the item group of spec 041.
ALTER TABLE base.party ADD COLUMN supplier_group text
    CHECK (supplier_group IS NULL OR supplier_group ~ '^[A-Z0-9_-]{1,30}$');
CREATE INDEX party_supplier_group_idx ON base.party (supplier_group) WHERE supplier_group IS NOT NULL;

-- The policy (D6): what is required, of whom, at which stage.
CREATE TABLE supplier.requirement (
    id          serial PRIMARY KEY,
    cert_type   text NOT NULL REFERENCES supplier.cert_type(code) ON UPDATE CASCADE,
    scope       text NOT NULL CHECK (scope IN ('all', 'item_group', 'product', 'supplier_group')),
    scope_value text,                                           -- item group, product code or supplier group
    stage       text NOT NULL DEFAULT 'both' CHECK (stage IN ('purchase', 'receipt', 'both')),
    active      boolean NOT NULL DEFAULT true,
    reason      text NOT NULL CHECK (length(btrim(reason)) BETWEEN 3 AND 300),
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK ((scope = 'all') = (scope_value IS NULL))
);
CREATE UNIQUE INDEX requirement_uk ON supplier.requirement (cert_type, scope, COALESCE(scope_value, ''), stage) WHERE active;
COMMENT ON TABLE supplier.requirement IS 'Política: certificações exigidas por item, grupo de item ou grupo de fornecedor (spec 071, D6)';

-- A one-off exception (D7): a second person approves, it has a deadline (90 days at most) and stays in the audit.
-- Past the deadline the block is back with no write (CA-071-04).
CREATE TABLE supplier.exception (
    id           bigserial PRIMARY KEY,
    party_id     integer NOT NULL REFERENCES base.party(id),
    cert_type    text REFERENCES supplier.cert_type(code) ON UPDATE CASCADE,   -- NULL: any missing certification
    product_id   integer REFERENCES base.product(id),                         -- NULL: every item
    reason       text NOT NULL CHECK (length(btrim(reason)) BETWEEN 10 AND 500),
    valid_until  timestamptz NOT NULL,
    status       text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'revoked')),
    requested_by text NOT NULL,
    requested_at timestamptz NOT NULL DEFAULT now(),
    approved_by  text,
    approved_at  timestamptz,
    decision_note text CHECK (length(decision_note) <= 500),
    CHECK (valid_until > requested_at AND valid_until <= requested_at + interval '90 days'),
    CHECK (approved_by IS NULL OR approved_by <> requested_by),                  -- four eyes, by the database
    CHECK (status <> 'approved' OR approved_by IS NOT NULL)
);
CREATE INDEX exception_party_idx ON supplier.exception (party_id) WHERE status = 'approved';
COMMENT ON TABLE supplier.exception IS 'Exceção pontual ao bloqueio de fornecedor, com quatro olhos e prazo (spec 071, D7)';

-- Public restrictive lists (D9), a catalog like the sources of spec 070. per_tax_id: one query per supplier sending only
-- the CNPJ; bulk: the whole list is read and compared here — no CNPJ leaves the company (RNF-071-03).
CREATE TABLE supplier.list_source (
    code          text PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_]{1,40}$'),
    name          text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 120),
    connector     text NOT NULL CHECK (connector ~ '^[a-z][a-z0-9_]{1,62}$'),
    mode          text NOT NULL CHECK (mode IN ('per_tax_id', 'bulk')),
    path          text NOT NULL DEFAULT '' CHECK (length(path) <= 500),
    config        jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(config) = 'object'),
    domains       text[] NOT NULL CHECK (cardinality(domains) BETWEEN 1 AND 10),
    every_minutes integer NOT NULL DEFAULT 1440 CHECK (every_minutes BETWEEN 15 AND 43200),
    per_run       integer NOT NULL DEFAULT 50 CHECK (per_run BETWEEN 1 AND 1000),
    package       text,
    active        boolean NOT NULL DEFAULT true,
    -- State, written only when it changes (P15).
    last_hash     text,
    last_run      timestamptz,
    last_ok       timestamptz,
    last_error    text,
    failures      integer NOT NULL DEFAULT 0,
    CHECK (mode <> 'per_tax_id' OR path LIKE '%{cnpj}%')
);
COMMENT ON TABLE supplier.list_source IS 'Listas públicas restritivas consultadas por conector (spec 071, D9)';

CREATE TABLE supplier.list_hit (
    id            bigserial PRIMARY KEY,
    party_id      integer NOT NULL REFERENCES base.party(id),
    source        text NOT NULL REFERENCES supplier.list_source(code) ON UPDATE CASCADE,
    found_at      timestamptz NOT NULL DEFAULT now(),
    detail        text NOT NULL CHECK (length(detail) BETWEEN 1 AND 500),
    sha256        text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    file_id       bigint,
    status        text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'confirmed', 'cleared')),
    task          bigint,
    reviewed_by   text,
    reviewed_at   timestamptz,
    review_reason text CHECK (length(review_reason) <= 500),
    CHECK (status = 'open' OR (reviewed_by IS NOT NULL AND length(btrim(review_reason)) >= 5))
);
-- One standing finding per supplier and list: found again while open or confirmed opens nothing new.
CREATE UNIQUE INDEX list_hit_standing_uk ON supplier.list_hit (party_id, source) WHERE status IN ('open', 'confirmed');
COMMENT ON TABLE supplier.list_hit IS 'Fornecedor encontrado numa lista pública restritiva, até a revisão de uma pessoa (spec 071, CA-071-06)';

-- When each supplier was last queried in a per_tax_id list (written when the result changes or the interval passed).
CREATE TABLE supplier.check_state (
    party_id    integer NOT NULL REFERENCES base.party(id),
    source      text NOT NULL REFERENCES supplier.list_source(code) ON UPDATE CASCADE ON DELETE CASCADE,
    checked_at  timestamptz NOT NULL,
    result_hash text NOT NULL,
    PRIMARY KEY (party_id, source)
);

-- Tasks for Purchasing about one order (D7): kept to close them when the block ends or the order closes.
CREATE TABLE supplier.order_task (
    order_id   integer NOT NULL REFERENCES supply.purchase_order(id),
    task       bigint NOT NULL,
    reason     text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    closed_at  timestamptz,
    PRIMARY KEY (order_id, task)
);
CREATE UNIQUE INDEX order_task_open_uk ON supplier.order_task (order_id) WHERE closed_at IS NULL;

-- ---------------------------------------------------------------- the block (T-071-02, RNF-071-03)
-- Why this supplier may not have this item at this stage ('purchase' or 'receipt'), or NULL. The fast path first:
-- with no active requirement and no standing finding, two index probes and nothing else.
CREATE FUNCTION supplier.block_reason(p_party integer, p_product integer, p_stage text) RETURNS text
LANGUAGE plpgsql STABLE SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    r record;
    v_hit record;
    v_cert record;
    v_code text;
    v_group text;
    v_sgroup text;
BEGIN
    SELECT s.name, h.found_at, h.detail INTO v_hit
      FROM supplier.list_hit h JOIN supplier.list_source s ON s.code = h.source
     WHERE h.party_id = p_party AND h.status IN ('open', 'confirmed') ORDER BY h.found_at LIMIT 1;
    IF FOUND THEN
        RETURN format('lista pública %s (%s): %s', v_hit.name, to_char(v_hit.found_at, 'DD/MM/YYYY'), v_hit.detail);
    END IF;
    IF NOT EXISTS (SELECT 1 FROM supplier.requirement WHERE active) THEN
        RETURN NULL;
    END IF;
    SELECT code, item_group INTO v_code, v_group FROM base.product WHERE id = p_product;
    SELECT supplier_group INTO v_sgroup FROM base.party WHERE id = p_party;
    FOR r IN SELECT DISTINCT q.cert_type, t.name
               FROM supplier.requirement q JOIN supplier.cert_type t ON t.code = q.cert_type
              WHERE q.active AND q.stage IN (p_stage, 'both')
                AND (q.scope = 'all'
                     OR (q.scope = 'item_group' AND q.scope_value = v_group)
                     OR (q.scope = 'product' AND q.scope_value = v_code)
                     OR (q.scope = 'supplier_group' AND q.scope_value = v_sgroup))
              ORDER BY q.cert_type
    LOOP
        CONTINUE WHEN EXISTS (SELECT 1 FROM supplier.certification c
                               WHERE c.party_id = p_party AND c.cert_type = r.cert_type AND c.status = 'valid'
                                 AND c.valid_until >= current_date);
        CONTINUE WHEN EXISTS (SELECT 1 FROM supplier.exception e
                               WHERE e.party_id = p_party AND e.status = 'approved' AND e.valid_until > now()
                                 AND (e.cert_type IS NULL OR e.cert_type = r.cert_type)
                                 AND (e.product_id IS NULL OR e.product_id = p_product));
        SELECT c.status, c.valid_until INTO v_cert FROM supplier.certification c
         WHERE c.party_id = p_party AND c.cert_type = r.cert_type AND c.status IN ('valid', 'revoked', 'replaced')
         ORDER BY c.valid_until DESC, c.id DESC LIMIT 1;
        IF NOT FOUND THEN
            RETURN format('%s ausente', r.name);
        ELSIF v_cert.status = 'revoked' THEN
            RETURN format('%s sem validade (cassação registrada)', r.name);
        END IF;
        RETURN format('%s com validade vencida em %s', r.name, to_char(v_cert.valid_until, 'DD/MM/YYYY'));
    END LOOP;
    RETURN NULL;
END $$;

CREATE FUNCTION supplier.order_line_block() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_party integer;
    v_reason text;
BEGIN
    IF TG_OP = 'UPDATE' AND NEW.product_id = OLD.product_id THEN
        RETURN NEW;
    END IF;
    SELECT supplier_id INTO v_party FROM supply.purchase_order WHERE id = NEW.order_id;
    v_reason := supplier.block_reason(v_party, NEW.product_id, 'purchase');
    IF v_reason IS NOT NULL THEN
        RAISE EXCEPTION 'SUPPLIER_BLOCKED: fornecedor bloqueado para este item — %', v_reason USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER purchase_order_line_supplier_block BEFORE INSERT OR UPDATE OF product_id ON supply.purchase_order_line
    FOR EACH ROW EXECUTE FUNCTION supplier.order_line_block();

-- Changing the supplier of an order checks every line again.
CREATE FUNCTION supplier.order_supplier_block() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_reason text;
BEGIN
    SELECT supplier.block_reason(NEW.supplier_id, l.product_id, 'purchase') INTO v_reason
      FROM supply.purchase_order_line l
     WHERE l.order_id = NEW.id AND supplier.block_reason(NEW.supplier_id, l.product_id, 'purchase') IS NOT NULL LIMIT 1;
    IF v_reason IS NOT NULL THEN
        RAISE EXCEPTION 'SUPPLIER_BLOCKED: fornecedor bloqueado para esta ordem — %', v_reason USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER purchase_order_supplier_block BEFORE UPDATE OF supplier_id ON supply.purchase_order
    FOR EACH ROW WHEN (NEW.supplier_id IS DISTINCT FROM OLD.supplier_id) EXECUTE FUNCTION supplier.order_supplier_block();

CREATE FUNCTION supplier.receipt_line_block() RETURNS trigger LANGUAGE plpgsql SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_party integer;
    v_product integer;
    v_reason text;
BEGIN
    SELECT o.supplier_id, l.product_id INTO v_party, v_product
      FROM supply.receipt r JOIN supply.purchase_order o ON o.id = r.order_id
      JOIN supply.purchase_order_line l ON l.order_id = o.id AND l.line = NEW.order_line
     WHERE r.id = NEW.receipt_id;
    v_reason := supplier.block_reason(v_party, v_product, 'receipt');
    IF v_reason IS NOT NULL THEN
        RAISE EXCEPTION 'SUPPLIER_BLOCKED: recebimento recusado, fornecedor bloqueado — %', v_reason USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER receipt_line_supplier_block BEFORE INSERT ON supply.receipt_line
    FOR EACH ROW EXECUTE FUNCTION supplier.receipt_line_block();

-- ---------------------------------------------------------------- who may keep it (programs never read ana_system, P10)
INSERT INTO ana_system.access_group (name, description, program_patterns)
VALUES ('supply', 'Compras: certificações de fornecedores, exigências, exceções e revisão das listas públicas',
        ARRAY['supply.*', 'supplier.*'])
ON CONFLICT DO NOTHING;

CREATE FUNCTION supplier.can_manage(p_user text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM ana_system.app_user u WHERE u.username = p_user AND u.active
                    AND (u.role = 'admin' OR EXISTS (SELECT 1 FROM ana_system.user_group g
                                                     WHERE g.username = u.username AND g.group_name = 'supply')))
$$;
REVOKE ALL ON FUNCTION supplier.can_manage(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION supplier.can_manage(text) TO ana_exec;

-- A list needs a connector; programs never write integration.connector (P10): this creates one when missing — outbound
-- HTTP, no credentials, the list's domains as allowed hosts — and never changes an existing one.
CREATE FUNCTION supplier.ensure_connector(p_name text, p_base_url text, p_domains text[], p_user text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
DECLARE host text := lower(substring(p_base_url FROM '^https?://([^/:?#]+)'));
BEGIN
    IF p_name !~ '^[a-z][a-z0-9_]{1,62}$' OR host IS NULL OR NOT (host = ANY (p_domains)) THEN
        RAISE EXCEPTION 'SUPPLIER_LIST: endereço % fora dos domínios da lista', p_base_url USING ERRCODE = 'P0001';
    END IF;
    IF p_base_url !~ '^https://' AND host NOT IN ('localhost', '127.0.0.1') THEN
        RAISE EXCEPTION 'SUPPLIER_LIST: lista pública só por https (%)', p_base_url USING ERRCODE = 'P0001';
    END IF;
    INSERT INTO integration.connector (name, description, kind, base_url, auth, allowed_hosts, timeout_ms, rate_per_min, updated_by)
    VALUES (p_name, 'Lista pública de fornecedores (spec 071)', 'http_api', p_base_url, 'none', p_domains, 20000, 30, p_user)
    ON CONFLICT (name) DO NOTHING;
    RETURN FOUND;
END $$;
CREATE FUNCTION supplier.connector_url(p_name text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT base_url FROM integration.connector WHERE name = p_name AND kind = 'http_api' AND active
$$;
REVOKE ALL ON FUNCTION supplier.ensure_connector(text, text, text[], text), supplier.connector_url(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION supplier.ensure_connector(text, text, text[], text), supplier.connector_url(text) TO ana_exec;

-- Is this file (active) in this folder? The document of a certification must be in the supplier's "Certificações" folder;
-- the executions do not read files.file, and this answers only that.
CREATE FUNCTION supplier.file_in_folder(p_file bigint, p_folder bigint) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM files.file WHERE id = p_file AND folder_id = p_folder AND status = 'active')
$$;
REVOKE ALL ON FUNCTION supplier.file_in_folder(bigint, bigint) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION supplier.file_in_folder(bigint, bigint) TO ana_exec;

GRANT USAGE ON SCHEMA supplier TO ana_exec, ana_read;
GRANT SELECT ON ALL TABLES IN SCHEMA supplier TO ana_exec, ana_read;
GRANT INSERT, UPDATE ON supplier.cert_type, supplier.certification, supplier.requirement, supplier.exception,
    supplier.list_source, supplier.list_hit, supplier.check_state, supplier.order_task TO ana_exec;
GRANT DELETE ON supplier.check_state TO ana_exec;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA supplier TO ana_exec;
GRANT EXECUTE ON FUNCTION supplier.block_reason(integer, integer, text) TO ana_exec, ana_read;
