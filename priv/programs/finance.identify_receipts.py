# ana:description Identifica de novo os recebimentos parados que um cadastro, associação, liberação ou título novo destravou
# ana:menu no
# ana:category Financeiro/Recebimentos
"""Spec 080 (D4, RF-080-05). Run by the core (ana_receipts, as the robot "system") when a fact marks stopped receipts
for reprocessing — never by a click on each line. `receipts` given: only those (a person's action on the screen)."""

from ana_lib.finance import receipt_rules

PARAMS = {
    "receipts": {"type": "list", "label": "recebimentos (vazio = os marcados para reprocessar)"},
    "limit": {"type": "int", "default": 500, "label": "no máximo"},
}


def main(receipts=None, limit=500):
    ids = [int(x) for x in receipts] if receipts else receipt_rules.pending_recheck(max(1, min(int(limit), 5000)))
    if not ids:
        return {"identified": 0, "posted": 0, "stopped": {}, "more": False}
    r = receipt_rules.identify(ids, ana.context.user)
    ana.log_summary({"Reprocessados": len(r["receipts"]), "Lançados": r["posted"], "Identificados": r["identified"],
                     "Ainda parados": sum(r["stopped"].values())})
    more = not receipts and ana.sql_value("SELECT EXISTS (SELECT 1 FROM finance.receipt WHERE recheck)")
    return {"identified": r["identified"], "posted": r["posted"], "stopped": r["stopped"], "more": bool(more)}
