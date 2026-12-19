# ana:description Finanças do projeto: lucro pela alocação, projeção de viabilidade, cenários
# ana:kind library
"""Spec 021, RF-021-12..15. Computed on read (P15). Cost and profit are
confidential: callers must check access.can_manage (RNF-021-02).

Revenue follows how spec 008 invoices: billable hours × project rate of the
profile, milestones and rebillable expenses (with markup). Fixed price
counts the milestones (or the budget when there are none) instead of hours.

Labor per activity: allocated hours when the activity has allocation,
otherwise its planned hours (by the activity profile). In execution, the
actual part (time entries, expenses) is added to what remains: allocations
from the current week on and planned hours still not logged.
"""

import datetime
from decimal import Decimal

from ana_lib.projects import consulting as C
from ana_lib.tax import engine as tax_engine

ZERO = Decimal(0)
HUNDRED = Decimal(100)


def policy():
    return ana.sql_one("SELECT target_margin_pct, min_margin_pct, overhead_pct FROM projects.policy WHERE id = 1") or \
        {"target_margin_pct": Decimal(30), "min_margin_pct": Decimal(15), "overhead_pct": ZERO}


def profile_costs():
    # ana:lint-ok unbounded_select — one row per rate profile (aggregate over the people master)
    rows = ana.sql(
        "SELECT r.code, COALESCE(r.standard_cost, avg(e.hourly_cost) FILTER (WHERE e.active)) AS cost "
        "FROM projects.rate_profile r LEFT JOIN projects.employee e ON e.profile = r.code GROUP BY r.code")
    return {r["code"]: Decimal(r["cost"] or 0) for r in rows}


def month(d):
    return d.replace(day=1)


def add_months(d, n):
    y, m = divmod(d.month - 1 + n, 12)
    return d.replace(year=d.year + y, month=m + 1, day=1)


def months_between(a, b):
    out, m = [], month(a)
    while m <= month(b):
        out.append(m)
        m = add_months(m, 1)
    return out


def factor(pct):
    return 1 + Decimal(pct or 0) / HUNDRED


def _by_project(ids, rows):
    out = {i: [] for i in ids}
    for r in rows:
        out[r.pop("project_id")].append(r)
    return out


