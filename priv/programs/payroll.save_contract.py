# ana:description Vínculo do colaborador e suas condições com vigência: cargo, CBO, jornada, salário, centro de custo
# ana:restricted yes
# ana:category Pessoal/Cadastro trabalhista
"""Spec 073 (T-073-01, RF-073-02, D1, D2). Without a bond, it creates one — category, registration and admission — with
its first terms from the admission. With a bond, it records new terms from a date: the current ones end the day before
and stay as history (a raise never edits the past). New terms on the same date as the latest ones correct them (the
database lets only the latest be replaced). Terms before the latest ones are refused: the payroll of those months
already used them (retroactive changes come with etapa 11).

What the category requires — the personal data and the fields of the terms — is data of the category: missing personal
data is refused when the bond is created, with the list of what to fill in."""

from ana_lib.payroll import people

PARAMS = {
    "employee": {"type": "int", "required": True, "label": "colaborador", "order": 1,
                 "lookup": {"program": "projects.lookup", "params": {"kind": "employees"}}},
    "bond": {"type": "int", "label": "vínculo (id; vazio = novo vínculo)", "order": 2},
    "category": {"type": "str", "label": "categoria (novo vínculo)", "order": 3,
                 "choices": [["101", "Empregado (CLT)"], ["103", "Aprendiz"], ["723", "Sócio com pró-labore"],
                             ["701", "Autônomo"], ["901", "Estagiário"]]},
    "registration": {"type": "str", "label": "matrícula (novo vínculo)", "order": 4},
    "admitted_on": {"type": "date", "label": "admissão ou início (novo vínculo)", "order": 5},
    "valid_from": {"type": "date", "label": "condições a partir de (vínculo existente)", "order": 6},
    "role": {"type": "str", "required": True, "label": "cargo ou função", "order": 7},
    "cbo": {"type": "str", "label": "CBO (6 dígitos)", "order": 8},
    "weekly_hours": {"type": "decimal", "label": "jornada semanal (horas)", "order": 9},
    "salary": {"type": "decimal", "required": True, "label": "salário ou pró-labore", "order": 10},
    "salary_unit": {"type": "str", "default": "month", "label": "unidade do salário", "order": 11,
                    "choices": [["month", "Por mês"], ["day", "Por dia"], ["hour", "Por hora"], ["task", "Por tarefa"]]},
    "union_code": {"type": "str", "label": "sindicato (código da convenção)", "order": 12},
    "cost_center": {"type": "str", "label": "centro de custo", "order": 13},
    "reason": {"type": "str", "default": "Admissão", "label": "motivo (admissão, reajuste, promoção…)", "order": 14},
}
RESULT = {"keys": ["bond", "contract", "created_bond", "corrected", "closed"]}
NEXT = [{"label": "Ficha trabalhista", "program": "payroll.employee", "open": True}]


