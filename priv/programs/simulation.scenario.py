# ana:description Uso simulado: o próximo passo de um cenário — personas percorrendo esteiras inteiras com variação e semente
# ana:menu no
"""Spec 067 (D2, RF-067-02). A scenario is a business pipeline from start to end — sale, purchase, field service,
production, project, stock — with variation drawn from the run's seed: items, quantities, partial deliveries,
cancellations, returns, partial receipts, and the human mistakes of each persona. The core asks the next step, runs it
as the persona's robot user (its own execution, its own COMMIT — the pipelines' automation runs as in real use), and
asks again with the result. Same seed, same data, same version: the same steps (RNF-067-02).

The answer is one of:
  {"action": "run", "persona", "program", "params", "save"?, "may_fail"?, "advance"?, "mistake"?}
  {"action": "probe", "probe": {...}, "timeout_s", "title"}   — wait until the pipeline reaches a state (simulation.probe)
  {"action": "race", "title", "mode", "steps": [run, run]}   — two personas act on the same document at once (D12)
  {"action": "check", "title", "ok", "detail"}               — what the scenario reads after a race: no state in between
  {"action": "done"}
A mistake (D12) carries "kind" (the catalog's) and "expect" (the business refusal it must get); "blank" asks the core
to empty a required parameter of the routine, read from the routine's own declaration.
This program only reads (it runs read-only): it decides, it does not act.

The plan is built again at every step (the same choices from the seed). A value the plan reads from the database is
read again at the next step: a setting changed by the scenario and restored at the end is saved by a step of its own
first (`save`), never read when the plan is built (L-053)."""

import datetime
import random
from decimal import Decimal

PARAMS = {"state": {"type": "dict", "required": True, "label": "estado do cenário"}}
# Spec 085 (T-085-04): what main returns, as contract — the reader of the contract cannot tell it from the code.
RESULT = {"value": "o próximo passo do cenário (spec 067)"}

# D1: how often each scenario happens in a working day (the mix of a small company that sells, buys, serves and makes).
MIX = {"venda": 4, "compra": 2, "campo": 1, "producao": 1, "projeto": 1, "estoque": 1, "cadastro": 1}
# Flow steps the pipelines automate when the run turns the flows on (the same as the business-process trails, spec 042).
FLOWS = {"purchase": {1: "auto", 2: "auto"}, "field": {3: "auto"}, "production": {1: "auto", 2: "auto", 4: "auto"}}


def rng(state, *parts):
    return random.Random(":".join(str(p) for p in (state["seed"], state.get("instance", 0), state["scenario"], *parts)))


def today(offset=0):
    return (datetime.date.today() + datetime.timedelta(days=offset)).isoformat()


def run(persona, program, params, save=None, may_fail=False):
    return {"action": "run", "persona": persona, "program": program, "params": params, "save": save, "may_fail": may_fail}


def probe(title, timeout_s=90, **p):
    return {"action": "probe", "probe": p, "timeout_s": timeout_s, "title": title}


def statement(lines):
    """The money arrives (or leaves) in the bank with the document's number: the bill settles by itself."""
    day = datetime.date.today().strftime("%d/%m/%Y")
    csv = "data;histórico;valor\n" + "".join(f"{day};{d};{str(a).replace('.', ',')}\n" for d, a in lines)
    return {"bank_account": "CAIXA", "format": "csv", "content": csv}


# ------------------------------------------------------------------ setup of the run (as who started it)
def names(tag):
    """The run's own records, named by its tag: nothing of the company's is touched."""
    return {"goods": [f"SIM{tag}A", f"SIM{tag}B"], "component": f"SIM{tag}C", "made": f"SIM{tag}M", "service": f"SIM{tag}S",
            "tag": tag}


def setup(state, s, r):
    n = names(state["tag"])
    tag, goods, comp, made, service = n["tag"], n["goods"], n["component"], n["made"], n["service"]
    prof = ana.sql_value("SELECT code FROM projects.rate_profile ORDER BY code LIMIT 1")
    return [
        run("admin", "base.save_party", {"name": f"Cliente Simulado {tag}", "state": "SP"}, "customer"),
        run("admin", "base.save_party", {"name": f"Fornecedor Simulado {tag}", "kind": "supplier", "state": "SP"}, "supplier"),
        run("admin", "base.save_product", {"code": goods[0], "description": f"Mercadoria simulada A {tag}", "price": "50"}),
        run("admin", "base.save_product", {"code": goods[1], "description": f"Mercadoria simulada B {tag}", "price": "35"}),
        run("admin", "base.save_product", {"code": service, "description": f"Serviço simulado {tag}", "price": "80", "kind": "service"}),
        run("admin", "base.save_product", {"code": comp, "description": f"Componente simulado {tag}", "price": "5"}),
        run("admin", "base.save_product", {"code": made, "description": f"Produto fabricado simulado {tag}", "price": "90"}),
        run("admin", "inventory.stock_in", {"product": goods[0], "quantity": 2000, "warehouse": "CENTRAL", "unit_cost": "20"}),
        run("admin", "inventory.stock_in", {"product": goods[1], "quantity": 2000, "warehouse": "CENTRAL", "unit_cost": "15"}),
        run("admin", "inventory.stock_in", {"product": goods[0], "quantity": 200, "warehouse": "LAB", "unit_cost": "20"}),
        run("admin", "inventory.stock_in", {"product": comp, "quantity": 5000, "warehouse": "CENTRAL", "unit_cost": "5"}),
        run("admin", "logistics.save_carrier", {"name": f"Transportadora Simulada {tag}"}, "carrier"),
        run("admin", "production.save_item_plan", {"product": made, "make_or_buy": "make", "lead_time_days": 1, "standard_cost": "12"}),
        run("admin", "production.save_structure", {"product": made, "lines": [{"component": comp, "quantity": 2}]}),
        run("admin", "projects.save_employee", {"name": f"Técnico Simulado {tag}", "profile": prof, "hourly_cost": "40",
                                                  "username": free_username(state["personas"]["tecnico"]["username"])}, "employee"),
        lambda: run("admin", "field.save_technician", {"employee": s["employee"]["id"], "warehouse": "LAB"}),
        lambda: run("admin", "supply.save_supplier_item", {"product": goods[0], "supplier": s["supplier"]["id"], "price": "20",
                                                            "lead_time_days": 3, "preferred": True}),
        run("admin", "supply.settings", {"limit_kind": "group", "limit_target": "sim_aprovadores"}),
        # Spec 080 fase 2 (T-080-08b): the card acquirer the sales paid by card come from (the same for every run).
        run("admin", "finance.save_card_acquirer", {"code": CARD_ACQUIRER, "name": "Credenciadora da simulação",
                                                     "bank_account": "CAIXA"}),
        # D12: a customer blocked for credit, for the seller's mistake of selling to it
        run("admin", "base.save_party", {"name": f"Cliente Bloqueado Simulado {tag}", "state": "SP"}, "blocked"),
        lambda: run("admin", "finance.credit_block", {"customer": s["blocked"]["id"], "action": "block",
                                                      "reason": f"simulação {tag}: atraso recorrente"}),
    ]


def free_username(username):
    """The run's technician is the technician persona's employee (its "my week" has something to show), when no
    employee is the persona's yet: the system user of an employee is unique (L-049) — an earlier run's keeps it."""
    taken = ana.sql_value("SELECT 1 FROM projects.employee WHERE username = $1", username)
    return None if taken else username


# ------------------------------------------------------------------ scenarios
def venda(state, s, r):
    u = state["setup"]
    qty = r.randint(1, 5)
    lines = [{"product": r.choice(u["goods"]), "quantity": qty}]
    if r.random() < 0.4:
        lines.append({"product": u["service"], "quantity": 1})
    cancel = r.random() < 0.15
    deliver = r.random() < 0.7
    give_back = r.random() < 0.2
    n = lambda: s["order"]["number"]                                            # noqa: E731
    steps = [run("vendedor", "sales.create_order", {"customer": u["customer"], "items": lines}, "order")]
    if cancel:
        return steps + [run("vendedor", "sales.cancel_order", {"number": n}, "cancel")]
    steps += [lambda: run("almoxarife", "logistics.ship", {"order": n(), "carrier": u["carrier"]}, "shipment")]
    if deliver:
        steps += [lambda: run("almoxarife", "logistics.deliver", {"shipment": s["shipment"]["shipment"], "received_by": "Cliente"})
                  if s.get("shipment", {}).get("shipment") else None]
    steps += [lambda: run("financeiro", "sales.invoice_order", {"number": n()})]
    if give_back:
        steps += [lambda: run("almoxarife", "logistics.register_return", {"customer": u["customer"], "order": n(),
                                                                           "items": [{"product": lines[0]["product"], "quantity": 1}],
                                                                           "reason": "simulação: cliente devolveu"})]
    paid_by = r.random()
    if paid_by < 0.25:
        # Spec 080 fase 2 (T-080-08): paid by boleto — the bank's return file settles the bill, then the bank's credit
        # of the net clears the transit account.
        steps += [lambda: pay_boleto(f"ORD-{n()}"), lambda: boleto_credit(f"ORD-{n()}")]
    elif paid_by < 0.40:
        # T-080-08b: paid by card — the acquirer's file settles the bill, then its credit clears "cartões a receber".
        steps += [lambda: pay_card(f"ORD-{n()}"), lambda: card_credit(f"ORD-{n()}")]
    else:
        steps += [lambda: pay_doc(f"ORD-{n()}")]
    return steps


BOLETO_FEE = Decimal("2.50")


def _cnab(line, start, text):
    return line[:start - 1] + text + line[start - 1 + len(text):]


def boleto_return(bills, day):
    """A bank's return file of boletos (FEBRABAN CNAB 240, segments T and U): each bill paid on `day`, the bank's fee
    taken from the credit of the same day. The "seu número" is the bill's document."""
    blank = "34100013" + " " * 232
    lines = [_cnab(blank, 8, "0"), _cnab(blank, 8, "1")]
    money = lambda v, w=15: str(int(Decimal(v) * 100)).rjust(w, "0")              # noqa: E731
    date = day.strftime("%d%m%Y")
    for b in bills:
        t = _cnab(_cnab(blank, 8, "3"), 14, "T")
        for start, text in ((16, "06"), (38, str(b["id"]).rjust(20, "0")), (59, b["document"][:15].ljust(15)), (74, date),
                            (82, money(b["amount"])), (133, "0"), (199, money(BOLETO_FEE))):
            t = _cnab(t, start, text)
        u = _cnab(_cnab(blank, 8, "3"), 14, "U")
        for start, text in ((16, "06"), (78, money(b["amount"])), (93, money(Decimal(b["amount"]) - BOLETO_FEE)),
                            (138, date), (146, date)):
            u = _cnab(u, start, text)
        lines += [t, u]
    lines += [_cnab(blank, 8, "5"), _cnab(blank, 8, "9")]
    return "\r\n".join(lines) + "\r\n"


def pay_boleto(doc):
    bills = ana.sql("SELECT id, document, amount FROM finance.bill WHERE status = 'open' AND kind = 'receivable' "
                    "AND (document = $1 OR document LIKE $1 || '/%') AND amount > $2 ORDER BY id", doc, BOLETO_FEE)
    if not bills:
        return None
    return run("financeiro", "finance.import_return",
               {"bank_account": "CAIXA", "content": boleto_return(bills, datetime.date.today()), "file_name": f"{doc}.ret"})


def boleto_credit(doc):
    """The bank credits the nets of the day's boletos in one line: it finds them by the date and clears the transit."""
    net = ana.sql_value("SELECT sum(net) FROM finance.receipt WHERE bank_account = 'CAIXA' AND status = 'posted' "
                        "AND net IS NOT NULL AND payout_line_id IS NULL AND (reference = $1 OR reference LIKE $1 || '/%')", doc)
    if not net:
        return None
    return run("financeiro", "finance.import_statement", statement([(f"CRED COBRANCA {doc}", net)]))


CARD_ACQUIRER = "SIMULACAO"
CARD_FEE = Decimal("0.03")


def card_sales(bills, day):
    """The acquirer's export of the day (default layout): each bill paid at once by card, credited the same day."""
    money = lambda v: f"{Decimal(v):.2f}".replace(".", ",")                       # noqa: E731
    date = day.strftime("%d/%m/%Y")
    rows = ["NSU;Autorização;Data da venda;Parcela;Valor bruto;Taxa;Valor líquido;Data prevista;Pedido;Status;Bandeira"]
    for b in bills:
        gross = Decimal(b["amount"])
        fee = (gross * CARD_FEE).quantize(Decimal("0.01"))
        rows.append(f"{b['id']};A{b['id']};{date};1/1;{money(gross)};{money(fee)};{money(gross - fee)};{date};{b['document']};"
                    "Aprovada;Visa")
    return "\n".join(rows) + "\n"