def inputs(projects, today=None):
    """Everything projection() and scenarios() read, for many projects at once: one query per table, never one per
    project or per scenario (L-071: the portfolio repeated ~25 queries for each of its projects, three times).
    `projects`: rows as access.project returns them; their tax share is filled in place (`_tax_share`)."""
    ps = list(projects)
    ids = sorted({int(p["id"]) for p in ps})
    today = today or datetime.date.today()
    plans = C.load_plans(ids)
    b = {"today": today, "policy": policy(), "pcost": profile_costs(), "rates": C.rates_many(ids), "plans": plans}
    if not ids:
        return b
    b["employees"] = _by_project(ids, ana.sql(
        "SELECT x.project_id, e.id, e.name, e.hourly_cost, COALESCE(pm.profile, e.profile) AS profile "
        "FROM (SELECT project_id, employee_id FROM projects.project_member WHERE project_id = ANY($1::int[]) "
        "      UNION SELECT project_id, employee_id FROM projects.allocation "
        "            WHERE project_id = ANY($1::int[]) AND employee_id IS NOT NULL "
        "      UNION SELECT project_id, employee_id FROM projects.time_entry WHERE project_id = ANY($1::int[])) x "
        "JOIN projects.employee e ON e.id = x.employee_id "
        "LEFT JOIN projects.project_member pm ON pm.employee_id = e.id AND pm.project_id = x.project_id", ids))
    b["allocs"] = _by_project(ids, ana.sql(
        "SELECT project_id, task_id, week, employee_id, profile, hours FROM projects.allocation "
        "WHERE project_id = ANY($1::int[])", ids))
    b["logged"] = _by_project(ids, ana.sql(
        "SELECT project_id, task_id, sum(hours) AS hours FROM projects.time_entry "
        "WHERE project_id = ANY($1::int[]) AND status <> 'rejected' GROUP BY project_id, task_id", ids))
    b["time"] = _by_project(ids, ana.sql(
        "SELECT t.project_id, t.entry_date, t.hours, t.billable, t.employee_id, e.name, "
        "  COALESCE(t.hourly_cost, e.hourly_cost) AS cost, COALESCE(t.hourly_rate, pr.hourly_rate, rp.hourly_rate) AS rate "
        "FROM projects.time_entry t JOIN projects.employee e ON e.id = t.employee_id "
        "JOIN projects.rate_profile rp ON rp.code = t.profile "
        "LEFT JOIN projects.project_rate pr ON pr.project_id = t.project_id AND pr.profile = t.profile "
        "WHERE t.project_id = ANY($1::int[]) AND t.status <> 'rejected'", ids))
    b["expenses"] = _by_project(ids, ana.sql(
        "SELECT project_id, expense_date, quantity * unit_cost AS cost, rebillable, markup_pct "
        "FROM projects.expense WHERE project_id = ANY($1::int[])", ids))
    b["invoiced"] = {r["project_id"]: r["total"] for r in ana.sql(
        "SELECT project_id, COALESCE(sum(total), 0) AS total FROM projects.invoice "
        "WHERE project_id = ANY($1::int[]) AND status = 'issued' GROUP BY project_id", ids)}
    b["milestones"] = _by_project(ids, ana.sql(
        "SELECT project_id, amount, due_date, completed_on, status FROM projects.milestone "
        "WHERE project_id = ANY($1::int[])", ids))
    b["planned"] = _by_project(ids, ana.sql(
        "SELECT id, project_id, description, kind, amount, monthly, expected_date, rebillable, markup_pct, "
        "created_by, created_at FROM projects.planned_expense WHERE project_id = ANY($1::int[])", ids))
    b["scenario_policy"] = ana.sql_one(
        "SELECT id, target_margin_pct, min_margin_pct, overhead_pct, optimistic_hours_pct, "
        "optimistic_cost_pct, optimistic_rate_pct, optimistic_delay_weeks, pessimistic_hours_pct, "
        "pessimistic_cost_pct, pessimistic_rate_pct, pessimistic_delay_weeks, updated_by, "
        "updated_at FROM projects.policy WHERE id = 1")
    b["scenarios"] = _by_project(ids, ana.sql(
        "SELECT id, project_id, name, kind, rate_pct, hours_pct, cost_pct, delay_weeks, notes, created_by, created_at "
        "FROM projects.scenario WHERE project_id = ANY($1::int[]) ORDER BY name", ids))
    # One holiday read covering every project's calendar (C.schedule spans its dates with the same margins).
    dates = [today] + [p.get("start_date") for p in ps]
    for tasks, _ in plans.values():
        dates += [d for t in tasks for d in (t["planned_start"], t["planned_finish"])]
    b["holidays"] = C.holidays_between(*C.span(*dates))
    tax_shares(ps)
    return b


def tax_shares(projects):
    """Spec 049 (RNF-049-04): the tax share comes from the engine's rules for each contract, never from a rate here —
    all the contracts in one batch of the engine; kept in the project row (`_tax_share`) for every scenario."""
    todo = [p for p in projects if "_tax_share" not in p]
    for p, r in zip(todo, tax_engine.burden_rates([{"operation": "service_sale", "recipient": p["customer_id"],
                                                    "contract": p["code"]} for p in todo])):
        if isinstance(r, tax_engine.TaxError):
            p["_tax_share"], p["_tax_warning"] = ZERO, f"impostos não estimados: {r.message}"
        else:
            p["_tax_share"], p["_tax_warning"] = r, None


