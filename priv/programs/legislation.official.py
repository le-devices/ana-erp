# ana:description Legislação vigiada: conciliação das mudanças aprovadas na empresa com o pacote fiscal oficial
# ana:kind library
"""Spec 070 (D4, T-070-08, RF-070-05, CA-070-06). When an official package (spec 066, D6) brings again a change the
company approved from a norm:

- the same change (same date, criteria and formulas; same value and data for a table row): the package's replaces the
  local one — no effect on the calculation, the trail stays (the local rule is retired, not deleted);
- a different one: the local one stays in force, the package's item is held, and a task gives the tax area both
  versions and the difference in the test cases. "Adopt the package's" or "keep ours" is remembered for that content of
  the package (its hash), so applying the same version again neither asks again nor changes anything.

    plan = official.plan(pname, content, add, data)    # before writing: what is held, retired and adopted
    official.record(pname, version, plan)              # in the package's transaction, after its rows were written
    official.decide(reconciliation_id, adopt)          # the tax area's answer to a "different"

A company without the package keeps its own approved proposals (nothing here runs).
"""

import datetime
import hashlib
import json
from decimal import Decimal

from ana_lib.tax import admin
from ana_lib.tax import engine

TAX_GROUP = "tax"


def _j(v):
    return json.loads(v) if isinstance(v, str) else (v if v is not None else {})


def _hash(item):
    return hashlib.sha256(engine.canonical(item).encode("utf-8")).hexdigest()


def _d(v):
    return None if v in (None, "") else engine.as_date(v)


def _rule_item(r):
    return {"key": r["key"], "tax": r["tax"], "name": r["name"], "valid_from": str(_d(r["valid_from"])),
            "valid_to": str(_d(r.get("valid_to"))) if r.get("valid_to") else None,
            "criteria": r.get("criteria") or {}, "formulas": [list(f) for f in r["formulas"]]}


def _row_item(t):
    return {"table_name": t["table_name"], "key": str(t["key"]), "valid_from": str(_d(t.get("valid_from"))),
            "valid_to": str(_d(t.get("valid_to"))) if t.get("valid_to") else None,
            "value": None if t.get("value") in (None, "") else str(t["value"]), "data": t.get("data") or {}}


def plan(pname, content, add, data):
    """What the package does to the changes approved here. `add` are the package's rules about to be written."""
    local_rules = ana.sql(
        "SELECT r.id, r.tax, r.name, r.valid_from, r.criteria, r.formulas, r.proposal, o.package_key AS origin_key, "
        "o.valid_from AS origin_from FROM tax.rule r JOIN tax.rule o ON o.id = r.copied_from "
        "WHERE r.proposal IS NOT NULL AND r.status = 'active' AND o.package = $1", pname)
    decisions = {(d["item_key"], d["item_hash"]): d for d in ana.sql(
        "SELECT id, item_key, item_hash, outcome FROM legislation.reconciliation WHERE package = $1", pname)}
    out = {"hold": set(), "retire": [], "adopt_rows": set(), "items": []}
    for loc in local_rules:
        newer = sorted((r for r in add if r["key"] == loc["origin_key"] and _d(r["valid_from"]) > _d(loc["origin_from"])),
                       key=lambda r: _d(r["valid_from"]))
        if not newer:
            continue
        pkg = newer[0]                                # the package's own version of the norm the company read
        item = _rule_item(pkg)
        h = _hash(item)
        same = (_d(pkg["valid_from"]) == _d(loc["valid_from"]) and (pkg.get("criteria") or {}) == _j(loc["criteria"])
                and [list(f) for f in pkg["formulas"]] == [list(f) for f in _j(loc["formulas"])])
        prev = decisions.get((pkg["key"], h))
        if same or (prev and prev["outcome"] == "adopted"):
            out["retire"].append(loc["id"])
            if same:
                out["items"].append({"kind": "rule", "proposal": loc["proposal"], "item_key": pkg["key"], "hash": h,
                                     "local_rule": loc["id"], "item": item, "outcome": "same", "differences": []})
            continue
        out["hold"].add(pkg["id"])                    # the local one stays in force until the tax area decides
        if prev is None:
            cand = {**pkg, "status": "active", "criteria": pkg.get("criteria") or {}}
            diffs = admin.compare(admin.run_all(data), admin.run_all(admin.with_changes(data, add_rules=[cand],
                                                                                         retire=[loc["id"]])))
            out["items"].append({"kind": "rule", "proposal": loc["proposal"], "item_key": pkg["key"], "hash": h,
                                 "local_rule": loc["id"], "item": item, "outcome": "different", "differences": diffs[:50],
                                 "title": loc["name"], "valid_from": str(_d(pkg["valid_from"]))})
    rows = {(t["table_name"], str(t["key"]), str(_d(t.get("valid_from")))): t for t in content.get("tables", [])}
    for loc in ana.sql("SELECT table_name, key, valid_from, value, data, proposal FROM tax.table_row "
                       "WHERE proposal IS NOT NULL"):
        k = (loc["table_name"], loc["key"], str(loc["valid_from"]))
        pkg = rows.get(k)
        if pkg is None:
            continue
        item = _row_item(pkg)
        h = _hash(item)
        same = (_dec(pkg.get("value")) == _dec(loc["value"])) and (pkg.get("data") or {}) == _j(loc["data"])
        prev = decisions.get((f"{k[0]}:{k[1]}", h))
        if same or (prev and prev["outcome"] == "adopted"):
            out["adopt_rows"].add(k)
            if same:
                out["items"].append({"kind": "table", "proposal": loc["proposal"], "item_key": f"{k[0]}:{k[1]}", "hash": h,
                                     "local_rule": None, "item": item, "outcome": "same", "differences": []})
        elif prev is None:
            out["items"].append({"kind": "table", "proposal": loc["proposal"], "item_key": f"{k[0]}:{k[1]}", "hash": h,
                                 "local_rule": None, "item": item, "outcome": "different",
                                 "differences": [{"table": k[0], "key": k[1], "valid_from": k[2],
                                                  "local": str(loc["value"]), "package": item["value"]}],
                                 "title": f"tabela {k[0]} / {k[1]}", "valid_from": k[2]})
    return out


