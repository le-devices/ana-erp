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
  {"action": "done"}
This program only reads (it runs read-only): it decides, it does not act."""

import datetime
import random

PARAMS = {"state": {"type": "dict", "required": True, "label": "estado do cenário"}}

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
    steps += [lambda: pay_doc(f"ORD-{n()}")]
    return steps


def pay_doc(doc):
    bills = ana.sql("SELECT document, amount FROM finance.bill WHERE status = 'open' AND (document = $1 OR document LIKE $1 || '/%') "
                    "ORDER BY id", doc)
    if not bills:
        return None
    return run("financeiro", "finance.import_statement", statement([(f"PIX {b['document']} CLIENTE", b["amount"]) for b in bills]))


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
             lambda: log_hours(s, code, u["employee"]["id"], hours),
             lambda: run("gestor", "projects.approve_time", {"project": code}) if s.get("logged") else None,
             lambda: run("financeiro", "projects.invoice_project", {"project": code}, "invoice") if s.get("logged") else None,
             lambda: pay_bill(s["invoice"].get("bill")) if s.get("logged") else None]
    return steps


def log_hours(s, code, employee, hours):
    """The manager logs only what still fits in the employee's day (24 h, the product's rule): several simulated projects
    share the same employee. A day already full logs nothing — and nothing is approved or invoiced for it (issue #41)."""
    used = ana.sql_value("SELECT COALESCE(sum(hours), 0) FROM projects.time_entry WHERE employee_id = $1 AND entry_date = $2 "
                         "AND status <> 'rejected'", employee, datetime.date.today())
    fits = min(hours, int(24 - used))
    s["logged"] = fits > 0
    if not s["logged"]:
        return None
    return run("gestor", "projects.log_time", {"project": code, "task": "1", "hours": fits, "description": "trabalho simulado",
                                               "employee": employee})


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
                             "WHERE l.bank_account = $1 AND r.payer_document IS NOT NULL ORDER BY r.id DESC LIMIT 1", acct)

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
            "estoque": estoque, "cadastro": cadastro, "mes": mes, "consultas": consultas}


# ------------------------------------------------------------------ human mistakes (D1)
def mistake(step):
    """What a person gets wrong now and then: a negative quantity, an order without items. The routine must refuse it
    with a message that says what to do — accepting it, or failing with a technical error, is a finding."""
    p = dict(step["params"])
    if "quantity" in p and isinstance(p["quantity"], (int, float)):
        p["quantity"] = -abs(p["quantity"]) or -1
    elif isinstance(p.get("items"), list) and p["items"]:
        p["items"] = []
    else:
        return None
    return {**step, "params": p, "may_fail": True, "advance": False, "mistake": True}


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
            if (step["persona"] != "admin" and not step.get("visit") and i not in (state.get("mistakes") or [])
                    and rng(state, i, "mistake").random() < float(persona.get("error_rate", 0))):
                wrong = mistake(step)
                if wrong:
                    return {**wrong, "step": i}
        return {**step, "step": i}
    return {"action": "done", "step": i}