def projection(p, adj=None, today=None, bundle=None):
    """`bundle`: inputs() of a set of projects that includes p (the portfolio, the scenarios of one project)."""
    adj = {"rate_pct": 0, "hours_pct": 0, "cost_pct": 0, "delay_weeks": 0, **(adj or {})}
    today = today or datetime.date.today()
    if bundle is None or int(p["id"]) not in bundle["plans"] or bundle["today"] != today:
        bundle = inputs([p], today)
    pid = int(p["id"])
    executing = p["status"] != "proposal"
    rate_f, hours_f, cost_f = factor(adj["rate_pct"]), factor(adj["hours_pct"]), factor(adj["cost_pct"])
    shift = datetime.timedelta(weeks=int(adj["delay_weeks"] or 0))
    pol = bundle["policy"]
    rates = bundle["rates"][pid]
    pcost = bundle["pcost"]
    tasks, deps = bundle["plans"][pid]
    sched = C.schedule(p, tasks, deps, today, forecast=executing, holidays=bundle["holidays"])
    this_week = C.monday(today)
    employees = {r["id"]: r for r in bundle["employees"][pid]}
    by_task = {}
    for a in bundle["allocs"][pid]:
        by_task.setdefault(a["task_id"], []).append(a)
    logged = {r["task_id"]: r["hours"] for r in bundle["logged"][pid]} if executing else {}
    hourly_revenue = p["billing"] in ("hourly", "mixed")
    warnings = []
    tax_shares([p])                                  # already there when p came with the bundle
    tax_share = p["_tax_share"]
    if p.get("_tax_warning"):
        warnings.append(p["_tax_warning"])
    monthly = {}
    people = {}

    def book(when, revenue=ZERO, cost=ZERO):
        m = monthly.setdefault(month(when), {"revenue": ZERO, "cost": ZERO})
        m["revenue"] += revenue
        m["cost"] += cost

    def person(key, name, hours, cost, revenue):
        r = people.setdefault(key, {"who": name, "hours": ZERO, "cost": ZERO, "revenue": ZERO})
        r["hours"] += hours
        r["cost"] += cost
        r["revenue"] += revenue

    labor_cost = labor_revenue = hours_total = ZERO
    pending_revenue = []          # [when, revenue, billable hours] of the remaining/planned labor
    # ---------------------------------------------------------------- actual (execution)
    actual = {"labor_cost": ZERO, "labor_revenue": ZERO, "hours": ZERO, "expenses": ZERO, "invoiced": ZERO}
    if executing:
        for r in bundle["time"][pid]:
            cost = r["hours"] * r["cost"]
            rev = r["hours"] * r["rate"] if (r["billable"] and hourly_revenue) else ZERO
            book(r["entry_date"], rev, cost)
            person(("e", r["employee_id"]), r["name"], r["hours"], cost, rev)
            actual["labor_cost"] += cost
            actual["labor_revenue"] += rev
            actual["hours"] += r["hours"]
        for x in bundle["expenses"][pid]:
            rev = x["cost"] * (1 + x["markup_pct"] / HUNDRED) if x["rebillable"] else ZERO
            book(x["expense_date"], rev, x["cost"])
            actual["expenses"] += x["cost"]
        actual["invoiced"] = bundle["invoiced"].get(pid, ZERO)
        labor_cost += actual["labor_cost"]
        labor_revenue += actual["labor_revenue"]
        hours_total += actual["hours"]

    # ---------------------------------------------------------------- remaining / planned labor
    all_costs = [Decimal(e["hourly_cost"]) for e in employees.values() if e["hourly_cost"]]
    fallback_cost = (sum(all_costs) / len(all_costs)) if all_costs else ZERO
    for t in tasks:
        if t["kind"] != "activity" or (executing and t["status"] == "done"):
            continue
        rows = by_task.get(t["id"], [])
        chunks = []          # (week, hours, cost_rate, bill_rate, person_key, person_name)
        if rows:
            for a in rows:
                if executing and a["week"] < this_week:
                    continue
                if a["employee_id"] is not None:
                    e = employees.get(a["employee_id"])
                    chunks.append((a["week"], a["hours"], Decimal(e["hourly_cost"] or 0),
                                   rates.get(e["profile"]) or ZERO, ("e", e["id"]), e["name"]))
                else:
                    chunks.append((a["week"], a["hours"], pcost.get(a["profile"], ZERO), rates.get(a["profile"]) or ZERO,
                                   ("p", a["profile"]), f"perfil {a['profile']}"))
        else:
            remaining = Decimal(t["planned_hours"] or 0) - Decimal(logged.get(t["id"]) or 0)
            if remaining > 0:
                prof = t["profile"]
                if prof is None:
                    warnings.append(f"atividade {t['code']} sem perfil nem alocação: custo médio da empresa")
                cost_rate = pcost.get(prof, fallback_cost) if prof else fallback_cost
                if prof and not cost_rate:
                    warnings.append(f"perfil {prof} sem custo padrão nem pessoas com custo: custo zero")
                s = sched["items"][t["id"]]
                start = max(s["es"], today) if executing else s["es"]
                finish = max(s["ef"], start)
                for w, h in C.distribute(remaining, start, finish, sched["calendar"]).items():
                    chunks.append((w, h, cost_rate, rates.get(prof) or ZERO, ("p", prof or "-"),
                                   f"perfil {prof}" if prof else "sem perfil"))
        for week, hours, cost_rate, bill_rate, key, name in chunks:
            # hours_pct is effort deviation from the estimate: it changes cost; billing follows the
            # planned scope (RF-021-14).
            h = hours * hours_f
            cost = h * cost_rate * cost_f
            rev = hours * bill_rate * rate_f if (t["billable"] and hourly_revenue) else ZERO
            pending_revenue.append([week + shift, rev, hours if rev else ZERO])
            book(week + shift, ZERO, cost)
            person(key, name, h, cost, rev)
            labor_cost += cost
            hours_total += h

    # Billable hours never go beyond the client's hour budget (the excess is not invoiced).
    billable = sum((x[2] for x in pending_revenue), ZERO)
    already = actual["hours"] if executing else ZERO
    scale = Decimal(1)
    if p["budget_hours"] and hourly_revenue and billable:
        room = max(Decimal(p["budget_hours"]) - already, ZERO)
        if billable > room:
            scale = room / billable
            warnings.append(f"{C.q2(billable - room)} h faturáveis acima do orçamento de {p['budget_hours']} h "
                            f"do cliente: não entram no faturamento")
    for when, rev, _ in pending_revenue:
        book(when, rev * scale)
        labor_revenue += rev * scale

    # ---------------------------------------------------------------- milestones and fixed price
    planned_finish = sched["finish"] + shift
    project_start = (p["start_date"] or sched["start"])
    milestone_revenue = ZERO
    milestones = bundle["milestones"][pid]
    for m in milestones:
        amount = m["amount"] * (rate_f if m["status"] == "planned" else 1)
        when = m["completed_on"] or ((m["due_date"] or planned_finish) + (shift if m["status"] == "planned" else
                                                                          datetime.timedelta()))
        book(when, amount)
        milestone_revenue += amount
    if p["billing"] == "fixed" and not milestones and p["budget_amount"]:
        # Fixed price without milestones: recognized in proportion to labor cost by month.
        total_cost = sum((v["cost"] for v in monthly.values()), ZERO) or Decimal(1)
        budget = p["budget_amount"] * rate_f
        for v in monthly.values():
            v["revenue"] += budget * v["cost"] / total_cost
        milestone_revenue = budget

    # ---------------------------------------------------------------- planned expenses
    expense_cost = actual["expenses"]
    expense_revenue = ZERO
    months = months_between(today if executing else project_start, max(planned_finish, today if executing else
                                                                       project_start))
    for x in bundle["planned"][pid]:
        markup = (1 + x["markup_pct"] / HUNDRED) if x["rebillable"] else ZERO
        if x["monthly"]:
            for m in months:
                book(m, x["amount"] * markup, x["amount"] * cost_f)
                expense_cost += x["amount"] * cost_f
                expense_revenue += x["amount"] * markup
        else:
            when = (x["expected_date"] or project_start) + shift
            if executing and when < month(today):
                continue
            book(when, x["amount"] * markup, x["amount"] * cost_f)
            expense_cost += x["amount"] * cost_f
            expense_revenue += x["amount"] * markup

    # ---------------------------------------------------------------- totals
    # Overhead: % of labor cost, booked in each month in proportion to that month's cost.
    overhead = labor_cost * pol["overhead_pct"] / HUNDRED
    month_cost = sum((v["cost"] for v in monthly.values()), ZERO)
    if overhead and month_cost:
        for v in monthly.values():
            v["cost"] += overhead * v["cost"] / month_cost
    revenue = labor_revenue + milestone_revenue + expense_revenue      # labor_revenue is 0 for fixed price
    taxes = revenue * tax_share
    cost = labor_cost + expense_cost + overhead
    profit = revenue - taxes - cost
    margin = (profit / revenue * HUNDRED) if revenue else None
    if margin is None:
        verdict = "inviable"
        warnings.append("o projeto não gera receita com os parâmetros atuais")
    elif margin >= pol["target_margin_pct"]:
        verdict = "viable"
    elif margin >= pol["min_margin_pct"]:
        verdict = "attention"
    else:
        verdict = "inviable"
    # Monthly series with taxes; cumulative result and payback month.
    series, cum, payback = [], ZERO, None
    for m in sorted(monthly):
        v = monthly[m]
        tax = v["revenue"] * tax_share
        result = v["revenue"] - tax - v["cost"]
        cum += result
        series.append({"month": m, "revenue": C.q2(v["revenue"]), "taxes": C.q2(tax), "cost": C.q2(v["cost"]),
                       "result": C.q2(result), "cumulative": C.q2(cum)})
    for i, s in enumerate(series):
        if all(x["cumulative"] >= 0 for x in series[i:]):
            payback = s["month"]
            break
    return {
        "project": p["code"], "status": p["status"], "billing": p["billing"], "executing": executing,
        "adjustments": adj, "hours": C.q2(hours_total),
        "revenue": C.q2(revenue), "taxes": C.q2(taxes), "net_revenue": C.q2(revenue - taxes),
        "labor_cost": C.q2(labor_cost), "expense_cost": C.q2(expense_cost), "overhead": C.q2(overhead),
        "cost": C.q2(cost), "profit": C.q2(profit), "margin_pct": C.q2(margin) if margin is not None else None,
        "verdict": verdict, "policy": pol, "start": project_start, "finish": planned_finish,
        "monthly": series, "payback_month": payback,
        "people": [{**v, "hours": C.q2(v["hours"]), "cost": C.q2(v["cost"]), "revenue": C.q2(v["revenue"])}
                   for v in sorted(people.values(), key=lambda r: -r["cost"])],
        "actual": {k: C.q2(v) for k, v in actual.items()}, "warnings": warnings,
    }


