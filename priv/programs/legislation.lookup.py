# ana:description Legislação vigiada: listas para escolher fonte, proposta ou publicação
# ana:exposed yes
# ana:read_only yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Choices for the forms of spec 070."""

PARAMS = {"kind": {"type": "str", "required": True, "label": "lista",
                   "choices": [["sources", "fontes"], ["proposals", "propostas"]]},
          "q": {"type": "str", "label": "busca"}}


def main(kind, q=None):
    like = f"%{(q or '').strip()}%"
    if kind == "sources":
        return [{"value": r["code"], "label": r["name"]} for r in ana.sql(
            "SELECT code, name FROM legislation.source WHERE name ILIKE $1 OR code ILIKE $1 ORDER BY name LIMIT 50", like)]
    if kind == "proposals":
        return [{"value": r["id"], "label": f"{r['id']} — {r['title']}"} for r in ana.sql(
            "SELECT id, title FROM legislation.proposal WHERE status IN ('draft', 'submitted') AND title ILIKE $1 "
            "ORDER BY id DESC LIMIT 50", like)]
    raise ana.Error("INVALID_PARAMETER", f"lista desconhecida: {kind}")
