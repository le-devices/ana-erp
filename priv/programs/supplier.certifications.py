# ana:description Fornecedores certificados: certificações e licenças de um fornecedor, o que a política exige e se ele está bloqueado
# ana:exposed yes
# ana:read_only yes
# ana:command certificacoes
# ana:category Compras/Fornecedores certificados
"""Spec 071 (T-071-01..04): the "Certificações" tab of the supplier — documents with validity, what the policy requires
of it and what is missing, exceptions, findings of the public lists, and the ways out."""

from ana_lib.supplier import policy

PARAMS = {"supplier": {"type": "int", "required": True, "label": "fornecedor",
                       "lookup": {"program": "supplier.lookup", "params": {"kind": "suppliers"}}}}


def main(supplier):
    p = policy.party(supplier)
    today = policy.today()
    certs = ana.sql("SELECT c.id, c.cert_type, t.name, c.number, c.issuer, c.valid_until, c.status, c.file_id, "
                    "  c.submitted_via, c.submitted_by, c.reviewed_by, c.review_note FROM supplier.certification c "
                    "JOIN supplier.cert_type t ON t.code = c.cert_type WHERE c.party_id = $1 "
                    "ORDER BY c.status = 'pending_review' DESC, c.valid_until DESC, c.id DESC LIMIT 200", p["id"])
    reqs = policy.requirements_of(p["id"])
    hits = ana.sql("SELECT h.id, s.name, h.found_at, h.detail, h.status FROM supplier.list_hit h "
                   "JOIN supplier.list_source s ON s.code = h.source WHERE h.party_id = $1 ORDER BY h.id DESC LIMIT 50", p["id"])
    exc = ana.sql("SELECT id, cert_type, valid_until, status, requested_by, approved_by FROM supplier.exception "
                  "WHERE party_id = $1 AND status IN ('pending', 'approved') AND valid_until > now() ORDER BY id DESC", p["id"])
    missing = [r for r in reqs if not r["valid_until"] or r["valid_until"] < today]
    standing = [h for h in hits if h["status"] in ("open", "confirmed")]
    soon = [c for c in certs if c["status"] == "valid" and 0 <= (c["valid_until"] - today).days <= 30]
    blocked = bool(standing) or bool(missing and not [e for e in exc if e["status"] == "approved" and not e["cert_type"]])
    ana.metrics([{"label": "Situação", "value": "bloqueado" if blocked else "regular",
                  "status": "bad" if blocked else "ok"},
                 {"label": "Exigências não atendidas", "value": len(missing), "status": "bad" if missing else "ok"},
                 {"label": "Vencem em 30 dias", "value": len(soon), "status": "warn" if soon else "ok"},
                 {"label": "Listas públicas", "value": len(standing) or "nada consta",
                  "status": "bad" if standing else "ok"}],
                title=f"{p['name']}" + (f" — {p['tax_id']}" if p["tax_id"] else ""))
    manage = policy.can_manage()
    ana.table([{"exigida": r["name"], "por": {"all": "todos", "item_group": f"grupo de itens {r['scope_value']}",
                                               "product": f"item {r['scope_value']}",
                                               "supplier_group": f"grupo {r['scope_value']}"}[r["scope"]],
                "válida até": r["valid_until"] or "—",
                "situação": "ok" if r["valid_until"] and r["valid_until"] >= today else "falta: bloqueia",
                "_actions": [{"label": "Registrar", "program": "supplier.save_certification",
                              "params": {"supplier": p["id"], "cert_type": r["cert_type"]}}] if manage else []}
               for r in reqs], title="O que a política exige deste fornecedor",
              empty="A política não exige certificação deste fornecedor", empty_good=True)

    def acts(c):
        out = []
        if c["file_id"]:
            out.append({"label": "Abrir o documento", "program": "files.download", "params": {"file": c["file_id"]}, "open": True})
        if manage and c["status"] == "pending_review":
            out += [{"label": "Aprovar", "program": "supplier.review_certification",
                     "params": {"certification": c["id"], "approve": True}, "style": "primary",
                     "confirm": f"Conferiu o documento? Ele passa a valer até {c['valid_until']:%d/%m/%Y}."},
                    {"label": "Recusar", "program": "supplier.review_certification",
                     "params": {"certification": c["id"], "approve": False}, "open": True}]
        if manage and c["status"] == "valid":
            out.append({"label": "Cassada", "program": "supplier.revoke_certification", "params": {"certification": c["id"]},
                        "open": True})
        return out

    ana.table([{"tipo": c["name"], "número": c["number"] or "—", "emissor": c["issuer"] or "—", "validade": c["valid_until"],
                "situação": ("vencida" if c["status"] == "valid" and c["valid_until"] < today else policy.CERT_STATUS[c["status"]]),
                "enviada por": ("portal: " if c["submitted_via"] == "portal" else "") + c["submitted_by"],
                "conferida por": c["reviewed_by"] or "—", "_actions": acts(c)} for c in certs],
              title="Certificações e licenças", empty="Nenhuma certificação registrada",
              empty_action={"label": "Registrar certificação", "program": "supplier.save_certification",
                            "params": {"supplier": p["id"]}} if manage else None,
              empty_good=not manage)
    if exc:
        ana.table([{"exceção": e["id"], "certificação": e["cert_type"] or "qualquer", "até": e["valid_until"],
                    "situação": "aprovada" if e["status"] == "approved" else "aguarda aprovação",
                    "pedida por": e["requested_by"], "aprovada por": e["approved_by"] or "—"} for e in exc],
                  title="Exceções em vigor")
    if hits:
        ana.table([{"lista": h["name"], "encontrado em": h["found_at"], "o que consta": h["detail"],
                    "situação": {"open": "a revisar (bloqueia)", "confirmed": "confirmado (bloqueia)",
                                 "cleared": "liberado"}[h["status"]],
                    "_actions": [{"label": "Revisar", "program": "supplier.list_hits", "params": {"hit": h["id"]}, "open": True}]
                    if h["status"] != "cleared" else []} for h in hits], title="Listas públicas")
    out = []
    if manage:
        out = [{"label": "Registrar certificação", "program": "supplier.save_certification", "params": {"supplier": p["id"]},
                "style": "primary"},
               {"label": "Pedir exceção", "program": "supplier.request_exception", "params": {"supplier": p["id"]}},
               {"label": "Consultar as listas públicas agora", "program": "supplier.list_check", "params": {"supplier": p["id"]},
                "open": True}]
    ana.actions(out, title="Próximos passos")
    return {"supplier": p["id"], "blocked": blocked, "missing": [r["cert_type"] for r in missing],
            "hits": [h["id"] for h in standing], "certifications": [{"id": c["id"], "type": c["cert_type"],
                                                                      "status": c["status"]} for c in certs]}