VERDICT = {"viable": ("viável", "ok"), "attention": ("atenção", "warn"), "inviable": ("inviável", "bad")}


# ---------------------------------------------------------------- scenarios (RF-021-14/14a)

SCENARIO_LABEL = {"base": "base", "optimistic": "otimista", "pessimistic": "pessimista"}
FIELDS = ("hours_pct", "cost_pct", "rate_pct", "delay_weeks")


def standard_scenarios(p, bundle=None):
    """Base, optimistic and pessimistic adjustments: project overrides, else company policy."""
    if bundle is None or int(p["id"]) not in bundle["plans"]:
        bundle = inputs([p])
    pol = bundle["scenario_policy"]
    own = {r["kind"]: r for r in bundle["scenarios"][int(p["id"])] if r["kind"] != "custom"}
    out = [("base", "base", {f: 0 for f in FIELDS})]
    for kind in ("optimistic", "pessimistic"):
        src = own.get(kind)
        adj = {f: (src[f] if src else pol[f"{kind}_{f}"]) for f in FIELDS}
        out.append((kind, SCENARIO_LABEL[kind] + (" (do projeto)" if src else ""), adj))
    return out


def scenarios(p, extra=None, bundle=None):
    """[(key, label, adjustments, projection)] — always base, optimistic, pessimistic; then custom ones. `bundle`:
    inputs() of many projects (the portfolio); without it, one is read for this project and shared by its scenarios."""
    if bundle is None or int(p["id"]) not in bundle["plans"]:
        bundle = inputs([p])
    items = standard_scenarios(p, bundle)
    for r in bundle["scenarios"][int(p["id"])]:                 # ordered by name
        if r["kind"] == "custom":
            items.append((f"custom:{r['id']}", r["name"], {f: r[f] for f in FIELDS}))
    if extra:
        items.append(("simulation", "simulação", extra))
    return [(k, label, adj, projection(p, adj, bundle=bundle)) for k, label, adj in items]


