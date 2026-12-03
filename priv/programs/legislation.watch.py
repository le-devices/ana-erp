# ana:description Legislação vigiada: perfil fiscal, coleta das fontes, prova, propostas, impacto e quatro olhos
# ana:kind library
"""Spec 070 (phase 1: T-070-01..06, 10; phase 2: T-070-07..09). What the programs of the area share:

- profile(): the company's fiscal profile, computed (nothing is written, D2);
- collect(source): reads one source by its connector, records what is new — a discarded publication keeps only its id
  and reason (D8) — and turns a relevant one into a proposal with its proof (D6);
- fill / impact / submit / decide: the proposal over draft rules of spec 049 (D3). The calculation never changes before
  a second person approves (RNF-070-01), and then only from the date of the norm (CA-070-03);
- suggest / apply_suggestion: the language model of the assistant reads the norm and suggests the proposal (D5) — a
  person applies it; without a model the proposal stays manual;
- open_task / sync_task: the review task of the tax group, due some days before the date of the norm and escalated to
  the person who answers for taxes (D7).

The text collected is untrusted data: it is stored and shown, never followed (D5). Nothing here executes what a
publication says.
"""

import base64
import binascii
import datetime
import hashlib
import html
import json
import re
from decimal import Decimal

from ana_lib.legislation import adapters
from ana_lib.legislation import extraction
from ana_lib.legislation import relevance
from ana_lib.tax import admin
from ana_lib.tax import engine

FOLDER = "/Fiscal/Legislação"
EXCERPT_MAX = 4000
FAILURES_FINDING = 3
TAX_GROUP = "tax"
READS_PER_RUN = 5                    # model readings in one collection (each one is a call that costs tokens)
_reads = {"n": 0}


def _j(v):
    return json.loads(v) if isinstance(v, str) else (v if v is not None else {})


# ---------------------------------------------------------------- profile (D2)
def profile():
    """Regime, UF and city of the company; the UFs where it operates (its own and those of the customers and suppliers
    with documents in 12 months); the NCMs of its items; the taxes it pays (in the calculations of 12 months, and those
    of the rules in force for its regime)."""
    c = ana.sql_one("SELECT state, city, tax_regime FROM base.company ORDER BY id LIMIT 1") or {}
    ufs = {str(c["state"]).upper()} if c.get("state") else set()
    ufs |= {r["uf"] for r in ana.sql(
        "SELECT DISTINCT upper(p.state) AS uf FROM base.party p WHERE p.state ~* '^[a-z]{2}$' AND ("
        " EXISTS (SELECT 1 FROM sales.sales_order o WHERE o.customer_id = p.id AND o.order_date >= current_date - 365)"
        " OR EXISTS (SELECT 1 FROM supply.purchase_order o WHERE o.supplier_id = p.id AND o.created_at >= now() - interval '365 days'))")}
    taxes = {r["tax"] for r in ana.sql(
        "SELECT DISTINCT t->>'tax' AS tax FROM tax.calculation c, jsonb_array_elements(c.result->'taxes') t "
        "WHERE c.created_at >= now() - interval '365 days' AND t ? 'tax'")}
    regime = c.get("tax_regime")
    for r in ana.sql("SELECT tax, criteria FROM tax.rule WHERE status = 'active' AND valid_from <= current_date "
                     "AND (valid_to IS NULL OR valid_to >= current_date)"):
        crit = _j(r["criteria"]).get("emitter.regime")
        wanted = crit if isinstance(crit, list) else ([crit] if crit else None)
        if wanted is None or regime in wanted:
            taxes.add(r["tax"])
    ncms = {re.sub(r"\D", "", r["value"]) for r in ana.sql(
        "SELECT DISTINCT value FROM tax.attribute_value WHERE entity = 'item' AND attribute = 'ncm' AND value IS NOT NULL")}
    return {"regime": regime, "uf": (c.get("state") or "").upper() or None, "city": c.get("city"),
            "ufs": ufs, "taxes": taxes, "ncms": {n for n in ncms if len(n) == 8}}


def terms():
    """The words that name each tax: the tax's own name and the terms of the packages."""
    out = {}
    for r in ana.sql("SELECT code, name FROM tax.tax"):  # ana:lint-ok unbounded_select — catálogo de tributos (dezenas)
        out.setdefault(r["code"], []).append(r["name"])
    for r in ana.sql("SELECT tax, term FROM legislation.term"):  # ana:lint-ok unbounded_select — termos dos pacotes (centenas)
        out.setdefault(r["tax"], []).append(r["term"])
    return out


