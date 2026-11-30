-- 095 — Connector settings kept in memory (spec 062, T-062-11, D2; constitution P20).
--
-- Every outbound call used to read its connector from the database. The core now keeps the row (never the secrets,
-- which stay in the vault and are read on each call) in memory on every node; any change to a connector, by the
-- screen, the API, a transport or plain SQL, tells every node at COMMIT so the next call reads it again.
CREATE OR REPLACE FUNCTION integration.connector_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('ana_connector', CASE WHEN TG_OP = 'DELETE' THEN OLD.name ELSE NEW.name END);
    IF TG_OP = 'UPDATE' AND NEW.name IS DISTINCT FROM OLD.name THEN
        PERFORM pg_notify('ana_connector', OLD.name);
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER connector_changed AFTER INSERT OR UPDATE OR DELETE ON integration.connector
    FOR EACH ROW EXECUTE FUNCTION integration.connector_changed();
