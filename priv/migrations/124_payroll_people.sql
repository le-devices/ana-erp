-- SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
-- SPDX-License-Identifier: AGPL-3.0-or-later
-- Spec 073 fase 1, etapa 1 (T-073-01, RF-073-02, D1, D2; part of RF-073-09, D9): the person behind the payroll.
--   * the employee stays projects.employee (one person in the ERP): hours, absences, field agenda and access keep
--     pointing at the same id; the payroll adds the personal data, the dependents and the bond;
--   * a bond (vínculo) has the category of the eSocial, the registration and the admission; its terms (role, CBO,
--     hours, salary, union, cost center) have validity: a raise is a new row from its date, never an edit — the
--     database refuses overlaps and edits, and lets only the latest row be replaced (a correction);
--   * salary, documents, address and dependents are confidential: no grant to ana_read (SQL console), the history masks
--     them, the cost center of the terms scopes who sees them (spec 009), and only group "pessoal" runs payroll.* (the
--     routines are restricted by their header, `# ana:restricted yes` — L-097);
--   * the categories and the code lists of the eSocial are data (P21): the minimal rows below let the bond exist now;
--     the labor package of etapa 2 takes them over (column package).
CREATE SCHEMA payroll;

-- Code lists of the eSocial the person's data uses (relation of dependents, race, marital status, education).
CREATE TABLE payroll.code (
    list    text NOT NULL CHECK (list IN ('relation', 'race', 'marital', 'education')),
    code    text NOT NULL CHECK (code ~ '^[0-9]{1,2}$'),
    label   text NOT NULL CHECK (length(label) BETWEEN 2 AND 200),
    package text,
    PRIMARY KEY (list, code)
);
COMMENT ON TABLE payroll.code IS 'Tabelas de códigos do eSocial usadas no cadastro da pessoa';

INSERT INTO payroll.code (list, code, label) VALUES
    ('relation', '01', 'Cônjuge'),
    ('relation', '02', 'Companheiro(a) com quem tenha filho ou viva há mais de 5 anos'),
    ('relation', '03', 'Filho(a) ou enteado(a)'),
    ('relation', '04', 'Filho(a) ou enteado(a) universitário(a) ou em escola técnica, até 24 anos'),
    ('relation', '06', 'Irmão(ã), neto(a) ou bisneto(a) sem arrimo dos pais, do(a) qual detenha a guarda judicial'),
    ('relation', '09', 'Pais, avós e bisavós'),
    ('relation', '10', 'Menor pobre do qual detenha a guarda judicial'),
    ('relation', '11', 'A pessoa absolutamente incapaz, da qual seja tutor ou curador'),
    ('relation', '12', 'Ex-cônjuge'),
    ('relation', '99', 'Agregado/outros'),
    ('race', '1', 'Branca'), ('race', '2', 'Preta'), ('race', '3', 'Parda'), ('race', '4', 'Amarela'),
    ('race', '5', 'Indígena'), ('race', '6', 'Não informado'),
    ('marital', '1', 'Solteiro(a)'), ('marital', '2', 'Casado(a)'), ('marital', '3', 'Divorciado(a)'),
    ('marital', '4', 'Separado(a)'), ('marital', '5', 'Viúvo(a)'),
    ('education', '01', 'Analfabeto'), ('education', '02', 'Até o 5º ano incompleto do ensino fundamental'),
    ('education', '03', '5º ano completo do ensino fundamental'), ('education', '04', 'Do 6º ao 9º ano do ensino fundamental incompleto'),
    ('education', '05', 'Ensino fundamental completo'), ('education', '06', 'Ensino médio incompleto'),
    ('education', '07', 'Ensino médio completo'), ('education', '08', 'Educação superior incompleta'),
    ('education', '09', 'Educação superior completa'), ('education', '10', 'Pós-graduação completa'),
    ('education', '11', 'Mestrado completo'), ('education', '12', 'Doutorado completo');

