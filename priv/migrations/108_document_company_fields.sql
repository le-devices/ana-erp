-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 081 fase 2 (D7a, RF-081-07): the company's own fields also on the product's documents — sales order, purchase
-- order, project invoice, purchase receipt and bill. Defined as data (master.custom_field, spec 040), kept in the
-- document's `custom` column and checked by the database on every write: screen, API, routine or plain SQL.

-- ---------------------------------------------------------------- which records take the company's fields
DO $$
DECLARE c text;
BEGIN
    SELECT conname INTO c FROM pg_constraint
     WHERE conrelid = 'master.custom_field'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%entity%party%';
    EXECUTE format('ALTER TABLE master.custom_field DROP CONSTRAINT %I', c);
END $$;
ALTER TABLE master.custom_field ADD CONSTRAINT custom_field_entity_check
    CHECK (entity IN ('party', 'product', 'sales_order', 'purchase_order', 'project_invoice', 'purchase_receipt', 'bill'));
-- On a document, "required" depends on the case and is checked by the company's program at the extension point:
-- a new field never stops the product's routines.
ALTER TABLE master.custom_field ADD CONSTRAINT custom_field_document_optional
    CHECK (NOT required OR entity IN ('party', 'product'));

ALTER TABLE sales.sales_order ADD COLUMN custom jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(custom) = 'object');
ALTER TABLE supply.purchase_order ADD COLUMN custom jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(custom) = 'object');
ALTER TABLE projects.invoice ADD COLUMN custom jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(custom) = 'object');
ALTER TABLE supply.receipt ADD COLUMN custom jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(custom) = 'object');
ALTER TABLE finance.bill ADD COLUMN custom jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(custom) = 'object');

-- ---------------------------------------------------------------- the check (D7a)
-- Only the keys that change are checked: a value kept from a field deactivated later stays as it was.
CREATE FUNCTION master.check_custom(p_entity text, p_old jsonb, p_new jsonb) RETURNS void
LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
DECLARE
    k text;
    v jsonb;
    f record;
    t text;
    ok boolean;
BEGIN
    IF (SELECT count(*) FROM jsonb_object_keys(p_new)) > 50 THEN
        RAISE EXCEPTION 'CUSTOM_FIELD: no máximo 50 campos da empresa por registro' USING ERRCODE = 'check_violation';
    END IF;
    FOR k, v IN SELECT * FROM jsonb_each(p_new) LOOP
        CONTINUE WHEN p_old IS NOT NULL AND (p_old -> k) IS NOT DISTINCT FROM v;
        SELECT c.label, c.type, c.choices, c.active INTO f FROM master.custom_field c WHERE c.entity = p_entity AND c.name = k;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'CUSTOM_FIELD: % não é um campo da empresa deste registro', k USING ERRCODE = 'check_violation';
        END IF;
        CONTINUE WHEN jsonb_typeof(v) = 'null';
        IF NOT f.active THEN
            RAISE EXCEPTION 'CUSTOM_FIELD: %: campo desativado não recebe valor novo', f.label USING ERRCODE = 'check_violation';
        END IF;
        t := jsonb_typeof(v);
        ok := CASE f.type
            WHEN 'text' THEN t = 'string' AND length(v #>> '{}') <= 500
            WHEN 'int' THEN (t = 'number' AND (v #>> '{}') ~ '^-?\d{1,18}$')
                         OR (t = 'string' AND (v #>> '{}') ~ '^-?\d{1,18}$')
            WHEN 'decimal' THEN t IN ('number', 'string') AND (v #>> '{}') ~ '^-?\d{1,15}(\.\d{1,6})?$'
            WHEN 'bool' THEN t = 'boolean'
            WHEN 'date' THEN t = 'string' AND (v #>> '{}') ~ '^\d{4}-\d{2}-\d{2}$'
                         AND pg_input_is_valid(v #>> '{}', 'date')
            WHEN 'choice' THEN t = 'string' AND (v #>> '{}') = ANY (f.choices)
            ELSE false END;
        IF NOT ok THEN
            RAISE EXCEPTION 'CUSTOM_FIELD: %: %', f.label,
                CASE f.type WHEN 'text' THEN 'texto de até 500 caracteres'
                            WHEN 'int' THEN 'informe um número inteiro'
                            WHEN 'decimal' THEN 'informe um número (até 6 casas decimais)'
                            WHEN 'bool' THEN 'informe sim ou não'
                            WHEN 'date' THEN 'informe uma data válida'
                            WHEN 'choice' THEN 'escolha uma das opções: ' || array_to_string(f.choices, ', ')
                            ELSE 'tipo desconhecido' END
                USING ERRCODE = 'check_violation';
        END IF;
    END LOOP;
END $$;

-- TG_ARGV[0]: the entity of master.custom_field.
CREATE FUNCTION master.check_custom_row() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        PERFORM master.check_custom(TG_ARGV[0], NULL, NEW.custom);
    ELSIF NEW.custom IS DISTINCT FROM OLD.custom THEN
        PERFORM master.check_custom(TG_ARGV[0], OLD.custom, NEW.custom);
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER check_custom BEFORE INSERT OR UPDATE OF custom ON base.party
    FOR EACH ROW WHEN (NEW.custom <> '{}'::jsonb) EXECUTE FUNCTION master.check_custom_row('party');
CREATE TRIGGER check_custom BEFORE INSERT OR UPDATE OF custom ON base.product
    FOR EACH ROW WHEN (NEW.custom <> '{}'::jsonb) EXECUTE FUNCTION master.check_custom_row('product');
CREATE TRIGGER check_custom BEFORE INSERT OR UPDATE OF custom ON sales.sales_order
    FOR EACH ROW WHEN (NEW.custom <> '{}'::jsonb) EXECUTE FUNCTION master.check_custom_row('sales_order');
CREATE TRIGGER check_custom BEFORE INSERT OR UPDATE OF custom ON supply.purchase_order
    FOR EACH ROW WHEN (NEW.custom <> '{}'::jsonb) EXECUTE FUNCTION master.check_custom_row('purchase_order');
CREATE TRIGGER check_custom BEFORE INSERT OR UPDATE OF custom ON projects.invoice
    FOR EACH ROW WHEN (NEW.custom <> '{}'::jsonb) EXECUTE FUNCTION master.check_custom_row('project_invoice');
CREATE TRIGGER check_custom BEFORE INSERT OR UPDATE OF custom ON supply.receipt
    FOR EACH ROW WHEN (NEW.custom <> '{}'::jsonb) EXECUTE FUNCTION master.check_custom_row('purchase_receipt');
CREATE TRIGGER check_custom BEFORE INSERT OR UPDATE OF custom ON finance.bill
    FOR EACH ROW WHEN (NEW.custom <> '{}'::jsonb) EXECUTE FUNCTION master.check_custom_row('bill');

REVOKE ALL ON FUNCTION master.check_custom(text, jsonb, jsonb), master.check_custom_row() FROM PUBLIC;