def describe(adj):
    parts = []
    for f, label in (("hours_pct", "horas"), ("cost_pct", "custo"), ("rate_pct", "valor-hora")):
        if adj.get(f):
            parts.append(f"{label} {Decimal(adj[f]):+.0f}%")
    if adj.get("delay_weeks"):
        parts.append(f"atraso {adj['delay_weeks']} sem")
    return ", ".join(parts) or "plano"


def check_and_record(p, number, justification=None):
    """RF-021-15: before a baseline is kept, applies the margin policy and stores the projection in it.
    Below the minimum margin requires a justification (LOW_MARGIN)."""
    res = {k: r for k, _, _, r in scenarios(p)}
    base, pes = res["base"], res["pessimistic"]
    pol = base["policy"]
    low = base["margin_pct"] is None or base["margin_pct"] < pol["min_margin_pct"]
    if low and not (justification and len(justification.strip()) >= 10):
        # Spec 042 (B-04): without a projected revenue there is no margin to show — say what is missing.
        why = (f"margem projetada {base['margin_pct']}% abaixo da mínima de {pol['min_margin_pct']}%" if base["margin_pct"] is not None
               else f"o projeto ainda não tem receita prevista (valor-hora dos perfis, preço fixo ou marcos), então a margem "
                    f"não se calcula e a mínima é {pol['min_margin_pct']}%")
        raise ana.Error("LOW_MARGIN",
                        f"{why}: corrija valores, horas ou prazos, ou justifique (mínimo 10 caracteres)",
                        {"margin_pct": base["margin_pct"], "min_margin_pct": pol["min_margin_pct"],
                         "profit": base["profit"]})
    if pes["profit"] < 0:
        ana.log(f"atenção: no cenário pessimista o projeto dá prejuízo de {-pes['profit']}", "warning")
    ana.sql_exec("UPDATE projects.baseline SET projected_revenue = $3, projected_cost = $4, projected_profit = $5, "
                 "low_margin_justification = $6 WHERE project_id = $1 AND number = $2",
                 p["id"], number, base["revenue"], base["cost"], base["profit"],
                 justification.strip() if (low and justification) else None)
    return base
