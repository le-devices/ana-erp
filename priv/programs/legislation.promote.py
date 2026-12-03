# ana:description Legislação vigiada: uma publicação descartada que importa vira proposta (com a prova coletada agora)
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (D2): the filter may miss; a person decides. The proof is collected and kept now."""

from ana_lib.legislation import watch

PARAMS = {"publication": {"type": "int", "required": True, "label": "publicação"}}


def main(publication):
    pid = watch.promote(publication)
    ana.actions([{"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": pid}, "open": True}],
                title="Próximos passos")
    return {"proposal": pid}
