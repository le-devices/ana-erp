# ana:description Emissões: listas para escolher combustível, modal, chave do catálogo ou fator
# ana:exposed yes
# ana:read_only yes
# ana:menu no
# ana:category Produção/Emissões
"""Choices for the forms of spec 071, phase 2."""

PARAMS = {"kind": {"type": "str", "required": True, "label": "lista",
                   "choices": [["fuels", "combustíveis"], ["transport_modes", "modais"], ["keys", "catálogo"],
                               ["factors", "fatores em vigor"]]},
          "q": {"type": "str", "label": "busca"}}


def main(kind, q=None):
    like = f"%{(q or '').strip()}%"
    if kind in ("fuels", "transport_modes"):
        basis = "fuel" if kind == "fuels" else "transport_mode"
        return [{"value": r["key"], "label": r["name"]} for r in ana.sql(
            "SELECT key, name FROM carbon.factor_key WHERE basis = $1 AND (name ILIKE $2 OR key ILIKE $2) ORDER BY name",
            basis, like)]
    if kind == "keys":
        return [{"value": f"{r['basis']}:{r['key']}", "label": r["name"]} for r in ana.sql(
            "SELECT basis, key, name FROM carbon.factor_key WHERE name ILIKE $1 OR key ILIKE $1 ORDER BY basis, name", like)]
    if kind == "factors":
        return [{"value": r["id"], "label": f"{r['id']} — {r['basis']} {r['key']}: {r['kg_co2e']} kg CO₂e/{r['per']}"}
                for r in ana.sql(
            "SELECT id, basis, key, kg_co2e, per FROM carbon.factor WHERE (valid_to IS NULL OR valid_to >= current_date) "
            "AND (key ILIKE $1 OR source ILIKE $1) ORDER BY basis, key LIMIT 50", like)]
    raise ana.Error("INVALID_PARAMETER", f"lista desconhecida: {kind}")
