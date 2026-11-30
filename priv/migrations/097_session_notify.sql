-- 097 — A session ended on one node ends on every node at once (spec 062, T-062-13, D2; spec 001/011).
--
-- Each node keeps validated sessions, API keys and execution owners in memory for 30 s. A logout, a revocation, a
-- deactivation or a role change used to clear only the memory of the node that did it: the others kept accepting the
-- old credential until their copy expired. These triggers tell every node at COMMIT, whoever made the change.
CREATE OR REPLACE FUNCTION ana_system.session_ended() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('ana_session', 's:' || encode(OLD.token_hash, 'hex'));
    RETURN NULL;
END $$;
CREATE TRIGGER session_ended AFTER DELETE ON ana_system.session
    FOR EACH ROW EXECUTE FUNCTION ana_system.session_ended();

-- Who the user is and may do (not the last sign-in time, written at every login).
CREATE OR REPLACE FUNCTION ana_system.credential_changed() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    PERFORM pg_notify('ana_session', 'all');
    RETURN NULL;
END $$;
CREATE TRIGGER credential_changed AFTER UPDATE OF role, active, must_change_password, password_hash, kind, party_id, name
    ON ana_system.app_user FOR EACH STATEMENT EXECUTE FUNCTION ana_system.credential_changed();
CREATE TRIGGER credential_changed AFTER DELETE ON ana_system.app_user
    FOR EACH STATEMENT EXECUTE FUNCTION ana_system.credential_changed();
CREATE TRIGGER credential_changed AFTER UPDATE OF revoked_at, expires_at, ip_allow OR DELETE ON ana_system.api_key
    FOR EACH STATEMENT EXECUTE FUNCTION ana_system.credential_changed();