-- Categories of the bond (eSocial table 01). The category decides what the payroll asks and calculates (D1).
CREATE TABLE payroll.category (
    code            text PRIMARY KEY CHECK (code ~ '^[0-9]{3}$'),
    name            text NOT NULL CHECK (length(name) BETWEEN 2 AND 200),
    kind            text NOT NULL CHECK (kind IN ('employee', 'apprentice', 'director', 'individual', 'intern')),
    person_fields   text[] NOT NULL DEFAULT '{}',          -- fields of payroll.person the admission asks for
    terms_fields    text[] NOT NULL DEFAULT '{}',          -- fields of payroll.contract the category requires
    requires_review boolean NOT NULL DEFAULT false,        -- closes a payroll only after the specialist's review (fase 1v)
    package         text,
    active          boolean NOT NULL DEFAULT true
);
COMMENT ON TABLE payroll.category IS 'Categorias de vínculo (tabela 01 do eSocial): o que a folha pede e calcula';

INSERT INTO payroll.category (code, name, kind, person_fields, terms_fields, requires_review) VALUES
    ('101', 'Empregado — geral (CLT)', 'employee', ARRAY['birth_date', 'sex', 'race', 'marital', 'education', 'address'],
     ARRAY['cbo', 'weekly_hours'], true),
    ('103', 'Empregado — aprendiz', 'apprentice', ARRAY['birth_date', 'sex', 'race', 'marital', 'education', 'address'],
     ARRAY['cbo', 'weekly_hours'], true),
    ('701', 'Contribuinte individual — autônomo em geral', 'individual', ARRAY['birth_date'], '{}', false),
    ('723', 'Contribuinte individual — empresário, sócio e membro de conselho (pró-labore)', 'director',
     ARRAY['birth_date'], '{}', false),
    ('901', 'Estagiário', 'intern', ARRAY['birth_date', 'sex', 'education', 'address'], ARRAY['weekly_hours'], false);

-- NIS (PIS/PASEP/NIT): 11 digits, the last one a check digit (weights 3,2,9,8,7,6,5,4,3,2; 10 and 11 give 0).
CREATE FUNCTION payroll.valid_nis(p text) RETURNS boolean LANGUAGE plpgsql IMMUTABLE PARALLEL SAFE AS $$
DECLARE
    w int[] := ARRAY[3, 2, 9, 8, 7, 6, 5, 4, 3, 2];
    s int := 0;
    d int;
BEGIN
    IF p IS NULL OR p !~ '^[0-9]{11}$' OR p ~ '^(.)\1{10}$' THEN
        RETURN false;
    END IF;
    FOR i IN 1..10 LOOP
        s := s + substr(p, i, 1)::int * w[i];
    END LOOP;
    d := 11 - s % 11;
    IF d >= 10 THEN
        d := 0;
    END IF;
    RETURN d = substr(p, 11, 1)::int;
END $$;

-- Address of the person: only these keys, the city by its IBGE code and the CEP with 8 digits.
CREATE FUNCTION payroll.valid_address(a jsonb) RETURNS boolean LANGUAGE sql IMMUTABLE PARALLEL SAFE AS $$
    SELECT jsonb_typeof(a) = 'object'
       AND NOT EXISTS (SELECT 1 FROM jsonb_object_keys(a) k
                        WHERE k NOT IN ('street', 'number', 'complement', 'district', 'city', 'city_name', 'state', 'zip'))
       AND (a ->> 'city' IS NULL OR a ->> 'city' ~ '^[0-9]{7}$')
       AND (a ->> 'zip' IS NULL OR a ->> 'zip' ~ '^[0-9]{8}$')
       AND (a ->> 'state' IS NULL OR a ->> 'state' ~ '^[A-Z]{2}$')
$$;

CREATE TABLE payroll.person (
    employee_id integer PRIMARY KEY REFERENCES projects.employee(id),
    birth_date  date CHECK (birth_date > DATE '1900-01-01'),
    social_name text CHECK (length(social_name) BETWEEN 2 AND 200),
    sex         text CHECK (sex IN ('F', 'M')),
    race        text CHECK (race ~ '^[1-6]$'),
    marital     text CHECK (marital ~ '^[1-5]$'),
    education   text CHECK (education ~ '^(0[1-9]|1[0-2])$'),
    nis         text CHECK (nis IS NULL OR payroll.valid_nis(nis)),
    rg          text CHECK (length(rg) BETWEEN 3 AND 30),
    address     jsonb NOT NULL DEFAULT '{}' CHECK (payroll.valid_address(address)),
    phone       text CHECK (length(phone) BETWEEN 8 AND 30),
    email       text CHECK (email ~ '^[^@[:space:]]+@[^@[:space:]]+\.[^@[:space:]]+$'),
    updated_at  timestamptz NOT NULL DEFAULT now()
);
COMMENT ON TABLE payroll.person IS 'Dados pessoais e documentos do colaborador (sigilosos)';

