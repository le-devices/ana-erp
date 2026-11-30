-- 096 — The scheduler wakes when something changes (spec 062, T-062-12, D2; constitution P20).
--
-- The leader used to read the job, trigger and occurrence tables every second. It now works when something is due
-- (an Erlang timer on the earliest date) and when a job, a trigger or an occurrence changes: these triggers tell every
-- node at COMMIT (NOTIFY ana_wake "scheduler", the bus of spec 062), whoever made the change — the screen, the API,
-- a program, a transport. One notice per statement (and PostgreSQL folds equal notices of one transaction).
CREATE OR REPLACE FUNCTION scheduler.wake() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('ana_wake', 'scheduler');
    RETURN NULL;
END $$;

CREATE TRIGGER wake AFTER INSERT OR UPDATE OR DELETE ON scheduler.job
    FOR EACH STATEMENT EXECUTE FUNCTION scheduler.wake();
CREATE TRIGGER wake AFTER INSERT OR UPDATE OR DELETE ON scheduler.trigger
    FOR EACH STATEMENT EXECUTE FUNCTION scheduler.wake();
CREATE TRIGGER wake AFTER INSERT ON scheduler.occurrence
    FOR EACH STATEMENT EXECUTE FUNCTION scheduler.wake();