def _dec(v):
    return None if v in (None, "") else Decimal(str(v))


def summary(p):
    return [{"item": i["item_key"], "outcome": i["outcome"], "proposal": i["proposal"], "differences": len(i["differences"])}
            for i in p["items"]]


def record(pname, version, p, reason):
    """In the package's transaction: the local rules replaced are retired, the local rows replaced are removed (the
    package wrote its own), and each new reconciliation is kept — a "different" one with a task for the tax area."""
    user = ana.context.user
    if p["retire"]:
        ana.sql_exec("UPDATE tax.rule SET status = 'retired', reason = $2 WHERE id = ANY($1) AND status = 'active'",
                     p["retire"], f"substituída pelo pacote oficial {pname} {version} (mesma mudança): {reason}"[:1000])
    for t, k, d in sorted(p["adopt_rows"]):
        # ana:lint-ok sql_in_loop — as poucas linhas que uma norma aprovada mudou (uma ou duas)
        ana.sql_exec("DELETE FROM tax.table_row WHERE table_name = $1 AND key = $2 AND valid_from = $3 AND proposal IS NOT NULL",
                     t, k, engine.as_date(d))
    for i in p["items"]:
        # ana:lint-ok sql_in_loop — um item por mudança aprovada que o pacote trouxe de novo (poucos)
        rid = ana.sql_value(
            "INSERT INTO legislation.reconciliation (proposal, kind, package, version, item_key, item_hash, local_rule, "
            "package_item, outcome, differences) VALUES ($1, $2, $3, $4, $5, $6, $7, $8::text::jsonb, $9, $10::text::jsonb) "
            "ON CONFLICT (package, item_key, item_hash) DO NOTHING RETURNING id",
            i["proposal"], i["kind"], pname, version, i["item_key"], i["hash"], i["local_rule"], engine.canonical(i["item"]),
            i["outcome"], engine.canonical(i["differences"]))
        if rid and i["outcome"] == "different":
            _task(rid, pname, version, i, user)


def _task(rid, pname, version, i, user):
    name = f"Pacote {pname} {version} difere da regra aprovada aqui: {i['title']}"[:200]
    text = (f"A proposta {i['proposal']} aprovou uma mudança que o pacote oficial trouxe diferente ({i['item_key']}, "
            f"vigência {i['valid_from']}). A nossa continua valendo até a decisão; {len(i['differences'])} caso(s) de teste "
            "mudam com a do pacote. Adote a do pacote ou mantenha a nossa.")
    task = ana.sql_value(
        "SELECT automation.create_task($1, 'human', 'legislation_reconciliation', $2, NULL, NULL, $3, $4, "
        "'legislation.reconcile', $5::jsonb, $6::jsonb, $7::jsonb, NULL, 2, $8)",
        name, str(rid), TAX_GROUP, text, json.dumps({"reconciliation": rid}),
        json.dumps({"package": pname, "version": version, "item": i["item_key"], "differences": i["differences"][:10]},
                   default=str),
        json.dumps([{"label": "Adotar a do pacote", "program": "legislation.reconcile",
                     "params": {"reconciliation": rid, "adopt": True}},
                    {"label": "Manter a nossa", "program": "legislation.reconcile",
                     "params": {"reconciliation": rid, "adopt": False}},
                    {"label": "Abrir a proposta", "program": "legislation.proposal", "params": {"proposal": i["proposal"]}}]),
        user)
    ana.sql_exec("UPDATE legislation.reconciliation SET task = $2 WHERE id = $1", rid, task)


