# ana:description Legislação vigiada: aplica na proposta o que a leitura da norma sugeriu (vigência e o que muda)
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (T-070-07, D5). Who applies the suggestion fills the proposal — the rules become drafts and the cases run, as
when filled by hand — and so cannot approve it: another person of the tax area does (four eyes)."""

from ana_lib.legislation import watch

PARAMS = {"proposal": {"type": "int", "required": True, "label": "proposta",
                       "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}},
          "title": {"type": "str", "label": "título (vazio = o da publicação)"}}
NEXT = [{"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": "{{params.proposal}}"},
         "open": True}]


def main(proposal, title=None):
    r = watch.apply_suggestion(proposal, title)
    ana.log(f"proposta {proposal}: sugestão aplicada — {len(r['rules'])} regra(s) em rascunho, {len(r['tables'])} linha(s) "
            f"de tabela; {r['cases']['run']} caso(s) rodados, {len(r['cases']['changed'])} mudam")
    return r
