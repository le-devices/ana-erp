-- 094 — Pricing (spec 078, T-078-01, D1–D6, D9; plan §2).
--
-- The price is data: a scheme (the lines from the starting price to the total), components (what each line is and
-- how it calculates) and pricing rules (value, percent, brackets or a closed formula, with validity and criteria),
-- chosen like the tax rules — the most specific in force wins, a tie is an error said on the screen (rules.choice,
-- shared with the tax engine). Nothing changes for whoever configures nothing: with no rule, the list price is the
-- item's price, as today.
CREATE SCHEMA pricing;

CREATE TABLE pricing.component (
    code        text PRIMARY KEY CHECK (code ~ '^[a-z][a-z0-9_]{1,40}$'),
    name        text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 80),
    kind        text NOT NULL CHECK (kind IN ('price', 'discount', 'surcharge', 'freight', 'financial', 'tax')),
    -- fixed (per line), per_unit, percent (of the line's base), bracket, formula, external (another engine: the
    -- payment term, the tax engine — never typed here)
    calc        text NOT NULL CHECK (calc IN ('fixed', 'per_unit', 'percent', 'bracket', 'formula', 'external')),
    search      jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(search) = 'array'),   -- the order the screen explains
    decimals    integer NOT NULL DEFAULT 2 CHECK (decimals BETWEEN 0 AND 6),
    role        text,                                -- accounting role (finance.default_account), when it has one
    description text NOT NULL DEFAULT '' CHECK (length(description) <= 400),
    created_by  text NOT NULL DEFAULT 'ana'
);

CREATE TABLE pricing.scheme (
    id          bigserial PRIMARY KEY,
    code        text NOT NULL CHECK (code ~ '^[a-z][a-z0-9_]{1,40}$'),
    version     integer NOT NULL DEFAULT 1 CHECK (version > 0),
    name        text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 120),
    side        text NOT NULL CHECK (side IN ('sales', 'purchase')),
    criteria    jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(criteria) = 'object'),
    -- [{step, component, base: "price" | "subtotal" | [steps], sign: add | subtract | inform, required, editable,
    --   max_manual_pct, label}]
    lines       jsonb NOT NULL CHECK (jsonb_typeof(lines) = 'array' AND jsonb_array_length(lines) BETWEEN 1 AND 40),
    valid_from  date NOT NULL DEFAULT DATE '2000-01-01',
    valid_to    date,
    status      text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'retired')),
    created_by  text NOT NULL DEFAULT 'ana',
    created_at  timestamptz NOT NULL DEFAULT now(),
    UNIQUE (code, version),
    CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

CREATE TABLE pricing.rule (
    id          bigserial PRIMARY KEY,
    component   text NOT NULL REFERENCES pricing.component(code) ON UPDATE CASCADE,
    name        text NOT NULL CHECK (length(name) BETWEEN 2 AND 200),
    criteria    jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(criteria) = 'object'),
    value       numeric(18,6),                       -- money (fixed, per_unit) or percent
    brackets    jsonb CHECK (brackets IS NULL OR jsonb_typeof(brackets) = 'array'),   -- [{from, value}], ascending
    formula     text CHECK (formula IS NULL OR length(formula) <= 2000),
    currency    text NOT NULL DEFAULT 'BRL' CHECK (currency ~ '^[A-Z]{3}$'),
    valid_from  date NOT NULL,
    valid_to    date,
    status      text NOT NULL DEFAULT 'active' CHECK (status IN ('draft', 'active', 'retired')),
    version     integer NOT NULL DEFAULT 1,
    reason      text,
    -- A change above the company's limit waits as a draft batch for a second person (D5, four eyes); ends_rule:
    -- the rule this one replaces (its validity ends the day before this one starts, when the batch is approved).
    batch       uuid,
    ends_rule   bigint REFERENCES pricing.rule(id),
    approved_by text,
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK ((value IS NOT NULL)::int + (brackets IS NOT NULL)::int + (formula IS NOT NULL)::int = 1),
    CHECK (approved_by IS NULL OR approved_by <> created_by)
);
CREATE INDEX pricing_rule_batch_idx ON pricing.rule (batch) WHERE batch IS NOT NULL;
CREATE INDEX pricing_rule_component_idx ON pricing.rule (component, status);
CREATE INDEX pricing_rule_item_idx ON pricing.rule ((criteria ->> 'item.code')) WHERE criteria ? 'item.code';