def main(employee, role, salary, reason="Admissão", bond=None, category=None, registration=None, admitted_on=None,
         valid_from=None, cbo=None, weekly_hours=None, salary_unit="month", union_code=None, cost_center=None):
    e = people.employee(employee)
    cbo = "".join(ch for ch in (cbo or "") if ch.isdigit()) or None
    union_code = (union_code or "").strip().upper() or None
    cost_center = (cost_center or "").strip().upper() or None
    if salary_unit not in people.UNITS:
        raise ana.Error("INVALID_PARAMETER", f"unidade do salário desconhecida: {salary_unit}")
    if salary < 0:
        raise ana.Error("INVALID_PARAMETER", "o salário não pode ser negativo")
    if cost_center and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM finance.cost_center WHERE code = $1)", cost_center):
        raise ana.Error("COST_CENTER_NOT_FOUND", f"centro de custo {cost_center} não existe")
    terms = {"cbo": cbo, "weekly_hours": weekly_hours, "union_code": union_code, "cost_center": cost_center}
    created_bond = False
    if bond is None:
        if not (category and registration and admitted_on):
            raise ana.Error("INVALID_PARAMETER", "um vínculo novo pede categoria, matrícula e admissão")
        cat = people.category(category)
        if cat["kind"] in ("employee", "apprentice", "intern") and not e["tax_id"]:
            raise ana.Error("PAYROLL_PERSON_INCOMPLETE", "falta o CPF do colaborador (cadastro do colaborador)",
                            {"missing": ["CPF"]})
        missing = people.missing_person(people.person(employee), cat)
        if missing:
            raise ana.Error("PAYROLL_PERSON_INCOMPLETE",
                            f"para {cat['name'].lower()}, faltam nos dados pessoais: {', '.join(missing)}",
                            {"missing": missing, "program": "payroll.save_person", "params": {"employee": employee}})
        lacking = people.missing_terms(terms, cat)
        if lacking:
            raise ana.Error("PAYROLL_TERMS_INCOMPLETE", f"para {cat['name'].lower()}, faltam: {', '.join(lacking)}",
                            {"missing": lacking})
        registration = registration.strip()
        if ana.sql_value("SELECT EXISTS (SELECT 1 FROM payroll.bond WHERE registration = $1)", registration):
            raise ana.Error("PAYROLL_REGISTRATION_USED", f"a matrícula {registration} já é de outro vínculo")
        if ana.sql_value("SELECT EXISTS (SELECT 1 FROM payroll.bond WHERE employee_id = $1 "
                         "  AND COALESCE(ended_on, 'infinity') >= $2)", employee, admitted_on):
            raise ana.Error("PAYROLL_BOND_OPEN", "o colaborador já tem um vínculo nesse período: encerre-o antes de abrir outro")
        bond = ana.sql_value("INSERT INTO payroll.bond (employee_id, category, registration, admitted_on, created_by) "
                             "VALUES ($1, $2, $3, $4, $5) RETURNING id", employee, category, registration, admitted_on,
                             ana.context.user)
        created_bond, start = True, admitted_on
    else:
        b = ana.sql_one("SELECT b.id, b.category, b.admitted_on, b.ended_on FROM payroll.bond b "
                        "WHERE b.id = $1 AND b.employee_id = $2", bond, employee)
        if not b:
            raise ana.Error("PAYROLL_BOND_NOT_FOUND", f"vínculo {bond} não existe para este colaborador")
        if category and category != b["category"]:
            raise ana.Error("PAYROLL_CATEGORY_CHANGE", "outra categoria é outro vínculo: encerre este e abra um novo")
        cat = people.category(b["category"])
        lacking = people.missing_terms(terms, cat)
        if lacking:
            raise ana.Error("PAYROLL_TERMS_INCOMPLETE", f"para {cat['name'].lower()}, faltam: {', '.join(lacking)}",
                            {"missing": lacking})
        if not valid_from:
            raise ana.Error("INVALID_PARAMETER", "informe a partir de quando valem as novas condições")
        start = valid_from
    latest = ana.sql_one("SELECT id, valid_from FROM payroll.contract WHERE bond_id = $1 ORDER BY valid_from DESC LIMIT 1",
                         bond)
    corrected, closed = False, None
    if latest:
        if start < latest["valid_from"]:
            raise ana.Error("PAYROLL_CONTRACT_PAST",
                            f"as condições atuais valem desde {people.date_br(latest['valid_from'])}: registre a partir "
                            "dessa data (correção) ou depois dela")
        if start == latest["valid_from"]:
            ana.sql_exec("DELETE FROM payroll.contract WHERE id = $1", latest["id"])
            corrected = True
        else:
            ana.sql_exec("UPDATE payroll.contract SET valid_to = $2::date - 1 WHERE id = $1", latest["id"], start)
            closed = latest["id"]
    contract = ana.sql_value(
        "INSERT INTO payroll.contract (bond_id, employee_id, valid_from, role, cbo, weekly_hours, salary, salary_unit, "
        "  union_code, cost_center, reason, created_by) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12) RETURNING id",
        bond, employee, start, role.strip(), cbo, weekly_hours, salary, salary_unit, union_code, cost_center,
        reason.strip(), ana.context.user)
    return {"bond": bond, "contract": contract, "created_bond": created_bond, "corrected": corrected, "closed": closed}
