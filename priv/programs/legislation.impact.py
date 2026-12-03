# ana:description Legislação vigiada: mede quanto a proposta muda os impostos da empresa, mês a mês, pela projeção de cenários
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (T-070-05): the projection of spec 069 with the proposal in force from the date of the norm, against the
base. Only the tax differences are shown and kept with the proposal (one write)."""

from ana_lib.legislation import watch

PARAMS = {"proposal": {"type": "int", "required": True, "label": "proposta",
                       "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}},
          "weeks": {"type": "int", "default": 26, "label": "semanas de projeção (até 52)"}}


def main(proposal, weeks=26):
    r = watch.impact(proposal, max(4, min(int(weeks), 52)))
    sign = "aumenta" if r["monthly_avg"] > 0 else "reduz" if r["monthly_avg"] < 0 else "não muda"
    ana.metrics([{"label": "Por mês, a partir da vigência", "value": f"R$ {r['monthly_avg']:,.2f}",
                  "status": "warn" if r["monthly_avg"] > 0 else "ok", "hint": f"a mudança {sign} os impostos"},
                 {"label": f"No horizonte ({r['weeks']} semanas)", "value": f"R$ {r['total_change']:,.2f}"}],
                title="Impacto da proposta")
    ana.table([{"mês": m["month"], "imposto hoje": m["base"], "com a proposta": m["proposal"], "diferença": m["change"]}
               for m in r["monthly"]], title="Mês a mês", empty="Nenhum faturamento projetado no horizonte", empty_good=True)
    ana.table([{"cliente": c["name"], "diferença": c["change"]} for c in r["customers"]], title="Clientes mais afetados",
              empty="Nenhum cliente afetado", empty_good=True)
    ana.actions([{"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": proposal}, "open": True}],
                title="Próximos passos")
    return r
