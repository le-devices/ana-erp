# ana:description Cobra os títulos de uma fatura quando a nota fiscal dela é autorizada — chamada pelo canal com o governo
# ana:menu no
# ana:category Financeiro/Cobrança
"""Spec 059 (D3, etapa 4). With the emission on, the bills of a sale wait for the note; the channel with the government
(spec 072) runs this program after the authority's answer, as who invoiced, with the transmission's result. Authorized:
the database has already released the bills (fiscal.release_bills); the charges of the payment term with a connector go
now, one per installment, as invoicing would have issued them. Any other answer: nothing here (the rejection is a task,
written by the database)."""

PARAMS = {
    "transmission": {"type": "int", "required": True, "label": "transmissão"},
    "doc_key": {"type": "str", "label": "chave do documento"},
    "obligation": {"type": "str", "label": "obrigação"},
    "status": {"type": "str", "required": True, "label": "resultado"},
    "code": {"type": "str", "label": "código"},
    "message": {"type": "str", "label": "mensagem"},
    "protocol": {"type": "str", "label": "protocolo"},
}
RESULT = {"keys": ["charges"]}

METHOD = {"pix": "pix", "boleto": "boleto", "credit_card": "card_link"}


def main(transmission, status, doc_key=None, obligation=None, code=None, message=None, protocol=None):
    if status != "authorized":
        return {"charges": []}
    bills = ana.sql("SELECT b.id, t.connector, t.method FROM fiscal.document d "
                    "JOIN finance.bill b ON b.fiscal_document_id = d.id "
                    "JOIN finance.payment_term t ON t.code = b.payment_term "
                    "WHERE d.transmission_id = $1 AND d.status = 'authorized' AND b.status = 'open' AND NOT b.fiscal_hold "
                    "  AND t.connector IS NOT NULL AND t.method = ANY($2) "
                    "  AND NOT EXISTS (SELECT 1 FROM finance.charge c WHERE c.bill_id = b.id AND c.status IN ('requested', 'issued')) "
                    "ORDER BY b.id", int(transmission), sorted(METHOD))
    charges = []
    for b in bills:
        # one charge request per installment (queued in the outbox), as invoicing issues them
        charges.append(ana.call("finance.create_charge", bill=b["id"], connector=b["connector"], method=METHOD[b["method"]])["charge"])
    return {"charges": charges}