# ---------------------------------------------------------------- collection (D1, D6, D8)
def due(window_minutes, now=None):
    """Sources due now, with no state written: a source of every N minutes is due in the window where the minutes
    since the epoch, modulo N, are below the window (the collection runs every `window_minutes`)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    minute = int(now.timestamp() // 60)
    rows = ana.sql("SELECT code, name, connector, path, adapter, adapter_config, scope, uf, city, domains, every_minutes, "
                   "max_items, active, last_seen, failures, last_error FROM legislation.source WHERE active ORDER BY code LIMIT 500")
    return [s for s in rows if minute % int(s["every_minutes"]) < int(window_minutes)]


def _base(source):
    base = ana.sql_value("SELECT legislation.connector_url($1)", source["connector"])
    if not base:
        raise ana.Error("LEGISLATION_SOURCE", f"o conector {source['connector']} da fonte não existe")
    host = adapters.host(base)
    if not any(host == d or host.endswith("." + d) for d in source["domains"]):
        raise ana.Error("LEGISLATION_SOURCE", f"o conector aponta para {host}, fora dos domínios oficiais da fonte")
    if not base.lower().startswith("https://") and host not in ("localhost", "127.0.0.1"):
        raise ana.Error("LEGISLATION_SOURCE", "fonte oficial só por https")
    return base


def _text(resp):
    """The body as text. A page that is not UTF-8 (many official pages are ISO-8859-1) arrives in base64 from the
    connector — HTML and XML always have '<', which base64 never has — and is read as Latin-1."""
    if resp.get("text") is not None:
        t = str(resp["text"])
        compact = re.sub(r"\s+", "", t)
        if compact and len(compact) % 4 == 0 and "<" not in t and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", compact):
            try:
                raw = base64.b64decode(t, validate=False)
                return raw.decode("utf-8") if _is_utf8(raw) else raw.decode("latin-1")
            except (ValueError, binascii.Error):
                return t
        return t
    if resp.get("json") is not None:
        return json.dumps(resp["json"])
    return ""


def _is_utf8(raw):
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def _relative(link, base):
    """The connector takes a path of its own host or an https URL of an allowed host."""
    m = re.match(r"^(https?://[^/]+)(/.*)?$", base)
    if m and link.startswith(m.group(1)):
        return link[len(m.group(1)):] or "/"
    return link


def collect(source, prof=None, words=None):
    """Reads one source. Returns {"source", "new", "relevant", "proposals"} or raises ana.Error (the caller records it)."""
    base = _base(source)
    resp = ana.http(source["connector"], "GET", source["path"] or "")
    if not resp.ok:
        raise ana.Error("LEGISLATION_SOURCE", f"a fonte respondeu HTTP {resp.get('status')}")
    try:
        items = adapters.parse(source["adapter"], _j(source["adapter_config"]), _text(resp))
    except adapters.FormatError as e:
        raise ana.Error("LEGISLATION_FORMAT", f"formato da fonte: {e}") from None
    items = items[: int(source["max_items"])]
    fresh = []
    for it in items:                                   # incremental: newest first, up to the last one seen
        if it["id"] == source["last_seen"]:
            break
        fresh.append(it)
    known = {r["external_id"] for r in ana.sql(
        "SELECT external_id FROM legislation.publication WHERE source = $1 AND external_id = ANY($2)",
        source["code"], [i["id"] for i in fresh])} if fresh else set()
    fresh = [i for i in fresh if i["id"] not in known]
    out = {"source": source["code"], "new": len(fresh), "relevant": 0, "proposals": []}
    if fresh:
        prof = prof or profile()
        words = words or terms()
        page = base.rstrip("/") + (source["path"] or "")
        decided = []
        for it in reversed(fresh):                     # oldest first: ids grow with the dates
            it["link"] = adapters.absolute(it["link"], page)
            decided.append((it, *relevance.decide(source, it, prof, words)))
        # One write for everything read; the relevant ones come back with their ids for the proof and the proposal.
        rows = ana.sql(
            "INSERT INTO legislation.publication (source, external_id, published_on, title, link, relevant, reason) "
            "SELECT $1, x.external_id, x.published_on, x.title, x.link, x.relevant, x.reason "
            "FROM jsonb_to_recordset($2::text::jsonb) AS x(external_id text, published_on date, title text, link text, "
            "relevant boolean, reason text) ON CONFLICT (source, external_id) DO NOTHING RETURNING id, external_id, relevant",
            source["code"], engine.canonical([{"external_id": it["id"], "published_on": it["date"] and str(it["date"]),
                                               "title": it["title"], "link": it["link"], "relevant": ok, "reason": reason}
                                              for it, ok, reason in decided]))
        ids = {r["external_id"]: r["id"] for r in rows if r["relevant"]}
        for it, ok, _ in decided:
            if ok and it["id"] in ids:
                out["relevant"] += 1
                out["proposals"].append(propose(ids[it["id"]], source, it, base, words, prof))
    newest = items[0]["id"] if items else source["last_seen"]
    if newest != source["last_seen"] or source["failures"] or source["last_error"]:
        ana.sql_exec("UPDATE legislation.source SET last_seen = $2, last_run = now(), last_ok = now(), last_error = NULL, "
                     "failures = 0 WHERE code = $1", source["code"], newest)
    return out


def failed(source, error):
    """A failure is a change: counted, kept with its message (RNF-070-03); never stops the other sources."""
    ana.sql_exec("UPDATE legislation.source SET last_run = now(), last_error = $2, failures = failures + 1 WHERE code = $1",
                 source["code"], str(error)[:500])


def _plain(raw):
    t = raw.decode("utf-8", "replace") if isinstance(raw, (bytes, bytearray)) else str(raw)
    t = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", t)
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def excerpt(text, words, taxes):
    """The passage around the first mention of a tax of the profile — what the tax officer reads first. The mention is
    found in the text without accents, so the position is near (a few characters off); the window covers it."""
    folded = relevance.fold(text)
    at = None
    for tax in taxes:
        for term in words.get(tax, ()):
            m = re.search(r"(?<![a-z0-9])" + re.escape(relevance.fold(term)) + r"(?![a-z0-9])", folded)
            if m and (at is None or m.start() < at):
                at = m.start()
    start = max(0, (at or 0) - 600)
    return text[start:start + EXCERPT_MAX]


def propose(pid, source, item, base, words, prof):
    """The proof (D6) and a proposal in draft with the passage and the link — filled by a person (phase 1)."""
    raw, note = None, ""
    if item.get("link"):
        try:
            r = ana.http(source["connector"], "GET", _relative(item["link"], base))
            if r.ok:
                body = _text(r)
                raw = body.encode("utf-8")
            else:
                note = f" (o texto completo respondeu HTTP {r.get('status')}; guardado o resumo)"
        except ana.Error as e:
            note = f" (texto completo indisponível: {e.message}; guardado o resumo)"
    if raw is None:
        raw = f"{item['title']}\n\n{item.get('summary', '')}\n\n{item.get('link') or ''}".encode("utf-8")
    sha = hashlib.sha256(raw).hexdigest()
    folder = ana.files.folder(f"{FOLDER}/{source['code']}")
    name = re.sub(r"[^A-Za-z0-9._-]+", "_", f"{pid}-{item['id']}")[-120:] + ".txt"
    f = ana.files.put(name, raw, folder=folder,
                      comment=f"Coletado de {source['name']} em {datetime.datetime.now():%d/%m/%Y %H:%M}; SHA-256 {sha}{note}")
    ana.sql_exec("UPDATE legislation.publication SET file_id = $2, sha256 = $3 WHERE id = $1", pid, int(f["file"]), sha)
    text = _plain(raw)
    passage = excerpt(text, words, sorted(prof["taxes"])) or item.get("summary") or ""
    new = ana.sql_value(
        "INSERT INTO legislation.proposal (publication, title, excerpt, link, created_by) VALUES ($1, $2, $3, $4, $5) "
        "ON CONFLICT (publication) WHERE publication IS NOT NULL DO NOTHING RETURNING id",
        pid, item["title"][:300], passage, item.get("link"), ana.context.user)
    if new:
        open_task(new)
        if _reads["n"] < READS_PER_RUN:
            _reads["n"] += 1
            suggest(new, text, prof)
    return new


# ---------------------------------------------------------------- proposals (D3)
def get(proposal_id, lock=False):
    p = ana.sql_one("SELECT id, publication, title, excerpt, link, valid_from, confidence, extracted_by, status, changes, "
                    "cases, impact, created_at, created_by, filled_by, submitted_by, decided_by, decided_at, decision_reason, "
                    "suggestion, task, escalated_at FROM legislation.proposal WHERE id = $1" + (" FOR UPDATE" if lock else ""), int(proposal_id))
    if not p:
        raise ana.Error("NOT_FOUND", f"proposta {proposal_id} não existe")
    p["changes"] = _j(p["changes"])
    p["suggestion"] = _j(p["suggestion"]) if p["suggestion"] is not None else None
    return p


def _state(p, *allowed):
    if p["status"] not in allowed:
        names = {"draft": "em preparo", "submitted": "enviada", "approved": "aprovada", "rejected": "recusada"}
        raise ana.Error("LEGISLATION_STATE", f"a proposta {p['id']} está {names[p['status']]}")


def _drop_drafts(p):
    ids = p["changes"].get("rules", [])
    if ids:
        ana.sql_exec("DELETE FROM tax.rule WHERE id = ANY($1) AND status = 'draft'", ids)


def _check_table(t):
    name = str(t.get("table_name") or "")
    if not ana.sql_value("SELECT EXISTS (SELECT 1 FROM tax.table_row WHERE table_name = $1)", name):
        raise ana.Error("LEGISLATION_CHANGE", f"tabela {name} não existe")
    if not str(t.get("key") or "").strip():
        raise ana.Error("LEGISLATION_CHANGE", f"tabela {name}: informe a chave")
    try:
        value = None if t.get("value") in (None, "") else str(Decimal(str(t["value"]).replace(",", ".")))
    except ArithmeticError:
        raise ana.Error("LEGISLATION_CHANGE", f"tabela {name}: valor {t.get('value')!r} não é número") from None
    data = t.get("data") or {}
    if not isinstance(data, dict):
        raise ana.Error("LEGISLATION_CHANGE", f"tabela {name}: dados devem ser um objeto")
    return {"table_name": name, "key": str(t["key"]).strip(), "value": value, "data": data}


def fill(proposal_id, valid_from, rules=(), tables=(), title=None, confidence="manual", extracted_by="manual"):
    """The person states what changes and from when (phase 1: manual; phase 2: suggested by a model, reviewed the same
    way). Rules become drafts copied from the rule in force (spec 049) with the date of the norm; tables, proposed rows.
    The test cases run at once (CA-070-01)."""
    admin.require_tax()
    p = get(proposal_id, lock=True)
    _state(p, "draft")
    day = engine.as_date(valid_from)
    if not rules and not tables:
        raise ana.Error("LEGISLATION_CHANGE", "informe ao menos uma regra ou uma linha de tabela que muda")
    _drop_drafts(p)
    ids = []
    for r in rules:
        if not isinstance(r, dict) or not r.get("rule"):
            raise ana.Error("LEGISLATION_CHANGE", "cada regra que muda é {rule, formulas?, criteria?, name?}")
        cur = admin.get_rule(int(r["rule"]))
        if cur["status"] != "active":
            raise ana.Error("LEGISLATION_CHANGE", f"a regra {cur['id']} não está em vigor (só uma regra em vigor ganha nova vigência)")
        formulas = None
        if r.get("formulas"):
            new = {str(f[0]): str(f[1]) for f in r["formulas"]}
            base_f = [list(f) for f in _j(cur["formulas"])]
            formulas = [[n, new.pop(n, e)] for n, e in base_f] + [[n, e] for n, e in new.items()]
        ids.append(admin.copy_with_date(cur["id"], day, formulas=formulas, criteria=r.get("criteria"), name=r.get("name")))
    if ids:
        ana.sql_exec("UPDATE tax.rule SET proposal = $2 WHERE id = ANY($1)", ids, p["id"])
    rows = [{**_check_table(t), "valid_from": str(day)} for t in tables]
    changes = {"rules": ids, "tables": rows}
    cases = run_cases(ids, rows, day)
    ana.sql_exec("UPDATE legislation.proposal SET valid_from = $2, changes = $3::text::jsonb, cases = $4::text::jsonb, "
                 "impact = NULL, filled_by = $5, title = COALESCE($6, title), confidence = $7, extracted_by = $8 "
                 "WHERE id = $1", p["id"], day, engine.canonical(changes), engine.canonical(cases), ana.context.user,
                 (title or "").strip()[:300] or None, confidence, str(extracted_by)[:80])
    sync_task(p["id"])
    return {"proposal": p["id"], "rules": ids, "tables": rows, "cases": cases}


def run_cases(rule_ids, rows, day):
    """The company's test cases with the rules of today and with the proposal (the comparison of the activation, spec
    049), each case on the date of the norm when it is dated before: the same document, the day the change counts."""
    data = engine.load()
    after = engine.with_drafts([(i, day) for i in rule_ids], rows)
    cases = []
    for c in admin.active_cases():
        doc = dict(_j(c["document"]))
        doc["date"] = str(max(engine.as_date(doc.get("date") or day), day))
        cases.append({**c, "document": doc})
    before_r = {c["id"]: (c, admin.run_case(c, data)) for c in cases}
    after_r = {c["id"]: (c, admin.run_case(c, after)) for c in cases}
    diffs = [{"case": d["case"], "name": d["name"], "before": d["before"], "after": d["after"]}
             for d in admin.compare(before_r, after_r)]
    return {"run": len(before_r), "changed": diffs[:50], "more": max(0, len(diffs) - 50),
            "at": datetime.datetime.now().isoformat(timespec="seconds")}


def impact(proposal_id, weeks=26):
    """The money (T-070-05): the projection of spec 069 with the proposal in force from its date, against the base —
    the tax of each month and the customers that weigh most. Only tax differences are shown."""
    from ana_lib.scenario import compare as cmp_lib
    from ana_lib.scenario import projection
    from ana_lib.scenario import shocks as sh
    p = get(proposal_id)
    _state(p, "draft", "submitted")
    if not p["valid_from"]:
        raise ana.Error("LEGISLATION_STATE", "preencha a proposta (vigência e o que muda) antes de medir o impacto")
    _, checked = cmp_lib.combined(None, [{"kind": "tax_proposal", "params": {"proposal": p["id"]}}])
    base = projection.build(weeks, cash=True)
    scen = sh.project(checked, weeks, cash=True)
    b, s = taxes_by(base), taxes_by(scen)
    months = sorted(set(b["months"]) | set(s["months"]))
    monthly = [{"month": m, "base": b["months"].get(m, Decimal(0)), "proposal": s["months"].get(m, Decimal(0)),
                "change": s["months"].get(m, Decimal(0)) - b["months"].get(m, Decimal(0))} for m in months]
    cust = {k: s["customers"].get(k, Decimal(0)) - b["customers"].get(k, Decimal(0))
            for k in set(b["customers"]) | set(s["customers"])}
    top = sorted(((k, v) for k, v in cust.items() if v), key=lambda kv: -abs(kv[1]))[:5]
    names = {r["id"]: r["name"] for r in ana.sql("SELECT id, name FROM base.party WHERE id = ANY($1)",
                                                 [k for k, _ in top if k is not None])}
    total = sum((m["change"] for m in monthly), Decimal(0))
    touched = [m for m in monthly if m["month"] >= str(p["valid_from"])[:7]]
    out = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "weeks": weeks, "total_change": total,
           "monthly_avg": (sum((m["change"] for m in touched), Decimal(0)) / len(touched)).quantize(Decimal("0.01"))
           if touched else Decimal(0),
           "monthly": monthly, "customers": [{"id": k, "name": names.get(k, "—"), "change": v} for k, v in top]}
    ana.sql_exec("UPDATE legislation.proposal SET impact = $2::text::jsonb WHERE id = $1", p["id"], engine.canonical(out))
    return out


def taxes_by(g):
    """Tax paid in the projection, by month and by customer (the invoice the tax comes from)."""
    events = {e["id"]: e for e in g.events}
    months, customers = {}, {}
    for e in g.events:
        if e["kind"] != "cash_out" or not e.get("tax"):
            continue
        amount = -Decimal(e["amount"])
        m = f"{e['date']:%Y-%m}"
        months[m] = months.get(m, Decimal(0)) + amount
        inv = events.get(e["after"][0][0]) if e.get("after") else None
        k = inv.get("party") if inv else None
        customers[k] = customers.get(k, Decimal(0)) + amount
    return {"months": months, "customers": customers}


def submit(proposal_id):
    admin.require_tax()
    p = get(proposal_id, lock=True)
    _state(p, "draft")
    if not p["valid_from"] or not (p["changes"].get("rules") or p["changes"].get("tables")):
        raise ana.Error("LEGISLATION_STATE", "preencha a vigência e o que muda antes de enviar")
    ana.sql_exec("UPDATE legislation.proposal SET status = 'submitted', submitted_at = now(), submitted_by = $2 WHERE id = $1",
                 p["id"], ana.context.user)
    sync_task(p["id"])
    return {"proposal": p["id"], "status": "submitted"}


def back_to_draft(proposal_id):
    """Whoever submitted can take it back to change it (it was not decided yet)."""
    admin.require_tax()
    p = get(proposal_id, lock=True)
    _state(p, "submitted")
    ana.sql_exec("UPDATE legislation.proposal SET status = 'draft', submitted_at = NULL, submitted_by = NULL WHERE id = $1",
                 p["id"])
    sync_task(p["id"])
    return {"proposal": p["id"], "status": "draft"}


def decide(proposal_id, approve, reason):
    """Four eyes (RF-070-04, CA-070-04): a person of the tax area who neither filled nor submitted it. Approving
    activates the drafts (conflicts refused, cases run — spec 049) and writes the table rows, all in this transaction,
    each from the date of the norm (CA-070-03)."""
    admin.require_tax()
    reason = (reason or "").strip()
    if len(reason) < 3:
        raise ana.Error("INVALID_PARAMETER", "informe o motivo da decisão")
    p = get(proposal_id, lock=True)
    _state(p, "submitted")
    user = ana.context.user
    if user in (p["submitted_by"], p["filled_by"]):
        raise ana.Error("LEGISLATION_FOUR_EYES", "quem preencheu ou enviou a proposta não a decide: outra pessoa do fiscal aprova")
    if not approve:
        _drop_drafts(p)
        ana.sql_exec("UPDATE legislation.proposal SET status = 'rejected', decided_at = now(), decided_by = $2, "
                     "decision_reason = $3 WHERE id = $1", p["id"], user, reason)
        close_task(p["id"], "rejected", reason)
        return {"proposal": p["id"], "status": "rejected"}
    why = f"legislação vigiada, proposta {p['id']} ({p['title'][:120]}): {reason}"
    activated = []
    for rid in p["changes"].get("rules", []):
        r = admin.activate(rid, why[:1000], confirm=True, by_proposal=True)
        activated.append(r["rule"])
    for t in p["changes"].get("tables", []):
        day = engine.as_date(t["valid_from"])
        # ana:lint-ok sql_in_loop — as poucas linhas de tabela que uma norma muda (uma ou duas)
        ana.sql_exec("UPDATE tax.table_row SET valid_to = $3 - 1 WHERE table_name = $1 AND key = $2 "
                     "AND (valid_from IS NULL OR valid_from < $3) AND (valid_to IS NULL OR valid_to >= $3)",
                     t["table_name"], t["key"], day)
        # ana:lint-ok sql_in_loop — idem: a linha nova de cada uma
        ana.sql_exec("INSERT INTO tax.table_row (table_name, key, valid_from, value, data, updated_by, proposal) "
                     "VALUES ($1, $2, $3, $4, $5::text::jsonb, $6, $7)", t["table_name"], t["key"], day,
                     None if t.get("value") is None else Decimal(str(t["value"])), engine.canonical(t.get("data") or {}),
                     user, p["id"])
    ana.sql_exec("INSERT INTO tax.change (kind, target, reason, cases_run, differences, username) "
                 "VALUES ('proposal', $1, $2, $3, $4::text::jsonb, $5)", f"proposal:{p['id']}", why[:1000],
                 int((p.get("cases") and _j(p["cases"]).get("run")) or 0),
                 engine.canonical(_j(p["cases"]).get("changed", []) if p.get("cases") else []), user)
    ana.sql_exec("UPDATE legislation.proposal SET status = 'approved', decided_at = now(), decided_by = $2, "
                 "decision_reason = $3 WHERE id = $1", p["id"], user, reason)
    close_task(p["id"], "approved", reason)
    return {"proposal": p["id"], "status": "approved", "rules": activated, "tables": len(p["changes"].get("tables", [])),
            "valid_from": p["valid_from"]}


def new_proposal(title, link=None, excerpt_text="", publication=None):
    """A proposal by hand (a notice from the accountant) or from a publication that was discarded (a person promotes
    it): the same path from then on."""
    admin.require_tax()
    title = (title or "").strip()
    if len(title) < 3:
        raise ana.Error("INVALID_PARAMETER", "informe o título da norma")
    if link and not re.match(r"^https://", link):
        raise ana.Error("INVALID_PARAMETER", "o link da norma é um endereço https")
    pid = ana.sql_value("INSERT INTO legislation.proposal (publication, title, excerpt, link, created_by) "
                        "VALUES ($1, $2, $3, $4, $5) RETURNING id", publication, title[:300], (excerpt_text or "")[:EXCERPT_MAX],
                        link, ana.context.user)
    open_task(pid)
    return pid


def promote(publication_id):
    """A discarded publication a person judges relevant: the proof is collected now and it becomes a proposal."""
    admin.require_tax()
    pub = ana.sql_one("SELECT id, source, external_id, title, link FROM legislation.publication WHERE id = $1",
                      int(publication_id))
    if not pub:
        raise ana.Error("NOT_FOUND", f"publicação {publication_id} não existe")
    if ana.sql_value("SELECT id FROM legislation.proposal WHERE publication = $1", pub["id"]):
        raise ana.Error("LEGISLATION_STATE", "esta publicação já tem proposta")
    src = ana.sql_one("SELECT code, name, connector, path, adapter, adapter_config, scope, uf, city, domains, every_minutes, "
                      "max_items, active, last_seen, failures, last_error FROM legislation.source WHERE code = $1", pub["source"])
    base = _base(src)
    item = {"id": pub["external_id"], "title": pub["title"], "link": pub["link"], "summary": ""}
    return propose(pub["id"], src, item, base, terms(), profile())


def trace(rule_id):
    """RNF-070-04: from a rule to its proposal, publication and proof."""
    return ana.sql_one(
        "SELECT r.id AS rule, r.name, p.id AS proposal, p.title, p.valid_from, p.submitted_by, p.decided_by, p.decided_at, "
        "p.cases, pub.id AS publication, pub.source, pub.link, pub.file_id, pub.sha256, pub.collected_at "
        "FROM tax.rule r JOIN legislation.proposal p ON p.id = r.proposal "
        "LEFT JOIN legislation.publication pub ON pub.id = p.publication WHERE r.id = $1", int(rule_id))


# ---------------------------------------------------------------- reading by a language model (D5, T-070-07)
def _value(name, default):
    try:
        v = ana.value(name)
    except ana.Error:
        return default
    return default if v is None or v == "" else v


def candidates(prof=None, text=""):
    """What a reading may change: the rules in force of the taxes the company pays that the norm cites (all of the
    company's when it cites none by name), and the rows in force of the tables those taxes use (named after them). Only
    these are offered to the model, and only these pass validation."""
    paid = (prof or profile())["taxes"]
    taxes = relevance.taxes_cited(text, terms(), paid) or sorted(paid)
    rules = [{"id": r["id"], "tax": r["tax"], "name": r["name"], "valid_from": r["valid_from"],
              "formulas": [list(f) for f in _j(r["formulas"])]}
             for r in ana.sql("SELECT id, tax, name, valid_from, formulas FROM tax.rule WHERE status = 'active' "
                              "AND tax = ANY($1) AND valid_from <= current_date AND (valid_to IS NULL OR valid_to >= current_date) "
                              "ORDER BY tax, id LIMIT 60", taxes)]
    tables = {}
    for t in ana.sql("SELECT table_name, key, value FROM tax.table_row WHERE (valid_from IS NULL OR valid_from <= current_date) "
                     "AND (valid_to IS NULL OR valid_to >= current_date) AND split_part(table_name, '_', 1) = ANY($1) "
                     "ORDER BY table_name, key LIMIT 400", sorted({x.split("_")[0] for x in taxes})):
        tables.setdefault(t["table_name"], []).append([t["key"], t["value"]])
    return rules, tables


def _norm_text(p):
    pub = ana.sql_one("SELECT file_id FROM legislation.publication WHERE id = $1", p["publication"]) if p["publication"] else None
    if pub and pub["file_id"]:
        try:
            return _plain(ana.files.get(int(pub["file_id"]))["data"])
        except ana.Error as e:
            ana.log(f"prova da proposta {p['id']} ilegível ({e.message}): a leitura usa o trecho guardado")
    return f"{p['title']}\n\n{p['excerpt']}"


def suggest(proposal_id, text=None, prof=None):
    """The model reads the norm and suggests the proposal (D5). The answer is validated against the schema and against
    the rules and tables the company has; whatever it says is kept as a suggestion for a person — nothing changes. Off
    (no model, or the company value turned off): None, and the proposal stays manual."""
    p = get(proposal_id)
    _state(p, "draft")
    if _value("fiscal.legislacao_leitura_modelo", True) is False:
        return None
    text = text if text is not None else _norm_text(p)
    rules, tables = candidates(prof, text)
    now = datetime.datetime.now().isoformat(timespec="seconds")
    try:
        r = ana.extract(extraction.document(text),
                        extraction.instructions(rules, tables), extraction.SCHEMA)
    except ana.Error as e:
        out = {"error": f"a leitura não respondeu: {e.message}", "at": now}
    else:
        if r is None:
            return None
        out = {"model": r.get("model"), "tokens_in": r.get("tokens_in"), "tokens_out": r.get("tokens_out"), "at": now}
        try:
            sug = extraction.validate(r.get("data"), rules, tables)
            by_id = {x["id"]: x for x in rules}
            for c in sug["rules"]:                     # the formulas of spec 049 parse, with the rest of the rule
                cur = by_id[c["rule"]]
                new = dict(c["formulas"])
                admin.check_rule({"tax": cur["tax"], "name": cur["name"], "criteria": {},
                                  "formulas": [[n, new.get(n, e)] for n, e in cur["formulas"]]})
            out.update(sug)
        except (extraction.SuggestionError, ana.Error) as e:
            out["error"] = f"a leitura não foi aceita: {getattr(e, 'message', None) or e}"
    ana.sql_exec("UPDATE legislation.proposal SET suggestion = $2::text::jsonb WHERE id = $1", p["id"], engine.canonical(out))
    return out


def apply_suggestion(proposal_id, title=None):
    """A person takes the model's suggestion as the proposal (and becomes who filled it: another person approves)."""
    p = get(proposal_id)
    s = p["suggestion"]
    if not s or s.get("error"):
        raise ana.Error("LEGISLATION_STATE", "esta proposta não tem sugestão da leitura para aplicar")
    if not s.get("valid_from") or not (s.get("rules") or s.get("tables")):
        raise ana.Error("LEGISLATION_STATE", "a leitura não achou a vigência ou o que muda: preencha à mão")
    return fill(p["id"], s["valid_from"], s.get("rules") or [], s.get("tables") or [], title,
                confidence=s["confidence"], extracted_by=s.get("model") or "modelo")


# ---------------------------------------------------------------- review task (D7, T-070-09)
def deadline(valid_from, created=None, today=None):
    """(due, warn): escalated N days before the date of the norm (fiscal.legislacao_escalar_dias), warned five days
    before that; without a date yet, due in fiscal.legislacao_prazo_dias from the creation."""
    now = datetime.datetime.now(datetime.timezone.utc)
    if valid_from:
        days = int(_value("fiscal.legislacao_escalar_dias", 5))
        due = datetime.datetime.combine(engine.as_date(valid_from) - datetime.timedelta(days=days), datetime.time(9),
                                        tzinfo=now.tzinfo)
    else:
        due = (created or now) + datetime.timedelta(days=int(_value("fiscal.legislacao_prazo_dias", 15)))
    warn = due - datetime.timedelta(days=5)
    return due, (warn if warn > now else None)


def _task_text(p):
    if p["status"] == "submitted":
        return (f"Decidir a proposta de legislação {p['id']}: {p['title'][:120]}",
                f"Enviada por {p['submitted_by']}. Outra pessoa do fiscal confere o trecho, os casos e o impacto e aprova "
                "ou recusa (quatro olhos).")
    return (f"Revisar a norma {p['id']}: {p['title'][:120]}",
            "Leia o trecho e a prova, confira a sugestão da leitura (se houver), preencha a vigência e o que muda e envie "
            "para outra pessoa aprovar.")


def open_task(proposal_id):
    p = get(proposal_id)
    name, instructions = _task_text(p)
    task = ana.sql_value(
        "SELECT automation.create_task($1, 'human', 'legislation_proposal', $2, NULL, NULL, $3, $4, 'legislation.proposal', "
        "$5::jsonb, $6::jsonb, $7::jsonb, NULL, 2, $8)",
        name, str(p["id"]), TAX_GROUP, instructions, json.dumps({"proposal": p["id"]}),
        json.dumps({"title": p["title"], "link": p["link"]}),
        json.dumps([{"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": p["id"]}}]),
        ana.context.user)
    ana.sql_exec("UPDATE legislation.proposal SET task = $2 WHERE id = $1", p["id"], task)
    _set_deadline(task, p)
    return task


