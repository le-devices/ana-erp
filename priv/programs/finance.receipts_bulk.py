# ana:description Ação em massa sobre recebimentos ou pagamentos parados: só com o código do ensaio da mesma seleção
# ana:category Financeiro/Recebimentos
"""Spec 080 (D4, T-080-10, spec 056). Reprocessing is by event; a mass action stays for the exceptional case — a bank
that sent a day of PIX without the payer, a hundred card fees with no rule yet. It is always rehearsed first: the
rehearsal (F9) runs the action on the selection and undoes it, showing what would change and the code of that
selection; the action runs only with that code. A selection that changed since the rehearsal (a receipt arrived or
was solved) has another code and is refused: what runs is what was seen.
Actions: identify again, mark as returned (receipts only), post to an account (the statement lines of the selection,
when there is no bill — fees, salaries, taxes, yields)."""

import hashlib
import json

from ana_lib.finance import receipt_rules as rr
from ana_lib.finance import statement

PARAMS = {
    "action": {"type": "str", "required": True, "label": "ação", "order": 1,
               "choices": [["retry", "Identificar de novo"], ["returned", "Marcar como devolvidos (só recebimentos)"],
                           ["post_to", "Lançar numa conta (sem título)"]]},
    "direction": {"type": "str", "default": "in", "label": "sentido", "order": 2,
                  "choices": [["in", "Recebimentos (entradas)"], ["out", "Pagamentos (saídas)"]]},
    "reason": {"type": "str", "label": "motivo da parada", "order": 3,
               "choices": [["payer_unknown", "pagador ou favorecido não encontrado"], ["customer_blocked", "cliente bloqueado"],
                           ["no_bill", "nenhum título em aberto"], ["ambiguous", "mais de um título possível"],
                           ["amount_differs", "valor diferente do título"], ["already_paid", "título já pago"]]},
    "method": {"type": "str", "label": "forma", "order": 4,
               "choices": [["pix", "PIX"], ["boleto", "boleto"], ["card", "cartão"], ["transfer", "TED/DOC"],
                           ["deposit", "depósito"], ["other", "outro"]]},
    "bank_account": {"type": "str", "label": "conta bancária", "order": 5,
                     "lookup": {"program": "finance.lookup", "params": {"kind": "bank_accounts"}}},
    "start": {"type": "date", "label": "de", "order": 6},
    "end": {"min": {"field": "start"}, "type": "date", "label": "até", "order": 7},
    "text": {"type": "str", "label": "texto no histórico ou no documento do extrato", "order": 8},
    "receipts": {"type": "list", "label": "só estes (ids)", "order": 9},
    "account": {"type": "str", "label": "conta contábil (lançar numa conta)", "order": 10,
                "lookup": {"program": "finance.lookup", "params": {"kind": "accounts"}}},
    "cost_center": {"type": "str", "label": "centro de custo (lançar numa conta)", "order": 11,
                    "lookup": {"program": "finance.lookup", "params": {"kind": "cost_centers"}}},
    "note": {"type": "str", "label": "motivo ou histórico", "order": 12},
    "confirm": {"type": "str", "label": "código do ensaio (o ensaio, F9, mostra o código desta seleção)", "order": 13},
}
# Spec 085 (T-085-04): what main returns, as contract.
RESULT = {"value": "a seleção (quantos, código do ensaio) e o que foi feito"}
NEXT = [{"label": "Voltar aos recebimentos parados", "program": "finance.receipts", "params": {"view": "stopped"}, "open": True},
        {"label": "Voltar aos pagamentos parados", "program": "finance.receipts", "params": {"view": "stopped", "direction": "out"},
         "open": True}]
MAX = 1000
ACTIONS = {"retry": "identificar de novo", "returned": "marcar como devolvidos", "post_to": "lançar numa conta"}


