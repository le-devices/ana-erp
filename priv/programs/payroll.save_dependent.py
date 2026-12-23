# ana:description Dependente do colaborador para a folha (IRRF, salário-família), com vigência
# ana:restricted yes
# ana:category Pessoal/Cadastro trabalhista
"""Spec 073 (T-073-01, D2, D9). A dependent counts for the IRRF and for the salário-família from a date, and stops
counting at another (valid_to) — the history of who counted in which month stays for the calculation of that month.
The IRRF asks for the dependent's CPF; the database refuses the same CPF twice for the same employee. "Remover" is for
a record made by mistake: a dependent who stops counting gets an end date instead."""

from ana_lib.payroll import people

PARAMS = {
    "id": {"type": "int", "label": "dependente (id; vazio = novo)", "order": 1},
    "employee": {"type": "int", "required": True, "label": "colaborador", "order": 2,
                 "lookup": {"program": "projects.lookup", "params": {"kind": "employees"}}},
    "name": {"type": "str", "required": True, "label": "nome", "order": 3},
    "tax_id": {"type": "str", "label": "CPF", "order": 4},
    "birth_date": {"type": "date", "required": True, "label": "data de nascimento", "order": 5},
    "relation": {"type": "str", "default": "03", "label": "parentesco (código do eSocial)", "order": 6,
                 "choices": [["01", "Cônjuge"], ["02", "Companheiro(a)"], ["03", "Filho(a) ou enteado(a)"],
                             ["04", "Filho(a) ou enteado(a) universitário(a), até 24 anos"], ["06", "Irmão(ã), neto(a) ou bisneto(a) sob guarda"],
                             ["09", "Pais, avós e bisavós"], ["10", "Menor pobre sob guarda judicial"],
                             ["11", "Pessoa incapaz sob tutela ou curatela"], ["12", "Ex-cônjuge"], ["99", "Agregado/outros"]]},
    "income_tax": {"type": "bool", "default": False, "label": "conta para o IRRF", "order": 7},
    "family_allowance": {"type": "bool", "default": False, "label": "conta para o salário-família", "order": 8},
    "valid_from": {"type": "date", "label": "conta a partir de (padrão: hoje)", "order": 9},
    "valid_to": {"min": {"field": "valid_from"}, "type": "date", "label": "deixa de contar em", "order": 10},
    "remove": {"type": "bool", "default": False, "label": "remover (cadastro feito por engano)", "order": 11},
}
RESULT = {"keys": ["id", "created", "removed"]}
NEXT = [{"label": "Ficha trabalhista", "program": "payroll.employee", "open": True}]


def main(employee, name, birth_date, relation="03", tax_id=None, income_tax=False, family_allowance=False,
         valid_from=None, valid_to=None, id=None, remove=False):
    people.employee(employee)
    if id is not None and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM payroll.dependent WHERE id = $1 AND employee_id = $2)",
                                            id, employee):
        raise ana.Error("DEPENDENT_NOT_FOUND", f"dependente {id} não existe para este colaborador")
    if remove:
        if id is None:
            raise ana.Error("INVALID_PARAMETER", "informe o dependente a remover")
        ana.sql_exec("DELETE FROM payroll.dependent WHERE id = $1", id)
        return {"id": id, "created": False, "removed": True}
    people.check_code("relation", relation, "parentesco")
    tax_id = (tax_id or "").strip() or None
    if tax_id:
        if not ana.sql_value("SELECT base.valid_cpf($1)", tax_id):
            raise ana.Error("INVALID_TAX_ID", f"CPF inválido: {tax_id}")
        tax_id = ana.sql_value("SELECT base.format_tax_id($1)", tax_id)
    if income_tax and not tax_id:
        raise ana.Error("INVALID_PARAMETER", "para contar no IRRF, o dependente precisa do CPF")
    today = ana.sql_value("SELECT current_date")
    if birth_date > today:
        raise ana.Error("INVALID_PARAMETER", "a data de nascimento não pode ser no futuro")
    start = valid_from or (ana.sql_value("SELECT valid_from FROM payroll.dependent WHERE id = $1", id) if id else None) or today
    if valid_to is not None and valid_to < start:
        raise ana.Error("INVALID_PARAMETER", "o fim vem depois do início")
    same = ana.sql_value("SELECT id FROM payroll.dependent WHERE employee_id = $1 AND tax_id = $2 AND id IS DISTINCT FROM $3",
                         employee, tax_id, id) if tax_id else None
    if same:
        raise ana.Error("DUPLICATE_TAX_ID", f"este CPF já é de outro dependente do colaborador (id {same})")
    if id is None:
        new = ana.sql_value("INSERT INTO payroll.dependent (employee_id, name, tax_id, birth_date, relation, income_tax, "
                            "  family_allowance, valid_from, valid_to) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9) RETURNING id",
                            employee, name.strip(), tax_id, birth_date, relation, income_tax, family_allowance, start, valid_to)
        return {"id": new, "created": True, "removed": False}
    ana.sql_exec("UPDATE payroll.dependent SET name = $2, tax_id = $3, birth_date = $4, relation = $5, income_tax = $6, "
                 "family_allowance = $7, valid_from = $8, valid_to = $9 WHERE id = $1",
                 id, name.strip(), tax_id, birth_date, relation, income_tax, family_allowance, start, valid_to)
    return {"id": id, "created": False, "removed": False}
