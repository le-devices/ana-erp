# ana:description Importa o arquivo de vendas no cartão da credenciadora: baixa os títulos pagos e espera cada parcela no extrato
# ana:exposed yes
# ana:command cartao
# ana:category Financeiro/Conciliação bancária
"""Spec 080 fase 2, etapa 2 (T-080-08b, D6, RF-080-09, CA-080-07). Each card sale of the acquirer's file becomes a
receipt (one per sale: the key is the acquirer, the date and the sale's id, so importing the file again writes
nothing), with one credit per installment. Identified — by the company's order informed in the sale, or amount and
date — it settles the bill against "cartões a receber" with the acquirer's fee; what is not identified stops with the
reason and the action that resolves it, in the Receipts screen. Each credit of the acquirer in the statement clears
its installments: now, if the statement came first, or when it comes (finance.reconcile)."""

import datetime

from ana_lib.finance import receipt_rules, return_files, statement

PARAMS = {
    "acquirer": {"type": "str", "required": True, "label": "credenciadora", "order": 1,
                 "lookup": {"program": "finance.lookup", "params": {"kind": "card_acquirers"}}},
    "content": {"type": "str", "required": True, "label": "conteúdo do arquivo", "order": 2},
    "file_name": {"type": "str", "label": "nome do arquivo", "order": 3},
}

MAX_SALES = 100000


def main(acquirer, content, file_name=None):
    code = acquirer.strip().upper()
    acq = ana.sql_one("SELECT code, name, bank_account, layout FROM finance.card_acquirer WHERE code = $1 AND active", code)
    if not acq:
        raise ana.Error("NOT_FOUND", f"credenciadora {code} não cadastrada ou inativa")
    sales, others = return_files.parse_card_csv(content or "", acq["layout"])
    if len(sales) > MAX_SALES:
        raise ana.Error("LIMIT_EXCEEDED", f"o arquivo tem {len(sales)} vendas; o limite é {MAX_SALES} por arquivo")
    account = acq["bank_account"]
    items = [{"method": "card",
              "txn_key": receipt_rules.txn_key("card", acquirer=code, sale_id=x["sale_id"], sold_on=x["sold_on"]),
              "occurred_at": datetime.datetime.combine(x["sold_on"], datetime.time(0, 0)), "amount": x["gross"],
              "bank_account": account, "auth_code": x["auth_code"], "reference": x["reference"], "fee": x["fee"],
              "net": x["net"], "credit_date": x["credit_date"], "source": "return_file"} for x in sales]
    ids = receipt_rules.record(items)
    keys = [it["txn_key"] for it in items]
    credits = [(ids[k], c) for k, x in zip(keys, sales) for c in x["credits"]]
    if credits:
        # Each installment the acquirer will credit; a file imported again (or a later file listing the same sale)
        # finds them already there.
        ana.sql_exec("INSERT INTO finance.receipt_credit (receipt_id, installment, net, credit_date) "
                     "SELECT * FROM unnest($1::bigint[], $2::smallint[], $3::numeric[], $4::date[]) ON CONFLICT DO NOTHING",
                     [r for r, _ in credits], [c["installment"] for _, c in credits], [c["net"] for _, c in credits],
                     [c["credit_date"] for _, c in credits])
    # created_at = now(): inserted by this transaction (a file imported again finds its receipts already there).
    rows = ana.sql("SELECT id, status, created_at = now() AS new FROM finance.receipt WHERE id = ANY($1)", sorted(set(ids.values())))
    new = sum(1 for r in rows if r["new"])
    pending = [r["id"] for r in rows if r["status"] in ("stopped", "identified")]
    result = receipt_rules.identify(pending, ana.context.user) if pending else {"identified": 0, "posted": 0, "stopped": {}}
    # The acquirer's credit already in the statement (it came before the file): cleared now.
    credited = statement.card_payouts(account, ana.context.user)
    stopped = sum(result["stopped"].values())
    ana.metrics([{"label": "Vendas no arquivo", "value": len(sales)},
                 {"label": "Parcelas a receber", "value": len(credits)},
                 {"label": "Baixadas agora", "value": result["posted"], "status": "ok"},
                 {"label": "Já importadas antes", "value": len(sales) - new},
                 {"label": "Paradas (veja o motivo)", "value": stopped, "status": "warn" if stopped else "ok"},
                 {"label": "Créditos da credenciadora encontrados no extrato", "value": credited}],
                title=f"Cartão — {acq['name']}")
    if others:
        ana.log("Linhas do arquivo que não são dinheiro: " + ", ".join(f"{k}: {v}" for k, v in sorted(others.items())), "info")
    ana.log_summary({"Vendas": len(sales), "Baixadas": result["posted"], "Paradas": stopped})
    if stopped:
        ana.actions([{"label": "Ver os recebimentos parados", "program": "finance.receipts",
                      "params": {"view": "stopped", "method": "card"}, "style": "primary", "open": True}],
                    title="Próximo passo")
    return {"acquirer": code, "sales": len(sales), "installments": len(credits), "new": new, "posted": result["posted"],
            "stopped": result["stopped"], "credited": credited, "other_lines": others, "file_name": file_name}
