# ana:description Legislação vigiada: aprova ou recusa uma proposta (outra pessoa do fiscal; vale na data da norma)
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (T-070-06, RF-070-04, CA-070-03, CA-070-04). Four eyes: whoever filled or submitted the proposal gets
LEGISLATION_FOUR_EYES. Approving activates the draft rules (conflicts refused and cases run, as in spec 049) and writes
the table rows, each from the date of the norm: the calculation does not change before it."""

from ana_lib.legislation import watch

PARAMS = {"proposal": {"type": "int", "required": True, "label": "proposta",
                       "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}},
          "approve": {"type": "bool", "required": True, "label": "aprovar (desmarcado = recusar)"},
          "reason": {"type": "str", "required": True, "label": "motivo (ex.: conferido com a norma e com o contador)"}}


def main(proposal, approve, reason):
    r = watch.decide(proposal, bool(approve), reason)
    if r["status"] == "approved":
        ana.log(f"proposta {proposal} aprovada: vale a partir de {r['valid_from']:%d/%m/%Y}")
    else:
        ana.log(f"proposta {proposal} recusada; os rascunhos foram descartados")
    ana.actions([{"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": proposal}, "open": True}],
                title="Próximos passos")
    return r
