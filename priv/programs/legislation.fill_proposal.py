# ana:description Legislação vigiada: preenche a proposta — vigência da norma e o que muda (regra ou linha de tabela)
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (T-070-04, D3; phase 1: manual). The person reads the norm and states what changes from when: a rule in
force gets a new validity (a draft copied from it, spec 049) with the formulas that change, or a table gets a new row.
The test cases run at once; nothing changes in the calculation until another person approves."""

from ana_lib.legislation import watch

PARAMS = {
    "proposal": {"type": "int", "required": True, "label": "proposta",
                 "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}},
    "valid_from": {"type": "date", "required": True, "label": "vigência da norma (a partir de)"},
    "rule": {"type": "int", "label": "regra em vigor que muda",
             "lookup": {"program": "tax.lookup", "params": {"kind": "rules"}}},
    "formula": {"type": "str", "label": "fórmula que muda (ex.: rate)"},
    "expression": {"type": "str", "label": "nova expressão (ex.: 0.195)"},
    "table": {"type": "str", "label": "ou: tabela que muda (ex.: icms_internal)"},
    "key": {"type": "str", "label": "chave da tabela (ex.: SP)"},
    "value": {"type": "decimal", "label": "novo valor da tabela"},
    "changes": {"type": "dict", "label": "várias mudanças: {rules: [{rule, formulas: [[nome, expressão]]}], tables: [{table_name, key, value, data}]}"},
    "title": {"type": "str", "label": "título (vazio = o da publicação)"},
}


def main(proposal, valid_from, rule=None, formula=None, expression=None, table=None, key=None, value=None, changes=None,
         title=None):
    rules = list((changes or {}).get("rules") or [])
    tables = list((changes or {}).get("tables") or [])
    if rule:
        if bool(formula) != bool(expression):
            raise ana.Error("INVALID_PARAMETER", "informe a fórmula e a nova expressão juntas")
        rules.append({"rule": rule, "formulas": [[formula, expression]] if formula else []})
    if table:
        tables.append({"table_name": table, "key": key, "value": value})
    r = watch.fill(proposal, valid_from, rules, tables, title)
    changed = r["cases"]["changed"]
    ana.log(f"proposta {proposal}: {len(r['rules'])} regra(s) em rascunho, {len(r['tables'])} linha(s) de tabela; "
            f"{r['cases']['run']} caso(s) rodados, {len(changed)} mudam")
    ana.actions([{"label": "Medir o impacto", "program": "legislation.impact", "params": {"proposal": proposal}, "open": True},
                 {"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": proposal}, "open": True}],
                title="Próximos passos")
    return r
