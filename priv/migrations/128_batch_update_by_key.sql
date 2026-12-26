-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- L-110: the valuation writes the cost of the movements of one run in one statement joined to unnest(…) by the key.
-- With the key only in the join, what it read depended on the plan: the whole movement history (a hash join) when
-- the batch was large next to the table in the plan made for the values, the key in the generic plan PL/pgSQL adopts
-- after 5 runs. The key also as `s.id = ANY(ids)` makes the movements be read by their index in both plans. Same
-- function as migration 102 otherwise.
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
          FROM unnest(ids, costs, vals, ucs, ckgs) AS x(id, c, v, uc, ck) WHERE s.id = x.id AND s.id = ANY(ids);
    END IF;
END $$;