CREATE TABLE payroll.dependent (
    id               serial PRIMARY KEY,
    employee_id      integer NOT NULL REFERENCES projects.employee(id),
    name             text NOT NULL CHECK (length(name) BETWEEN 2 AND 200),
    tax_id           text CHECK (tax_id IS NULL OR base.valid_cpf(tax_id)),
    birth_date       date NOT NULL CHECK (birth_date > DATE '1900-01-01'),
    relation         text NOT NULL CHECK (relation ~ '^[0-9]{2}$'),
    income_tax       boolean NOT NULL DEFAULT false,        -- counts for the IRRF
    family_allowance boolean NOT NULL DEFAULT false,        -- counts for the salário-família
    valid_from       date NOT NULL,
    valid_to         date,
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    CHECK (NOT income_tax OR tax_id IS NOT NULL)            -- the IRRF asks for the dependent's CPF
);
CREATE INDEX dependent_employee_idx ON payroll.dependent (employee_id);
CREATE UNIQUE INDEX dependent_cpf_idx ON payroll.dependent (employee_id, tax_id) WHERE tax_id IS NOT NULL;
COMMENT ON TABLE payroll.dependent IS 'Dependentes do colaborador, com vigência (IRRF, salário-família)';

-- The bond: who, which category, registration and admission. Bonds of a person never overlap.
CREATE TABLE payroll.bond (
    id           serial PRIMARY KEY,
    employee_id  integer NOT NULL REFERENCES projects.employee(id),
    category     text NOT NULL REFERENCES payroll.category(code),
    registration text NOT NULL UNIQUE CHECK (registration ~ '^[A-Za-z0-9./-]{1,30}$'),
    admitted_on  date NOT NULL,
    ended_on     date CHECK (ended_on >= admitted_on),
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   text NOT NULL,
    UNIQUE (id, employee_id),
    EXCLUDE USING gist (employee_id WITH =, daterange(admitted_on, ended_on, '[]') WITH &&)
);
CREATE INDEX bond_category_idx ON payroll.bond (category);
COMMENT ON TABLE payroll.bond IS 'Vínculo do colaborador: categoria, matrícula, admissão e desligamento';

-- The terms of the bond with validity (contract history). A change is a new row from its date.
CREATE TABLE payroll.contract (
    id           bigserial PRIMARY KEY,
    bond_id      integer NOT NULL,
    employee_id  integer NOT NULL,
    valid_from   date NOT NULL,
    valid_to     date,
    role         text NOT NULL CHECK (length(role) BETWEEN 2 AND 120),
    cbo          text CHECK (cbo ~ '^[0-9]{6}$'),
    weekly_hours numeric(5,2) CHECK (weekly_hours > 0 AND weekly_hours <= 44),
    salary       numeric(14,2) NOT NULL CHECK (salary >= 0),
    salary_unit  text NOT NULL DEFAULT 'month' CHECK (salary_unit IN ('month', 'day', 'hour', 'task')),
    union_code   text CHECK (union_code ~ '^[A-Z0-9_-]{1,30}$'),
    cost_center  text REFERENCES finance.cost_center(code) ON UPDATE CASCADE,
    reason       text NOT NULL CHECK (length(reason) BETWEEN 2 AND 300),
    created_at   timestamptz NOT NULL DEFAULT now(),
    created_by   text NOT NULL,
    FOREIGN KEY (bond_id, employee_id) REFERENCES payroll.bond(id, employee_id),
    CHECK (valid_to IS NULL OR valid_to >= valid_from),
    EXCLUDE USING gist (bond_id WITH =, daterange(valid_from, valid_to, '[]') WITH &&)
);
CREATE INDEX contract_employee_idx ON payroll.contract (employee_id, valid_from DESC);
CREATE INDEX contract_cost_center_idx ON payroll.contract (cost_center) WHERE cost_center IS NOT NULL;
COMMENT ON TABLE payroll.contract IS 'Condições do vínculo com vigência (histórico contratual): cargo, CBO, jornada, salário';

