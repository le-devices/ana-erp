# ana:description Ficha trabalhista: vínculo, condições com vigência, dados pessoais, dependentes e o que falta
# ana:restricted yes
# ana:exposed yes
# ana:read_only yes
# ana:command ficha
# ana:category Pessoal/Cadastro trabalhista
"""Spec 073 (T-073-01, D2, D9, D10). Without a person, the employees with their current bond and terms; with one, the
record: the bond and the history of its terms (each with its validity and reason), the personal data, the dependents
and — first — what the category still asks for. Only group "pessoal" opens it (the salary is confidential); the CPF of
a dependent appears masked, as in spec 080 (D8)."""

from ana_lib.finance.receipt_rules import masked
from ana_lib.payroll import people
from ana_lib.util.format import date_br

PARAMS = {
    "employee": {"type": "int", "label": "colaborador (vazio = todos)", "order": 1,
                 "lookup": {"program": "projects.lookup", "params": {"kind": "employees"}}},
    "inactive": {"type": "bool", "default": False, "label": "incluir vínculos encerrados", "order": 2},
}
RESULT = {"keys": ["employee", "bonds", "missing", "dependents", "items"]}


def listing(inactive):
    rows = ana.sql(
        "SELECT e.id, e.name, b.id AS bond, b.category, c.name AS category_name, b.registration, b.admitted_on, b.ended_on, "
        "  t.role, t.salary, t.salary_unit, t.cost_center, t.valid_from "
        "FROM projects.employee e "
        "LEFT JOIN LATERAL (SELECT * FROM payroll.bond b WHERE b.employee_id = e.id ORDER BY b.admitted_on DESC LIMIT 1) b ON true "
        "LEFT JOIN payroll.category c ON c.code = b.category "
        "LEFT JOIN LATERAL (SELECT * FROM payroll.contract t WHERE t.bond_id = b.id ORDER BY t.valid_from DESC LIMIT 1) t ON true "
        "WHERE e.active AND ($1 OR b.id IS NULL OR b.ended_on IS NULL OR b.ended_on >= current_date) "
        "ORDER BY b.id IS NULL, e.name LIMIT 1000", inactive)
    items = [{"employee": r["id"], "name": r["name"], "bond": r["bond"], "category": r["category"]} for r in rows]
    ana.table([{"colaborador": r["name"], "categoria": r["category_name"] or "sem vínculo",
                "matrícula": r["registration"] or "—", "admissão": date_br(r["admitted_on"]) or "—",
                "cargo": r["role"] or "—", "salário": people.salary_text(r) if r["salary"] is not None else "—",
                "centro de custo": r["cost_center"] or "—",
                "_actions": [{"label": "Ficha", "program": "payroll.employee", "params": {"employee": r["id"]}, "open": True}]
                + ([] if r["bond"] else [{"label": "Registrar vínculo", "program": "payroll.save_contract", "open": True,
                                          "params": {"_form": "1", "employee": r["id"]}}])}
               for r in rows], title="Colaboradores e vínculos",
              empty="Nenhum colaborador ativo: cadastre em Cadastros › Colaboradores.")
    return {"employee": None, "bonds": [], "missing": [], "dependents": [], "items": items}


