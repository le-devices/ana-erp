-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 073 fase 1, etapa 2a (T-073-02, RF-073-03, D3, P21): the rubrics of the payroll are data, like the rules of the
-- tax engine (spec 049), and live the same life:
--   * a rubric has a code, a kind (earning, deduction, base or informative), the nature of the eSocial, the order in
--     which it is calculated, the bases it enters (INSS, IRRF, FGTS, union), the categories it applies to (criteria)
--     and closed formulas in the language of tax.formula, opened for the payroll (roots employee, contract, period and
--     variable; functions item, base and dependents);
--   * draft → active → retired; an active rubric never changes (a change is a copy with a new date) and a rubric
--     that was ever active is never removed: the payrolls calculated with it keep saying what they used;
--   * two active rubrics with the same code never overlap in time;
--   * the tables (INSS, IRRF, minimum wage…) stay in tax.table_row, with names that begin with payroll_: validity
--     without overlap and the package of origin already exist there.
-- Rubrics are law applied, not personal data: the SQL console (ana_read) may read them.
CREATE TABLE payroll.item (
    id           bigserial PRIMARY KEY,
    code         text NOT NULL CHECK (code ~ '^[A-Z][A-Z0-9_]{0,29}$'),
    name         text NOT NULL CHECK (length(name) BETWEEN 2 AND 120),
    kind         text NOT NULL CHECK (kind IN ('earning', 'deduction', 'base', 'informative')),
    nature       text CHECK (nature ~ '^[0-9]{4}$'),                       -- eSocial table 03
    sequence     integer NOT NULL DEFAULT 100 CHECK (sequence BETWEEN 0 AND 9999),
    incidences   text[] NOT NULL DEFAULT '{}' CHECK (incidences <@ ARRAY['inss', 'irrf', 'fgts', 'union']),
    criteria     jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(criteria) = 'object'),
    formulas     jsonb NOT NULL CHECK (jsonb_typeof(formulas) = 'array' AND jsonb_array_length(formulas) > 0),
    valid_from   date NOT NULL,
    valid_to     date,
    status       text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'retired')),
    version      integer NOT NULL DEFAULT 1,
    package      text,
    package_key  text,
    copied_from  bigint REFERENCES payroll.item(id),
    reason       text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   text NOT NULL,
    activated_at timestamptz,
    activated_by text,
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK (kind IN ('earning', 'deduction') OR incidences = '{}'),     -- only money paid or kept enters a base
    EXCLUDE USING gist (code WITH =, daterange(valid_from, valid_to, '[]') WITH &&) WHERE (status = 'active')
);
CREATE INDEX item_active_idx ON payroll.item (valid_from) WHERE status = 'active';
CREATE INDEX item_copied_from_idx ON payroll.item (copied_from);            -- removing a draft checks its copies
CREATE UNIQUE INDEX item_package_key_uk ON payroll.item (package, package_key, valid_from) WHERE package IS NOT NULL;
COMMENT ON TABLE payroll.item IS 'Rubricas da folha com vigência: tipo, natureza do eSocial, incidências, categorias e fórmulas';

CREATE FUNCTION payroll.item_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status = 'active' AND (NEW.code IS DISTINCT FROM OLD.code OR NEW.kind IS DISTINCT FROM OLD.kind
        OR NEW.nature IS DISTINCT FROM OLD.nature OR NEW.sequence IS DISTINCT FROM OLD.sequence
        OR NEW.incidences IS DISTINCT FROM OLD.incidences OR NEW.criteria IS DISTINCT FROM OLD.criteria
        OR NEW.formulas IS DISTINCT FROM OLD.formulas OR NEW.valid_from IS DISTINCT FROM OLD.valid_from
        OR NEW.status = 'draft') THEN
        RAISE EXCEPTION 'PAYROLL_ITEM_ACTIVE: rubrica % ativa não muda; copie com nova data', OLD.code USING ERRCODE = 'P0001';
    END IF;
    IF OLD.status = 'retired' AND NEW IS DISTINCT FROM OLD THEN
        RAISE EXCEPTION 'PAYROLL_ITEM_RETIRED: rubrica % retirada não muda', OLD.code USING ERRCODE = 'P0001';
    END IF;
    IF NEW.criteria IS DISTINCT FROM OLD.criteria OR NEW.formulas IS DISTINCT FROM OLD.formulas THEN
        NEW.version := OLD.version + 1;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER item_guard BEFORE UPDATE ON payroll.item FOR EACH ROW EXECUTE FUNCTION payroll.item_guard();

CREATE FUNCTION payroll.item_keep() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status <> 'draft' THEN
        RAISE EXCEPTION 'PAYROLL_ITEM_KEEP: rubrica % já usada não é apagada; retire-a', OLD.code USING ERRCODE = 'P0001';
    END IF;
    RETURN OLD;
END $$;
CREATE TRIGGER item_keep BEFORE DELETE ON payroll.item FOR EACH ROW EXECUTE FUNCTION payroll.item_keep();

GRANT SELECT ON payroll.item TO ana_exec, ana_read;
GRANT INSERT, UPDATE, DELETE ON payroll.item TO ana_exec;
GRANT USAGE ON SEQUENCE payroll.item_id_seq TO ana_exec;
