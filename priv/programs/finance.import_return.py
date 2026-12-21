# ana:description Importa o arquivo de retorno de boletos do banco (CNAB 240): baixa os títulos pagos sem duplicar
# ana:exposed yes
# ana:command retorno
# ana:category Financeiro/Conciliação bancária
"""Spec 080 fase 2, etapa 1 (T-080-08, D6, RF-080-09, CA-080-06). Each paid boleto of the bank's return file becomes a
receipt (one per boleto: the key is the account and the "nosso número", so importing the file again writes nothing).
Identified — by the document the company gave the boleto ("seu número"), the payer's CPF/CNPJ, or amount and date — it
settles the bill against "boletos liquidados a creditar" with the bank's fee; what is not identified stops with the
reason and the action that resolves it, in the Receipts screen. The bank's credit in the statement (one line per day
with the sum of the nets, or one per boleto) clears the transit account: now, if the statement came first, or when it
comes (finance.reconcile)."""

import datetime

from ana_lib.finance import receipt_rules, return_files, statement

PARAMS = {
    "bank_account": {"type": "str", "required": True, "label": "conta bancária do convênio", "order": 1,
                     "lookup": {"program": "finance.lookup", "params": {"kind": "bank_accounts"}}},
    "content": {"type": "str", "required": True, "label": "conteúdo do arquivo", "order": 2},
    "file_name": {"type": "str", "label": "nome do arquivo", "order": 3},
}

MAX_PAYMENTS = 100000


def main(bank_account, content, file_name=None):
    account = bank_account.strip().upper()
    if not ana.sql_value("SELECT 1 FROM finance.bank_account WHERE code = $1", account):
        raise ana.Error("NOT_FOUND", f"conta bancária {account} não cadastrada")
    if not return_files.is_collection_return(content or ""):
        raise ana.Error("INVALID_FORMAT", "o arquivo não é um retorno de boletos em CNAB 240 (segmentos T e U)")
    payments, others = return_files.parse_cnab240_collection(content)
    if len(payments) > MAX_PAYMENTS:
        raise ana.Error("LIMIT_EXCEEDED", f"o arquivo tem {len(payments)} pagamentos; o limite é {MAX_PAYMENTS} por arquivo")
    items = [{"method": "boleto",
              "txn_key": receipt_rules.txn_key("boleto", our_number=p["our_number"], bank_account=account),
              "occurred_at": datetime.datetime.combine(p["paid_on"], datetime.time(0, 0)), "amount": p["amount"],
              "bank_account": account, "payer_document": p["payer_document"], "payer_name": p["payer_name"],
              "our_number": p["our_number"], "reference": p["reference"], "fee": p["fee"], "net": p["net"],
              "interest": p["interest"], "discount": p["discount"],
              "credit_date": p["credit_date"], "source": "return_file"} for p in payments]
    ids = receipt_rules.record(items)
    # created_at = now(): inserted by this transaction (a file imported again finds its receipts already there).
    rows = ana.sql("SELECT id, status, created_at = now() AS new FROM finance.receipt WHERE id = ANY($1)", sorted(set(ids.values())))
    new = sum(1 for r in rows if r["new"])
    pending = [r["id"] for r in rows if r["status"] in ("stopped", "identified")]
    result = receipt_rules.identify(pending, ana.context.user) if pending else {"identified": 0, "posted": 0, "stopped": {}}
    # The bank's credit already in the statement (it came before the file): cleared now.
    credited = statement.collection_payouts(account, ana.context.user)
    stopped = sum(result["stopped"].values())
    ana.metrics([{"label": "Boletos pagos no arquivo", "value": len(payments)},
                 {"label": "Baixados agora", "value": result["posted"], "status": "ok"},
                 {"label": "Já importados antes", "value": len(payments) - new},
                 {"label": "Parados (veja o motivo)", "value": stopped, "status": "warn" if stopped else "ok"},
                 {"label": "Créditos do banco encontrados no extrato", "value": credited}])
    if others:
        ana.log("Outros movimentos do arquivo (sem dinheiro): " + ", ".join(f"{k}: {v}" for k, v in sorted(others.items())), "info")
    ana.log_summary({"Pagos": len(payments), "Baixados": result["posted"], "Parados": stopped})
    if stopped:
        ana.actions([{"label": "Ver os recebimentos parados", "program": "finance.receipts",
                      "params": {"view": "stopped", "method": "boleto"}, "style": "primary", "open": True}],
                    title="Próximo passo")
    return {"payments": len(payments), "new": new, "posted": result["posted"], "stopped": result["stopped"],
            "credited": credited, "other_movements": others, "file_name": file_name}
