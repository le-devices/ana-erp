# ana:description Folha: pessoa, dependentes, vínculo e condições com vigência — leitura comum às rotinas
# ana:kind library
"""Spec 073 (T-073-01, D1, D2). The person behind the payroll is the employee of projects.employee; the payroll adds
the personal data (payroll.person), the dependents, the bond (category, registration, admission) and its terms with
validity (payroll.contract). What a category requires is data of the category (person_fields, terms_fields): the
same list tells the admission what to ask and the record what is still missing."""

from ana_lib.util.format import date_br, money

KINDS = {"employee": "empregado", "apprentice": "aprendiz", "director": "sócio ou diretor (pró-labore)",
         "individual": "contribuinte individual (autônomo)", "intern": "estagiário"}
UNITS = {"month": "por mês", "day": "por dia", "hour": "por hora", "task": "por tarefa"}
PERSON_FIELDS = {"birth_date": "data de nascimento", "social_name": "nome social", "sex": "sexo", "race": "raça/cor",
                 "marital": "estado civil", "education": "escolaridade", "nis": "NIS (PIS/PASEP/NIT)", "rg": "RG",
                 "address": "endereço", "phone": "telefone", "email": "e-mail pessoal"}
TERMS_FIELDS = {"cbo": "CBO", "weekly_hours": "jornada semanal", "union_code": "sindicato", "cost_center": "centro de custo"}
SEX = {"F": "feminino", "M": "masculino"}
ADDRESS_KEYS = ("street", "number", "complement", "district", "city", "city_name", "state", "zip")


def employee(employee_id):
    e = ana.sql_one("SELECT id, name, tax_id, username, active FROM projects.employee WHERE id = $1", employee_id)
    if not e:
        raise ana.Error("EMPLOYEE_NOT_FOUND", f"colaborador {employee_id} não existe")
    return e


def codes(lst):
    return {r["code"]: r["label"] for r in ana.sql("SELECT code, label FROM payroll.code WHERE list = $1 ORDER BY code", lst)}


def check_code(lst, code, what):
    if code is not None and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM payroll.code WHERE list = $1 AND code = $2)", lst, code):
        raise ana.Error("INVALID_PARAMETER", f"{what} desconhecido: {code}")


def category(code):
    c = ana.sql_one("SELECT code, name, kind, person_fields, terms_fields, requires_review, active "
                    "FROM payroll.category WHERE code = $1", code)
    if not c or not c["active"]:
        raise ana.Error("PAYROLL_CATEGORY_NOT_FOUND", f"categoria {code} não existe ou está desativada")
    return c


def filled(value):
    return value not in (None, "", {}, [])


def missing_person(person, cat):
    """Labels of the personal data the category asks for and the record lacks."""
    person = person or {}
    out = []
    for f in cat["person_fields"]:
        v = person.get(f)
        if f == "address":
            v = (v or {}).get("city") and (v or {}).get("zip") and (v or {}).get("street")
        if not filled(v):
            out.append(PERSON_FIELDS.get(f, f))
    return out


def missing_terms(terms, cat):
    return [TERMS_FIELDS.get(f, f) for f in cat["terms_fields"] if not filled(terms.get(f))]


def person(employee_id):
    return ana.sql_one("SELECT * FROM payroll.person WHERE employee_id = $1", employee_id)


def bonds(employee_id):
    """The bonds of the person, newest first, each with its terms (newest first)."""
    rows = ana.sql("SELECT b.id, b.category, c.name AS category_name, c.kind, b.registration, b.admitted_on, b.ended_on "
                   "FROM payroll.bond b JOIN payroll.category c ON c.code = b.category "
                   "WHERE b.employee_id = $1 ORDER BY b.admitted_on DESC", employee_id)
    terms = ana.sql("SELECT id, bond_id, valid_from, valid_to, role, cbo, weekly_hours, salary, salary_unit, union_code, "
                    "cost_center, reason, created_by FROM payroll.contract WHERE employee_id = $1 "
                    "ORDER BY valid_from DESC", employee_id)
    for b in rows:
        b["terms"] = [t for t in terms if t["bond_id"] == b["id"]]
    return rows


def address_text(a):
    a = a or {}
    if not a:
        return "—"
    line = ", ".join(x for x in (a.get("street"), a.get("number"), a.get("complement"), a.get("district")) if x)
    city = " — ".join(x for x in (a.get("city_name") or a.get("city"), a.get("state")) if x)
    zip_ = f"CEP {a['zip'][:5]}-{a['zip'][5:]}" if a.get("zip") else ""
    return "; ".join(x for x in (line, city, zip_) if x) or "—"


def salary_text(t):
    return f"{money(t['salary'])} {UNITS.get(t['salary_unit'], t['salary_unit'])}"


def period_text(start, end):
    return f"{date_br(start)} a {date_br(end)}" if end else f"desde {date_br(start)}"