def _set_deadline(task, p):
    due, warn = deadline(p["valid_from"], p.get("created_at"))
    target = ana.sql_value("SELECT legislation.escalation_target($1)", str(_value("fiscal.responsavel", "")))
    ana.sql_exec("UPDATE bpm.task SET due_at = $2, warn_at = $3, warned = false, escalated = false, "
                 "escalate = $4::jsonb WHERE id = $1 AND status IN ('ready', 'waiting')", task, due, warn,
                 json.dumps({"mode": "notify", "to": target} if target else {"mode": "notify"}))


def sync_task(proposal_id):
    """The task follows the proposal: its name and instructions by the state, its deadline by the date of the norm."""
    p = ana.sql_one("SELECT id, title, status, valid_from, submitted_by, created_at, task FROM legislation.proposal "
                    "WHERE id = $1", int(proposal_id))
    if not p or not p["task"]:
        return
    name, instructions = _task_text(p)
    ana.sql_exec("UPDATE bpm.task SET name = $2, instructions = $3 WHERE id = $1 AND status IN ('ready', 'waiting') "
                 "AND (name <> $2 OR instructions <> $3)", p["task"], name, instructions)
    cur = ana.sql_one("SELECT due_at FROM bpm.task WHERE id = $1 AND status IN ('ready', 'waiting')", p["task"])
    if cur:
        due, _ = deadline(p["valid_from"], p["created_at"])
        if cur["due_at"] != due:
            _set_deadline(p["task"], p)


def close_task(proposal_id, outcome, comment):
    ana.sql_exec("UPDATE bpm.task t SET status = 'done', how = 'manual', done_by = $2, outcome = $3, comment = $4, "
                 "assignee = COALESCE(t.assignee, $2), finished_at = now() FROM legislation.proposal p "
                 "WHERE p.id = $1 AND t.id = p.task AND t.status IN ('ready', 'waiting')",
                 int(proposal_id), ana.context.user, outcome, (comment or "")[:1000] or None)


def mark_escalated():
    """The proposals whose task the engine escalated (it writes only when one was)."""
    return ana.sql("UPDATE legislation.proposal p SET escalated_at = now() FROM bpm.task t WHERE t.id = p.task "
                   "AND t.escalated AND p.escalated_at IS NULL AND p.status IN ('draft', 'submitted') RETURNING p.id")