def decide(reconciliation_id, adopt, comment=None):
    """The tax area's answer to a "different": adopt the package's item (the local one is retired or removed and the
    package's is written as the package would) or keep ours (the package's item stays held, for this content)."""
    admin.require_tax()
    r = ana.sql_one("SELECT id, proposal, kind, package, version, item_key, local_rule, package_item, outcome, task "
                    "FROM legislation.reconciliation WHERE id = $1 FOR UPDATE", int(reconciliation_id))
    if not r:
        raise ana.Error("NOT_FOUND", f"conciliação {reconciliation_id} não existe")
    if r["outcome"] != "different":
        raise ana.Error("LEGISLATION_STATE", f"a conciliação {r['id']} já foi resolvida")
    item, user = _j(r["package_item"]), ana.context.user
    why = f"conciliação {r['id']} com o pacote {r['package']} {r['version']}: " + (
        "adotada a versão do pacote" if adopt else "mantida a regra aprovada na empresa") + (f" — {comment}" if comment else "")
    if adopt and r["kind"] == "rule":
        before = admin.run_all(engine.load())
        ana.sql_exec("UPDATE tax.rule SET status = 'retired', reason = $2 WHERE id = $1 AND status = 'active'",
                     r["local_rule"], why[:1000])
        ana.sql_exec("INSERT INTO tax.rule (tax, name, valid_from, valid_to, criteria, formulas, status, package, package_key, "
                     "reason, created_by, activated_at, activated_by) VALUES ($1, $2, $3, $4, $5::text::jsonb, $6::text::jsonb, "
                     "'active', $7, $8, $9, $10, now(), $10)",
                     item["tax"], item["name"], engine.as_date(item["valid_from"]), _d(item.get("valid_to")),
                     engine.canonical(item["criteria"]), engine.canonical(item["formulas"]), r["package"], item["key"],
                     why[:1000], user)
        diffs = admin.compare(before, admin.run_all(engine.load()))
    elif adopt:
        before = admin.run_all(engine.load())
        ana.sql_exec("DELETE FROM tax.table_row WHERE table_name = $1 AND key = $2 AND valid_from = $3 AND proposal IS NOT NULL",
                     item["table_name"], item["key"], engine.as_date(item["valid_from"]))
        ana.sql_exec("INSERT INTO tax.table_row (table_name, key, valid_from, valid_to, value, data, package, updated_by) "
                     "VALUES ($1, $2, $3, $4, $5, $6::text::jsonb, $7, $8)", item["table_name"], item["key"],
                     engine.as_date(item["valid_from"]), _d(item.get("valid_to")), _dec(item.get("value")),
                     engine.canonical(item.get("data") or {}), r["package"], user)
        diffs = admin.compare(before, admin.run_all(engine.load()))
    else:
        diffs = []
    if adopt:
        ana.sql_exec("INSERT INTO tax.change (kind, target, reason, cases_run, differences, username) "
                     "VALUES ('package', $1, $2, 0, $3::text::jsonb, $4)", f"reconciliation:{r['id']}", why[:1000],
                     engine.canonical(diffs), user)
    ana.sql_exec("UPDATE legislation.reconciliation SET outcome = $2, decided_by = $3, decided_at = now() WHERE id = $1",
                 r["id"], "adopted" if adopt else "kept", user)
    ana.sql_exec("UPDATE bpm.task SET status = 'done', how = 'manual', done_by = $2, outcome = $3, comment = $4, "
                 "assignee = COALESCE(assignee, $2), finished_at = now() WHERE id = $1 AND status IN ('ready', 'waiting')",
                 r["task"], user, "adopted" if adopt else "kept", (comment or "")[:1000] or None)
    return {"reconciliation": r["id"], "outcome": "adopted" if adopt else "kept", "differences": diffs,
            "at": datetime.datetime.now().isoformat(timespec="seconds")}