def pay_card(doc):
    bills = ana.sql("SELECT id, document, amount FROM finance.bill WHERE status = 'open' AND kind = 'receivable' "
                    "AND (document = $1 OR document LIKE $1 || '/%') ORDER BY id", doc)
    if not bills:
        return None
    return run("financeiro", "finance.import_card_file",
               {"acquirer": CARD_ACQUIRER, "content": card_sales(bills, datetime.date.today()), "file_name": f"{doc}.csv"})


def card_credit(doc):
    """The acquirer credits the day's installments in one line: found by the date, it clears the transit."""
    net = ana.sql_value("SELECT sum(c.net) FROM finance.receipt_credit c JOIN finance.receipt r ON r.id = c.receipt_id "
                        "WHERE r.bank_account = 'CAIXA' AND r.status = 'posted' AND c.payout_line_id IS NULL "
                        "AND (r.reference = $1 OR r.reference LIKE $1 || '/%')", doc)
    if not net:
        return None
    return run("financeiro", "finance.import_statement", statement([(f"CRED CARTAO {doc}", net)]))


def pay_doc(doc, twice=False):
    bills = ana.sql("SELECT document, amount FROM finance.bill WHERE status = 'open' AND (document = $1 OR document LIKE $1 || '/%') "
                    "ORDER BY id", doc)
    if not bills:
        return None
    step = run("financeiro", "finance.import_statement", statement([(f"PIX {b['document']} CLIENTE", b["amount"]) for b in bills]))
    if twice:
        # D12: the same statement imported twice at the same time (two people, or a person and the bank's robot) — the
        # second import finds the lines already there; the money is received once.
        return race("receber duas vezes o mesmo extrato", step, {**step, "persona": "contador"}, mode="once")
    return step


def settled_one_way(number):
    """CA-067-10: after invoicing and cancelling at once, the order is either invoiced with its bill or cancelled
    without one — never both, never half."""
    # the number as a number and the document as text: one parameter never has two types (L-067)
    o = ana.sql_one("SELECT status, (SELECT count(*) FROM finance.bill WHERE document = $2 OR document LIKE $2 || '/%') "
                    "AS bills FROM sales.sales_order WHERE number = $1", number, f"ORD-{number}")
    ok = bool(o) and ((o["status"] == "INVOICED" and o["bills"] > 0) or (o["status"] == "CANCELLED" and o["bills"] == 0))
    return verified("pedido faturado e cancelado ao mesmo tempo ficou num estado só", ok, {"order": number, "seen": o})


def received_once(doc):
    """D12: the statement imported twice holds each line once, and the bill of the document was settled once."""
    row = ana.sql_one("SELECT count(*) AS lines, count(DISTINCT description) AS bills FROM finance.bank_statement_line "
                      "WHERE description IN (SELECT 'PIX ' || document || ' CLIENTE' FROM finance.bill "
                      "WHERE document = $1 OR document LIKE $1 || '/%')", doc)
    left = ana.sql_value("SELECT count(*) FROM finance.bill WHERE status = 'open' AND (document = $1 OR document LIKE $1 || '/%')", doc)
    ok = bool(row) and row["lines"] == row["bills"] and not left
    return verified("extrato importado duas vezes ao mesmo tempo recebeu uma vez só", ok, {"document": doc, "lines": row, "open_bills": left})


