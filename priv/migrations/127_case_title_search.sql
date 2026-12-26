-- Issue #172, where else (L-109): the search of the cases (bpm.cases) over the concluded ones, which grow with the
-- history, read every case ever started: measured on a throwaway database with 200 000 cases, 68 000 rows and 2.5–4.7 s
-- per search in the generic plan. The trigram index of the title finds the cases that contain the text, in both plans
-- (bpm.cases asks it in a step of its own); the open ones keep being searched over their own index (case_open_idx).
-- Without the pending list (fastupdate off): with it, the cases inserted since the last vacuum made the index look
-- expensive and the planner read the whole table up to ~80 000 cases (measured), depending on when the autovacuum came.
-- Cases enter one at a time: updating the index at once costs little.
CREATE INDEX case_title_trgm ON bpm.case USING gin (base.norm(title) public.gin_trgm_ops) WITH (fastupdate = off);
-- The newest cases of one process (the list of the process's page), by its index: never the whole history.
CREATE INDEX case_process_idx ON bpm.case (process_code, id);