-- The history of the terms is kept: a row starts inside the bond, only its end may change, and only the latest row of
-- the bond may be removed (to be replaced by a correction in the same transaction).
CREATE FUNCTION payroll.contract_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    b payroll.bond%ROWTYPE;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT * INTO b FROM payroll.bond WHERE id = NEW.bond_id;
        IF NEW.valid_from < b.admitted_on OR (b.ended_on IS NOT NULL AND NEW.valid_from > b.ended_on) THEN
            RAISE EXCEPTION 'PAYROLL_CONTRACT_PERIOD: as condições começam dentro do vínculo (admissão em %)',
                to_char(b.admitted_on, 'DD/MM/YYYY') USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        IF (to_jsonb(NEW) - 'valid_to') IS DISTINCT FROM (to_jsonb(OLD) - 'valid_to') THEN
            RAISE EXCEPTION 'PAYROLL_CONTRACT_KEEP: condições do vínculo não se editam; registre novas a partir da data'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN NEW;
    END IF;
    IF EXISTS (SELECT 1 FROM payroll.contract c WHERE c.bond_id = OLD.bond_id AND c.valid_from > OLD.valid_from) THEN
        RAISE EXCEPTION 'PAYROLL_CONTRACT_KEEP: só as condições mais recentes do vínculo podem ser corrigidas'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN OLD;
END $$;
CREATE TRIGGER contract_keep BEFORE INSERT OR UPDATE OR DELETE ON payroll.contract
    FOR EACH ROW EXECUTE FUNCTION payroll.contract_guard();

-- History (spec 038): everything goes to the employee's history, the confidential values masked.
CREATE TRIGGER master_log AFTER INSERT OR UPDATE OR DELETE ON payroll.person FOR EACH ROW
    EXECUTE FUNCTION master.log_changes('employee', 'employee_id',
        'birth_date,social_name,sex,race,marital,education,nis,rg,address,phone,email');
CREATE TRIGGER master_log AFTER INSERT OR UPDATE OR DELETE ON payroll.dependent FOR EACH ROW
    EXECUTE FUNCTION master.log_changes('employee', 'employee_id', 'name,tax_id,birth_date,relation,income_tax,family_allowance');
CREATE TRIGGER master_log AFTER INSERT OR UPDATE OR DELETE ON payroll.bond FOR EACH ROW
    EXECUTE FUNCTION master.log_changes('employee', 'employee_id', '');
CREATE TRIGGER master_log AFTER INSERT OR UPDATE OR DELETE ON payroll.contract FOR EACH ROW
    EXECUTE FUNCTION master.log_changes('employee', 'employee_id', 'salary,salary_unit');

-- Data scope (spec 009): a Pessoal group limited to cost centers sees only the terms (salary) of its centers.
ALTER TABLE payroll.contract ENABLE ROW LEVEL SECURITY;
CREATE POLICY all_rows ON payroll.contract USING (true);
CREATE POLICY data_scope ON payroll.contract AS RESTRICTIVE TO ana_scoped USING (base.scope_cc(cost_center));

-- Only group "pessoal" runs the payroll's routines; the SQL console (ana_read) sees the categories and codes only.
INSERT INTO ana_system.access_group (name, description, program_patterns)
VALUES ('pessoal', 'Departamento pessoal: cadastro trabalhista, folha, férias, rescisões (dados sigilosos)', ARRAY['payroll.*'])
ON CONFLICT (name) DO NOTHING;

GRANT USAGE ON SCHEMA payroll TO ana_exec, ana_read;
GRANT SELECT ON payroll.code, payroll.category TO ana_exec, ana_read;
GRANT SELECT ON payroll.person, payroll.dependent, payroll.bond, payroll.contract TO ana_exec;
GRANT INSERT, UPDATE ON payroll.person TO ana_exec;
GRANT INSERT, UPDATE, DELETE ON payroll.dependent TO ana_exec;
GRANT INSERT ON payroll.bond TO ana_exec;
GRANT INSERT, DELETE ON payroll.contract TO ana_exec;
GRANT UPDATE (valid_to) ON payroll.contract TO ana_exec;
GRANT USAGE ON SEQUENCE payroll.dependent_id_seq, payroll.bond_id_seq, payroll.contract_id_seq TO ana_exec;
GRANT EXECUTE ON FUNCTION payroll.valid_nis(text), payroll.valid_address(jsonb) TO ana_exec, ana_read;

SELECT ana_system.sync_scoped_role();
