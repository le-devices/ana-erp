# ana:description Minhas certificações: o que a empresa exige de você, o que vence e o envio do documento renovado
# ana:exposed yes
# ana:read_only yes
# ana:portal yes
# ana:command minhas_certificacoes
# ana:category Documentos e arquivos/Portal
"""Spec 071 (T-071-03, D8): the supplier's side, in the portal. It sees only its own certifications and what the buying
company requires of it; the renewed document goes to its "Certificações" folder (upload for that supplier only) and is
sent with "Enviar documento renovado" — it counts after Purchasing checks it."""

from ana_lib.supplier import policy

PARAMS = {"supplier": {"type": "int", "label": "fornecedor (só para usuários internos)",
                       "lookup": {"program": "supplier.lookup", "params": {"kind": "suppliers"}}}}
STATUS = {"pending_review": "em conferência", "valid": "válida", "rejected": "recusada", "revoked": "cassada",
          "replaced": "substituída"}


def main(supplier=None):
    party = ana.context.party or supplier
    if not party:
        raise ana.Error("INVALID_PARAMETER", "informe o fornecedor")
    if ana.context.party and supplier and int(supplier) != int(ana.context.party):
        raise ana.Error("FORBIDDEN", "a conta do portal só vê as certificações da própria empresa")
    p = policy.party(party)
    today = policy.today()
    folder = policy.submission_folder(p["id"])
    reqs = policy.requirements_of(p["id"])
    certs = ana.sql("SELECT c.id, c.cert_type, t.name, c.number, c.valid_until, c.status, c.review_note "
                    "FROM supplier.certification c JOIN supplier.cert_type t ON t.code = c.cert_type "
                    "WHERE c.party_id = $1 AND c.status <> 'replaced' ORDER BY c.valid_until DESC, c.id DESC LIMIT 100", p["id"])
    ana.table([{"documento exigido": r["name"], "código": r["cert_type"], "válido até": r["valid_until"] or "—",
                "situação": "em dia" if r["valid_until"] and (r["valid_until"] - today).days > 30
                else ("vence em breve" if r["valid_until"] and r["valid_until"] >= today else "pendente"),
                "_actions": [{"label": "Enviar documento renovado", "program": "supplier.submit_certification",
                              "params": {"cert_type": r["cert_type"]}}]} for r in reqs],
              title=f"O que a empresa exige de {p['name']}",
              empty="Nenhum documento exigido no momento", empty_good=True)
    ana.table([{"documento": c["name"], "número": c["number"] or "—", "validade": c["valid_until"],
                "situação": "vencida" if c["status"] == "valid" and c["valid_until"] < today else STATUS[c["status"]],
                "observação": c["review_note"] or "—"} for c in certs],
              title="Documentos enviados", empty="Nenhum documento registrado ainda")
    ana.actions([{"label": "Enviar documento renovado", "program": "supplier.submit_certification", "style": "primary"}],
                title=f"Envie o arquivo para a pasta Certificações (pasta {folder}) e informe o tipo, o número e a validade")
    return {"supplier": p["id"], "folder": folder, "required": [r["cert_type"] for r in reqs],
            "certifications": [{"id": c["id"], "type": c["cert_type"], "status": c["status"]} for c in certs]}
