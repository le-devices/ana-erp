# ana:description Legislação vigiada: o modelo de linguagem do assistente lê a norma de novo e sugere a proposta
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (T-070-07, D5, RF-070-06). The norm is data: the model has no tools and answers only the proposal's schema,
validated against the rules and tables the company has. The suggestion is kept apart — nothing changes until a person
applies it and another approves. Without a model configured in the assistant (spec 052), the proposal stays manual."""

from ana_lib.legislation import watch
from ana_lib.tax import admin

PARAMS = {"proposal": {"type": "int", "required": True, "label": "proposta",
                       "lookup": {"program": "legislation.lookup", "params": {"kind": "proposals"}}}}
NEXT = [{"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": "{{params.proposal}}"},
         "open": True}]


def main(proposal):
    admin.require_tax()
    r = watch.suggest(proposal)
    if r is None:
        ana.log("sem modelo de linguagem ligado no assistente (ou a leitura está desligada em fiscal.legislacao_leitura_modelo): "
                "preencha a proposta à mão")
        return {"proposal": proposal, "suggestion": None}
    if r.get("error"):
        ana.log(r["error"])
    else:
        ana.log(f"leitura de {r['model']}: {len(r['rules'])} regra(s) e {len(r['tables'])} linha(s) de tabela sugeridas, "
                f"confiança {r['confidence']} — confira e aplique na proposta")
    return {"proposal": proposal, "suggestion": r}
