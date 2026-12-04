# ana:description Fornecedores certificados: listas para escolher fornecedor, tipo de certificação, lista pública ou exceção
# ana:exposed yes
# ana:read_only yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Choices for the forms of spec 071."""

PARAMS = {"kind": {"type": "str", "required": True, "label": "lista",
                   "choices": [["suppliers", "fornecedores"], ["cert_types", "tipos de certificação"],
                               ["sources", "listas públicas"], ["exceptions", "exceções pendentes"],
                               ["hits", "achados abertos"], ["certifications", "certificações"]]},
          "q": {"type": "str", "label": "busca"}}


def main(kind, q=None):
    like = f"%{(q or '').strip()}%"
    if kind == "suppliers":
        return [{"value": r["id"], "label": r["name"] + (f" — {r['tax_id']}" if r["tax_id"] else "")} for r in ana.sql(
            "SELECT id, name, tax_id FROM base.party WHERE kind IN ('supplier', 'both') AND active "
            "AND (name ILIKE $1 OR tax_id ILIKE $1) ORDER BY name LIMIT 50", like)]
    if kind == "cert_types":
        return [{"value": r["code"], "label": r["name"]} for r in ana.sql(
            "SELECT code, name FROM supplier.cert_type WHERE active AND (name ILIKE $1 OR code ILIKE $1) ORDER BY name LIMIT 50",
            like)]
    if kind == "sources":
        return [{"value": r["code"], "label": r["name"]} for r in ana.sql(
            "SELECT code, name FROM supplier.list_source WHERE name ILIKE $1 OR code ILIKE $1 ORDER BY name LIMIT 50", like)]
    if kind == "exceptions":
        return [{"value": r["id"], "label": f"{r['id']} — {r['name']}: {r['reason'][:60]}"} for r in ana.sql(
            "SELECT e.id, p.name, e.reason FROM supplier.exception e JOIN base.party p ON p.id = e.party_id "
            "WHERE e.status IN ('pending', 'approved') AND p.name ILIKE $1 ORDER BY e.id DESC LIMIT 50", like)]
    if kind == "hits":
        return [{"value": r["id"], "label": f"{r['id']} — {r['name']} ({r['source']})"} for r in ana.sql(
            "SELECT h.id, p.name, h.source FROM supplier.list_hit h JOIN base.party p ON p.id = h.party_id "
            "WHERE h.status IN ('open', 'confirmed') AND p.name ILIKE $1 ORDER BY h.id DESC LIMIT 50", like)]
    if kind == "certifications":
        return [{"value": r["id"], "label": f"{r['id']} — {r['name']}: {r['type_name']} até {r['valid_until']:%d/%m/%Y}"}
                for r in ana.sql(
            "SELECT c.id, p.name, t.name AS type_name, c.valid_until FROM supplier.certification c "
            "JOIN base.party p ON p.id = c.party_id JOIN supplier.cert_type t ON t.code = c.cert_type "
            "WHERE c.status IN ('valid', 'pending_review') AND p.name ILIKE $1 ORDER BY c.id DESC LIMIT 50", like)]
    raise ana.Error("INVALID_PARAMETER", f"lista desconhecida: {kind}")
