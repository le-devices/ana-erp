-- Issue #172, where else (L-109): the search of the cases (bpm.cases) over the concluded ones, which grow with the
-- history, read every case ever started: measured on a throwaway database with 200 000 cases, 68 000 rows and 2.5–4.7 s
-- per search in the generic plan. The trigram index of the title finds the cases that contain the text, in both plans
-- (bpm.cases asks it in a step of its own); the open ones keep being searched over their own index (case_open_idx).
CREATE INDEX case_title_trgm ON bpm.case USING gin (base.norm(title) public.gin_trgm_ops);
