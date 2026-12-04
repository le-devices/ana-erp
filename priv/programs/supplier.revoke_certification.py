# ana:description Fornecedores certificados: marca uma certificação como cassada (a política volta a bloquear)
# ana:exposed yes
# ana:menu no
# ana:category Compras/Fornecedores certificados
"""Spec 071 (D7): a license revoked by the authority stops counting at once; the open orders it was covering become
tasks for Purchasing (CA-071-03)."""

from ana_lib.supplier import policy

PARAMS = {"certification": {"type": "int", "required": True, "label": "certificação",
                            "lookup": {"program": "supplier.lookup", "params": {"kind": "certifications"}}},
          "reason": {"type": "str", "required": True, "label": "motivo (ex.: licença cassada pelo órgão em 01/12)"}}


def main(certification, reason):
    policy.require_manage()
    if len((reason or "").strip()) < 5:
        raise ana.Error("INVALID_PARAMETER", "diga o motivo")
    c = ana.sql_one("UPDATE supplier.certification SET status = 'revoked', review_note = $2, reviewed_by = $3, "
                    "reviewed_at = now() WHERE id = $1 AND status = 'valid' RETURNING party_id",
                    int(certification), reason.strip()[:500], ana.context.user)
    if not c:
        raise ana.Error("INVALID_STATE", f"certificação {certification} não está válida")
    tasks = policy.order_tasks(c["party_id"])
    return {"certification": int(certification), "status": "revoked", "order_tasks": tasks["opened"]}
