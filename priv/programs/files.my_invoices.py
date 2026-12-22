# ana:description Minhas faturas: títulos, PDFs e notas fiscais do cliente da conta do portal
# ana:portal yes
# ana:command faturas
# ana:category Documentos e arquivos/Portal
"""Spec 016 (H3, CA-016-05). For an external portal account: its receivable bills and the
invoice PDFs shared in its folder. Internal users choose the customer."""

from ana_lib.docs.common import link as doc_link
from ana_lib.util.format import money

PARAMS = {"customer": {"type": "int", "label": "cliente (só para usuários internos)"}}


def main(customer=None):
    party = ana.context.party or customer
    if not party:
        raise ana.Error("INVALID_PARAMETER", "informe o cliente")
    if ana.context.party and customer and int(customer) != int(ana.context.party):
        raise ana.Error("FORBIDDEN", "a conta do portal só vê as próprias faturas")
    bills = ana.sql("SELECT id, document, issue_date, due_date, amount, status FROM finance.bill "
                    "WHERE party_id = $1 AND kind = 'receivable' AND NOT fiscal_hold ORDER BY issue_date DESC, id DESC LIMIT 200", party)
    labels = {"open": "em aberto", "settled": "paga", "cancelled": "cancelada"}
    # Spec 035 (CA-035-01): each invoice opens with its installments, charges and origin.
    ana.table([{"documento": b["document"], "_open": doc_link("bill", b["id"]), "emissão": b["issue_date"], "vencimento": b["due_date"],
                "valor": money(b["amount"]), "situação": labels.get(b["status"], b["status"]),
                "_actions": [{"label": "PDF", "program": "finance.bill_pdf", "params": {"bill": b["id"]}, "download": True}]}
               for b in bills],
              title="Faturas")
    # Spec 059 (D7): the authorized notes, with the DANFSE and the XML delivered to the customer's folder.
    notes = ana.sql("SELECT id, number, status, amount, delivered_at, danfse_file, xml_file FROM fiscal.document "
                    "WHERE party_id = $1 AND status IN ('authorized', 'cancelled') ORDER BY id DESC LIMIT 200", party)
    if notes:
        ana.table([{"nota": n["number"], "_open": doc_link("fiscal_document", n["id"]), "valor": money(n["amount"]),
                    "situação": "autorizada" if n["status"] == "authorized" else "cancelada",
                    "entregue": n["delivered_at"] or "a caminho",
                    "_actions": [a for a in ({"label": "DANFSE", "program": "fiscal.note_file",
                                              "params": {"document": n["id"], "kind": "danfse"}, "download": True}
                                             if n["danfse_file"] else None,
                                             {"label": "XML", "program": "fiscal.note_file",
                                              "params": {"document": n["id"], "kind": "xml"}, "download": True}
                                             if n["xml_file"] else None) if a]}
                   for n in notes], title="Notas fiscais")
    try:
        folder = ana.files.folder(entity=("party", int(party)), subfolder="Faturas", create=False)
        pdfs = ana.files.list(folder)["files"]
    except ana.Error:
        pdfs = []
    if pdfs:
        ana.table([{"arquivo": f["name"], "atualizado": f["updated_at"]} for f in pdfs],
                  title="PDFs (baixe em Arquivos)")
    return {"bills": len(bills), "pdfs": [f["name"] for f in pdfs], "notes": len(notes)}
