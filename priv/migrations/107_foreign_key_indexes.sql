-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Queue item 21c4 (P22, L-026): what made the integration battery slow, fixed by class.
--
-- 1. A foreign key needs an index the check can use on the referencing column (whole, or partial "col IS NOT NULL"),
--    or deleting a referenced row reads the whole referencing table once per row. finance.receipt.party_id had only
--    an index of the stopped receipts: deleting 30 000 customers read 100 000 receipts 30 000 times (35–61 s in the
--    battery). The ones below are the references whose table grows with the movement and whose referenced row is
--    deleted in volume (customer, statement line of an undone import, project task, process case). A partial index
--    on (party_id) WHERE … becomes the whole index (one index instead of two; the filtered reads keep using it).
--    The remaining references without an index are listed, each with the reason, in tests/fixtures/fk_without_index.json
--    and checked by the battery: a new one fails until it gets its index or its reason.
DROP INDEX finance.receipt_party_stopped_idx;
CREATE INDEX receipt_party_idx ON finance.receipt (party_id);
DROP INDEX finance.credit_block_active_idx;
CREATE INDEX credit_block_party_idx ON finance.credit_block (party_id);
DROP INDEX finance.credit_release_party_idx;
CREATE INDEX credit_release_party_idx ON finance.credit_release (party_id);
DROP INDEX supplier.exception_party_idx;
CREATE INDEX exception_party_idx ON supplier.exception (party_id);
DROP INDEX supplier.certification_pending_idx;
CREATE INDEX certification_party_any_idx ON supplier.certification (party_id);
CREATE INDEX list_hit_party_idx ON supplier.list_hit (party_id);
CREATE INDEX fulfillment_rule_customer_idx ON sales.fulfillment_rule (customer_id);
CREATE INDEX charge_payout_line_idx ON finance.charge (payout_line_id) WHERE payout_line_id IS NOT NULL;
CREATE INDEX milestone_task_idx ON projects.milestone (task_id);
CREATE INDEX allocation_task_idx ON projects.allocation (task_id);
DROP INDEX bpm.token_case_idx;
CREATE INDEX token_case_idx ON bpm.token (case_id);
CREATE INDEX task_token_idx ON bpm.task (token_id);

-- 2. automation.read_log: the changes of each row were aggregated by a subquery per row over the inlined CTE "named",
--    which recomputed the split of every row read for each of them (quadratic: 5 000 rows took 15–21 s in the battery,
--    5 s here). Now one aggregation grouped by row and one join: the same rows, 72 ms.
CREATE OR REPLACE FUNCTION automation.read_log(p_after bigint, p_missing bigint[], p_limit integer DEFAULT 500,
                                    p_entity text DEFAULT NULL, p_since timestamptz DEFAULT NULL)
RETURNS TABLE (id bigint, entity text, row_key text, op text, changes jsonb, username text, origin text, execution_id text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = pg_catalog, pg_temp AS $$
    WITH watched AS (
        SELECT DISTINCT r.entity FROM automation.rule r JOIN automation.watch_entity e ON e.entity = r.entity
         WHERE r.active AND r.trigger_kind = 'changed' AND e.source = 'master' AND p_entity IS NULL
        UNION SELECT p_entity WHERE p_entity IS NOT NULL
    ), rows AS (
        SELECT l.* FROM master.change_log l
         WHERE l.id > p_after AND (p_entity IS NULL OR l.entity = p_entity) AND (p_since IS NULL OR l.at >= p_since)
         ORDER BY l.id LIMIT greatest(p_limit, 1)
    ), more AS (
        SELECT l.* FROM master.change_log l WHERE l.id = ANY (p_missing) AND l.id <= p_after
    ), picked AS (
        SELECT * FROM rows UNION ALL SELECT * FROM more
    ), cells AS (
        -- the company's own fields are one change of "custom" in the history: split by field
        SELECT p.id, 'custom.' || k AS ref,
               CASE WHEN jsonb_typeof(p.changes -> 'custom' -> 0) = 'object' THEN p.changes -> 'custom' -> 0 -> k END AS before,
               CASE WHEN jsonb_typeof(p.changes -> 'custom' -> 1) = 'object' THEN p.changes -> 'custom' -> 1 -> k END AS after
          FROM picked p
         CROSS JOIN LATERAL jsonb_object_keys(
                CASE WHEN jsonb_typeof(p.changes -> 'custom' -> 0) = 'object' THEN p.changes -> 'custom' -> 0 ELSE '{}' END ||
                CASE WHEN jsonb_typeof(p.changes -> 'custom' -> 1) = 'object' THEN p.changes -> 'custom' -> 1 ELSE '{}' END) k
         WHERE p.entity IN (SELECT entity FROM watched) AND p.op IN ('insert', 'update', 'delete')
           AND jsonb_typeof(p.changes -> 'custom') = 'array'
        UNION ALL
        SELECT p.id, p.table_name || '.' || c.key, c.value -> 0, c.value -> 1
          FROM picked p CROSS JOIN LATERAL jsonb_each(p.changes) c
         WHERE p.entity IN (SELECT entity FROM watched) AND p.op IN ('insert', 'update', 'delete')
           AND c.key <> 'custom' AND jsonb_typeof(c.value) = 'array'
    ), named AS (
        SELECT c.id, c.ref,
               CASE WHEN w.classification = 'secret' THEN '["***", "***"]'::jsonb
                    ELSE jsonb_build_array(c.before, c.after) END AS pair
          FROM cells c JOIN picked p ON p.id = c.id
          JOIN automation.watchable w ON w.entity = p.entity
                                     AND c.ref = CASE WHEN w.custom THEN w.field ELSE w.table_name || '.' || w.field END
         WHERE c.before IS DISTINCT FROM c.after OR c.before = '"***"'::jsonb    -- masked by the history: it changed
    )
    SELECT p.id, p.entity, p.row_key, p.op, a.changes, p.username, p.origin, p.execution_id
      FROM picked p
      LEFT JOIN (SELECT n.id, jsonb_object_agg(n.ref, n.pair) AS changes FROM named n GROUP BY n.id) a ON a.id = p.id
     ORDER BY p.id
$$;
