# ana:description Legislação vigiada: envia a proposta preenchida para outra pessoa do fiscal aprovar
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (D3, RF-070-04): whoever submits is recorded and cannot approve (four eyes)."""

from ana_lib.legislation import watch

PARAMS = {"proposal": {"type": "int", "required": True, "label": "proposta",
                       "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}}}


def main(proposal):
    r = watch.submit(proposal)
    ana.log(f"proposta {proposal} enviada: outra pessoa do fiscal decide")
    ana.offer_undo("legislation.withdraw_proposal", {"proposal": proposal}, label="Retirar o envio")
    return r
