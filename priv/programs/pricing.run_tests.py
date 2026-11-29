# ana:description Preço: roda os casos de teste de preço e mostra o que mudou (esperado × calculado)
# ana:exposed yes
# ana:read_only yes
# ana:category Vendas/Preços
"""Spec 078 (T-078-04, D5): every case of the company against the rules in force. Publishing a rule, a scheme or a
reajuste runs the same cases against the candidate rules first (pricing.save_rule, pricing.adjust)."""

from ana_lib.pricing import engine

PARAMS = {}
NEXT = [{"label": "Qual preço vale?", "program": "pricing.explain", "params": {}, "open": True}]


def main():
    res = engine.run_cases(engine.load_cases(), engine.load())
    bad = [r for r in res if not r["ok"]]
    ana.metrics([{"label": "Casos", "value": len(res)}, {"label": "Com diferença", "value": len(bad), "status": "bad" if bad else "ok"}],
                title="Casos de teste de preço")
    ana.table([{"caso": r["name"], "situação": "confere" if r["ok"] else "diferente",
                "o que mudou": r.get("error") or "; ".join(f"{d['what']}: esperado {d['expected']}, calculado {d['got']}"
                                                         for d in r.get("diffs", []))}
               for r in res], title="Resultado", empty="Nenhum caso de teste ainda",
              empty_action={"label": "Guardar um caso de teste", "program": "pricing.save_test_case"})
    return {"cases": res, "failed": len(bad)}