def main(action, direction="in", reason=None, method=None, bank_account=None, start=None, end=None, text=None, receipts=None,
         account=None, cost_center=None, note=None, confirm=None):
    if action not in ACTIONS or direction not in ("in", "out"):
        raise ana.Error("INVALID_PARAMETER", "ação ou sentido desconhecido")
    if reason and reason not in rr.REASONS:
        raise ana.Error("INVALID_PARAMETER", "motivo desconhecido")
    note = (note or "").strip()
    if action == "returned" and direction == "out":
        raise ana.Error("INVALID_PARAMETER", "só um recebimento é devolvido")
    if action in ("returned", "post_to") and len(note) < 3:
        raise ana.Error("INVALID_PARAMETER", "explique o motivo (fica em cada um)")
    if action == "post_to":
        if not account or not ana.sql_value("SELECT count(*) FROM finance.account WHERE code = $1 AND postable", account):
            raise ana.Error("INVALID_PARAMETER", f"conta {account or ''} inexistente ou não lançável")
    acc = bank_account.strip().upper() if bank_account else None
    ids = [int(x) for x in receipts] if receipts else None
    # The stopped ones of the filter (identify again also takes the identified waiting for their line); the ones a
    # person or the worker holds right now are left out, as the worker does.
    # Issue #172 (L-106): what is read is the working set, never the history. The receipts come from their own index
    # (stopped or identified, migration 126). The text is looked for in the open lines — the reconciliation's working
    # set, with the expression of its trigram index (migration 053: the description and the document) — or in the
    # line of a stopped receipt that already left "open" (receipt_follow_line keeps those that came from more than the
    # statement). Written as one OR, the lines never lead: a plain filter on the line let the planner read the whole
    # statement first (200 thousand lines for 11 found, on a throwaway database). Each receipt's line is fetched by
    # its key (LATERAL … LIMIT 1, one per receipt): a join let the planner, which takes bank and status as unrelated,
    # read the whole statement into a hash when the history of the bank grew (8 003 lines for 3 stopped, L-106).
    rows = ana.sql(
        "SELECT r.id, r.occurred_at, r.amount, r.method, r.status, r.reason, r.payer_document, r.payer_name, r.line_id, "
        "  l.status AS line_status, l.description "
        "FROM finance.receipt r LEFT JOIN LATERAL (SELECT x.status, x.description, x.document "
        "  FROM finance.bank_statement_line x WHERE x.id = r.line_id LIMIT 1) l ON true "
        "WHERE r.direction = $1 AND r.status IN ('stopped', 'identified') AND (r.status = 'stopped' OR $2 = 'retry') "
        "  AND ($3::text IS NULL OR r.reason = $3) AND ($4::text IS NULL OR r.method = $4) "
        "  AND ($5::text IS NULL OR r.bank_account = $5) AND ($6::date IS NULL OR r.occurred_at >= $6::date) "
        "  AND ($7::date IS NULL OR r.occurred_at < $7::date + 1) "
        # ana:lint-ok leading_wildcard, function_on_column — the trigram index's expression (053) or the selection's own line
        "  AND ($8::text IS NULL "
        "       OR r.line_id IN (SELECT x.id FROM finance.bank_statement_line x WHERE x.status = 'open' "
        "                          AND lower(x.description || ' ' || COALESCE(x.document, '')) LIKE '%' || lower($8) || '%') "
        "       OR (l.status <> 'open' AND lower(l.description || ' ' || COALESCE(l.document, '')) LIKE '%' || lower($8) || '%')) "
        "  AND ($9::bigint[] IS NULL OR r.id = ANY($9)) "
        "ORDER BY r.occurred_at, r.id LIMIT $10 FOR UPDATE OF r SKIP LOCKED",
        direction, action, reason, method, acc, start, end, like_text(text), ids, MAX + 1)
    if len(rows) > MAX:
        raise ana.Error("SELECTION_TOO_LARGE", f"mais de {MAX} na seleção: restrinja o filtro (conta, período, motivo)")
    if action == "post_to":
        missing = [r["id"] for r in rows if not r["line_id"] or r["line_status"] != "open"]
        if missing:
            raise ana.Error("INVALID_PARAMETER", f"{len(missing)} da seleção não têm linha do extrato em aberto: "
                                                 "lançar numa conta vale só para o que está no extrato")
    code = selection_code(action, direction, account, cost_center, note, [r["id"] for r in rows])
    noun = "pagamento(s)" if direction == "out" else "recebimento(s)"
    if not ana.context.rehearsal:
        if not confirm:
            raise ana.Error("REHEARSAL_REQUIRED", "ação em massa só depois do ensaio (F9): ele mostra o efeito e o código "
                                                  "que confirma esta seleção")
        if confirm.strip().upper() != code:
            raise ana.Error("SELECTION_CHANGED", f"a seleção mudou desde o ensaio (agora {len(rows)} {noun}): ensaie de novo")
    if not rows:
        ana.table([], title="Seleção", empty=f"Nenhum {noun[:-3]} parado neste filtro.", empty_good=True)
        return {"selected": 0, "code": code, "done": 0}
    done = apply(action, rows, account, cost_center, note)
    ana.log_summary({"Selecionados": len(rows), ACTIONS[action].capitalize(): done})
    shown = rows[:50]
    ana.table([{"quando": r["occurred_at"], "forma": rr.METHODS.get(r["method"], r["method"]), "valor": r["amount"],
                "pessoa": " — ".join(x for x in (rr.masked(r["payer_document"]), r["payer_name"]) if x) or "—",
                "histórico": r["description"] or "—",
                "situação": rr.STATUS[r["status"]] + (f": {rr.reason_text(direction, r['reason'])}" if r["reason"] else "")}
               for r in shown], title=f"Seleção — {len(rows)} {noun}" + (" (os 50 primeiros)" if len(rows) > 50 else ""))
    if ana.context.rehearsal:
        what = f"{ACTIONS[action]}: {len(rows)} {noun}" + (f" na conta {account}" if action == "post_to" else "")
        ana.metrics([{"label": "Selecionados", "value": len(rows)}, {"label": "Código do ensaio", "value": code}])
        params = {"action": action, "direction": direction, "reason": reason, "method": method, "bank_account": acc,
                  "start": start, "end": end, "text": text, "receipts": receipts, "account": account,
                  "cost_center": cost_center, "note": note, "confirm": code}
        ana.actions([{"label": f"Executar ({len(rows)})", "program": "finance.receipts_bulk", "style": "primary",
                      "params": {k: v for k, v in params.items() if v not in (None, "", [])},
                      "confirm": f"{what[0].upper()}{what[1:]}. É o que o ensaio mostrou; se a seleção mudar, a ação é recusada."}],
                    title="O ensaio não gravou nada")
    return {"selected": len(rows), "code": code, "done": done}


