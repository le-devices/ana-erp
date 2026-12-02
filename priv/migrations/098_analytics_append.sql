-- 098 — The sales fact grows by what was invoiced, not rebuilt at every refresh (spec 063, T-063-08, D9; P15)
--
-- Before: any change to the sales tables made the next periodic refresh empty analytics.sales_fact and write the
-- whole invoiced history again — a cost that grew with the history, up to every 5 minutes during the day. Now
-- a refresh appends the orders invoiced since the last one. The whole table is written again only when what is
-- loaded no longer adds up: an invoice cancelled or issued again, an order that committed after a later one
-- (invoiced_at is the start of its transaction), or a refresh asked by a person (force).
--
-- What is loaded is checked by the count and the sum of the ids of the invoiced orders, read in the same statement
-- (one snapshot) as the rows appended: an order counted is an order loaded.

ALTER TABLE analytics.refresh_state
    ADD COLUMN fact_orders bigint,
    ADD COLUMN fact_idsum  numeric,
    ADD COLUMN fact_upto   timestamptz,
    ADD COLUMN fact_mode   text CHECK (fact_mode IN ('appended', 'rebuilt'));
COMMENT ON COLUMN analytics.refresh_state.fact_mode IS
    'Como o fato de vendas foi atualizado na última vez: acrescentado (só o faturado desde a anterior) ou refeito';

CREATE OR REPLACE FUNCTION analytics.refresh(force boolean DEFAULT false) RETURNS text LANGUAGE plpgsql AS $$
DECLARE
    sig numeric;
    st    analytics.refresh_state%ROWTYPE;
    v_n    bigint;
    v_s    numeric;
    v_upto timestamptz;
    v_fits boolean := false;
BEGIN
    IF NOT pg_try_advisory_xact_lock(hashtext('ana.analytics')) THEN
        RETURN 'already_running';
    END IF;
    SELECT COALESCE(sum(n_tup_ins + n_tup_upd + n_tup_del), 0) INTO sig
    FROM pg_stat_user_tables
    WHERE (schemaname, relname) IN (('sales', 'sales_order'), ('sales', 'sales_order_item'),
                                    ('inventory', 'stock_movement'));
    SELECT * INTO st FROM analytics.refresh_state WHERE id = 1;
    IF NOT force AND current_setting('track_counts')::boolean AND st.signature IS NOT DISTINCT FROM sig THEN
        RETURN 'unchanged';
    END IF;
    REFRESH MATERIALIZED VIEW CONCURRENTLY analytics.daily_sales;
    REFRESH MATERIALIZED VIEW CONCURRENTLY analytics.sales_by_customer;
    REFRESH MATERIALIZED VIEW CONCURRENTLY analytics.stock_balance;

    -- Append what was invoiced after the last refresh, when the totals say nothing else changed.
    IF NOT force AND st.fact_upto IS NOT NULL THEN
        WITH inv AS (
            SELECT id, number, order_date, customer_id, invoiced_at FROM sales.sales_order WHERE status = 'INVOICED'
        ), agg AS (
            SELECT count(*) AS n, COALESCE(sum(id), 0) AS s, max(invoiced_at) AS upto,
                   count(*) FILTER (WHERE invoiced_at > st.fact_upto) AS new_n,
                   COALESCE(sum(id) FILTER (WHERE invoiced_at > st.fact_upto), 0) AS new_s
            FROM inv
        ), ok AS (
            SELECT n, s, upto, (st.fact_orders + new_n = n AND st.fact_idsum + new_s = s) AS fits FROM agg
        ), ins AS (
            INSERT INTO analytics.sales_fact (sale_date, order_number, customer_id, product_id, quantity, amount)
            SELECT o.order_date, o.number, o.customer_id, i.product_id, i.quantity, i.amount
            FROM inv o JOIN sales.sales_order_item i ON i.order_id = o.id
            WHERE o.invoiced_at > st.fact_upto AND (SELECT fits FROM ok)
            RETURNING 1
        )
        -- A data-modifying CTE always runs to the end, read or not.
        SELECT ok.n, ok.s, ok.upto, ok.fits INTO v_n, v_s, v_upto, v_fits FROM ok;
    END IF;

    IF NOT COALESCE(v_fits, false) THEN
        TRUNCATE analytics.sales_fact;
        WITH inv AS (
            SELECT id, number, order_date, customer_id, invoiced_at FROM sales.sales_order WHERE status = 'INVOICED'
        ), ins AS (
            INSERT INTO analytics.sales_fact (sale_date, order_number, customer_id, product_id, quantity, amount)
            SELECT o.order_date, o.number, o.customer_id, i.product_id, i.quantity, i.amount
            FROM inv o JOIN sales.sales_order_item i ON i.order_id = o.id
            RETURNING 1
        )
        SELECT count(*), COALESCE(sum(id), 0), max(invoiced_at), false INTO v_n, v_s, v_upto, v_fits FROM inv;
    END IF;

    INSERT INTO analytics.refresh_state (id, signature, fact_orders, fact_idsum, fact_upto, fact_mode)
    VALUES (1, sig, v_n, v_s, COALESCE(v_upto, '-infinity'), CASE WHEN v_fits THEN 'appended' ELSE 'rebuilt' END)
    ON CONFLICT (id) DO UPDATE SET signature = EXCLUDED.signature, refreshed_at = now(),
        fact_orders = EXCLUDED.fact_orders, fact_idsum = EXCLUDED.fact_idsum,
        fact_upto = EXCLUDED.fact_upto, fact_mode = EXCLUDED.fact_mode;
    RETURN 'refreshed';
END $$;
REVOKE EXECUTE ON FUNCTION analytics.refresh(boolean) FROM PUBLIC;
