# ana:description Modelo de conector: processa avisos de pagamento de um gateway genérico (webhook)
# ana:menu no
"""Template for gateway webhooks (spec 017, RF-017-10): copy it and adapt the mapping.

Expected event: {"id", "type": "charge.paid", "charge_id", "amount", "fee"?, "paid_at"?, "end_to_end_id"?,
"payer": {"document", "name"}?} — the payer and the PIX end-to-end id make the receipt of spec 080.
Other types are acknowledged and ignored. Settling is idempotent (finance.settle_charge)."""

PARAMS = {
    "event": {"type": "dict", "required": True, "label": "evento"},
    "connector": {"type": "dict", "required": True, "label": "conector"},
    "attempt": {"type": "int", "label": "tentativa"},
}
# Spec 085 (T-085-04): what main returns, as contract — the reader of the contract cannot tell it from the code.
RESULT = {"value": "o resultado da baixa da cobrança, ou o evento ignorado"}


def main(event, connector, attempt=1):
    e = event["payload"]
    if e.get("type") != "charge.paid":
        return {"ignored": e.get("type")}
    opts = connector.get("options") or {}
    payer = e.get("payer") or {}
    return ana.call("finance.settle_charge", external_id=str(e["charge_id"]), amount=e.get("amount"),
                    fee=e.get("fee") or 0, event_id=event["event_id"], bank_account=opts.get("bank_account", "CAIXA"),
                    end_to_end_id=e.get("end_to_end_id"), payer_document=payer.get("document"),
                    payer_name=payer.get("name"), paid_at=e.get("paid_at"))