def like_text(text):
    """The text as itself inside LIKE: a % or _ typed by the person is a character, not "anything"."""
    t = (text or "").strip()
    return t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") if t else None


def selection_code(action, direction, account, cost_center, note, ids):
    """The rehearsal's code: the action, its target and exactly these receipts — another selection, another code."""
    raw = json.dumps([action, direction, account or "", cost_center or "", note, sorted(ids)], separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()[:8].upper()


def apply(action, rows, account, cost_center, note):
    ids = [r["id"] for r in rows]
    user = ana.context.user
    if action == "retry":
        return rr.identify(ids, user)["posted"]
    if action == "returned":
        n = ana.sql_exec("UPDATE finance.receipt SET status = 'returned', reason = NULL, layer = COALESCE(layer, 'manual'), "
                         "  explanation = $2, recheck = false, updated_at = now() WHERE id = ANY($1) AND status = 'stopped'",
                         ids, f"devolvido (em massa): {note}"[:500])
        for r in rows:
            ana.log(f"Recebimento de R$ {r['amount']:.2f} marcado como devolvido (em massa): {note}", "success",
                    object="receipt", key=str(r["id"]))
        return n
    lines = ana.sql("SELECT id, bank_account, posted_on, amount, description FROM finance.bank_statement_line "
                    "WHERE id = ANY($1) AND status = 'open' ORDER BY id FOR UPDATE", [r["line_id"] for r in rows])
    if len(lines) != len(rows):
        raise ana.Error("LINE_NOT_OPEN", "alguma linha do extrato foi conciliada enquanto isso: ensaie de novo")
    # The line's trigger posts each receipt (finance.receipt_follow_line), as the single action does.
    return len(statement.post_lines(lines, account, cost_center, note, "manual", user))
