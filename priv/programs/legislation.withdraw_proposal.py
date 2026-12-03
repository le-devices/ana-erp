# ana:description Legislação vigiada: retira uma proposta enviada (ainda não decidida) para ajustar
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070: back to preparation, before anyone decided."""

from ana_lib.legislation import watch

PARAMS = {"proposal": {"type": "int", "required": True, "label": "proposta",
                       "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}}}


def main(proposal):
    return watch.back_to_draft(proposal)
