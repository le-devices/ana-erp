# ana:description Fornecedores certificados: achados das listas públicas — o que consta, de que fonte e quando — para revisar
# ana:exposed yes
# ana:read_only yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D9, CA-071-06): a finding blocks until a person reviews it — confirming keeps the block; releasing needs
the reason."""

from ana_lib.supplier import policy

PARAMS = {"hit": {"type": "int", "label": "só este achado", "lookup": {"program": "supplier.lookup", "params": {"kind": "hits"}}},
          "all": {"type": "bool", "default": False, "label": "incluir os liberados"}}
STATUS = {"open": "a revisar (bloqueia)", "confirmed": "confirmado (bloqueia)", "cleared": "liberado"}


def main(hit=None, all=False):
    rows = ana.sql("SELECT h.id, h.party_id, p.name, p.tax_id, s.name AS source, h.found_at, h.detail, h.sha256, h.status, "
                   "  h.reviewed_by, h.reviewed_at, h.review_reason FROM supplier.list_hit h "
                   "JOIN base.party p ON p.id = h.party_id JOIN supplier.list_source s ON s.code = h.source "
                   "WHERE ($1::bigint IS NULL OR h.id = $1) AND ($1::bigint IS NOT NULL OR $2 OR h.status <> 'cleared') "
                   "ORDER BY h.status = 'open' DESC, h.id DESC LIMIT 200", hit, bool(all))
    manage = policy.can_manage()

    def acts(h):
        if not manage or h["status"] == "cleared":
            return []
        out = [{"label": "Liberar (com motivo)", "program": "supplier.review_hit", "params": {"hit": h["id"], "decision": "clear"},
                "open": True}]
        if h["status"] == "open":
            out.insert(0, {"label": "Confirmar (mantém o bloqueio)", "program": "supplier.review_hit",
                           "params": {"hit": h["id"], "decision": "confirm"}, "open": True})
        return out

    ana.table([{"fornecedor": h["name"], "CNPJ": h["tax_id"], "lista": h["source"], "encontrado em": h["found_at"],
                "o que consta": h["detail"], "prova (SHA-256)": h["sha256"] or "—", "situação": STATUS[h["status"]],
                "revisado por": h["reviewed_by"] or "—", "motivo": h["review_reason"] or "—", "_actions": acts(h),
                "_open": {"program": "supplier.certifications", "params": {"supplier": h["party_id"]}}} for h in rows],
              title="Achados das listas públicas", empty="Nenhum fornecedor encontrado nas listas", empty_good=True)
    return {"hits": [{"id": h["id"], "status": h["status"]} for h in rows]}
