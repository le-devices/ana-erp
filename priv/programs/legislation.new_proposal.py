# ana:description Legislação vigiada: registra à mão uma norma (aviso do contador, leitura própria) como proposta
# ana:exposed yes
# ana:category Fiscal/Legislação
"""Spec 070 (D3): the same path as a collected publication from here on — fill, cases, impact, four eyes."""

from ana_lib.legislation import watch

PARAMS = {"title": {"type": "str", "required": True, "label": "norma (ex.: Decreto 12.345/2026 — ICMS SP 19,5%)"},
          "link": {"type": "str", "label": "link oficial (https)"},
          "excerpt": {"type": "str", "label": "trecho que muda o cálculo"}}


def main(title, link=None, excerpt=None):
    pid = watch.new_proposal(title, link, excerpt or "")
    ana.actions([{"label": "Preencher (vigência e o que muda)", "program": "legislation.fill_proposal",
                  "params": {"proposal": pid}, "open": True, "style": "primary"}], title="Próximos passos")
    return {"proposal": pid}
