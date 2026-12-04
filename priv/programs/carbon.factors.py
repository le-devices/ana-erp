# ana:description Emissões: fatores de emissão em vigor, com fonte e vigência, e o que ainda falta para calcular
# ana:exposed yes
# ana:read_only yes
# ana:command fatores
# ana:category Produção/Emissões
"""Spec 071 (T-071-05, RF-071-01, D1). The factors in force by basis, the catalog keys still without a value (the
emission of those facts is not computed — never invented), the items bought without a way to compute and the history
of imports and adjustments."""

from ana_lib.carbon import common

PARAMS = {}


def main():
    manage = common.can_manage()
    rows = ana.sql("SELECT id, basis, key, kg_co2e, per, region, valid_from, valid_to, source, source_url, package, reason, "
                   "created_by FROM carbon.factor WHERE valid_to IS NULL OR valid_to >= current_date "
                   "ORDER BY basis, key, region NULLS FIRST, valid_from LIMIT 1000")
    ana.table([{"fator de": common.BASIS[r["basis"]], "código": r["key"], "kg CO₂e": r["kg_co2e"], "por": common.PER[r["per"]],
                "UF": r["region"] or "nacional", "desde": r["valid_from"], "até": r["valid_to"] or "—",
                "fonte": r["source"] + (f" ({r['source_url']})" if r["source_url"] else ""),
                "_actions": [{"label": "Ajustar", "program": "carbon.save_factor",
                              "params": {"basis": r["basis"], "key": r["key"], "per": r["per"], "region": r["region"],
                                         "source": r["source"]}}] if manage else []} for r in rows],
              title="Fatores em vigor",
              empty="Nenhum fator cadastrado: as emissões não são calculadas até a empresa trazer os fatores do ano.",
              empty_action={"label": "Importar os fatores do ano", "program": "carbon.import_factors"} if manage else None,
              empty_good=not manage)
    missing = ana.sql("SELECT k.basis, k.key, k.name, k.per, k.source, k.source_url FROM carbon.factor_key k "
                      "WHERE NOT EXISTS (SELECT 1 FROM carbon.factor f WHERE f.basis = k.basis AND f.key = k.key "
                      "  AND f.valid_from <= current_date AND (f.valid_to IS NULL OR f.valid_to >= current_date)) "
                      "ORDER BY k.basis, k.name")
    ana.table([{"falta": m["name"], "por": common.PER[m["per"]], "onde buscar": m["source"] + (f" ({m['source_url']})" if m["source_url"] else ""),
                "_actions": [{"label": "Informar", "program": "carbon.save_factor",
                              "params": {"basis": m["basis"], "key": m["key"], "per": m["per"], "source": m["source"],
                                         "source_url": m["source_url"]}}] if manage else []} for m in missing],
              title="Catálogo sem valor vigente", empty="Energia, combustíveis e modais têm fator vigente", empty_good=True)
    uncovered = ana.sql(
        "SELECT p.code, p.description, count(*) AS receipts FROM supply.receipt_line rl "
        "JOIN supply.receipt rc ON rc.id = rl.receipt_id "
        "JOIN supply.purchase_order_line l ON l.order_id = rc.order_id AND l.line = rl.order_line "
        "JOIN base.product p ON p.id = l.product_id "
        "WHERE rl.co2e_kg IS NULL AND rc.received_at >= current_date - 90 AND carbon.enabled() "
        "GROUP BY p.code, p.description ORDER BY count(*) DESC LIMIT 50")
    ana.table([{"item": f"{u['code']} — {u['description']}", "recebimentos sem emissão (90 dias)": u["receipts"],
                "_actions": [{"label": "Dar um fator", "program": "carbon.save_factor",
                              "params": {"basis": "product", "key": u["code"]}}] if manage else []} for u in uncovered],
              title="Compras sem emissão calculada",
              empty="Todas as compras dos últimos 90 dias têm emissão (ou não há fatores)", empty_good=True)
    changes = ana.sql("SELECT kind, cardinality(factors) AS n, note, created_by, created_at FROM carbon.factor_change "
                      "ORDER BY id DESC LIMIT 20")
    ana.table([{"quando": c["created_at"], "o quê": {"import": "importação", "adjust": "ajuste", "close": "encerramento"}[c["kind"]],
                "fatores": c["n"], "motivo": c["note"], "quem": c["created_by"]} for c in changes],
              title="Últimas mudanças", empty="Nenhuma mudança de fator ainda", empty_good=True)
    if manage:
        ana.actions([{"label": "Importar os fatores do ano", "program": "carbon.import_factors", "style": "primary"},
                     {"label": "Novo fator", "program": "carbon.save_factor"},
                     {"label": "Pegada e emissões", "program": "carbon.footprint", "open": True}], title="Próximos passos")
    return {"factors": len(rows), "missing": len(missing)}