CREATE TABLE pricing.test_case (
    id          bigserial PRIMARY KEY,
    name        text NOT NULL CHECK (length(btrim(name)) BETWEEN 3 AND 200),
    document    jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'),
    expected    jsonb NOT NULL CHECK (jsonb_typeof(expected) = 'object'),   -- {total?, lines: [{net_price?, total?}]}
    created_by  text NOT NULL,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- The manual discount each group may give (the highest of a person's groups); none: the company value.
CREATE TABLE pricing.discount_limit (
    group_name  text PRIMARY KEY REFERENCES ana_system.access_group(name) ON UPDATE CASCADE ON DELETE CASCADE,
    max_pct     numeric(6,2) NOT NULL CHECK (max_pct BETWEEN 0 AND 100),
    updated_by  text NOT NULL,
    updated_at  timestamptz NOT NULL DEFAULT now()
);

-- Version of the pricing data: the engine's cache is invalidated when it changes (RNF-078-01).
CREATE TABLE pricing.state (
    id      boolean PRIMARY KEY DEFAULT true CHECK (id),
    version bigint NOT NULL DEFAULT 1
);
INSERT INTO pricing.state DEFAULT VALUES;
CREATE FUNCTION pricing.bump() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    UPDATE pricing.state SET version = version + 1;
    RETURN NULL;
END $$;
DO $$
DECLARE t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['component', 'scheme', 'rule', 'discount_limit'] LOOP
        EXECUTE format('CREATE TRIGGER %I AFTER INSERT OR UPDATE OR DELETE ON pricing.%I FOR EACH STATEMENT EXECUTE FUNCTION pricing.bump()',
                       t || '_bump', t);
    END LOOP;
END $$;

-- On the order: the starting price, what was applied (each line with its rule and version), the approval of a
-- discount above the limit (D6). The line's `price` keeps the net unit price: everything that reads the order
-- (invoice, scenarios, simulation) stays right.
ALTER TABLE sales.sales_order_item ADD COLUMN list_price numeric(14,2), ADD COLUMN pricing jsonb
    CHECK (pricing IS NULL OR jsonb_typeof(pricing) = 'object');
ALTER TABLE sales.sales_order ADD COLUMN pricing_scheme text, ADD COLUMN pricing_version integer,
    ADD COLUMN price_approval text NOT NULL DEFAULT 'none' CHECK (price_approval IN ('none', 'pending', 'approved', 'rejected'));
CREATE INDEX sales_order_price_approval_idx ON sales.sales_order (price_approval) WHERE price_approval = 'pending';

-- The discount given has its own role (a reduction of revenue, next to the returns): declared now, used when the
-- discount is posted apart from the net price (the line keeps the net price in phase 1).
INSERT INTO finance.account (code, description, nature, postable, cost_center_policy) VALUES
    ('4.1.8', 'Descontos concedidos', 'revenue', true, 'required')
ON CONFLICT DO NOTHING;
INSERT INTO finance.default_account (key, account, description) VALUES
    ('sales_discounts', '4.1.8', 'Descontos concedidos (redução da receita)')
ON CONFLICT DO NOTHING;

-- The components the product delivers (a new one is data: a row here, and rules).
INSERT INTO pricing.component (code, name, kind, calc, search, decimals, role, description) VALUES
('list_price', 'Preço de tabela', 'price', 'per_unit',
 '["party.id + item.code", "party.group + item.code", "doc.price_list + item.code", "item.code"]', 2, NULL,
 'O preço de partida; sem regra, o preço do cadastro do item'),
('customer_discount', 'Desconto do cliente', 'discount', 'percent', '["party.id", "party.group"]', 2, 'sales_discounts',
 'Desconto combinado com o cliente ou com o grupo dele'),
('item_discount', 'Desconto do item', 'discount', 'percent', '["party.id + item.code", "item.code", "item.group"]', 2,
 'sales_discounts', 'Desconto de um item ou de um grupo de itens'),
('quantity_discount', 'Desconto por quantidade', 'discount', 'bracket', '["item.code", "item.group", "(todos)"]', 2,
 'sales_discounts', 'Desconto por faixa de quantidade da linha'),
('manual', 'Ajuste no pedido', 'discount', 'external', '[]', 2, 'sales_discounts',
 'O que a pessoa muda no pedido, dentro do limite dela; acima, com aprovação'),
('freight', 'Frete', 'freight', 'percent', '["doc.region", "(todos)"]', 2, 'freight_revenue',
 'Frete estimado no pedido; na fatura vale o frete cobrado na expedição quando houver'),
('financial', 'Acréscimo financeiro', 'financial', 'external', '[]', 2, NULL,
 'Da condição de pagamento (onde se configura o percentual); a fatura o aplica uma vez'),
('taxes', 'Impostos', 'tax', 'external', '[]', 2, NULL, 'Pelo motor de impostos (spec 049); só informa no pedido');

INSERT INTO pricing.scheme (code, name, side, lines, status) VALUES
('venda_padrao', 'Venda — padrão do produto', 'sales',
 '[{"step":10,"component":"list_price","base":"price","sign":"add","required":true,"editable":false},
   {"step":20,"component":"customer_discount","base":"price","sign":"subtract"},
   {"step":30,"component":"item_discount","base":"price","sign":"subtract"},
   {"step":40,"component":"quantity_discount","base":"price","sign":"subtract"},
   {"step":50,"component":"manual","base":"subtotal","sign":"subtract","editable":true,"max_manual_pct":100},
   {"step":60,"component":"freight","base":"subtotal","sign":"inform"},
   {"step":70,"component":"financial","base":"subtotal","sign":"inform"},
   {"step":80,"component":"taxes","base":"subtotal","sign":"inform"}]', 'active');

-- Company values (spec 065): the manual discount with no group, the minimum margin and who approves.
INSERT INTO ana_system.company_value (name, description, area, value_type, created_by) VALUES
('comercial.desconto_maximo', 'Desconto manual máximo no pedido para quem não tem limite pelo grupo (%)', 'comercial', 'decimal', 'ana'),
('comercial.margem_minima', 'Margem mínima do pedido sobre a receita (%); abaixo dela o pedido avisa', 'comercial', 'decimal', 'ana'),
('comercial.margem_minima_bloqueia', 'Margem abaixo da mínima pede aprovação (em vez de só avisar)', 'comercial', 'boolean', 'ana'),
('comercial.aprovadores_desconto', 'Grupo de acesso que aprova desconto acima do limite e margem abaixo da mínima', 'comercial', 'text', 'ana'),
('comercial.reajuste_quatro_olhos', 'Reajuste de preço em lote acima deste percentual pede outra pessoa (%)', 'comercial', 'decimal', 'ana')
ON CONFLICT (name) DO NOTHING;
INSERT INTO ana_system.company_value_version (name, valid_from, content, requested_by)
SELECT v.name, DATE '2000-01-01', v.content::jsonb, 'ana'
  FROM (VALUES ('comercial.desconto_maximo', '100'), ('comercial.margem_minima', '0'),
               ('comercial.margem_minima_bloqueia', 'false'), ('comercial.aprovadores_desconto', '"pricing"'),
               ('comercial.reajuste_quatro_olhos', '10')) AS v(name, content)
 WHERE NOT EXISTS (SELECT 1 FROM ana_system.company_value_version w WHERE w.name = v.name);

-- Who keeps prices (rules, schemes, reajustes) besides administrators: like the "tax" group of spec 049.
INSERT INTO ana_system.access_group (name, description, program_patterns)
VALUES ('pricing', 'Preços: tabelas, regras, esquemas, reajustes e aprovação de desconto', ARRAY['pricing.*'])
ON CONFLICT DO NOTHING;

-- Programs never read ana_system (P10): one narrow answer — may this person keep prices, and their discount limit.
CREATE FUNCTION pricing.can_change(p_user text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM ana_system.app_user u WHERE u.username = p_user AND u.active
                    AND (u.role = 'admin' OR EXISTS (SELECT 1 FROM ana_system.user_group g
                                                     WHERE g.username = u.username AND g.group_name = 'pricing')))
$$;
CREATE FUNCTION pricing.discount_limit_of(p_user text) RETURNS numeric LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT CASE WHEN EXISTS (SELECT 1 FROM ana_system.app_user u WHERE u.username = p_user AND u.role = 'admin') THEN 100
                ELSE (SELECT max(l.max_pct) FROM pricing.discount_limit l JOIN ana_system.user_group g
                       ON g.group_name = l.group_name WHERE g.username = p_user) END
$$;
CREATE FUNCTION pricing.in_group(p_user text, p_group text) RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT EXISTS (SELECT 1 FROM ana_system.app_user u WHERE u.username = p_user AND u.active AND u.role = 'admin')
        OR EXISTS (SELECT 1 FROM ana_system.user_group g WHERE g.username = p_user AND g.group_name = p_group)
$$;
REVOKE ALL ON FUNCTION pricing.can_change(text), pricing.discount_limit_of(text), pricing.in_group(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION pricing.can_change(text), pricing.discount_limit_of(text), pricing.in_group(text, text) TO ana_exec;

GRANT USAGE ON SCHEMA pricing TO ana_exec, ana_read;
GRANT SELECT ON ALL TABLES IN SCHEMA pricing TO ana_exec, ana_read;
GRANT INSERT, UPDATE, DELETE ON pricing.rule, pricing.scheme, pricing.test_case, pricing.discount_limit TO ana_exec;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA pricing TO ana_exec;

-- The customers' group the price rules may name (like the items' group of spec 041).
ALTER TABLE base.party ADD COLUMN price_group text CHECK (price_group IS NULL OR price_group ~ '^[A-Z0-9_-]{1,30}$');
CREATE INDEX party_price_group_idx ON base.party (price_group) WHERE price_group IS NOT NULL;
