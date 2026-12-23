# ana:description Dados pessoais e documentos do colaborador para a folha (nascimento, NIS, endereço…)
# ana:restricted yes
# ana:category Pessoal/Cadastro trabalhista
"""Spec 073 (T-073-01, D2, D9). The personal data of the employee — confidential: the history masks every value, the SQL
console does not see them, and only group "pessoal" runs this routine. A field left out keeps what is recorded; an
empty text clears it. The database checks the NIS (check digit), the address (IBGE city code, CEP) and the codes."""

from ana_lib.payroll import people

PARAMS = {
    "employee": {"type": "int", "required": True, "label": "colaborador", "order": 1,
                 "lookup": {"program": "projects.lookup", "params": {"kind": "employees"}}},
    "birth_date": {"type": "date", "label": "data de nascimento", "order": 2},
    "social_name": {"type": "str", "label": "nome social", "order": 3},
    "sex": {"type": "str", "label": "sexo", "order": 4, "choices": [["F", "Feminino"], ["M", "Masculino"]]},
    "race": {"type": "str", "label": "raça/cor (código do eSocial)", "order": 5,
             "choices": [["1", "Branca"], ["2", "Preta"], ["3", "Parda"], ["4", "Amarela"], ["5", "Indígena"],
                         ["6", "Não informado"]]},
    "marital": {"type": "str", "label": "estado civil (código do eSocial)", "order": 6,
                "choices": [["1", "Solteiro(a)"], ["2", "Casado(a)"], ["3", "Divorciado(a)"], ["4", "Separado(a)"],
                            ["5", "Viúvo(a)"]]},
    "education": {"type": "str", "label": "escolaridade (código do eSocial, 01 a 12)", "order": 7},
    "nis": {"type": "str", "label": "NIS (PIS/PASEP/NIT)", "order": 8},
    "rg": {"type": "str", "label": "RG", "order": 9},
    "street": {"type": "str", "label": "endereço: logradouro", "order": 10},
    "number": {"type": "str", "label": "número", "order": 11},
    "complement": {"type": "str", "label": "complemento", "order": 12},
    "district": {"type": "str", "label": "bairro", "order": 13},
    "city": {"type": "str", "label": "município (código IBGE, 7 dígitos)", "order": 14},
    "city_name": {"type": "str", "label": "nome do município", "order": 15},
    "state": {"type": "str", "label": "UF", "order": 16},
    "zip": {"type": "str", "label": "CEP", "order": 17},
    "phone": {"type": "str", "label": "telefone", "order": 18},
    "email": {"type": "str", "label": "e-mail pessoal", "order": 19},
}
RESULT = {"keys": ["employee", "created", "missing"]}
NEXT = [{"label": "Ficha trabalhista", "program": "payroll.employee", "open": True}]

TEXT = ("social_name", "sex", "race", "marital", "education", "nis", "rg", "phone", "email")


def clean(v):
    return v.strip() if isinstance(v, str) else v


def main(employee, birth_date=None, social_name=None, sex=None, race=None, marital=None, education=None, nis=None,
         rg=None, street=None, number=None, complement=None, district=None, city=None, city_name=None, state=None,
         zip=None, phone=None, email=None):
    people.employee(employee)
    old = people.person(employee) or {}
    given = {"social_name": social_name, "sex": sex, "race": race, "marital": marital, "education": education,
             "nis": nis, "rg": rg, "phone": phone, "email": email}
    row = {k: old.get(k) for k in TEXT}
    for k, v in given.items():
        if v is not None:
            v = clean(v)
            if k == "nis":
                v = "".join(ch for ch in v if ch.isdigit())
            if k == "sex" and v:
                v = v.upper()
            row[k] = v or None
    people.check_code("race", row["race"], "raça/cor")
    people.check_code("marital", row["marital"], "estado civil")
    people.check_code("education", row["education"], "escolaridade")
    born = birth_date if birth_date is not None else old.get("birth_date")
    address = dict(old.get("address") or {})
    for k, v in (("street", street), ("number", number), ("complement", complement), ("district", district),
                 ("city", city), ("city_name", city_name), ("state", state), ("zip", zip)):
        if v is None:
            continue
        v = clean(v)
        if k == "zip":
            v = "".join(ch for ch in v if ch.isdigit())
        if k == "state":
            v = v.upper()
        if v:
            address[k] = v
        else:
            address.pop(k, None)
    if row["nis"] and not ana.sql_value("SELECT payroll.valid_nis($1)", row["nis"]):
        raise ana.Error("INVALID_NIS", "NIS inválido: confira os 11 dígitos (o último é o dígito verificador)")
    if not ana.sql_value("SELECT payroll.valid_address($1::jsonb)", address):
        raise ana.Error("INVALID_ADDRESS", "endereço inválido: município com o código IBGE de 7 dígitos, CEP com 8 e UF com 2 letras")
    created = ana.sql_value(
        "INSERT INTO payroll.person (employee_id, birth_date, social_name, sex, race, marital, education, nis, rg, "
        "  address, phone, email) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11, $12) "
        "ON CONFLICT (employee_id) DO UPDATE SET birth_date = EXCLUDED.birth_date, social_name = EXCLUDED.social_name, "
        "  sex = EXCLUDED.sex, race = EXCLUDED.race, marital = EXCLUDED.marital, education = EXCLUDED.education, "
        "  nis = EXCLUDED.nis, rg = EXCLUDED.rg, address = EXCLUDED.address, phone = EXCLUDED.phone, "
        "  email = EXCLUDED.email, updated_at = now() "
        "RETURNING (xmax = 0)", employee, born, row["social_name"], row["sex"], row["race"], row["marital"],
        row["education"], row["nis"], row["rg"], address, row["phone"], row["email"])
    # What the current bond's category still asks for (the admission and the record show the same list).
    cat = ana.sql_value("SELECT b.category FROM payroll.bond b WHERE b.employee_id = $1 AND b.ended_on IS NULL "
                        "ORDER BY b.admitted_on DESC LIMIT 1", employee)
    missing = people.missing_person(people.person(employee), people.category(cat)) if cat else []
    return {"employee": employee, "created": bool(created), "missing": missing}