def main(employee=None, inactive=False):
    if employee is None:
        return listing(inactive)
    e = people.employee(employee)
    p = people.person(employee) or {}
    bonds = people.bonds(employee)
    current = next((b for b in bonds if b["ended_on"] is None), None)
    missing = []
    if current:
        cat = people.category(current["category"])
        missing = people.missing_person(p, cat)
        if current["terms"]:
            missing += people.missing_terms(current["terms"][0], cat)
    elif not bonds:
        missing = ["vínculo (categoria, matrícula e admissão)"]
    terms0 = current["terms"][0] if current and current["terms"] else None
    ana.metrics([{"label": "Colaborador", "value": e["name"]},
                 {"label": "Categoria", "value": current["category_name"] if current else "sem vínculo ativo"},
                 {"label": "Cargo", "value": terms0["role"] if terms0 else "—"},
                 {"label": "Salário", "value": people.salary_text(terms0) if terms0 else "—"},
                 {"label": "Falta", "value": len(missing), "good": not missing}])
    if missing:
        ana.table([{"o que falta": m} for m in missing], title="O que falta para a folha",
                  empty="Nada falta.", empty_good=True)
    ana.table([{"vínculo": f"{b['category_name']} — matrícula {b['registration']}",
                "período": people.period_text(t["valid_from"], t["valid_to"]),
                "cargo": t["role"], "CBO": t["cbo"] or "—",
                "jornada": f"{t['weekly_hours']} h/semana" if t["weekly_hours"] else "—",
                "salário": people.salary_text(t), "sindicato": t["union_code"] or "—",
                "centro de custo": t["cost_center"] or "—", "motivo": t["reason"], "por": t["created_by"]}
               for b in bonds for t in b["terms"]],
              title="Vínculo e condições (histórico com vigência)", empty="Sem vínculo registrado.")
    a = p.get("address") or {}
    sexes, races, maritals, educations = people.SEX, people.codes("race"), people.codes("marital"), people.codes("education")
    ana.table([{"dado": label, "valor": v or "—"} for label, v in (
        ("Data de nascimento", date_br(p.get("birth_date"))), ("Nome social", p.get("social_name")),
        ("Sexo", sexes.get(p.get("sex"))), ("Raça/cor", races.get(p.get("race"))),
        ("Estado civil", maritals.get(p.get("marital"))), ("Escolaridade", educations.get(p.get("education"))),
        ("CPF", e["tax_id"]), ("NIS", p.get("nis")), ("RG", p.get("rg")), ("Endereço", people.address_text(a)),
        ("Telefone", p.get("phone")), ("E-mail pessoal", p.get("email")))], title="Dados pessoais (sigilosos)")
    relations = people.codes("relation")
    deps = ana.sql("SELECT id, name, tax_id, birth_date, relation, income_tax, family_allowance, valid_from, valid_to "
                   "FROM payroll.dependent WHERE employee_id = $1 ORDER BY valid_to IS NOT NULL, birth_date", employee)
    ana.table([{"dependente": d["name"], "CPF": masked(d["tax_id"]) or "—", "nascimento": date_br(d["birth_date"]),
                "parentesco": relations.get(d["relation"], d["relation"]),
                "conta para": ", ".join(x for x, on in (("IRRF", d["income_tax"]), ("salário-família", d["family_allowance"])) if on) or "—",
                "vigência": people.period_text(d["valid_from"], d["valid_to"]),
                "_actions": [{"label": "Editar", "program": "payroll.save_dependent", "open": True,
                              "params": {"_form": "1", "id": d["id"], "employee": employee, "name": d["name"],
                                         "birth_date": str(d["birth_date"]), "relation": d["relation"],
                                         "income_tax": d["income_tax"], "family_allowance": d["family_allowance"],
                                         "valid_from": str(d["valid_from"]),
                                         "valid_to": str(d["valid_to"]) if d["valid_to"] else None}}]}
               for d in deps], title="Dependentes", empty="Nenhum dependente.")
    actions = [{"label": "Dados pessoais", "program": "payroll.save_person", "open": True,
                "params": {"_form": "1", "employee": employee}},
               {"label": "Novo dependente", "program": "payroll.save_dependent", "open": True,
                "params": {"_form": "1", "employee": employee}}]
    if current:
        actions.append({"label": "Novas condições (reajuste, promoção…)", "program": "payroll.save_contract", "open": True,
                        "params": {"_form": "1", "employee": employee, "bond": current["id"],
                                   "role": terms0["role"] if terms0 else None, "cbo": terms0["cbo"] if terms0 else None,
                                   "weekly_hours": str(terms0["weekly_hours"]) if terms0 and terms0["weekly_hours"] else None,
                                   "salary_unit": terms0["salary_unit"] if terms0 else "month",
                                   "union_code": terms0["union_code"] if terms0 else None,
                                   "cost_center": terms0["cost_center"] if terms0 else None, "reason": "Reajuste"}})
    else:
        actions.append({"label": "Registrar vínculo", "program": "payroll.save_contract", "open": True,
                        "params": {"_form": "1", "employee": employee}})
    actions.append({"label": "Todos os colaboradores", "program": "payroll.employee", "open": True})
    ana.actions(actions)
    return {"employee": employee, "missing": missing,
            "bonds": [{"id": b["id"], "category": b["category"], "registration": b["registration"],
                       "admitted_on": str(b["admitted_on"]), "ended_on": str(b["ended_on"]) if b["ended_on"] else None,
                       "terms": [{"id": t["id"], "valid_from": str(t["valid_from"]),
                                  "valid_to": str(t["valid_to"]) if t["valid_to"] else None, "role": t["role"],
                                  "salary": str(t["salary"]), "reason": t["reason"]} for t in b["terms"]]}
                      for b in bonds],
            "dependents": [{"id": d["id"], "name": d["name"], "income_tax": d["income_tax"],
                            "valid_to": str(d["valid_to"]) if d["valid_to"] else None} for d in deps],
            "items": []}