def compra(state, s, r):
    u = state["setup"]
    qty = r.randint(5, 20)
    partial = r.random() < 0.3
    give_back = r.random() < 0.1
    auto = state.get("flows_on")
    req = lambda: s["request"]["number"]                                         # noqa: E731
    steps = [run("comprador", "supply.request_purchase", {"reason": "simulação", "product": u["goods"][0], "quantity": qty}, "request"),
             lambda: run("aprovador", "supply.approve_request", {"request": req()})]
    if auto:
        steps += [lambda: probe("compra aprovada vira ordem de compra sozinha", flow="purchase", key=str(req()), code="order",
                                statuses=["done"])]
    else:
        steps += [lambda: run("comprador", "supply.create_orders", {"requests": [req()]}, "orders")]
    po = lambda: ana.sql_value("SELECT max(o.number) FROM supply.purchase_order o JOIN supply.purchase_order_line l ON l.order_id = o.id "   # noqa: E731
                               "JOIN supply.purchase_request q ON q.id = l.request_id WHERE q.number = $1", req())
    if partial:
        steps += [lambda: run("almoxarife", "supply.receive", {"order": po(), "line": 1, "quantity": max(1, qty // 2)}),
                  lambda: run("almoxarife", "supply.receive", {"order": po(), "line": 1, "quantity": qty - max(1, qty // 2)})]
    else:
        steps += [lambda: run("almoxarife", "supply.receive", {"order": po()})]
    steps += [lambda: pay_supplier(po())]
    if give_back:
        steps += [lambda: run("almoxarife", "supply.return_to_supplier", {"order": po(), "line": 1, "quantity": 1, "reason": "avaria"})]
    return steps


def pay_supplier(po):
    bills = ana.sql("SELECT b.document, b.amount FROM finance.bill b JOIN supply.receipt r ON r.bill_id = b.id "
                    "JOIN supply.purchase_order o ON o.id = r.order_id WHERE o.number = $1 AND b.status = 'open'", po)
    if not bills:
        return None
    return run("financeiro", "finance.import_statement", statement([(f"PAG {b['document']} FORNECEDOR", -float(b["amount"])) for b in bills]))


def campo(state, s, r):
    u = state["setup"]
    auto = state.get("flows_on")
    hours = r.choice([1, 2, 3])
    use_part = r.random() < 0.6
    num = lambda: s["service_order"].get("number") or s["service_order"].get("order")   # noqa: E731
    steps = [run("vendedor", "field.open_order", {"customer": u["customer"], "description": "Manutenção simulada", "service": u["service"]},
                 "service_order"),
             lambda: run("gestor", "field.schedule", {"order": num(), "technician": u["employee"]["id"],
                                                      "start": free_start(u["employee"]["id"])}),
             lambda: run("tecnico", "field.start_trip", {"order": num()}),
             lambda: run("tecnico", "field.log_work", {"order": num(), "hours": hours, "km": r.randint(5, 40)})]
    if use_part:
        steps += [lambda: run("tecnico", "field.use_part", {"order": num(), "product": u["goods"][0], "quantity": 1})]
    steps += [lambda: run("tecnico", "field.sign_off", {"order": num(), "signed_by": "Cliente"})]
    if auto:
        steps += [lambda: probe("OS assinada é faturada sozinha", flow="field", key=str(num()), code="receipt", statuses=["waiting", "done"])]
    else:
        steps += [lambda: run("financeiro", "field.invoice_orders", {"orders": [num()]})]
    steps += [lambda: pay_doc(f"OS-{num()}")]
    return steps


def free_start(technician):
    """The manager books the technician after the last window already booked (issue #57): every simulated field
    scenario uses the same technician, so a fixed "one hour from now" clashed with the scenario before it. Decided when
    the step runs, not when the scenario is built, in the database's time zone (the one field.schedule reads)."""
    return ana.sql_value(
        "SELECT to_char(date_trunc('minute', greatest(now() + interval '1 hour', "
        "  COALESCE(max(upper(period)), now()) + interval '15 minutes')) + interval '1 minute', 'YYYY-MM-DD\"T\"HH24:MI') "
        "FROM field.assignment WHERE employee_id = $1 AND status <> 'cancelled'", technician)


def producao(state, s, r):
    u = state["setup"]
    auto = state.get("flows_on")
    qty = r.randint(2, 10)
    wo = lambda: s["work_order"]["order"]                                        # noqa: E731
    steps = [run("producao", "production.create_order", {"product": u["made"], "quantity": qty, "warehouse": "CENTRAL",
                                                         "due_date": today(3)}, "work_order")]
    if auto:
        steps += [lambda: probe("ordem liberada e componentes requisitados sozinhos", flow="production", key=str(wo()), code="make",
                                statuses=["waiting"])]
    else:
        steps += [lambda: run("producao", "production.release_order", {"order": wo()}),
                  lambda: run("almoxarife", "production.issue_components", {"order": wo()})]
    steps += [lambda: run("producao", "production.deliver", {"order": wo(), "good_qty": qty, "complete": True})]
    if auto:
        steps += [lambda: probe("ordem entregue é encerrada sozinha", flow="production", key=str(wo()), code="close", statuses=["done"])]
    else:
        steps += [lambda: run("producao", "production.close_order", {"order": wo()})]
    return steps


def projeto(state, s, r):
    u = state["setup"]
    code = f"S{u['tag']}{state.get('instance', 0)}"[:20]
    hours = r.randint(2, 8)
    # Creating a project is the administrator's (the product's rule); the manager runs it from there.
    steps = [run("admin", "projects.save_project", {"code": code, "name": f"Projeto simulado {code}", "customer": u["customer"],
                                                     "billing": "hourly", "manager": state["personas"]["gestor"]["username"]}),
             run("gestor", "projects.save_activity", {"project": code, "code": "1", "name": "Atividade", "planned_hours": 20}),
             run("gestor", "projects.allocate", {"project": code, "activity": "1", "employee": u["employee"]["id"], "hours": hours,
                                                 "week": today()}),
             run("gestor", "projects.approve_plan", {"project": code, "low_margin_justification": "projeto do uso simulado"}),
             lambda: log_hours(code, u["employee"]["id"], hours),
             lambda: run("gestor", "projects.approve_time", {"project": code}) if s.get("logged") else None,
             lambda: run("financeiro", "projects.invoice_project", {"project": code}, "invoice") if s.get("logged") else None,
             lambda: pay_bill(s["invoice"].get("bill")) if s.get("logged") else None]
    return steps


def log_hours(code, employee, hours, task="1", save="logged"):
    """The manager logs only what still fits in the employee's day (24 h, the product's rule): several simulated projects
    share the same employee. A day already full logs nothing — and nothing is approved or invoiced for it (issue #41).
    What was logged is saved by the step (`save`): the plan is built again at every step, so a mark set here would be
    gone by the next one (L-057)."""
    used = ana.sql_value("SELECT COALESCE(sum(hours), 0) FROM projects.time_entry WHERE employee_id = $1 AND entry_date = $2 "
                         "AND status <> 'rejected'", employee, datetime.date.today())
    fits = min(hours, int(24 - used))
    if fits <= 0:
        return None
    return run("gestor", "projects.log_time", {"project": code, "task": task, "hours": fits, "description": "trabalho simulado",
                                               "employee": employee}, save)


def pay_bill(bill):
    if not bill:
        return None
    row = ana.sql_one("SELECT document, amount FROM finance.bill WHERE id = $1 AND status = 'open'", bill)
    return run("financeiro", "finance.import_statement", statement([(f"TED {row['document']} CLIENTE", row["amount"])])) if row else None


def estoque(state, s, r):
    u = state["setup"]
    item = r.choice(u["goods"])
    steps = [run("almoxarife", "inventory.write_off", {"product": item, "quantity": 1, "reason": "simulação: quebra"})]
    if r.random() < 0.5:
        steps += [run("almoxarife", "logistics.transfer", {"action": "ship", "from_wh": "CENTRAL", "to_wh": "LAB",
                                                            "items": [{"product": item, "quantity": r.randint(1, 3)}], "notes": "simulação"})]
    return steps


def cadastro(state, s, r):
    """Spec 068 (T-068-12): someone edits the run's customer — the city or the e-mail (watched by the run's rule), the
    address (not watched), or saves it as it is. The oracle at the end expects one firing per change of a watched field,
    and none for the rest."""
    u = state["setup"]
    cur = ana.sql_one("SELECT name, kind, email, city, state, address FROM base.party WHERE id = $1", u["customer"])
    if not cur:
        return []
    inst = state.get("instance", 0)
    p = {"id": u["customer"], "name": cur["name"], "kind": cur["kind"], "state": cur["state"], "email": cur["email"],
         "city": cur["city"], "address": cur["address"]}
    what = r.choice(["city", "email", "address", "same"])
    if what == "city":
        p["city"] = f"{r.choice(['Campinas', 'Sorocaba', 'Santos', 'Jundiaí'])} {inst}"
    elif what == "email":
        p["email"] = f"compras{inst}.sim{u['tag']}@exemplo.com.br"
    elif what == "address":
        p["address"] = f"Rua Simulada, {inst}"
    return [run("vendedor", "base.save_party", p)]


def expecting(step, *codes):
    """A step whose business refusal is one of `codes` is an answer the company's data allows (the adjustment already
    posted, the receipt already settled by its identification): the scenario goes on. Any other failure is a finding."""
    return {**step, "expect": list(codes)}


def mes(state, s, r):
    """T-067-10 (D10, RF-067-11): the finance month, once a night after the last day. The administrator sets up the
    run's own bank account, cost centers, allocation rule, budget, payment term, statement rule and statement folder;
    a sale is invoiced on the run's term and charged; the bank brings a PIX from an unknown payer, a fee and a TED
    without reference; the finance persona associates the payer, leaves the money as credit and offsets it, matches
    the TED by hand, undoes and matches again; the accountant posts the payroll and blocks and releases the customer;
    the administrator allocates the month, reconciles everything and closes and reopens an old period. Gateway charges
    are not here: they call an external system (RNF-067-01)."""
    u = state["setup"]
    tag, cust = u["tag"], u["customer"]
    acct, src, dst1, dst2, term = f"SIM{tag}", f"SIM{tag}A", f"SIM{tag}B", f"SIM{tag}C", f"SIM{tag}"
    month = today()[:7]
    n = lambda: s["order"]["number"]                                            # noqa: E731
    doc = lambda: f"ORD-{n()}"                                                  # noqa: E731
    cents = 10 + int(tag) % 89                                                  # an amount no open bill has
    payer = "11222333000181"

    def open_bills():
        return [b["id"] for b in ana.sql("SELECT id FROM finance.bill WHERE status = 'open' AND kind = 'receivable' "
                                         "AND (document = $1 OR document LIKE $1 || '/%') ORDER BY id", doc())]

    def receipt():
        return ana.sql_value("SELECT r.id FROM finance.receipt r JOIN finance.bank_statement_line l ON l.id = r.line_id "
                             "WHERE l.bank_account = $1 AND r.direction = 'in' AND r.payer_document IS NOT NULL ORDER BY r.id DESC LIMIT 1", acct)

    def paid_line():
        return ana.sql_value("SELECT id FROM finance.bank_statement_line WHERE bank_account = $1 AND status = 'open' "
                             "AND description LIKE 'PIX ENVIADO%' ORDER BY id DESC LIMIT 1", acct)

    def ted_line():
        return ana.sql_value("SELECT id FROM finance.bank_statement_line WHERE bank_account = $1 AND description LIKE 'TED%' "
                             "ORDER BY id DESC LIMIT 1", acct)

    def ted():
        left = ana.sql_value("SELECT sum(amount) FROM finance.bill WHERE status = 'open' AND kind = 'receivable' "
                             "AND (document = $1 OR document LIKE $1 || '/%')", doc())
        if not left:
            return None
        return run("financeiro", "finance.import_statement", {
            "bank_account": acct, "format": "lines", "reconcile": False,
            "lines": [{"date": today(), "amount": str(left), "description": f"TED RECEBIDA {tag}", "id": f"TED{tag}"}]})

    def closing():
        """An old period, as the tests do: nothing of the company is in it, and it is reopened right after."""
        cur = ana.sql_value("SELECT finance.closed_until()")
        old = datetime.date.today() - datetime.timedelta(days=3650)
        if cur:
            old = max(old, cur + datetime.timedelta(days=1))
        return old

    policy = ana.sql_one("SELECT tolerance, auto_offset FROM finance.settlement_policy WHERE id = 1") or {}
    return [
        # the administrator's setup of the month
        run("admin", "finance.save_bank_account", {"code": acct, "name": f"Banco simulado {tag}", "account": "1.1.1",
                                                   "bank": "999", "branch": "0001", "number": tag}),
        run("admin", "finance.save_cost_center", {"code": src, "name": f"Administração simulada {tag}", "kind": "administrative"}),
        run("admin", "finance.save_cost_center", {"code": dst1, "name": f"Comercial simulado {tag}", "kind": "commercial"}),
        run("admin", "finance.save_cost_center", {"code": dst2, "name": f"Operação simulada {tag}", "kind": "operational"}),
        run("admin", "finance.save_allocation_rule", {"code": src, "name": f"Rateio simulado {tag}", "source": src,
                                                      "targets": [{"cost_center": dst1, "pct": "60"}, {"cost_center": dst2, "pct": "40"}]}),
        run("admin", "finance.save_budget", {"cost_center": src, "account": "5.5.1", "months": [month], "amount": "5000"}),
        run("admin", "finance.save_budget_plan", {"start": month, "end": month, "cost_center": src, "changes": [
            {"key": {"cost_center": src, "account": "5.2.1"}, "values": {month: "50"}}]}),
        run("admin", "finance.save_payment_term", {"code": term, "name": f"Boleto 30 dias simulado {tag}", "method": "boleto",
                                                   "installments": "30"}),
        run("admin", "finance.settlement_policy", {"tolerance": str(policy.get("tolerance", "0")),
                                                   "auto_offset": bool(policy.get("auto_offset"))}),     # as it is
        run("admin", "finance.statement_rules", {"pattern": f"TARIFA SIM{tag}", "account": "5.2.1", "direction": "out",
                                                 "bank_account": acct, "cost_center": src, "memo": "tarifa bancária"}),
        run("admin", "finance.statement_sources", {"bank_account": acct, "kind": "folder"}),
        run("admin", "finance.fetch_statements", {"bank_account": acct}),
        expecting(run("admin", "finance.inventory_opening_adjustment", {}), "ALREADY_DONE"),          # the preview
        run("financeiro", "finance.save_credit_profile", {"customer": cust, "credit_limit": "100000", "default_term": term}),
        # a sale on the run's term, invoiced and charged (no gateway on this term: the boleto goes by the bank)
        run("vendedor", "sales.create_order", {"customer": cust, "payment_term": term,
                                               "items": [{"product": u["goods"][0], "quantity": r.randint(2, 6)}]}, "order"),
        lambda: run("financeiro", "sales.invoice_order", {"number": n()}),
        lambda: run("financeiro", "finance.charge_document", {"document": doc()}),
        lambda: run("financeiro", "finance.bill_pdf", {"bill": open_bills()[0]}) if open_bills() else None,
        # the bank: a PIX from a payer nobody knows yet, and the bank's fee
        run("financeiro", "finance.import_statement", {"bank_account": acct, "format": "lines", "lines": [
            {"date": today(), "amount": f"20.{cents}", "description": f"PIX RECEBIDO {tag}", "id": f"PIX{tag}",
             "payer_document": payer, "payer_name": f"Pagador Simulado {tag}"},
            {"date": today(), "amount": "-2.50", "description": f"TARIFA SIM{tag}", "id": f"TAR{tag}"}]}),
        lambda: run("financeiro", "finance.receipt_action", {"receipt": receipt(), "action": "associate", "customer": cust})
        if receipt() else None,
        run("financeiro", "finance.identify_receipts", {}),
        lambda: expecting(run("financeiro", "finance.receipt_action", {"receipt": receipt(), "action": "credit",
                                                                       "reason": "simulação: pagamento sem título"}), "RECEIPT_DONE")
        if receipt() else None,
        run("financeiro", "finance.offset_credits", {"party": cust}),
        # T-080-09: a PIX the company sent to someone with no bill — the payment stops, and is posted to its account
        run("financeiro", "finance.import_statement", {"bank_account": acct, "format": "lines", "lines": [
            {"date": today(), "amount": f"-31.{cents}", "description": f"PIX ENVIADO {tag}", "id": f"PAG{tag}",
             "payee_document": "11444777000161", "payee_name": f"Favorecido Simulado {tag}"}]}),
        run("financeiro", "finance.receipts", {"direction": "out", "bank_account": acct}),
        # T-080-10 (D4): a mass action never runs without the rehearsal of the same selection (the simulation does not
        # rehearse: both refusals are the answer)
        expecting(run("financeiro", "finance.receipts_bulk", {"action": "post_to", "direction": "out", "bank_account": acct,
                                                              "text": "PIX ENVIADO", "account": "5.2.3",
                                                              "note": "simulação: em massa"}), "REHEARSAL_REQUIRED"),
        expecting(run("financeiro", "finance.receipts_bulk", {"action": "post_to", "direction": "out", "bank_account": acct,
                                                              "text": "PIX ENVIADO", "account": "5.2.3",
                                                              "note": "simulação: em massa", "confirm": "00000000"}),
                  "SELECTION_CHANGED"),
        lambda: run("financeiro", "finance.match_statement_line", {"line": paid_line(), "post_to": "5.2.3",
                                                                   "reason": "simulação: despesa sem título"})
        if paid_line() else None,
        # what is left of the bill arrives as a TED without reference: matched by hand, undone, matched again
        lambda: ted(),
        lambda: run("financeiro", "finance.match_statement_line", {"line": ted_line(), "bills": open_bills()})
        if ted_line() and open_bills() else None,
        lambda: run("financeiro", "finance.unmatch_statement_line", {"line": ted_line(), "reason": "simulação: baixa no título errado"})
        if ted_line() and not open_bills() else None,
        lambda: run("financeiro", "finance.match_statement_line", {"line": ted_line(), "bills": open_bills()})
        if ted_line() and open_bills() else None,
        run("financeiro", "finance.reconcile", {"bank_account": acct}),
        lambda: run("financeiro", "finance.reconcile_document", {"flow": "sales", "key": str(n())}),
        # the accountant: the payroll in the administration center, and the customer blocked and released
        run("contador", "finance.post_entry", {"memo": f"Folha simulada {tag}", "lines": [
            {"account": "5.5.1", "debit": "1000", "cost_center": src}, {"account": "1.1.1", "credit": "1000"}]}),
        run("contador", "finance.credit_block", {"customer": cust, "action": "block", "reason": "simulação: conferência de crédito"}),
        run("contador", "finance.credit_block", {"customer": cust, "action": "unblock", "reason": "simulação: conferido"}),
        # the administrator's month end: allocation (preview, then for real), everything reconciled, an old period closed
        run("admin", "finance.allocate_costs", {"month": today(), "rule": src}),
        run("admin", "finance.allocate_costs", {"month": today(), "rule": src, "execute": True}),
        run("admin", "finance.reconcile_all", {}),
        lambda: run("admin", "finance.close_period", {"action": "close", "until": closing().isoformat()}),
        lambda: run("admin", "finance.close_period", {"action": "reopen", "until": (closing() - datetime.timedelta(days=2)).isoformat(),
                                                      "reason": "simulação: reabre o período antigo"}),
    ]


def fiscal(state, s, r):
    """T-067-11 (D10, RF-067-11): the tax officer's month, once a night. The fiscal persona keeps the run's own tax,
    attributes and table (nothing of the company's: the rules match only documents that carry the run's attribute), a
    rule with its test case, a new validity copied and activated, the calculation and the simulation of a future date;
    a norm arrives by hand as a proposal, is filled over the run's rule, measured, sent, withdrawn to adjust, sent again
    and approved by another person (the administrator: four eyes); the certificate deadline is checked; at the end the
    run's rules are retired and its case switched off, so no other night runs them. Collecting official sources, the
    language model's reading and applying a product package call outside systems or change the company's taxes
    (RNF-067-01): the battery covers them (spec 049 and 070)."""
    u = state["setup"]
    tag, cust = u["tag"], u["customer"]
    tax, item_attr, party_attr, table = f"s{tag}", f"sa{tag}", f"sp{tag}", f"sim{tag}"
    year = datetime.date.today().year
    doc = {"operation": "service_sale", "items": [{"amount": "1000.00", "attributes": {item_attr: "A"}}]}
    rate = lambda pct: [["base", "amount"], ["rate", pct], ["amount", "round(base * rate, 2)"]]   # noqa: E731
    rule = lambda: s["rule"]["rule"]                                            # noqa: E731
    case = lambda: s["case"]["case"]                                            # noqa: E731
    prop = lambda: s["proposal"]["proposal"]                                    # noqa: E731

    def active():
        """The run's rule still in force (newest first): the cleanup retires them one by one."""
        return ana.sql_value("SELECT id FROM tax.rule WHERE tax = $1 AND status = 'active' ORDER BY valid_from DESC, id DESC "
                             "LIMIT 1", tax)

    def retire():
        return run("fiscal", "tax.retire_rule", {"rule": active(), "reason": "simulação: fim da rodada"}) if active() else None

    return [
        # the run's own tax, attributes and table
        run("fiscal", "tax.save_tax", {"code": tax, "name": f"Tributo simulado {tag}", "sequence": 980, "scope": "item",
                                       "roles": {"expense": "tax_on_revenue", "payable": "revenue_tax_payable"}}),
        run("fiscal", "tax.save_attribute", {"entity": "item", "code": item_attr, "description": f"Atributo simulado {tag}"}),
        run("fiscal", "tax.save_attribute", {"entity": "party", "code": party_attr, "description": f"Cliente simulado {tag}"}),
        run("fiscal", "tax.import_table", {"table": table, "rehearse": False,
                                           "csv": f"key;valid_from;valid_to;value\nx;2020-01-01;{year}-12-31;0.009\n"
                                                  f"x;{year + 1}-01-01;;0.011"}),
        # a rule of 1% with its test case, then a new validity of 2% from today (the case changes: confirmed)
        run("fiscal", "tax.save_rule", {"tax": tax, "name": f"Simulado {tag} 1%", "valid_from": "2020-01-01",
                                        "criteria": {f"item.{item_attr}": "A"}, "formulas": rate("0.01")}, "rule"),
        run("fiscal", "tax.save_case", {"name": f"Caso simulado {tag}", "document": doc,
                                        "expected": {"taxes": {tax: {"amount": "10.00"}}}}, "case"),
        lambda: run("fiscal", "tax.activate_rule", {"rule": rule(), "reason": "simulação: regra nova", "confirm": True}),
        run("fiscal", "tax.calculate", {"document": doc}),
        lambda: run("fiscal", "tax.copy_rule", {"rule": rule(), "valid_from": today(), "formulas": rate("0.02")}, "copy"),
        lambda: run("fiscal", "tax.activate_rule", {"rule": s["copy"]["rule"], "reason": "simulação: nova alíquota",
                                                    "confirm": True}),
        lambda: run("fiscal", "tax.save_case", {"case": case(), "name": f"Caso simulado {tag}", "document": doc,
                                                "expected": {"taxes": {tax: {"amount": "20.00"}}}}),
        run("fiscal", "tax.simulate", {"on": today(60), "document": doc}),
        # the run's customer gets the attribute from today; a rule by table for it, activated and then retired
        run("fiscal", "tax.set_attribute", {"attribute": f"party.{party_attr}", "target": str(cust), "value": "sim",
                                            "valid_from": today()}),
        run("fiscal", "tax.save_rule", {"tax": tax, "name": f"Simulado {tag} por tabela", "valid_from": "2020-01-01",
                                        "criteria": {f"recipient.{party_attr}": "sim", f"item.{item_attr}": "T"},
                                        "formulas": [["rate", f"table('{table}', 'x')"], ["base", "amount"],
                                                     ["amount", "round(base * rate, 2)"]]}, "by_table"),
        lambda: run("fiscal", "tax.activate_rule", {"rule": s["by_table"]["rule"], "reason": "simulação: alíquota por tabela",
                                                    "confirm": True}),
        lambda: run("fiscal", "tax.retire_rule", {"rule": s["by_table"]["rule"], "reason": "simulação: não vale mais"}),
        # a norm by hand (in force from tomorrow): proposal over the run's rule, measured, sent, withdrawn, sent again,
        # approved by another person
        run("fiscal", "legislation.new_proposal", {"title": f"Norma simulada {tag}", "excerpt": "a alíquota passa a 3%"},
            "proposal"),
        lambda: run("fiscal", "legislation.fill_proposal", {"proposal": prop(), "valid_from": today(1), "rule": s["copy"]["rule"],
                                                            "formula": "rate", "expression": "0.03"}),
        lambda: run("fiscal", "legislation.impact", {"proposal": prop(), "weeks": 4}),
        lambda: run("fiscal", "legislation.submit_proposal", {"proposal": prop()}),
        lambda: run("fiscal", "legislation.withdraw_proposal", {"proposal": prop()}),
        lambda: run("fiscal", "legislation.submit_proposal", {"proposal": prop()}),
        lambda: run("admin", "legislation.decide", {"proposal": prop(), "approve": True, "reason": "simulação: conferido"}),
        # an official source of the company, kept switched off (the run never reads outside: RNF-067-01)
        run("fiscal", "legislation.save_source", {"code": f"sim{tag}", "active": False, "name": f"Diário simulado {tag}",
                                                  "base_url": "https://www.in.gov.br", "path": "/sim", "adapter": "rss",
                                                  "scope": "federal", "every_minutes": 1440}),
        run("admin", "gov.cert_watch", {}),
        # the run's rules leave: retired, and the case switched off
        retire, retire, retire,
        lambda: run("fiscal", "tax.save_case", {"case": case(), "name": f"Caso simulado {tag}", "document": doc, "active": False}),
    ]


def bpm_node(i, kind, name, lane="l1", **props):
    return {"id": i, "type": kind, "name": name, "x": 0, "y": 0, "lane": lane, "props": props}


def processo(state, s, r):
    """T-067-11 (D10, RF-067-11): a process with approval, once a night. The administrator draws the run's process
    (a check by the area, an approval by the approvers' group), exports it, publishes and simulates it; the manager
    starts three cases: one checked and approved, one released, checked again and refused, one cancelled; the engine
    must open each task by itself (a case stopped where it should go on is a finding); the process is calibrated and
    discovered from the cases and switched off at the end. Starting by a message comes from an integration connector
    (RNF-067-01): the battery covers it (spec 039)."""
    tag = state["setup"]["tag"]
    code = f"sim{tag}"
    model = {"document": "none", "run_as": "system", "variables": [],
             "lanes": [{"id": "l1", "name": "Área", "role": "user"}, {"id": "l2", "name": "Aprovadores", "group": "sim_aprovadores"}],
             "nodes": [bpm_node("s", "start", "Pedido interno", trigger="manual"),
                       bpm_node("t", "task_human", "Conferir pedido"),
                       bpm_node("a", "task_approval", "Aprovar pedido", lane="l2"),
                       bpm_node("e", "end", "Fim")],
             "edges": [{"id": "s-t", "from": "s", "to": "t"}, {"id": "t-a", "from": "t", "to": "a"},
                       {"id": "a-e", "from": "a", "to": "e"}]}
    case = lambda k: s[k]["case"]                                               # noqa: E731

    def task(k, node):
        return ana.sql_value("SELECT id FROM bpm.task WHERE case_id = $1 AND node = $2 AND status = 'waiting' "
                             "ORDER BY id DESC LIMIT 1", case(k), node)

    def wait(k, node, title):
        return lambda: probe(title, timeout_s=60, bpm_case=case(k), node=node)

    def act(persona, k, node, action, **extra):
        return lambda: run(persona, "bpm.task_action", {"task": task(k, node), "action": action, **extra}) if task(k, node) else None

    sim = {"days": 5, "arrivals_per_day": 4, "hours_per_day": 8, "runs": 2, "seed": int(tag) % 1000,
           "resources": {"l1": {"count": 1, "cost_hour": 40}, "l2": {"count": 1, "cost_hour": 60}}}
    return [
        run("admin", "bpm.save_process", {"code": code, "name": f"Pedido interno simulado {tag}",
                                          "objective": "conferir e aprovar pedidos internos"}),
        run("admin", "bpm.save_model", {"process": code, "model": model}),
        run("admin", "bpm.bpmn", {"action": "export", "process": code}),
        run("admin", "bpm.publish", {"process": code, "comment": "simulação"}),
        run("admin", "bpm.simulate", {"process": code, "params": sim, "name": "1 pessoa por raia", "save": True}),
        run("admin", "bpm.scenarios", {"process": code}),
        # three requests
        run("gestor", "bpm.start", {"process": code, "title": f"Pedido A {tag}", "data": {"valor": r.randint(100, 900)}}, "c1"),
        run("gestor", "bpm.start", {"process": code, "title": f"Pedido B {tag}", "data": {"valor": r.randint(100, 900)}}, "c2"),
        run("gestor", "bpm.start", {"process": code, "title": f"Pedido C {tag}", "data": {"valor": r.randint(100, 900)}}, "c3"),
        # A: checked and approved
        wait("c1", "t", "o processo abre a conferência sozinho"),
        act("gestor", "c1", "t", "claim"),
        act("gestor", "c1", "t", "comment", comment="conferindo o pedido"),
        act("gestor", "c1", "t", "complete", vars={"conferido": True}),
        wait("c1", "a", "a conferência leva à aprovação sozinha"),
        act("aprovador", "c1", "a", "approve", comment="de acordo"),
        # B: taken, given back to the area, taken again, checked, and refused
        wait("c2", "t", "o processo abre a conferência sozinho"),
        act("gestor", "c2", "t", "claim"),
        act("gestor", "c2", "t", "release"),
        act("gestor", "c2", "t", "claim"),
        act("gestor", "c2", "t", "complete", vars={"conferido": True}),
        wait("c2", "a", "a conferência leva à aprovação sozinha"),
        act("aprovador", "c2", "a", "reject", comment="fora do orçamento do mês"),
        # C: cancelled by who keeps the process
        wait("c3", "t", "o processo abre a conferência sozinho"),
        lambda: run("admin", "bpm.case_action", {"case": case("c3"), "action": "cancel", "reason": "simulação: pedido desistido"}),
        lambda: probe("o caso aprovado termina sozinho", timeout_s=60, bpm_case=case("c1")),
        run("gestor", "bpm.notifications", {"all_read": True}),
        run("admin", "bpm.calibrate", {"process": code, "days": 2}),
        run("admin", "bpm.discover", {"process": code, "days": 2}),
        run("admin", "bpm.save_process", {"code": code, "name": f"Pedido interno simulado {tag}", "active": False}),
    ]


def ficha(state, s, r):
    """T-067-12 (D10, RF-067-11): the master sheet, the price and the certified supplier, once a night, on records of the
    run (an item and its group, a supplier, two imported customers) so nothing the day's scenarios use is touched.
    Sheet: the buyer creates the item and a supplier, imports two customers (preview, then confirmed), the administrator
    merges the duplicate; an item never used is deleted; the item is switched off and on; with the approval of sensitive
    fields on (as the company had it before, restored at the end), the price keeper changes the item's price and the
    administrator approves it; a field of the company's own on customers and on sales orders is switched on and off.
    Price: a list price, a test case, the price calculated and explained, a big reajuste waiting for a second person,
    a price table imported, the case deleted. Supplier: a requirement for the run's group, a certification registered
    and revoked, an exception asked and approved by another person, a public list registered switched off, the
    deadlines checked, the requirement switched off. A document sent through the portal comes as a file uploaded by
    the supplier's account, and the public lists are read outside (RNF-067-01): the battery covers them (spec 071)."""
    u = state["setup"]
    tag, cust = u["tag"], u["customer"]
    item, spare, group = f"SIM{tag}P", f"SIM{tag}X", f"SIM{tag}G"
    sup_name, imp = f"Fornecedor simulado {tag}", f"Importado simulado {tag}"
    party = lambda name: ana.sql_value("SELECT id FROM base.party WHERE name = $1 ORDER BY id DESC LIMIT 1", name)  # noqa: E731
    field = {"name": "sim_obs", "label": "Observação da simulação", "type": "text"}
    order_field = {"name": "sim_ref", "label": "Referência da simulação", "type": "text"}

    def pending():
        return ana.sql_value("SELECT r.id FROM master.change_request r JOIN base.product p ON p.id::text = r.row_key "
                             "WHERE r.status = 'pending' AND r.entity = 'product' AND p.code = $1 ORDER BY r.id DESC LIMIT 1", item)

    return [
        # the sheet: the run's item and supplier, two customers imported (one a duplicate), merged
        run("comprador", "master.save", {"entity": "product", "values": {"code": item, "description": f"Item da ficha {tag}",
                                                                          "price": "20,00", "item_group": group},
                                         "confirm_duplicate": True, "reason": "simulação: item novo"}),
        run("comprador", "master.save", {"entity": "party", "values": {"name": sup_name, "kind": "supplier"},
                                         "confirm_duplicate": True, "reason": "simulação: fornecedor novo"}),
        run("vendedor", "master.import", {"entity": "party", "content": f"Nome;Tipo;UF\n{imp} A;customer;SP\n{imp} B;customer;SP\n"}),
        run("vendedor", "master.import", {"entity": "party", "confirm": True,
                                          "content": f"Nome;Tipo;UF\n{imp} A;customer;SP\n{imp} B;customer;SP\n"}),
        lambda: run("admin", "master.merge", {"entity": "party", "keep": str(party(f"{imp} A")), "drop": str(party(f"{imp} B")),
                                              "reason": "simulação: mesmo cliente"}) if party(f"{imp} B") else None,
        run("comprador", "master.save", {"entity": "product", "values": {"code": spare, "description": f"Item nunca usado {tag}",
                                                                          "price": "1"}, "confirm_duplicate": True,
                                         "reason": "simulação: cadastro errado"}),
        run("comprador", "master.delete", {"entity": "product", "key": spare}),
        run("comprador", "master.set_active", {"entity": "product", "keys": [item], "active": False}),
        run("comprador", "master.set_active", {"entity": "product", "keys": [item], "active": True}),
        # a sensitive field under approval: the price keeper asks, the administrator approves. The company's setting is
        # read and saved first: the plan is built again at every step, so it cannot be read later (L-053)
        run("admin", "master.settings", {}, "policy"),
        run("admin", "master.settings", {"entity": "product", "approval": True}),
        run("precos", "master.save", {"entity": "product", "key": item, "values": {"price": "22,00"},
                                      "reason": "simulação: preço novo"}),
        lambda: run("admin", "master.requests", {"id": pending(), "decision": "approve", "reason": "conferido"}) if pending() else None,
        lambda: run("admin", "master.settings", {"entity": "product",
                                                 "approval": bool(s["policy"]["policies"].get("product"))}),
        # the company's own fields, on customers and on sales orders, switched on and off again
        run("admin", "master.settings", {"entity": "party", "field": field}),
        lambda: run("vendedor", "master.save", {"entity": "party", "key": str(cust), "values": {"sim_obs": f"rodada {tag}"},
                                                "reason": "simulação: campo próprio"}),
        run("admin", "master.settings", {"entity": "party", "field": {**field, "active": False}}),
        run("admin", "master.settings", {"entity": "sales_order", "field": order_field}),
        run("admin", "master.settings", {"entity": "sales_order", "field": {**order_field, "active": False}}),
        # the price of the run's item: rule, case, calculation, a big reajuste for two people, a table, the case gone
        run("precos", "pricing.save_rule", {"component": "list_price", "name": f"{item} base", "value": "22.00", "item": item,
                                            "valid_from": today(), "reason": "simulação: preço de tabela"}),
        run("precos", "pricing.save_test_case", {"name": f"Caso simulado {tag}", "customer": cust,
                                                 "items": [{"product": item, "quantity": 2}]}, "case"),
        run("vendedor", "pricing.calculate", {"customer": cust, "items": [{"product": item, "quantity": r.randint(1, 5)}]}),
        run("vendedor", "pricing.explain", {"customer": cust, "items": [{"product": item, "quantity": 1}]}),
        run("precos", "pricing.adjust", {"pct": "40", "valid_from": today(2), "items": [item], "reason": "simulação: reajuste grande",
                                         "accept_changes": True}, "adjust"),
        lambda: run("admin", "pricing.approve_batch", {"batch": s["adjust"]["batch"], "approve": True})
        if s["adjust"].get("status") == "draft" else None,
        run("precos", "pricing.import_prices", {"content": f"codigo;preco\n{item};33,00\n", "valid_from": today(5),
                                                "reason": "simulação: tabela do fornecedor", "accept_changes": True}),
        lambda: run("precos", "pricing.delete_test_case", {"id": s["case"]["id"]}),
        # the certified supplier of the run's group
        run("comprador", "supplier.save_requirement", {"cert_type": "LICENCA_AMBIENTAL", "scope": "item_group", "scope_value": group,
                                                       "reason": f"simulação {tag}"}, "requirement"),
        lambda: run("comprador", "supplier.save_certification", {"supplier": party(sup_name), "cert_type": "LICENCA_AMBIENTAL",
                                                                 "valid_until": today(365), "number": f"LO-{tag}"}, "cert"),
        lambda: run("comprador", "supplier.revoke_certification", {"certification": s["cert"]["certification"],
                                                                   "reason": "simulação: licença cassada"}),
        lambda: run("comprador", "supplier.request_exception", {"supplier": party(sup_name), "days": 5,
                                                                "reason": "simulação: renovação protocolada no órgão"}, "exception"),
        lambda: run("admin", "supplier.decide_exception", {"exception": s["exception"]["exception"], "decision": "approve",
                                                           "note": "conferido o protocolo"}),
        run("comprador", "supplier.save_list_source", {"code": f"sim{tag}", "active": False, "name": f"Lista simulada {tag}",
                                                       "base_url": "https://www.portaltransparencia.gov.br", "path": "/sim",
                                                       "mode": "bulk"}),
        run("admin", "supplier.cert_watch", {}),
        lambda: run("comprador", "supplier.save_requirement", {"id": s["requirement"]["requirement"], "cert_type": "LICENCA_AMBIENTAL",
                                                               "scope": "item_group", "scope_value": group,
                                                               "reason": f"simulação {tag}", "active": False}),
    ]


def erros(state, s, r):
    """T-067-14 (D12, RF-067-13, CA-067-10, CA-067-11), once a night: each mistake of the catalog at its moment, made by
    the persona who would make it, and the two races on the same document. Each mistake must be refused with the
    refusal the catalog expects and a message that says what to do; each race must end with one action passed and the
    other refused (invoice × cancel), or with the money received once (the same statement imported twice at once).
    The closed period is the weekly run's (it needs the simulated clock: scenario "fechamento"); the everyday
    mistakes — a value out of range, a required field left empty — also happen at any step, by each persona's rate."""
    u = state["setup"]
    tag, item = u["tag"], u["goods"][0]
    group = f"SIM{tag}E"
    lines = [{"product": item, "quantity": 1}]
    n = lambda: s["order"]["number"]                                            # noqa: E731
    m = lambda: s["paid"]["number"]                                             # noqa: E731
    plan = []
    oops(plan, state, "cliente_bloqueado", run("vendedor", "sales.create_order", {"customer": u["blocked"], "items": lines}))
    oops(plan, state, "campo_vazio", run("vendedor", "sales.create_order", {"customer": u["customer"], "items": lines}))
    oops(plan, state, "valor_fora_do_limite", run("comprador", "supply.request_purchase", {
        "reason": "simulação: quantidade trocada", "product": item, "quantity": -r.randint(1, 9)}))
    oops(plan, state, "data_invertida", run("producao", "production.create_order", {
        "product": u["made"], "quantity": 1, "warehouse": "CENTRAL", "due_date": today(3), "start_date": today(5)}))
    # finance tries to block a customer itself — the routine is a manager's (the customer is already blocked: harmless)
    oops(plan, state, "permissao_que_falta", run("financeiro", "finance.credit_block", {
        "customer": u["blocked"], "action": "block", "reason": "simulação: cliente em atraso"}))
    plan += [run("comprador", "supplier.save_requirement", {"cert_type": "LICENCA_AMBIENTAL", "scope": "item_group", "scope_value": group,
                                                           "reason": f"simulação {tag}: erros"}, "requirement")]
    oops(plan, state, "documento_em_duplicidade", run("comprador", "supplier.save_requirement", {
        "cert_type": "LICENCA_AMBIENTAL", "scope": "item_group", "scope_value": group, "reason": f"simulação {tag}: erros"}))
    plan += [lambda: run("comprador", "supplier.save_requirement", {"id": s["requirement"]["requirement"], "cert_type": "LICENCA_AMBIENTAL",
                                                                   "scope": "item_group", "scope_value": group,
                                                                   "reason": f"simulação {tag}: erros", "active": False}),
             # CA-067-10: the seller cancels while finance invoices the same order — one passes, the other is refused
             run("vendedor", "sales.create_order", {"customer": u["customer"], "items": lines}, "order"),
             lambda: race("faturar e cancelar o mesmo pedido", run("financeiro", "sales.invoice_order", {"number": n()}),
                          run("vendedor", "sales.cancel_order", {"number": n()})),
             lambda: settled_one_way(n())]
    # invoiced or cancelled, the order is no longer open: invoicing it again is refused either way
    oops(plan, state, "documento_ja_faturado", lambda: run("financeiro", "sales.invoice_order", {"number": n()}))
    plan += [lambda: pay_doc(f"ORD-{n()}"),
             # the same statement imported twice at the same time: received once
             run("vendedor", "sales.create_order", {"customer": u["customer"], "items": lines}, "paid"),
             lambda: run("financeiro", "sales.invoice_order", {"number": m()}),
             lambda: pay_doc(f"ORD-{m()}", twice=True),
             lambda: received_once(f"ORD-{m()}")]
    return plan


def monday(offset=0):
    d = datetime.date.today() + datetime.timedelta(days=offset)
    return (d - datetime.timedelta(days=d.weekday())).isoformat()


def atendimento(state, s, r):
    """T-067-17 (D9, D14): the sale beyond the happy path, once a night, on items of the run. The administrator keeps
    two exceptions of the fulfillment policy for the run's customer (an item held until it arrives, another accepted
    short) and asks which rule applies; the held order is released when the stock comes in; the short one is supplied by
    a purchase, cancelled, reopened and cancelled again. A price below the seller's limit waits for the price keeper;
    the order is invoiced, the invoice cancelled and issued again. A service order answers its checklist, is invoiced,
    the invoice cancelled and issued again, and the manager sees the technician's route. The exceptions go at the end."""
    u = state["setup"]
    tag, cust = u["tag"], u["customer"]
    auto = state.get("flows_on")
    held, short = f"SIM{tag}H", f"SIM{tag}F"
    num = lambda key: s[key]["number"]                                           # noqa: E731
    os_ = lambda: s["service_order"].get("number") or s["service_order"].get("order")   # noqa: E731

    def rules():
        return [x["id"] for x in ana.sql("SELECT r.id FROM sales.fulfillment_rule r JOIN base.product p ON p.id = r.product_id "
                                         "WHERE r.customer_id = $1 AND p.code = ANY($2) ORDER BY r.id", cust, [held, short])]

    steps = [
        run("admin", "base.save_product", {"code": held, "description": f"Item sob encomenda simulado {tag}", "price": "40"}),
        run("admin", "base.save_product", {"code": short, "description": f"Item em falta simulado {tag}", "price": "40"}),
        run("admin", "sales.fulfillment_policy", {"action": "rule", "customer": cust, "product": held, "mode": "hold",
                                                  "note": f"simulação {tag}: reter até chegar"}),
        run("admin", "sales.fulfillment_policy", {"action": "rule", "customer": cust, "product": short, "mode": "accept",
                                                  "note": f"simulação {tag}: aceitar com falta"}),
        run("admin", "sales.fulfillment_policy", {"action": "test", "customer": cust, "product": held}),
        # held until the stock arrives, then released
        run("vendedor", "sales.create_order", {"customer": cust, "items": [{"product": held, "quantity": 2}]}, "held"),
        run("almoxarife", "inventory.stock_in", {"product": held, "quantity": 2, "warehouse": "CENTRAL", "unit_cost": "15"}),
        lambda: run("admin", "sales.release_held", {"orders": [num("held")]}),
        # accepted short, supplied by a purchase, cancelled, reopened and cancelled for good
        run("vendedor", "sales.create_order", {"customer": cust, "items": [{"product": short, "quantity": 3}]}, "short"),
        lambda: run("vendedor", "sales.supply_order", {"number": num("short"), "kind": "purchase"}),
        lambda: run("vendedor", "sales.cancel_order", {"number": num("short")}),
        lambda: run("vendedor", "sales.reopen_order", {"number": num("short")}),
        lambda: run("vendedor", "sales.cancel_order", {"number": num("short")}),
        # a price below the seller's limit (10 %, migration 113): the price keeper approves it
        run("vendedor", "sales.create_order", {"customer": cust, "items": [{"product": u["goods"][0], "quantity": r.randint(1, 3),
                                                                             "price": "30"}]}, "priced"),
        lambda: run("precos", "sales.approve_price", {"number": num("priced"), "approve": True}),
        lambda: run("financeiro", "sales.invoice_order", {"number": num("priced")}),
        lambda: run("financeiro", "sales.cancel_invoice", {"number": num("priced"), "reason": "simulação: nota com erro"}),
        lambda: run("financeiro", "sales.invoice_order", {"number": num("priced")}),
        lambda: pay_doc(f"ORD-{num('priced')}"),
        # a service order: checklist, invoice cancelled and issued again, the technician's route
        run("vendedor", "field.open_order", {"customer": cust, "description": "Revisão simulada", "service": u["service"]},
            "service_order"),
        lambda: run("gestor", "field.schedule", {"order": os_(), "technician": u["employee"]["id"],
                                                 "start": free_start(u["employee"]["id"])}),
        lambda: run("tecnico", "field.start_trip", {"order": os_()}),
        lambda: run("tecnico", "field.checklist", {"order": os_()}),
        lambda: run("tecnico", "field.log_work", {"order": os_(), "hours": 1, "km": r.randint(5, 40)}),
        lambda: run("tecnico", "field.sign_off", {"order": os_(), "signed_by": "Cliente"}),
        (lambda: probe("OS assinada é faturada sozinha", flow="field", key=str(os_()), code="receipt", statuses=["waiting", "done"]))
        if auto else (lambda: run("financeiro", "field.invoice_orders", {"orders": [os_()]})),
        lambda: run("financeiro", "field.cancel_invoice", {"order": os_(), "reason": "simulação: valor errado"}),
        lambda: run("financeiro", "field.invoice_orders", {"orders": [os_()]}),
        lambda: pay_doc(f"OS-{os_()}"),
        run("gestor", "field.route", {"technician": u["employee"]["id"]}),
    ]
    remove = lambda: run("admin", "sales.fulfillment_policy", {"action": "remove", "rule": rules()[0]}) if rules() else None  # noqa: E731
    return steps + [remove, remove]


def suprimento(state, s, r):
    """T-067-17 (D9, D14): purchasing and stock beyond the happy path, once a night, in a warehouse of the run. The
    stock keeper opens the warehouse; the buyer keeps a replenishment rule there, lets the suggestion create the request
    and cancels it, and removes the rule. With the supplier's invoice matched against what was received (the company's
    setting saved first and restored at the end, L-053), a purchase gets its date confirmed, is received, and the
    invoice above the tolerance waits until the finance persona accepts the difference; another purchase order is
    cancelled. A return goes to quarantine and is released; the run's warehouse is counted."""
    u = state["setup"]
    tag, cust, item = u["tag"], u["customer"], u["goods"][0]
    wh = f"SIM{tag}W"
    auto = state.get("flows_on")
    req = lambda key: s[key]["number"]                                           # noqa: E731

    def po(key):
        return ana.sql_value("SELECT max(o.number) FROM supply.purchase_order o JOIN supply.purchase_order_line l ON l.order_id = o.id "
                             "JOIN supply.purchase_request q ON q.id = l.request_id WHERE q.number = $1", req(key))

    def order_of(key):
        steps = [run("comprador", "supply.request_purchase", {"reason": f"simulação {tag}", "product": item, "quantity": r.randint(5, 10)},
                     key),
                 lambda: run("aprovador", "supply.approve_request", {"request": req(key)})]
        if auto:
            return steps + [lambda: probe("compra aprovada vira ordem de compra sozinha", flow="purchase", key=str(req(key)),
                                          code="order", statuses=["done"])]
        return steps + [lambda: run("comprador", "supply.create_orders", {"requests": [req(key)]})]

    def received():
        return ana.sql_value("SELECT sum(r.total) FROM supply.receipt r JOIN supply.purchase_order o ON o.id = r.order_id "
                             "WHERE o.number = $1 AND r.invoice_id IS NULL AND r.bill_id IS NULL", po("bought"))

    def pending():
        return ana.sql_value("SELECT i.id FROM supply.supplier_invoice i JOIN supply.purchase_order o ON o.id = i.order_id "
                             "WHERE o.number = $1 AND i.status = 'pending' ORDER BY i.id DESC LIMIT 1", po("bought"))

    return [
        run("almoxarife", "inventory.save_warehouse", {"code": wh, "description": f"Depósito simulado {tag}"}),
        run("comprador", "supply.save_replenishment_rule", {"product": item, "warehouse": wh, "min_qty": 10, "max_qty": 50}),
        run("comprador", "supply.suggest_replenishment", {"warehouse": wh, "create": True}, "replenish"),
        lambda: run("comprador", "supply.cancel", {"kind": "request", "number": s["replenish"]["requests"][0],
                                                   "reason": "simulação: reposição já combinada"}) if s["replenish"].get("requests") else None,
        run("comprador", "supply.save_replenishment_rule", {"product": item, "warehouse": wh, "min_qty": 10, "max_qty": 50,
                                                            "remove": True}),
        # the supplier's invoice matched against what was received
        run("admin", "supply.settings", {}, "purchasing"),
        run("admin", "supply.settings", {"supplier_invoice": "match"}),
        *order_of("bought"),
        lambda: run("comprador", "supply.confirm_delivery_date", {"order": po("bought"), "promised_date": today(5)}),
        lambda: run("almoxarife", "supply.receive", {"order": po("bought")}),
        lambda: run("comprador", "supply.register_invoice", {"order": po("bought"), "number": f"NF{tag}",
                                                             "amount": str(round(float(received()) * 1.2 + 50, 2))}) if received() else None,
        lambda: run("financeiro", "supply.invoices", {"id": pending(), "decision": "accept"}) if pending() else None,
        lambda: run("admin", "supply.settings", {"supplier_invoice": s["purchasing"]["policy"]["supplier_invoice"]}),
        # a purchase order nobody needs any more
        *order_of("dropped"),
        lambda: run("admin" if auto else "comprador", "supply.cancel", {"kind": "order", "number": po("dropped"),
                                                                        "reason": "simulação: cliente desistiu"}) if po("dropped") else None,
        # a return inspected in quarantine, then the run's warehouse counted
        run("almoxarife", "logistics.register_return", {"customer": cust, "items": [{"product": item, "quantity": 1}],
                                                        "reason": "simulação: embalagem avariada", "quarantine": True}),
        run("almoxarife", "inventory.release_quarantine", {"product": item, "quantity": 1, "decision": "release",
                                                           "to_warehouse": "CENTRAL", "note": "laudo: sem defeito"}),
        run("almoxarife", "inventory.count", {"warehouse": wh, "lines": [{"product": item, "counted": 2}]}),
        run("almoxarife", "inventory.count", {"warehouse": wh, "lines": [{"product": item, "counted": 2}], "note": f"simulação {tag}",
                                              "confirm": True}),
    ]


def fabrica(state, s, r):
    """T-067-17 (D9, D14): planning and the shop floor, once a night, on the run's made item. The production persona
    keeps a resource and the item's routing, a forecast (one week by the item, another on the grid), plans in the run's
    own scenario and approves only the run's suggestions; the order reports its operation, is delivered and closed; an
    order nobody needs is cancelled; the forecast is cleared at the end, so no other plan sees it.
    With the run's automatic steps on, the pipeline releases a new order and issues its components by itself, often
    before the person's next step (issue #136, L-072): the cancel may then get the refusal the data allows
    (ORDER_IN_USE, "entregue e encerre") and the person does what it says; closing may find the pipeline closed it."""
    u = state["setup"]
    tag, made = u["tag"], u["made"]
    res, scenario = f"SIM{tag}R", f"sim{tag}"
    week1, week2 = monday(7), monday(14)

    def suggestions():
        return [x["id"] for x in ana.sql("SELECT s.id FROM production.suggestion s JOIN base.product p ON p.id = s.product_id "
                                         "WHERE s.scenario = $1 AND s.status = 'open' AND p.code = $2 ORDER BY s.id", scenario, made)]

    def first_operation(order):
        """The order's own numbering of its operations (the routing numbers them 10, 20, …): read, never guessed (L-055)."""
        return ana.sql_value("SELECT min(x.seq) FROM production.order_operation x JOIN production.work_order o ON o.id = x.order_id "
                             "WHERE o.number = $1", order)

    def status(order):
        return ana.sql_value("SELECT status FROM production.work_order WHERE number = $1", order)

    wo = lambda: (s.get("approved") or {}).get("orders", [None])[0]              # noqa: E731
    return [
        run("producao", "production.save_resource", {"code": res, "name": f"Bancada simulada {tag}", "kind": "bench",
                                                      "cost_per_hour": "30"}),
        run("producao", "production.save_routing", {"product": made, "operations": [
            {"resource": res, "description": "Montagem", "setup_min": 10, "run_min": 5}]}),
        run("producao", "production.save_forecast", {"product": made, "weeks": [{"week": week1, "quantity": 400}]}),
        run("producao", "production.save_forecast_plan", {"start": monday(), "weeks": 4, "product": made,
                                                          "changes": [{"key": {"product": made}, "values": {week2: "300"}}]}),
        run("producao", "production.plan", {"scenario": scenario, "horizon_weeks": 4}),
        lambda: run("producao", "production.approve_suggestions", {"scenario": scenario, "ids": suggestions()}, "approved")
        if suggestions() else None,
        lambda: expecting(run("producao", "production.release_order", {"order": wo()}), "INVALID_STATE")
        if wo() and status(wo()) == "planned" else None,
        lambda: run("producao", "production.report_operation", {"order": wo(), "seq": first_operation(wo()), "hours": 1,
                                                                "good_qty": 1})
        if wo() and status(wo()) in ("released", "in_progress") else None,
        lambda: expecting(run("almoxarife", "production.issue_components", {"order": wo()}), "NOTHING_TO_ISSUE")
        if wo() and status(wo()) in ("released", "in_progress") else None,
        lambda: run("producao", "production.deliver", {"order": wo(), "good_qty": 1, "complete": True})
        if wo() and status(wo()) in ("released", "in_progress") else None,
        lambda: expecting(run("producao", "production.close_order", {"order": wo()}), "INVALID_STATE")
        if wo() and status(wo()) == "completed" else None,
        # the plan's other weeks are not needed any more, and neither is an order made by hand
        *[lambda i=i: expecting(run("producao", "production.cancel_order", {"order": s["approved"]["orders"][i],
                                                                           "reason": "simulação: previsão revista"}), "ORDER_IN_USE")
          if len((s.get("approved") or {}).get("orders", [])) > i and status(s["approved"]["orders"][i]) == "planned" else None
          for i in (1, 2)],
        run("producao", "production.create_order", {"product": made, "quantity": 2, "warehouse": "CENTRAL", "due_date": today(10)},
            "dropped"),
        lambda: expecting(run("producao", "production.cancel_order", {"order": s["dropped"]["order"], "reason": "simulação: pedido desistiu"}),
                          "ORDER_IN_USE")
        if status(s["dropped"]["order"]) in ("planned", "released") else None,
        # refused because the components were issued: the person delivers what was made and closes, as the message says
        lambda: run("producao", "production.deliver", {"order": s["dropped"]["order"], "good_qty": 2, "complete": True})
        if status(s["dropped"]["order"]) in ("released", "in_progress") else None,
        lambda: expecting(run("producao", "production.close_order", {"order": s["dropped"]["order"]}), "INVALID_STATE")
        if status(s["dropped"]["order"]) == "completed" else None,
        run("producao", "production.save_forecast_plan", {"start": monday(), "weeks": 4, "product": made,
                                                          "changes": [{"key": {"product": made}, "values": {week1: "", week2: ""}}]}),
    ]

def projetos(state, s, r):
    """T-067-17 (D9, D14): a project from start to end, once a night, on records of the run. The administrator keeps a
    rate profile and a project template, and saves the company's project policy as it is (read first, L-053); the
    manager applies the template, marks the deliverable, plans the allocation week by week, the planned expense, a risk
    (opened and closed), a what-if scenario (saved and removed) and two milestones, and approves the plan; hours are
    logged (one entry deleted), the deliverable is done and accepted for the customer (its milestone completes), the
    other milestone is completed by hand, a scope change goes from the request to the customer's approval, an expense is
    posted; the finance persona invoices, cancels the invoice and issues it again; the manager writes the status report;
    an absence is registered and removed; the month's labor appropriation is only previewed — run for real, and invoicing
    every project at once, act on the whole company."""
    u = state["setup"]
    tag, cust, emp = u["tag"], u["customer"], u["employee"]["id"]
    code, prof, tpl = f"N{tag}{state.get('instance', 0)}"[:20], f"SIM{tag}", f"SIM{tag}"
    absence = lambda: ana.sql_value("SELECT id FROM projects.absence WHERE employee_id = $1 AND from_date = $2 "   # noqa: E731
                                    "ORDER BY id DESC LIMIT 1", emp, datetime.date.fromisoformat(today(30)))
    return [
        run("admin", "projects.save_profile", {"code": prof, "description": f"Engenharia simulada {tag}", "hourly_rate": "150"}),
        run("admin", "projects.save_template", {"code": tpl, "name": f"Placa simulada {tag}", "items": [
            {"code": "1", "kind": "phase", "name": "Projeto da placa"},
            {"code": "1.1", "parent": "1", "name": "Esquema elétrico", "profile": prof, "planned_hours": 8,
             "deliverable": "Esquema elétrico"},
            {"code": "1.2", "parent": "1", "name": "Leiaute da placa", "profile": prof, "planned_hours": 8, "predecessors": ["1.1"]}]}),
        run("admin", "projects.save_policy", {}, "project_policy"),
        lambda: run("admin", "projects.save_policy", dict(s["project_policy"])),                  # as it is
        run("admin", "projects.save_project", {"code": code, "name": f"Projeto completo simulado {code}", "customer": cust,
                                                "billing": "mixed", "manager": state["personas"]["gestor"]["username"]}),
        run("gestor", "projects.apply_template", {"project": code, "template": tpl}),
        run("gestor", "projects.save_activity", {"project": code, "code": "1.1", "deliverable": "Esquema elétrico",
                                                 "acceptance_criteria": "revisado pelo cliente", "client_visible": True}),
        run("gestor", "projects.allocate", {"project": code, "activity": "1.1", "employee": emp, "hours": 6, "week": today()}),
        run("gestor", "projects.save_allocation_plan", {"project": code, "start": monday(), "weeks": 3, "changes": [
            {"key": {"who": f"e:{emp}", "activity": "1.2"}, "values": {monday(7): "4"}}]}),
        run("gestor", "projects.save_planned_expense", {"project": code, "description": "Placas do protótipo", "kind": "pcb",
                                                        "amount": "300", "expected_date": today(10)}),
        run("gestor", "projects.save_risk", {"project": code, "kind": "risk", "title": "Atraso do fornecedor de placas",
                                             "probability": 3, "impact": 4, "action_plan": "segundo fornecedor cotado",
                                             "due_date": today(14)}, "risk"),
        lambda: run("gestor", "projects.save_risk", {"project": code, "id": s["risk"]["id"], "status": "closed"}),
        run("gestor", "projects.save_scenario", {"project": code, "name": f"Atraso {tag}", "hours_pct": 10, "delay_weeks": 2}),
        run("gestor", "projects.save_scenario", {"project": code, "name": f"Atraso {tag}", "remove": True}),
        run("gestor", "projects.save_milestone", {"project": code, "description": "Entrega do esquema", "amount": "1000",
                                                  "due_date": today(7), "activity": "1.1"}),
        run("gestor", "projects.save_milestone", {"project": code, "description": "Sinal", "amount": "500"}, "signal"),
        run("gestor", "projects.approve_plan", {"project": code, "low_margin_justification": "projeto do uso simulado"}),
        # the work: hours (one entry logged by mistake and deleted), the deliverable done and accepted for the customer
        lambda: log_hours(code, emp, 2, task="1.1"),
        lambda: log_hours(code, emp, 1, task="1.1", save="wrong"),
        lambda: run("gestor", "projects.delete_time_entry", {"id": s["wrong"]["id"]}) if s.get("wrong") else None,
        run("gestor", "projects.update_progress", {"project": code, "activity": "1.1", "status": "done", "percent": 100,
                                                   "note": "esquema revisado"}),
        run("gestor", "projects.client_approvals", {"action": "accept_deliverable", "project": code, "activity": "1.1",
                                                    "customer": cust, "comment": "aprovado na reunião"}),
        lambda: run("gestor", "projects.complete_milestone", {"id": s["signal"]["id"]}),
        # a scope change, from the request to the customer's approval
        run("gestor", "projects.scope_change", {"project": code, "action": "request", "title": "Segunda revisão da placa",
                                                "description": "o cliente pediu um conector a mais"}, "change"),
        lambda: run("gestor", "projects.scope_change", {"project": code, "action": "estimate", "number": s["change"]["number"],
                                                        "est_hours": 10, "est_amount": "1500", "est_days": 5}),
        lambda: run("gestor", "projects.scope_change", {"project": code, "action": "approve_internal", "number": s["change"]["number"]}),
        lambda: run("gestor", "projects.client_approvals", {"action": "approve_change", "project": code,
                                                            "number": s["change"]["number"], "customer": cust}),
        run("gestor", "projects.post_expense", {"project": code, "kind": "supplies", "description": "Solda e fluxo",
                                                "unit_cost": "50", "rebillable": True, "markup_pct": 10}),
        lambda: run("gestor", "projects.approve_time", {"project": code}) if s.get("logged") else None,
        # the invoice: issued, cancelled, issued again and paid
        run("financeiro", "projects.invoice_project", {"project": code}, "invoice"),
        lambda: run("financeiro", "projects.cancel_invoice", {"number": s["invoice"]["number"], "reason": "simulação: valor errado"}),
        run("financeiro", "projects.invoice_project", {"project": code}, "invoice_again"),
        lambda: pay_bill(s["invoice_again"].get("bill")),
        run("gestor", "projects.status_report", {"project": code, "days": 7}),
        # people: an absence registered and removed; the month's labor appropriation previewed
        run("admin", "projects.save_availability", {"employee": emp, "absence_from": today(30), "absence_to": today(32),
                                                    "kind": "training"}),
        lambda: run("admin", "projects.save_availability", {"employee": emp, "remove_absence": absence()}) if absence() else None,
        run("admin", "projects.appropriate_labor", {"month": today()}),
    ]


def transversal(state, s, r):
    """T-067-17 (D9, D14): the features that cross the pipelines, once a night, on records of the run. A field of the
    company's own on sales orders is switched on, filled on the run's order and switched off; the order's PDF is made
    and a download link created (not sent). The administrator keeps an emission factor for the run's item, imports
    another, refreshes the totals and previews a recalculation; saves the distance settings as they are (read first,
    L-053); reads the sales pipeline and simulates the condition of one of its steps; and keeps the bank details of the
    run's supplier (confidential: only the administrator changes them, L-059). The finance persona builds a what-if
    scenario (shocks added and one dropped), watches it, recalculates it and stops watching, asks a question the
    assistant would turn into shocks, and removes both.
    Geocoding, the connectors' templates and the automation's action call outside systems or are called by the core:
    the battery covers them."""
    u = state["setup"]
    tag, cust, sup = u["tag"], u["customer"], u["supplier"]
    field = {"name": "sim_doc", "label": "Referência do documento simulado", "type": "text"}
    number = lambda: str(s["order"]["number"])                                     # noqa: E731
    step = lambda: ana.sql_value("SELECT min(seq) FROM flow.step WHERE flow_code = 'sales' AND mode <> 'wait'")   # noqa: E731
    return [
        # the company's field on the run's order, its PDF and a download link
        run("admin", "master.settings", {"entity": "sales_order", "field": field}),
        run("vendedor", "sales.create_order", {"customer": cust, "items": [{"product": u["goods"][1], "quantity": r.randint(1, 4)}]},
            "order"),
        lambda: run("vendedor", "docs.company_fields", {"kind": "order", "key": number(), "values": {"sim_doc": f"rodada {tag}"}}),
        run("admin", "master.settings", {"entity": "sales_order", "field": {**field, "active": False}}),
        lambda: run("vendedor", "docs.pdf", {"kind": "order", "key": number()}),
        lambda: run("vendedor", "docs.share_link", {"kind": "order", "key": number(), "hours": 24, "max_downloads": 1}),
        # emissions of the run's items
        run("admin", "carbon.save_factor", {"basis": "product", "key": u["goods"][1], "kg_co2e": "1.5", "per": "unit",
                                            "valid_from": today(), "source": f"simulação {tag}", "reason": "fator do fornecedor"}),
        run("admin", "carbon.import_factors", {"rows": [{"basis": "product", "key": u["component"], "kg_co2e": "0.2", "per": "unit",
                                                         "valid_from": today(), "source": f"simulação {tag}"}],
                                               "reason": "fatores da rodada simulada"}),
        run("admin", "carbon.refresh", {}),
        run("admin", "carbon.recalculate", {"date_from": today(-1)}),
        # the distance settings as they are, the supplier's bank, the sales pipeline read and simulated
        run("admin", "base.geo_settings", {}, "geo"),
        lambda: run("admin", "base.geo_settings", {"road_factor": s["geo"]["road_factor"], "avg_speed_kmh": s["geo"]["avg_speed_kmh"]}),
        run("admin", "base.save_party_bank", {"party": sup, "bank": "001", "branch": "1234", "account": f"{tag}-0",
                                                  "kind": "checking", "main": True}),
        run("admin", "flows.configure", {"flow": "sales"}),
        lambda: run("admin", "flows.step_condition", {"flow": "sales", "step": step(), "simulate": True}) if step() else None,
        # a what-if scenario: built, watched, recalculated, no longer watched; a question turned into shocks; both removed
        run("financeiro", "scenario.save", {"name": f"Câmbio e atraso simulados {tag}", "shocks": []}, "what_if"),
        lambda: run("financeiro", "scenario.add_shock", {"id": s["what_if"]["id"], "kind": "currency", "currency": "USD", "pct": 10}),
        lambda: run("financeiro", "scenario.add_shock", {"id": s["what_if"]["id"], "kind": "customer_delay", "customer": cust,
                                                         "days": 15}),
        lambda: run("financeiro", "scenario.drop_shock", {"id": s["what_if"]["id"], "index": 1}),
        lambda: run("financeiro", "scenario.watch_set", {"id": s["what_if"]["id"], "cron": "0 7 * * 1", "limit": 0}),
        lambda: run("financeiro", "scenario.watch", {"id": s["what_if"]["id"]}),
        lambda: run("financeiro", "scenario.watch_set", {"id": s["what_if"]["id"], "cron": ""}),
        run("financeiro", "scenario.ask", {"question": f"E se as vendas do item {u['goods'][0]} caírem 20%?",
                                           "shocks": [{"kind": "sales_volume", "params": {"item": u["goods"][0], "pct": -20}}]},
            "asked"),
        lambda: run("financeiro", "scenario.remove", {"id": s["asked"]["id"]}),
        lambda: run("financeiro", "scenario.remove", {"id": s["what_if"]["id"]}),
    ]


def fechamento(state, s, r):
    """T-067-13 (D11, CA-067-09): the end of the weekly run, only with the simulated clock — the month that ended
    during the run is closed for real. The administrator reconciles everything, reads the reconciliations and closes
    the previous month; the accountant then posts into the closed month by mistake and must be refused
    (PERIOD_CLOSED); the closed date is read back. The oracle of the run checks that the control reconciliations end
    as they began."""
    if not state.get("clock"):
        return []
    tag = state["setup"]["tag"]
    last = datetime.date.today().replace(day=1) - datetime.timedelta(days=1)

    def closed():
        return ana.sql_value("SELECT finance.closed_until()") or datetime.date.min

    plan = [
        run("admin", "finance.reconcile_all", {}),
        visit(run("admin", "finance.reconciliations", {})),
        lambda: run("admin", "finance.close_period", {"action": "close"}) if closed() < last else None,
    ]
    # A person's mistake on purpose: refused with a business message, the run goes on; accepted, it is a finding.
    oops(plan, state, "periodo_fechado", run("contador", "finance.post_entry", {
        "memo": f"Lançamento atrasado simulado {tag}", "entry_date": last.isoformat(),
        "lines": [{"account": "5.5.1", "debit": "10"}, {"account": "1.1.1", "credit": "10"}]}))
    plan.append(visit(run("admin", "finance.close_period", {})))
    return plan


def visit(step, expect=()):
    """A read of the visit (T-067-16): a refusal does not stop the visit — it is a finding, unless it is one of the
    business answers the data of the run allows (`expect`, e.g. a company without coordinates)."""
    return {**step, "visit": True, "expect": list(expect)}


def latest(sql, *args):
    """The run's own record when it has one, the newest of the company's otherwise (the visit reads what exists)."""
    return ana.sql_value(sql, *args)


def consultas(state, s, r):
    """T-067-16 (D9, D14): once a night, after the last day, each area's persona opens the read-only routines of the
    menu with the run's data — its customer, supplier, order, project — in an order drawn from the seed. A read that
    fails with a technical error, refuses the persona or refuses data that exists is a finding; the visit goes on."""
    u = state["setup"]
    cust, supp, goods = u["customer"], u["supplier"], u["goods"]
    order = latest("SELECT max(number) FROM sales.sales_order WHERE customer_id = $1", cust) \
        or latest("SELECT max(number) FROM sales.sales_order")
    project = latest("SELECT code FROM projects.project WHERE customer_id = $1 ORDER BY id DESC LIMIT 1", cust) \
        or latest("SELECT code FROM projects.project ORDER BY id DESC LIMIT 1")
    case = latest("SELECT max(id) FROM bpm.case")
    calc = latest("SELECT max(id) FROM tax.calculation")
    pinv = latest("SELECT max(number) FROM projects.invoice WHERE status = 'issued'")
    no_geo = ("NO_COORDINATES",)
    steps = [
        # sales: what the salesperson looks at
        visit(run("vendedor", "analytics.sales_dashboard", {})),
        visit(run("vendedor", "sales.shortages", {})),
        visit(run("vendedor", "base.list_products", {"search": goods[0]})),
        visit(run("vendedor", "base.customers_by_distance", {}), no_geo),
        visit(run("vendedor", "base.distance", {"customer": cust}), no_geo),
        visit(run("vendedor", "base.lookup_tax_id", {"tax_id": "11222333000181"}),
              ("NO_LOOKUP_CONNECTOR", "TAX_ID_NOT_FOUND", "LOOKUP_FAILED")),        # no connector in the test instance
        visit(run("vendedor", "flows.board", {"flow": "sales"})),
        visit(run("vendedor", "files.my_invoices", {"customer": cust})),
        visit(run("vendedor", "files.my_documents", {"party": cust})),
        visit(run("vendedor", "pricing.price_list", {})),
        visit(run("vendedor", "pricing.run_tests", {})),
        # master data: the run's customer
        visit(run("vendedor", "master.describe", {})),
        visit(run("vendedor", "master.quality", {})),
        visit(run("vendedor", "master.search", {"entity": "party", "q": "Simulado"})),
        visit(run("vendedor", "master.lookup", {"entity": "party", "q": "Simulado"})),
        visit(run("vendedor", "master.get", {"entity": "party", "key": str(cust)})),
        visit(run("vendedor", "master.history", {"entity": "party", "key": str(cust)})),
        visit(run("vendedor", "master.usage", {"entity": "party", "key": str(cust)})),
        visit(run("vendedor", "master.duplicates", {"entity": "party", "key": str(cust)})),
        visit(run("vendedor", "master.export", {"entity": "product", "q": f"SIM{u['tag']}"})),
        # purchasing and certified suppliers
        visit(run("comprador", "supply.workbench", {})),
        visit(run("comprador", "supply.supplier_performance", {})),
        visit(run("comprador", "supplier.overview", {})),
        visit(run("comprador", "supplier.requirements", {})),
        visit(run("comprador", "supplier.certifications", {"supplier": supp})),
        visit(run("comprador", "supplier.my_certifications", {"supplier": supp})),
        # stock and shipping
        visit(run("almoxarife", "inventory.balance", {"product": goods[0]})),
        visit(run("almoxarife", "logistics.shipping_workbench", {})),
        # finance, tax, government, legislation, carbon
        visit(run("financeiro", "finance.receipts", {})),
        visit(run("financeiro", "finance.reconciliation", {"bank_account": "CAIXA"})),
        visit(run("financeiro", "finance.reconciliations", {})),
        visit(run("financeiro", "finance.trial_balance", {})),
        visit(run("financeiro", "finance.cost_center_report", {})),
        visit(run("financeiro", "finance.credit_report", {})),
        visit(run("financeiro", "finance.simulate_payment", {"term": "D30", "amount": "1000"})),
        visit(run("admin", "finance.budget_plan", {})),                                # the plan is the administrator's
        visit(run("financeiro", "tax.overview", {})),
        visit(run("financeiro", "tax.rules", {})),
        visit(run("financeiro", "tax.watch", {})),
        visit(run("financeiro", "tax.run_cases", {})),
        visit(run("financeiro", "tax.which_rule", {"document": {"date": today(), "recipient": cust, "operation": "sale",
                                                                "items": [{"product": goods[0], "quantity": 1, "unit_price": 50}]}})),
        visit(run("fiscal", "fiscal.series", {})),                     # spec 059: the series of the fiscal documents
        # spec 059 (etapa 3): the NFS-e an invoice would give and what the registry still lacks (reads only)
        visit(run("fiscal", "fiscal.dps_check", {"origin": "project_invoice", "key": str(pinv or 1)}), ("FISCAL_ORIGIN",)),
        visit(run("fiscal", "fiscal.notes", {"show": "attention"})),   # spec 059 (etapa 5b): the minimal panel of the notes
        visit(run("admin", "payroll.employee", {})),                   # spec 073 (etapa 1): employees and their bonds
        visit(run("financeiro", "gov.panel", {})),
        visit(run("financeiro", "gov.archive_search", {})),
        visit(run("financeiro", "legislation.overview", {})),
        visit(run("financeiro", "carbon.footprint", {})),
        visit(run("financeiro", "carbon.factors", {})),
        # field service
        visit(run("tecnico", "field.agenda", {})),
        visit(run("tecnico", "projects.my_week", {})),                 # the run's technician is the persona's employee
        visit(run("gestor", "field.workbench", {})),
        visit(run("gestor", "field.sla_report", {})),
        # production
        visit(run("producao", "production.workbench", {})),
        visit(run("producao", "production.capacity_load", {})),
        visit(run("producao", "production.forecast_plan", {})),
        visit(run("producao", "production.service_capacity", {})),
        # projects, processes and "what if"
        visit(run("gestor", "projects.dashboard", {})),
        visit(run("gestor", "projects.portfolio", {})),
        visit(run("gestor", "projects.allocation_board", {})),
        visit(run("gestor", "projects.my_projects", {"customer": cust})),
        visit(run("gestor", "bpm.catalog", {})),
        visit(run("gestor", "bpm.cases", {})),
        visit(run("gestor", "bpm.tasks", {})),
        visit(run("gestor", "bpm.dashboard", {"process": "esteira.sales"})),
        visit(run("gestor", "bpm.model", {"process": "esteira.sales"})),
        visit(run("gestor", "bpm.compare", {"process": "esteira.sales", "a": "1", "b": "1"})),
        visit(run("gestor", "scenario.workbench", {})),
        visit(run("gestor", "scenario.project", {})),
    ]
    # Reads that need a document of the run: when the night has none yet, the read is skipped (and the coverage says
    # so). Always the same number of places, so the order drawn from the seed does not move between the calls.
    steps += [order and visit(run("vendedor", "docs.view", {"kind": "order", "key": str(order)})),
              order and visit(run("vendedor", "flows.guide", {"flow": "sales", "document": str(order)})),
              project and visit(run("gestor", "projects.workspace", {"project": project})),
              project and visit(run("gestor", "projects.allocation_plan", {"project": project})),
              project and visit(run("gestor", "projects.baselines", {"project": project})),
              project and visit(run("gestor", "projects.projection", {"project": project})),
              project and visit(run("gestor", "projects.time_report", {"project": project})),
              case and visit(run("gestor", "bpm.case", {"case": case})),
              calc and visit(run("financeiro", "tax.recalculate", {"calculation": calc}))]
    steps = [x or None for x in steps]
    r.shuffle(steps)                                            # the order a day brings, from the seed
    return steps


BUILDERS = {"setup": setup, "venda": venda, "compra": compra, "campo": campo, "producao": producao, "projeto": projeto,
            "estoque": estoque, "cadastro": cadastro, "mes": mes, "fiscal": fiscal, "processo": processo, "ficha": ficha,
            "atendimento": atendimento, "suprimento": suprimento, "fabrica": fabrica, "projetos": projetos,
            "transversal": transversal, "consultas": consultas, "fechamento": fechamento, "erros": erros}


# ------------------------------------------------------------------ human mistakes (D12, RF-067-13)
# The catalog: each mistake, the business refusal it must get ([] = any business refusal) and how the report names it.
KINDS = {
    "valor_fora_do_limite": ([], "valor fora do limite"),
    "campo_vazio": (["INVALID_PARAMETER"], "campo obrigatório vazio"),
    "data_invertida": (["INVALID_DATE"], "data invertida"),
    "cliente_bloqueado": (["CUSTOMER_BLOCKED"], "cliente bloqueado"),
    "documento_em_duplicidade": (["ALREADY_EXISTS"], "documento em duplicidade"),
    "documento_ja_faturado": (["ORDER_NOT_OPEN"], "documento já faturado"),
    "permissao_que_falta": (["FORBIDDEN"], "permissão que falta"),
    "periodo_fechado": (["PERIOD_CLOSED"], "lançamento em período fechado"),
}
# What each persona gets wrong at any step, now and then (error_rate); the mistakes tied to a moment of a pipeline —
# the blocked customer, the order invoiced again — are placed in the pipeline itself (oops).
EVERYDAY = {"vendedor": ["valor_fora_do_limite", "campo_vazio"], "comprador": ["valor_fora_do_limite", "campo_vazio"],
            "almoxarife": ["valor_fora_do_limite", "campo_vazio"], "producao": ["valor_fora_do_limite", "campo_vazio"],
            "tecnico": ["valor_fora_do_limite", "campo_vazio"]}
DEFAULT_EVERYDAY = ["campo_vazio"]


def mistaken(step, kind):
    wrong = {**step, "may_fail": True, "advance": False, "mistake": True, "kind": kind, "expect": KINDS[kind][0]}
    return {**wrong, "blank": True} if kind == "campo_vazio" else wrong      # the core knows which parameter is required


def mistake(step, kind):
    """What a person gets wrong now and then. The routine must refuse it with a message that says what to do —
    accepting it, or failing with a technical error, is a finding (CA-067-11)."""
    p = dict(step["params"])
    if kind == "valor_fora_do_limite":
        if not ("quantity" in p and isinstance(p["quantity"], (int, float))):
            return None
        p["quantity"] = -abs(p["quantity"]) or -1
        return mistaken({**step, "params": p}, kind)
    if kind == "campo_vazio":
        return mistaken(step, kind)
    return None


def oops(plan, state, kind, step):
    """A mistake at its moment of the pipeline (D12): refused once, the scenario goes on — its index is in `mistakes`."""
    at = len(plan)
    plan.append(lambda: None if at in (state.get("mistakes") or []) else mistaken(step() if callable(step) else step, kind))


def race(title, a, b, mode="one"):
    """D12: two personas act on the same document at the same time. mode "one": one passes and the other is refused with
    a business message; mode "once": both may pass, and the scenario then checks the effect happened once."""
    return {"action": "race", "title": title, "mode": mode, "steps": [a, b]}


def verified(title, ok, detail):
    """What the scenario read after a race (action "check"). Never named `check`: that is the routine's own check (L-066)."""
    return {"action": "check", "title": title, "ok": bool(ok), "detail": detail}


def resolve(value):
    """Values that depend on earlier steps are given as functions; resolved now, with the results so far."""
    if callable(value):
        return value()
    if isinstance(value, dict):
        return {k: resolve(v) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v) for v in value]
    return value


def main(state):
    s = dict(state.get("ctx") or {})                            # this scenario's results so far
    # The run's setup for the scenarios: its records by name, and the ids saved by the setup steps.
    done = state.get("setup") or {}
    u = names(state.get("tag", "X"))
    u.update({k: (v["id"] if isinstance(v, dict) and "id" in v and k != "employee" else v) for k, v in done.items()})
    state = {**state, "setup": u}
    builder = BUILDERS.get(state["scenario"])
    if not builder:
        raise ana.Error("UNKNOWN_SCENARIO", f"cenário desconhecido: {state['scenario']}")
    plan = builder(state, s, rng(state))                       # the same choices at every call (same seed)
    i = state.get("step", 0)
    while i < len(plan):
        item = plan[i]
        step = item() if callable(item) else item
        if step is None:                                       # nothing to do here (no bill left, no shipment): next
            i += 1
            continue
        if step["action"] == "run":
            step = {**step, "params": resolve(step["params"])}
            persona = state.get("personas", {}).get(step["persona"], {})
            m = rng(state, i, "mistake")
            if (step["persona"] != "admin" and not step.get("visit") and not step.get("mistake")
                    and i not in (state.get("mistakes") or []) and m.random() < float(persona.get("error_rate", 0))):
                wrong = mistake(step, m.choice(EVERYDAY.get(step["persona"], DEFAULT_EVERYDAY)))
                if wrong:
                    return {**wrong, "step": i}
        elif step["action"] == "race":
            step = {**step, "steps": [{**x, "params": resolve(x["params"])} for x in step["steps"]]}
        return {**step, "step": i}
    return {"action": "done", "step": i}
