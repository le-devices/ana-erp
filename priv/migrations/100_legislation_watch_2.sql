-- 100 — Legislation watch, phase 2 (spec 070, T-070-07..09): the model's suggestion, the reconciliation with the
-- official package, the review task with a deadline from the date of the norm, and the "Fiscal" space of the panel.

-- T-070-07 (D5): what a language model read from the norm — validated against the proposal's schema and kept apart from
-- the proposal's changes. It never changes a rule: a person applies it (and becomes who filled the proposal).
ALTER TABLE legislation.proposal
    ADD COLUMN suggestion jsonb CHECK (suggestion IS NULL OR jsonb_typeof(suggestion) = 'object'),
    -- T-070-09 (D7): the review task in "Minhas tarefas" and when it was escalated.
    ADD COLUMN task bigint,
    ADD COLUMN escalated_at timestamptz;

-- T-070-08 (D4): each rule or table row approved here that an official package brought again. The same change replaces
-- the local one with no effect on the calculation; a different one keeps the local one in force and becomes a task with
-- both versions and the difference in the cases. A decision ("adopt the package's" or "keep ours") is remembered for that
-- content of the package, so applying the same version again does not ask again.
CREATE TABLE legislation.reconciliation (
    id           bigserial PRIMARY KEY,
    proposal     bigint NOT NULL REFERENCES legislation.proposal(id),
    kind         text NOT NULL CHECK (kind IN ('rule', 'table')),
    package      text NOT NULL,
    version      text NOT NULL,
    item_key     text NOT NULL,                                  -- package key of the rule, or "table:key"
    item_hash    text NOT NULL,                                  -- hash of the package's content of that item
    local_rule   bigint REFERENCES tax.rule(id),
    package_item jsonb NOT NULL CHECK (jsonb_typeof(package_item) = 'object'),
    outcome      text NOT NULL CHECK (outcome IN ('same', 'different', 'adopted', 'kept')),
    differences  jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(differences) = 'array'),
    task         bigint,
    created_at   timestamptz NOT NULL DEFAULT now(),
    decided_by   text,
    decided_at   timestamptz,
    CHECK (outcome IN ('same', 'different') OR decided_by IS NOT NULL)
);
CREATE INDEX reconciliation_proposal_idx ON legislation.reconciliation (proposal);
CREATE UNIQUE INDEX reconciliation_item_uk ON legislation.reconciliation (package, item_key, item_hash);
COMMENT ON TABLE legislation.reconciliation IS 'Conciliação das mudanças aprovadas localmente com o pacote fiscal oficial (spec 070, D4)';
GRANT SELECT ON legislation.reconciliation TO ana_exec, ana_read;
GRANT INSERT, UPDATE ON legislation.reconciliation TO ana_exec;
GRANT USAGE ON SEQUENCE legislation.reconciliation_id_seq TO ana_exec;

-- The review task's deadline follows the date of the norm (D7): the warning and the escalation are set by the program.
GRANT UPDATE (warn_at, warned, escalated, escalate, name, instructions) ON bpm.task TO ana_exec;

-- Company values (spec 065): who answers for taxes (the escalation goes to this person), how many days before the norm's
-- date a stalled proposal is escalated, the deadline of a proposal whose date is still unknown, and whether a configured
-- language model reads the norm (D5).
INSERT INTO ana_system.company_value (name, description, area, value_type, created_by) VALUES
('fiscal.responsavel', 'Responsável fiscal: usuário que recebe a proposta de legislação parada perto da vigência (vazio = um administrador)', 'fiscal', 'text', 'ana'),
('fiscal.legislacao_escalar_dias', 'Legislação vigiada: dias antes da vigência da norma em que uma proposta ainda não aprovada é escalada', 'fiscal', 'integer', 'ana'),
('fiscal.legislacao_prazo_dias', 'Legislação vigiada: prazo, em dias, para revisar uma proposta cuja vigência ainda não se sabe', 'fiscal', 'integer', 'ana'),
('fiscal.legislacao_leitura_modelo', 'Legislação vigiada: o modelo de linguagem do assistente lê a norma e sugere a proposta (uma pessoa revisa)', 'fiscal', 'boolean', 'ana')
ON CONFLICT (name) DO NOTHING;
INSERT INTO ana_system.company_value_version (name, valid_from, content, requested_by)
SELECT v.name, DATE '2000-01-01', v.content::jsonb, 'ana'
  FROM (VALUES ('fiscal.responsavel', '""'), ('fiscal.legislacao_escalar_dias', '5'),
               ('fiscal.legislacao_prazo_dias', '15'), ('fiscal.legislacao_leitura_modelo', 'true')) AS v(name, content)
 WHERE NOT EXISTS (SELECT 1 FROM ana_system.company_value_version w WHERE w.name = v.name);

-- Programs never read ana_system (P10): the escalation target — the responsible person when active, else an administrator.
CREATE FUNCTION legislation.escalation_target(p_user text) RETURNS text LANGUAGE sql STABLE SECURITY DEFINER
SET search_path = pg_catalog AS $$
    SELECT COALESCE((SELECT username FROM ana_system.app_user WHERE username = NULLIF(btrim(p_user), '') AND active),
                    (SELECT username FROM ana_system.app_user WHERE role = 'admin' AND active AND kind <> 'robot'
                      ORDER BY username = 'admin' DESC, username LIMIT 1))
$$;
REVOKE ALL ON FUNCTION legislation.escalation_target(text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION legislation.escalation_target(text) TO ana_exec;

-- D7: the panel shows the changes coming into force in 90 days — a space for the tax area; its block is added once by the
-- seed, after the programs exist (spec 048).
INSERT INTO ana_system.home_space (name, description, position, access_groups, updated_by)
SELECT 'Fiscal', 'Mudanças de legislação a vigorar nos próximos 90 dias e o impacto de cada uma.', 10, ARRAY['tax'], 'ana'
 WHERE NOT EXISTS (SELECT 1 FROM ana_system.home_space WHERE lower(btrim(name)) = 'fiscal');
