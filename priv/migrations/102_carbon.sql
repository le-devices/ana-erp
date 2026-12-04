-- 102 — Carbono por item e ordem (spec 071, fase 2: T-071-05..10).
--
-- The emission walks with the cost (plan, phase 2): each fact of the ERP computes its own emission in the database, in
-- the row it already writes (no extra statement, RNF-071-01):
--   receipt line            scope 3 (purchased goods)      quantity × factor of the item (or the supplier's declaration)
--   operation report        scope 2 (energy) and 1 (fuel)   hours × kW × grid factor; hours × l/h × fuel factor
--   shipment                scope 3 (transport)            t × km × factor of the carrier's mode
-- and the stock carries the footprint of each unit by the moving average, in the same writes as the cost
-- (inventory.value_movements): purchase in, production issue out, finished good in, sale out. Carrying is not
-- emitting: only the facts above count in the company's inventory by scope and period (D4).
-- With no factor registered nothing is filled in (fast path).
CREATE SCHEMA carbon;

-- ---------------------------------------------------------------- the catalog and the factors (D1, RF-071-01)

-- What the company may give a factor for, with the official source to look it up (P21: data, not code). The values are
-- published every year by the sources; the package does not invent them (plan, "Fatores do produto").
CREATE TABLE carbon.factor_key (
    basis      text NOT NULL CHECK (basis IN ('transport_mode', 'energy', 'fuel')),
    key        text NOT NULL CHECK (key ~ '^[a-z][a-z0-9_]{0,39}$'),
    name       text NOT NULL,
    per        text NOT NULL CHECK (per IN ('t_km', 'kwh', 'l')),
    scope      smallint NOT NULL CHECK (scope IN (1, 2, 3)),
    source     text NOT NULL,
    source_url text,
    package    text,
    PRIMARY KEY (basis, key)
);
COMMENT ON TABLE carbon.factor_key IS 'Catálogo do que pede fator: modais, rede elétrica e combustíveis, com a fonte oficial (spec 071)';
INSERT INTO carbon.factor_key (basis, key, name, per, scope, source, source_url, package) VALUES
('energy', 'grid', 'Energia elétrica da rede (SIN)', 'kwh', 2,
 'MCTI — fator médio anual de emissão do Sistema Interligado Nacional', 'https://www.gov.br/mcti/pt-br/acompanhe-o-mcti/sirene/dados-e-ferramentas/fatores-de-emissao', 'br_carbon'),
('fuel', 'diesel', 'Óleo diesel (com a mistura de biodiesel vigente)', 'l', 1,
 'Programa Brasileiro GHG Protocol — ferramenta de cálculo do ano', 'https://eaesp.fgv.br/centros/centro-estudos-sustentabilidade/projetos/programa-brasileiro-ghg-protocol', 'br_carbon'),
('fuel', 'gasoline', 'Gasolina C', 'l', 1,
 'Programa Brasileiro GHG Protocol — ferramenta de cálculo do ano', 'https://eaesp.fgv.br/centros/centro-estudos-sustentabilidade/projetos/programa-brasileiro-ghg-protocol', 'br_carbon'),
('fuel', 'lpg', 'GLP', 'l', 1,
 'Programa Brasileiro GHG Protocol — ferramenta de cálculo do ano', 'https://eaesp.fgv.br/centros/centro-estudos-sustentabilidade/projetos/programa-brasileiro-ghg-protocol', 'br_carbon'),
('transport_mode', 'road', 'Transporte rodoviário de carga', 't_km', 3,
 'Programa Brasileiro GHG Protocol — ferramenta de cálculo do ano', 'https://eaesp.fgv.br/centros/centro-estudos-sustentabilidade/projetos/programa-brasileiro-ghg-protocol', 'br_carbon'),
('transport_mode', 'rail', 'Transporte ferroviário de carga', 't_km', 3,
 'Programa Brasileiro GHG Protocol — ferramenta de cálculo do ano', 'https://eaesp.fgv.br/centros/centro-estudos-sustentabilidade/projetos/programa-brasileiro-ghg-protocol', 'br_carbon'),
('transport_mode', 'water', 'Transporte aquaviário de carga (cabotagem e hidrovia)', 't_km', 3,
 'Programa Brasileiro GHG Protocol — ferramenta de cálculo do ano', 'https://eaesp.fgv.br/centros/centro-estudos-sustentabilidade/projetos/programa-brasileiro-ghg-protocol', 'br_carbon'),
('transport_mode', 'air', 'Transporte aéreo de carga', 't_km', 3,
 'Programa Brasileiro GHG Protocol — ferramenta de cálculo do ano', 'https://eaesp.fgv.br/centros/centro-estudos-sustentabilidade/projetos/programa-brasileiro-ghg-protocol', 'br_carbon')
ON CONFLICT DO NOTHING;

-- A factor: kg CO2e per unit of reference, with validity and source. Never edited once used: adjusting closes its
-- validity and creates another with a reason, so a changed factor only counts for new facts (CA-071-07).
CREATE TABLE carbon.factor (
    id          bigserial PRIMARY KEY,
    basis       text NOT NULL CHECK (basis IN ('product', 'ncm', 'item_group', 'transport_mode', 'energy', 'fuel')),
    key         text NOT NULL CHECK (length(key) BETWEEN 1 AND 40),
    kg_co2e     numeric(18,6) NOT NULL CHECK (kg_co2e >= 0),
    per         text NOT NULL CHECK (per IN ('kg', 'unit', 'brl', 't_km', 'kwh', 'l')),
    region      text CHECK (region ~ '^[A-Z]{2}$'),
    valid_from  date NOT NULL,
    valid_to    date,
    source      text NOT NULL CHECK (length(btrim(source)) BETWEEN 3 AND 300),
    source_url  text CHECK (source_url ~ '^https?://'),
    package     text,
    reason      text CHECK (length(reason) <= 500),
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK (package IS NOT NULL OR length(btrim(COALESCE(reason, ''))) >= 3),
    CHECK (CASE basis WHEN 'transport_mode' THEN per = 't_km' WHEN 'energy' THEN per = 'kwh' WHEN 'fuel' THEN per = 'l'
                      ELSE per IN ('kg', 'unit', 'brl') END),
    EXCLUDE USING gist (basis WITH =, key WITH =, (COALESCE(region, '')) WITH =,
                        daterange(valid_from, valid_to, '[]') WITH &&)
);
CREATE INDEX factor_lookup_idx ON carbon.factor (basis, key, valid_from DESC);
COMMENT ON TABLE carbon.factor IS 'Fatores de emissão (kg CO2e por unidade de referência) com vigência e fonte (spec 071, D1)';

-- Only the end of the validity may change (to close it); the rest of a factor is history.
CREATE FUNCTION carbon.factor_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'CARBON_FACTOR: um fator não é apagado; encerre a vigência e crie outro com o motivo'
            USING ERRCODE = 'check_violation';
    END IF;
    IF (NEW.basis, NEW.key, NEW.kg_co2e, NEW.per, NEW.region, NEW.valid_from, NEW.source)
       IS DISTINCT FROM (OLD.basis, OLD.key, OLD.kg_co2e, OLD.per, OLD.region, OLD.valid_from, OLD.source) THEN
        RAISE EXCEPTION 'CARBON_FACTOR: o fator % não muda; encerre a vigência e crie outro com o motivo', OLD.id
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER factor_guard BEFORE UPDATE OR DELETE ON carbon.factor FOR EACH ROW EXECUTE FUNCTION carbon.factor_guard();

-- What was imported or adjusted, by whom and why (RF-071-01).
CREATE TABLE carbon.factor_change (
    id         bigserial PRIMARY KEY,
    kind       text NOT NULL CHECK (kind IN ('import', 'adjust', 'close')),
    factors    bigint[] NOT NULL,
    note       text NOT NULL,
    file_id    bigint,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------- the quantities the factors need

ALTER TABLE base.product ADD COLUMN net_weight_kg numeric(12,4) CHECK (net_weight_kg > 0);
COMMENT ON COLUMN base.product.net_weight_kg IS 'Peso líquido por unidade (kg) — converte fatores por kg (spec 071)';
ALTER TABLE production.resource
    ADD COLUMN power_kw     numeric(10,3) CHECK (power_kw >= 0),
    ADD COLUMN fuel         text CHECK (fuel ~ '^[a-z][a-z0-9_]{0,39}$'),
    ADD COLUMN fuel_l_per_h numeric(10,3) CHECK (fuel_l_per_h >= 0),
    ADD CHECK ((fuel IS NULL) = (fuel_l_per_h IS NULL));
COMMENT ON COLUMN production.resource.power_kw IS 'Potência média em uso (kW) — energia da rede, escopo 2 (spec 071)';
ALTER TABLE logistics.carrier ADD COLUMN transport_mode text NOT NULL DEFAULT 'road'
    CHECK (transport_mode ~ '^[a-z][a-z0-9_]{0,39}$');
ALTER TABLE logistics.shipment ADD COLUMN distance_km numeric(10,1) CHECK (distance_km >= 0);

-- The supplier's declaration (D2): a certification of kind "declaration", per item, with the declared value.
ALTER TABLE supplier.cert_type DROP CONSTRAINT cert_type_kind_check;
ALTER TABLE supplier.cert_type ADD CONSTRAINT cert_type_kind_check
    CHECK (kind IN ('license', 'clearance', 'certificate', 'seal', 'declaration'));
INSERT INTO supplier.cert_type (code, name, kind, issuer_hint, package) VALUES
('CARBON_DECL', 'Declaração de pegada de carbono do item', 'declaration', 'o próprio fornecedor, com o estudo anexado',
 'br_suppliers')
ON CONFLICT (code) DO NOTHING;
ALTER TABLE supplier.certification
    ADD COLUMN product_id       integer REFERENCES base.product(id),
    ADD COLUMN declared_kg_co2e numeric(18,6) CHECK (declared_kg_co2e >= 0),
    ADD COLUMN declared_per     text CHECK (declared_per IN ('kg', 'unit', 'brl')),
    ADD CHECK ((cert_type = 'CARBON_DECL') = (product_id IS NOT NULL AND declared_kg_co2e IS NOT NULL AND declared_per IS NOT NULL));
CREATE INDEX certification_declaration_idx ON supplier.certification (party_id, product_id, valid_until DESC)
    WHERE cert_type = 'CARBON_DECL' AND status = 'valid';
CREATE INDEX certification_product_idx ON supplier.certification (product_id);

-- ---------------------------------------------------------------- choosing a factor

CREATE FUNCTION carbon.enabled() RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM carbon.factor)
$$;

-- The factor of a basis and key on a date: the region's first, then the national one.
CREATE FUNCTION carbon.factor_at(p_basis text, p_key text, p_on date, p_region text DEFAULT NULL)
RETURNS TABLE (id bigint, kg_co2e numeric, per text) LANGUAGE sql STABLE AS $$
    SELECT f.id, f.kg_co2e, f.per FROM carbon.factor f
     WHERE f.basis = p_basis AND f.key = p_key AND f.valid_from <= p_on AND (f.valid_to IS NULL OR f.valid_to >= p_on)
       AND (f.region IS NULL OR f.region = p_region)
     ORDER BY f.region IS NULL, f.valid_from DESC LIMIT 1
$$;

-- kg CO2e per unit of an item bought from a supplier on a date, at a unit price (D1, D2): the supplier's valid
-- declaration, then the factor of the item, of its NCM (attribute item.ncm, spec 049) and of its group. Per kg needs the
-- net weight, per real the price; without them nothing is computed and the note says why — never invented.
CREATE FUNCTION carbon.item_intensity(p_product integer, p_supplier integer, p_on date, p_unit_price numeric,
                                      OUT kg_per_unit numeric, OUT factor_id bigint, OUT declaration_id bigint, OUT note text)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_val numeric; v_per text; v_weight numeric; v_code text; v_group text; v_ncm text;
BEGIN
    IF p_supplier IS NOT NULL THEN
        SELECT c.id, c.declared_kg_co2e, c.declared_per INTO declaration_id, v_val, v_per
          FROM supplier.certification c
         WHERE c.party_id = p_supplier AND c.product_id = p_product AND c.cert_type = 'CARBON_DECL'
           AND c.status = 'valid' AND c.valid_until >= p_on
         ORDER BY c.valid_until DESC, c.id DESC LIMIT 1;
    END IF;
    IF declaration_id IS NULL THEN
        IF NOT carbon.enabled() THEN
            RETURN;
        END IF;
        SELECT code, item_group INTO v_code, v_group FROM base.product WHERE id = p_product;
        SELECT f.id, f.kg_co2e, f.per INTO factor_id, v_val, v_per FROM carbon.factor_at('product', v_code, p_on) f;
        IF factor_id IS NULL THEN
            SELECT a.value INTO v_ncm FROM tax.attribute_value a
             WHERE a.entity = 'item' AND a.entity_id = v_code AND a.attribute = 'ncm'
               AND COALESCE(a.valid_from, '-infinity') <= p_on AND COALESCE(a.valid_to, 'infinity') >= p_on
             LIMIT 1;
            IF v_ncm IS NOT NULL THEN
                SELECT f.id, f.kg_co2e, f.per INTO factor_id, v_val, v_per
                  FROM carbon.factor_at('ncm', regexp_replace(v_ncm, '[^0-9]', '', 'g'), p_on) f;
            END IF;
        END IF;
        IF factor_id IS NULL AND v_group IS NOT NULL THEN
            SELECT f.id, f.kg_co2e, f.per INTO factor_id, v_val, v_per FROM carbon.factor_at('item_group', v_group, p_on) f;
        END IF;
        IF factor_id IS NULL THEN
            note := 'sem fator para o item';
            RETURN;
        END IF;
    END IF;
    IF v_per = 'unit' THEN
        kg_per_unit := v_val;
    ELSIF v_per = 'kg' THEN
        SELECT net_weight_kg INTO v_weight FROM base.product WHERE id = p_product;
        IF v_weight IS NULL THEN
            note := 'peso líquido do item não informado';
        ELSE
            kg_per_unit := v_val * v_weight;
        END IF;
    ELSIF v_per = 'brl' THEN
        IF p_unit_price IS NULL THEN
            note := 'sem preço para o fator por real';
        ELSE
            kg_per_unit := v_val * p_unit_price;
        END IF;
    END IF;
END $$;

-- ---------------------------------------------------------------- the facts (D3, D5)

-- Receipt: scope 3, purchased goods.
ALTER TABLE supply.receipt_line
    ADD COLUMN co2e_kg          numeric(14,3),
    ADD COLUMN co2e_factor      bigint REFERENCES carbon.factor(id),
    ADD COLUMN co2e_declaration bigint REFERENCES supplier.certification(id);
CREATE INDEX receipt_line_factor_idx ON supply.receipt_line (co2e_factor) WHERE co2e_factor IS NOT NULL;
CREATE INDEX receipt_line_declaration_idx ON supply.receipt_line (co2e_declaration) WHERE co2e_declaration IS NOT NULL;
CREATE INDEX receipt_received_brin ON supply.receipt USING brin (received_at);

CREATE FUNCTION carbon.receipt_line_emission() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r record; i record;
BEGIN
    SELECT o.supplier_id, l.product_id, rc.received_at::date AS on_day INTO r
      FROM supply.receipt rc JOIN supply.purchase_order o ON o.id = rc.order_id
      JOIN supply.purchase_order_line l ON l.order_id = o.id AND l.line = NEW.order_line
     WHERE rc.id = NEW.receipt_id;
    SELECT * INTO i FROM carbon.item_intensity(r.product_id, r.supplier_id, r.on_day, NEW.price);
    NEW.co2e_kg := round(NEW.quantity * i.kg_per_unit, 3);
    NEW.co2e_factor := CASE WHEN i.kg_per_unit IS NOT NULL THEN i.factor_id END;
    NEW.co2e_declaration := CASE WHEN i.kg_per_unit IS NOT NULL THEN i.declaration_id END;
    RETURN NEW;
END $$;
CREATE TRIGGER receipt_line_emission BEFORE INSERT ON supply.receipt_line
    FOR EACH ROW EXECUTE FUNCTION carbon.receipt_line_emission();

-- Operation report: scope 2 (grid energy) and scope 1 (own fuel).
ALTER TABLE production.operation_report
    ADD COLUMN energy_kg     numeric(14,3),
    ADD COLUMN energy_factor bigint REFERENCES carbon.factor(id),
    ADD COLUMN fuel_kg       numeric(14,3),
    ADD COLUMN fuel_factor   bigint REFERENCES carbon.factor(id);
CREATE INDEX operation_report_energy_factor_idx ON production.operation_report (energy_factor) WHERE energy_factor IS NOT NULL;
CREATE INDEX operation_report_fuel_factor_idx ON production.operation_report (fuel_factor) WHERE fuel_factor IS NOT NULL;
CREATE INDEX operation_report_at_brin ON production.operation_report USING brin (reported_at);

CREATE FUNCTION carbon.operation_emission(p_order integer, p_seq smallint, p_hours numeric, p_on date,
                                          OUT energy_kg numeric, OUT energy_factor bigint,
                                          OUT fuel_kg numeric, OUT fuel_factor bigint)
LANGUAGE plpgsql STABLE AS $$
DECLARE r record; f record;
BEGIN
    IF NOT carbon.enabled() OR p_hours IS NULL OR p_hours = 0 THEN
        RETURN;
    END IF;
    SELECT res.power_kw, res.fuel, res.fuel_l_per_h INTO r
      FROM production.order_operation op JOIN production.resource res ON res.code = op.resource_code
     WHERE op.order_id = p_order AND op.seq = p_seq;
    IF r.power_kw IS NOT NULL THEN
        SELECT * INTO f FROM carbon.factor_at('energy', 'grid', p_on);
        IF f.id IS NOT NULL THEN
            energy_kg := round(p_hours * r.power_kw * f.kg_co2e, 3);
            energy_factor := f.id;
        END IF;
    END IF;
    IF r.fuel IS NOT NULL THEN
        SELECT * INTO f FROM carbon.factor_at('fuel', r.fuel, p_on);
        IF f.id IS NOT NULL THEN
            fuel_kg := round(p_hours * r.fuel_l_per_h * f.kg_co2e, 3);
            fuel_factor := f.id;
        END IF;
    END IF;
END $$;

CREATE FUNCTION carbon.operation_report_emission() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e record;
BEGIN
    SELECT * INTO e FROM carbon.operation_emission(NEW.order_id, NEW.seq, NEW.hours, NEW.reported_at::date);
    NEW.energy_kg := e.energy_kg; NEW.energy_factor := e.energy_factor;
    NEW.fuel_kg := e.fuel_kg; NEW.fuel_factor := e.fuel_factor;
    RETURN NEW;
END $$;
CREATE TRIGGER operation_report_emission BEFORE INSERT ON production.operation_report
    FOR EACH ROW EXECUTE FUNCTION carbon.operation_report_emission();

-- Shipment: scope 3, contracted transport — t × km × factor of the carrier's mode, once weight, distance and carrier
-- are known (the shipping already computes the distance, spec 032).
ALTER TABLE logistics.shipment
    ADD COLUMN co2e_kg     numeric(14,3),
    ADD COLUMN co2e_factor bigint REFERENCES carbon.factor(id);
CREATE INDEX shipment_factor_idx ON logistics.shipment (co2e_factor) WHERE co2e_factor IS NOT NULL;
CREATE INDEX shipment_shipped_brin ON logistics.shipment USING brin (shipped_at);

CREATE FUNCTION carbon.transport_emission(p_carrier integer, p_weight_kg numeric, p_km numeric, p_on date,
                                          OUT co2e_kg numeric, OUT factor_id bigint)
LANGUAGE plpgsql STABLE AS $$
DECLARE f record;
BEGIN
    IF p_carrier IS NULL OR p_weight_kg IS NULL OR p_km IS NULL OR NOT carbon.enabled() THEN
        RETURN;
    END IF;
    SELECT x.* INTO f FROM logistics.carrier c, carbon.factor_at('transport_mode', c.transport_mode, p_on) x WHERE c.id = p_carrier;
    IF f.id IS NOT NULL THEN
        co2e_kg := round(p_weight_kg / 1000 * p_km * f.kg_co2e, 3);
        factor_id := f.id;
    END IF;
END $$;

CREATE FUNCTION carbon.shipment_emission() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE e record;
BEGIN
    SELECT * INTO e FROM carbon.transport_emission(NEW.carrier_id, NEW.weight_kg, NEW.distance_km,
                                                 COALESCE(NEW.shipped_at, now())::date);
    NEW.co2e_kg := e.co2e_kg; NEW.co2e_factor := e.factor_id;
    RETURN NEW;
END $$;
CREATE TRIGGER shipment_emission BEFORE INSERT OR UPDATE OF carrier_id, weight_kg, distance_km ON logistics.shipment
    FOR EACH ROW EXECUTE FUNCTION carbon.shipment_emission();

-- ---------------------------------------------------------------- the stock carries the footprint (D3, D5)

ALTER TABLE inventory.stock_movement
    ADD COLUMN unit_co2e numeric(18,6) CHECK (unit_co2e >= 0),
    ADD COLUMN co2e_kg   numeric(14,3);
COMMENT ON COLUMN inventory.stock_movement.unit_co2e IS
    'Pegada por unidade (kg CO2e): dada na entrada da compra e da produção; nas demais, a média do estoque (spec 071)';
ALTER TABLE inventory.item_cost
    ADD COLUMN co2e_kg  numeric(16,3) NOT NULL DEFAULT 0,
    ADD COLUMN avg_co2e numeric(18,6);
ALTER TABLE production.work_order ADD COLUMN co2e_delivered_kg numeric(14,3) NOT NULL DEFAULT 0;

CREATE OR REPLACE FUNCTION inventory.movement_defaults() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.reason := COALESCE(NEW.reason, CASE WHEN NEW.quantity > 0 THEN 'adjustment_in' ELSE 'adjustment_out' END);
    IF NEW.quantity < 0 AND NEW.reason <> 'purchase_return' THEN
        NEW.unit_cost := NULL;     -- an outgoing movement leaves at the average (a return to the supplier: at its price)
    END IF;
    IF NEW.quantity < 0 OR NEW.reason NOT IN ('purchase', 'production_receipt') THEN
        NEW.unit_co2e := NULL;     -- only a purchase and a finished good bring their own footprint; the rest, the average
    END IF;
    NEW.value := NULL;
    NEW.co2e_kg := NULL;
    NEW.entry_id := NULL;
    RETURN NEW;
END $$;

-- The valuation of spec 038, carrying the footprint in the same writes (one per item and one for all the movements).
-- A purchase or finished good without a footprint enters at the average (like the rest of the stock); with no
-- footprint anywhere, the carbon columns stay empty.
CREATE OR REPLACE FUNCTION inventory.value_movements(p_ids bigint[]) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    m record;
    v_pid integer;
    v_qty numeric; v_val numeric; v_avg numeric;
    v_cq numeric; v_cavg numeric;
    v_cost numeric; v_value numeric;
    v_uc numeric; v_ckg numeric;
    ids bigint[] := '{}'; costs numeric[] := '{}'; vals numeric[] := '{}'; ucs numeric[] := '{}'; ckgs numeric[] := '{}';
BEGIN
    FOR m IN SELECT id, product_id, quantity, reason, unit_cost, unit_co2e FROM inventory.stock_movement
             WHERE id = ANY(p_ids) AND value IS NULL ORDER BY product_id, id LOOP
        IF v_pid IS DISTINCT FROM m.product_id THEN
            IF v_pid IS NOT NULL THEN
                UPDATE inventory.item_cost SET quantity = v_qty, value = v_val, avg_cost = v_avg, co2e_kg = v_cq,
                       avg_co2e = v_cavg, updated_at = now()
                 WHERE product_id = v_pid;
            END IF;
            v_pid := m.product_id;
            INSERT INTO inventory.item_cost (product_id) VALUES (v_pid) ON CONFLICT DO NOTHING;
            SELECT quantity, value, avg_cost, co2e_kg, avg_co2e INTO v_qty, v_val, v_avg, v_cq, v_cavg
              FROM inventory.item_cost WHERE product_id = v_pid FOR UPDATE;
        END IF;
        IF m.reason = 'transfer' THEN
            v_cost := COALESCE(v_avg, inventory.fallback_cost(m.product_id));
            v_value := round(m.quantity * v_cost, 2);
            v_uc := v_cavg;
            v_ckg := round(m.quantity * v_uc, 3);
        ELSIF m.quantity > 0 THEN
            v_cost := COALESCE(m.unit_cost, v_avg, inventory.fallback_cost(m.product_id));
            v_value := round(m.quantity * v_cost, 2);
            v_uc := COALESCE(m.unit_co2e, v_cavg);
            v_ckg := round(m.quantity * v_uc, 3);
            -- The first footprint of an item: the stock already there is taken as alike (the average's own premise).
            IF v_cavg IS NULL AND v_uc IS NOT NULL AND v_qty > 0 THEN
                v_cq := round(v_qty * v_uc, 3);
            END IF;
            v_qty := v_qty + m.quantity;
            v_val := v_val + v_value;
            v_avg := CASE WHEN v_qty > 0 THEN round(v_val / v_qty, 6) ELSE COALESCE(v_avg, v_cost) END;
            IF v_uc IS NOT NULL THEN
                v_cq := v_cq + v_ckg;
                v_cavg := CASE WHEN v_qty > 0 THEN round(v_cq / v_qty, 6) ELSE v_uc END;
            END IF;
        ELSE
            v_cost := COALESCE(CASE WHEN m.reason = 'purchase_return' THEN m.unit_cost END, v_avg,
                               inventory.fallback_cost(m.product_id));
            v_value := CASE WHEN v_qty + m.quantity = 0 THEN -v_val ELSE round(m.quantity * v_cost, 2) END;
            v_uc := v_cavg;
            v_ckg := CASE WHEN v_uc IS NULL THEN NULL WHEN v_qty + m.quantity = 0 THEN -v_cq
                          ELSE round(m.quantity * v_uc, 3) END;
            v_qty := v_qty + m.quantity;
            v_val := v_val + v_value;
            v_avg := CASE WHEN m.reason = 'purchase_return' AND v_qty > 0 THEN round(v_val / v_qty, 6) ELSE COALESCE(v_avg, v_cost) END;
            IF v_ckg IS NOT NULL THEN
                v_cq := v_cq + v_ckg;
            END IF;
        END IF;
        ids := ids || m.id; costs := costs || round(v_cost, 6); vals := vals || v_value;
        ucs := ucs || round(v_uc, 6); ckgs := ckgs || v_ckg;
    END LOOP;
    IF v_pid IS NOT NULL THEN
        UPDATE inventory.item_cost SET quantity = v_qty, value = v_val, avg_cost = v_avg, co2e_kg = v_cq, avg_co2e = v_cavg,
               updated_at = now() WHERE product_id = v_pid;
        UPDATE inventory.stock_movement s SET unit_cost = x.c, value = x.v, unit_co2e = x.uc, co2e_kg = x.ck
          FROM unnest(ids, costs, vals, ucs, ckgs) AS x(id, c, v, uc, ck) WHERE s.id = x.id;
    END IF;
END $$;

-- What a work order has gathered and not yet passed to the finished good: the footprint of the components issued
-- (carried) plus the energy and fuel of its reports (emitted), minus what the deliveries already took.
CREATE FUNCTION carbon.order_pending(p_order integer) RETURNS numeric LANGUAGE sql STABLE AS $$
    SELECT COALESCE((SELECT -sum(m.co2e_kg) FROM inventory.stock_movement m
                      WHERE m.document = 'OP-' || o.number AND m.reason = 'production_issue'), 0)
         + COALESCE((SELECT sum(COALESCE(r.energy_kg, 0) + COALESCE(r.fuel_kg, 0)) FROM production.operation_report r
                      WHERE r.order_id = o.id), 0)
         - o.co2e_delivered_kg
      FROM production.work_order o WHERE o.id = p_order
$$;

-- Closing an order: what it gathered after the last delivery goes to the item's stock (like the cost variance) and is
-- marked as delivered in the same call, so it is never carried twice. One write per table, only when there is a rest.
CREATE FUNCTION carbon.close_order_rest(p_order integer) RETURNS numeric
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE v_rest numeric; v_product integer; v_status text; v_project integer;
BEGIN
    SELECT product_id, status, project_id INTO v_product, v_status, v_project FROM production.work_order WHERE id = p_order FOR UPDATE;
    IF v_status IS DISTINCT FROM 'completed' OR v_project IS NOT NULL THEN
        RETURN 0;
    END IF;
    v_rest := COALESCE(carbon.order_pending(p_order), 0);
    IF v_rest = 0 THEN
        RETURN 0;
    END IF;
    UPDATE inventory.item_cost SET co2e_kg = co2e_kg + v_rest,
           avg_co2e = round((co2e_kg + v_rest) / quantity, 6), updated_at = now()
     WHERE product_id = v_product AND quantity > 0;
    UPDATE production.work_order SET co2e_delivered_kg = co2e_delivered_kg + v_rest WHERE id = p_order;
    RETURN v_rest;
END $$;

-- ---------------------------------------------------------------- totals by month, scope and item (D5, RNF-071-02)

-- category: goods (receipt, scope 3), energy (scope 2), fuel (scope 1), transport (scope 3). product_id 0 = none.
CREATE TABLE carbon.period_total (
    month      date NOT NULL CHECK (extract(day FROM month) = 1),
    category   text NOT NULL CHECK (category IN ('goods', 'energy', 'fuel', 'transport')),
    scope      smallint NOT NULL CHECK (scope IN (1, 2, 3)),
    product_id integer NOT NULL,
    co2e_kg    numeric(16,3) NOT NULL,
    facts      integer NOT NULL,
    PRIMARY KEY (month, category, product_id)
);
COMMENT ON TABLE carbon.period_total IS 'Emissões por mês, categoria, escopo e item — agregado incremental (spec 071, D5)';

-- What each category had at the last refresh: the time of the latest fact seen and, per month, the count and sum
-- written — a month is written again only when what it holds changed (P15).
CREATE TABLE carbon.refresh_state (
    category text PRIMARY KEY,
    upto_at  timestamptz,
    ran_at   timestamptz
);
INSERT INTO carbon.refresh_state (category) VALUES ('goods'), ('energy'), ('fuel'), ('transport');
CREATE TABLE carbon.month_state (
    month    date NOT NULL,
    category text NOT NULL,
    facts    integer NOT NULL,
    co2e_kg  numeric(16,3) NOT NULL,
    PRIMARY KEY (month, category)
);

-- The facts of a category in some months, grouped by month and item.
CREATE FUNCTION carbon.month_facts(p_category text, p_months date[])
RETURNS TABLE (month date, product_id integer, co2e_kg numeric, facts integer) LANGUAGE sql STABLE AS $$
    SELECT date_trunc('month', rc.received_at)::date, l.product_id, sum(rl.co2e_kg), count(*)::int
      FROM supply.receipt rc JOIN supply.receipt_line rl ON rl.receipt_id = rc.id
      JOIN supply.purchase_order_line l ON l.order_id = rc.order_id AND l.line = rl.order_line
     WHERE p_category = 'goods' AND rl.co2e_kg IS NOT NULL
       AND rc.received_at >= (SELECT min(x) FROM unnest(p_months) x)
       AND date_trunc('month', rc.received_at)::date = ANY(p_months)
     GROUP BY 1, 2
    UNION ALL
    SELECT date_trunc('month', r.reported_at)::date, o.product_id,
           sum(CASE p_category WHEN 'energy' THEN r.energy_kg ELSE r.fuel_kg END), count(*)::int
      FROM production.operation_report r JOIN production.work_order o ON o.id = r.order_id
     WHERE p_category IN ('energy', 'fuel')
       AND (CASE p_category WHEN 'energy' THEN r.energy_kg ELSE r.fuel_kg END) IS NOT NULL
       AND r.reported_at >= (SELECT min(x) FROM unnest(p_months) x)
       AND date_trunc('month', r.reported_at)::date = ANY(p_months)
     GROUP BY 1, 2
    UNION ALL
    SELECT date_trunc('month', s.shipped_at)::date, 0, sum(s.co2e_kg), count(*)::int
      FROM logistics.shipment s
     WHERE p_category = 'transport' AND s.co2e_kg IS NOT NULL AND s.shipped_at IS NOT NULL
       AND s.status NOT IN ('cancelled')
       AND s.shipped_at >= (SELECT min(x) FROM unnest(p_months) x)
       AND date_trunc('month', s.shipped_at)::date = ANY(p_months)
     GROUP BY 1, 2
$$;

-- Rewrites the given months of a category when what they hold changed; returns the months written.
CREATE FUNCTION carbon.rewrite_months(p_category text, p_months date[]) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_scope smallint := CASE p_category WHEN 'energy' THEN 2 WHEN 'fuel' THEN 1 ELSE 3 END;
    v_written integer := 0;
    mo record;
BEGIN
    IF p_months IS NULL OR cardinality(p_months) = 0 THEN
        RETURN 0;
    END IF;
    IF to_regclass('pg_temp.carbon_facts') IS NULL THEN
        CREATE TEMP TABLE carbon_facts (month date, product_id integer, co2e_kg numeric, facts integer) ON COMMIT DROP;
    ELSE
        TRUNCATE carbon_facts;
    END IF;
    INSERT INTO carbon_facts SELECT * FROM carbon.month_facts(p_category, p_months);
    FOR mo IN SELECT m AS month, COALESCE(sum(f.facts), 0)::int AS facts, COALESCE(sum(f.co2e_kg), 0) AS kg
                FROM unnest(p_months) m LEFT JOIN carbon_facts f ON f.month = m GROUP BY m LOOP
        IF EXISTS (SELECT 1 FROM carbon.month_state s WHERE s.month = mo.month AND s.category = p_category
                      AND s.facts = mo.facts AND s.co2e_kg = mo.kg) THEN
            CONTINUE;
        END IF;
        DELETE FROM carbon.period_total WHERE month = mo.month AND category = p_category;
        INSERT INTO carbon.period_total (month, category, scope, product_id, co2e_kg, facts)
        SELECT f.month, p_category, v_scope, f.product_id, f.co2e_kg, f.facts FROM carbon_facts f WHERE f.month = mo.month;
        INSERT INTO carbon.month_state (month, category, facts, co2e_kg) VALUES (mo.month, p_category, mo.facts, mo.kg)
        ON CONFLICT (month, category) DO UPDATE SET facts = EXCLUDED.facts, co2e_kg = EXCLUDED.co2e_kg;
        v_written := v_written + 1;
    END LOOP;
    RETURN v_written;
END $$;

-- The incremental refresh: only the months of the facts after the mark of each category, with a margin of 15 minutes
-- for transactions that committed after a later one (the time of a fact is the start of its transaction). A month is
-- read again in that margin but written only when what it holds changed: nothing new, nothing written.
CREATE FUNCTION carbon.refresh() RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    st record;
    v_months date[];
    v_upto_at timestamptz;
    v_since timestamptz;
    v_out jsonb := '{}';
    v_n integer;
BEGIN
    IF NOT pg_try_advisory_xact_lock(hashtext('ana.carbon.refresh')) THEN
        RETURN jsonb_build_object('status', 'already_running');
    END IF;
    FOR st IN SELECT * FROM carbon.refresh_state ORDER BY category FOR UPDATE LOOP
        v_months := NULL; v_upto_at := NULL;
        v_since := COALESCE(st.upto_at - interval '15 minutes', '-infinity');
        IF st.category = 'goods' THEN
            SELECT array_agg(DISTINCT date_trunc('month', rc.received_at)::date), max(rc.received_at) INTO v_months, v_upto_at
              FROM supply.receipt rc WHERE rc.received_at > v_since;
        ELSIF st.category IN ('energy', 'fuel') THEN
            SELECT array_agg(DISTINCT date_trunc('month', r.reported_at)::date), max(r.reported_at) INTO v_months, v_upto_at
              FROM production.operation_report r WHERE r.reported_at > v_since;
        ELSE
            SELECT array_agg(DISTINCT date_trunc('month', s.shipped_at)::date), max(s.shipped_at) INTO v_months, v_upto_at
              FROM logistics.shipment s WHERE s.shipped_at > v_since;
        END IF;
        IF v_months IS NULL THEN
            CONTINUE;
        END IF;
        v_n := carbon.rewrite_months(st.category, v_months);
        IF v_upto_at > st.upto_at OR st.upto_at IS NULL THEN
            UPDATE carbon.refresh_state SET upto_at = v_upto_at, ran_at = now() WHERE category = st.category;
        END IF;
        IF v_n > 0 THEN
            v_out := v_out || jsonb_build_object(st.category, v_n);
        END IF;
    END LOOP;
    RETURN jsonb_build_object('status', CASE WHEN v_out = '{}' THEN 'unchanged' ELSE 'written' END, 'months', v_out);
END $$;

-- ---------------------------------------------------------------- recalculating the past (T-071-09, CA-071-07)

CREATE TABLE carbon.recalculation (
    id         bigserial PRIMARY KEY,
    date_from  date NOT NULL,
    date_to    date NOT NULL,
    before_kg  jsonb NOT NULL,
    after_kg   jsonb NOT NULL,
    facts      integer NOT NULL,
    reason     text NOT NULL CHECK (length(btrim(reason)) >= 3),
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (date_to >= date_from)
);

-- Each fact of the period with what it has and what the factors of today's table give it for its date.
CREATE FUNCTION carbon.recalc_preview(p_from date, p_to date)
RETURNS TABLE (category text, fact text, product_id integer, old_kg numeric, new_kg numeric,
               new_factor bigint, new_declaration bigint, fact_date date) LANGUAGE sql STABLE AS $$
    SELECT 'goods', rl.receipt_id || '/' || rl.order_line, l.product_id, rl.co2e_kg,
           round(rl.quantity * i.kg_per_unit, 3),
           CASE WHEN i.kg_per_unit IS NOT NULL THEN i.factor_id END,
           CASE WHEN i.kg_per_unit IS NOT NULL THEN i.declaration_id END, rc.received_at::date
      FROM supply.receipt rc JOIN supply.receipt_line rl ON rl.receipt_id = rc.id
      JOIN supply.purchase_order o ON o.id = rc.order_id
      JOIN supply.purchase_order_line l ON l.order_id = o.id AND l.line = rl.order_line
      CROSS JOIN LATERAL carbon.item_intensity(l.product_id, o.supplier_id, rc.received_at::date, rl.price) i
     WHERE rc.received_at >= p_from AND rc.received_at < p_to + 1
    UNION ALL
    SELECT 'energy', r.id::text, o.product_id, r.energy_kg, e.energy_kg, e.energy_factor, NULL, r.reported_at::date
      FROM production.operation_report r JOIN production.work_order o ON o.id = r.order_id
      CROSS JOIN LATERAL carbon.operation_emission(r.order_id, r.seq, r.hours, r.reported_at::date) e
     WHERE r.reported_at >= p_from AND r.reported_at < p_to + 1
    UNION ALL
    SELECT 'fuel', r.id::text, o.product_id, r.fuel_kg, e.fuel_kg, e.fuel_factor, NULL, r.reported_at::date
      FROM production.operation_report r JOIN production.work_order o ON o.id = r.order_id
      CROSS JOIN LATERAL carbon.operation_emission(r.order_id, r.seq, r.hours, r.reported_at::date) e
     WHERE r.reported_at >= p_from AND r.reported_at < p_to + 1
    UNION ALL
    SELECT 'transport', s.id::text, 0, s.co2e_kg, t.co2e_kg, t.factor_id, NULL, s.shipped_at::date
      FROM logistics.shipment s
      CROSS JOIN LATERAL carbon.transport_emission(s.carrier_id, s.weight_kg, s.distance_km, s.shipped_at::date) t
     WHERE s.shipped_at >= p_from AND s.shipped_at < p_to + 1
$$;

-- Applies it: one statement per source, then the months again. The footprint already carried by the stock is not
-- redone (what left, left); the preview says so.
CREATE FUNCTION carbon.recalc_apply(p_from date, p_to date, p_reason text, p_user text) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    v_before jsonb; v_after jsonb; v_n integer; v_months date[]; c text;
BEGIN
    IF NOT carbon.can_manage(p_user) OR p_user IS DISTINCT FROM COALESCE(NULLIF(current_setting('ana.username', true), ''), p_user) THEN
        RAISE EXCEPTION 'FORBIDDEN: recalcular emissões é do grupo Emissões' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF length(btrim(COALESCE(p_reason, ''))) < 3 THEN
        RAISE EXCEPTION 'CARBON_RECALC: diga o motivo do recálculo' USING ERRCODE = 'check_violation';
    END IF;
    IF p_to < p_from OR p_to - p_from > 3660 THEN
        RAISE EXCEPTION 'CARBON_RECALC: período inválido (até 10 anos)' USING ERRCODE = 'check_violation';
    END IF;
    IF to_regclass('pg_temp.carbon_recalc') IS NOT NULL THEN
        DROP TABLE carbon_recalc;
    END IF;
    CREATE TEMP TABLE carbon_recalc ON COMMIT DROP AS SELECT * FROM carbon.recalc_preview(p_from, p_to);
    SELECT COALESCE(jsonb_object_agg(category, o), '{}'), COALESCE(jsonb_object_agg(category, n), '{}') INTO v_before, v_after
      FROM (SELECT category, COALESCE(sum(old_kg), 0) AS o, COALESCE(sum(new_kg), 0) AS n FROM carbon_recalc GROUP BY 1) x;
    SELECT count(*) INTO v_n FROM carbon_recalc WHERE old_kg IS DISTINCT FROM new_kg;
    UPDATE supply.receipt_line rl SET co2e_kg = x.new_kg, co2e_factor = x.new_factor, co2e_declaration = x.new_declaration
      FROM carbon_recalc x WHERE x.category = 'goods' AND x.fact = rl.receipt_id || '/' || rl.order_line
       AND (rl.co2e_kg, rl.co2e_factor, rl.co2e_declaration) IS DISTINCT FROM (x.new_kg, x.new_factor, x.new_declaration);
    UPDATE production.operation_report r SET energy_kg = x.new_kg, energy_factor = x.new_factor
      FROM carbon_recalc x WHERE x.category = 'energy' AND x.fact = r.id::text
       AND (r.energy_kg, r.energy_factor) IS DISTINCT FROM (x.new_kg, x.new_factor);
    UPDATE production.operation_report r SET fuel_kg = x.new_kg, fuel_factor = x.new_factor
      FROM carbon_recalc x WHERE x.category = 'fuel' AND x.fact = r.id::text
       AND (r.fuel_kg, r.fuel_factor) IS DISTINCT FROM (x.new_kg, x.new_factor);
    -- The shipment trigger only fires on carrier, weight and distance: setting the result does not recompute it.
    UPDATE logistics.shipment s SET co2e_kg = x.new_kg, co2e_factor = x.new_factor
      FROM carbon_recalc x WHERE x.category = 'transport' AND x.fact = s.id::text
       AND (s.co2e_kg, s.co2e_factor) IS DISTINCT FROM (x.new_kg, x.new_factor);
    FOREACH c IN ARRAY ARRAY['goods', 'energy', 'fuel', 'transport'] LOOP
        SELECT array_agg(DISTINCT date_trunc('month', fact_date)::date) INTO v_months FROM carbon_recalc
         WHERE category = c AND old_kg IS DISTINCT FROM new_kg;
        PERFORM carbon.rewrite_months(c, v_months);
    END LOOP;
    INSERT INTO carbon.recalculation (date_from, date_to, before_kg, after_kg, facts, reason, created_by)
    VALUES (p_from, p_to, v_before, v_after, v_n, p_reason, p_user);
    RETURN jsonb_build_object('before', v_before, 'after', v_after, 'facts', v_n);
END $$;

-- ---------------------------------------------------------------- access

CREATE FUNCTION carbon.can_manage(p_user text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM ana_system.app_user u WHERE u.username = p_user AND u.active
                    AND (u.role = 'admin' OR EXISTS (SELECT 1 FROM ana_system.user_group g
                                                     WHERE g.username = u.username AND g.group_name = 'carbon')))
$$;
REVOKE ALL ON FUNCTION carbon.can_manage(text) FROM PUBLIC;

INSERT INTO ana_system.access_group (name, description, program_patterns)
VALUES ('carbon', 'Emissões: fatores de emissão, importação, ajuste e recálculo do passado', ARRAY['carbon.*'])
ON CONFLICT (name) DO NOTHING;

-- D10: a space of the home panel for who answers for the emissions; its block is added once by the seed (spec 048).
INSERT INTO ana_system.home_space (name, description, position, access_groups, updated_by)
SELECT 'Emissões', 'Emissões do mês por escopo, a tendência de 12 meses e o que mais emite.', 20, ARRAY['carbon'], 'ana'
 WHERE NOT EXISTS (SELECT 1 FROM ana_system.home_space WHERE lower(btrim(name)) = 'emissões');

GRANT USAGE ON SCHEMA carbon TO ana_exec, ana_read;
GRANT SELECT ON ALL TABLES IN SCHEMA carbon TO ana_exec, ana_read;
GRANT INSERT ON carbon.factor, carbon.factor_change TO ana_exec;
GRANT UPDATE (valid_to) ON carbon.factor TO ana_exec;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA carbon TO ana_exec;
GRANT EXECUTE ON FUNCTION carbon.enabled(), carbon.factor_at(text, text, date, text),
    carbon.item_intensity(integer, integer, date, numeric), carbon.operation_emission(integer, smallint, numeric, date),
    carbon.transport_emission(integer, numeric, numeric, date), carbon.order_pending(integer),
    carbon.month_facts(text, date[]), carbon.recalc_preview(date, date) TO ana_exec, ana_read;
GRANT EXECUTE ON FUNCTION carbon.refresh(), carbon.can_manage(text), carbon.rewrite_months(text, date[]),
    carbon.close_order_rest(integer),
    carbon.recalc_apply(date, date, text, text) TO ana_exec;
REVOKE EXECUTE ON FUNCTION carbon.refresh(), carbon.rewrite_months(text, date[]), carbon.recalc_apply(date, date, text, text),
    carbon.close_order_rest(integer) FROM PUBLIC;
