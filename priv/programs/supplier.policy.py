# ana:description Fornecedores certificados: bloqueio pela política, tarefas das ordens abertas, avisos de vencimento e listas públicas
# ana:kind library
"""Spec 071, phase 1 (T-071-01..04). What the programs of the area share:

- block_reason(party, product, stage): the same answer the database gives in its triggers (RNF-071-03) — the programs
  ask before writing only to show the reason and the way out; the trigger is the guarantee;
- order_tasks(): an open purchase order of a supplier that became blocked turns into a task for Purchasing (D7), and
  the task closes itself when the block ends or the order closes;
- warn_expiring(): the steps of 60, 30 and 7 days before a certification expires become a task and a renewal request
  to the supplier (D8), each step once;
- check_lists(): public restrictive lists by connector (D9) — a whole list compared here sends nothing; a query per
  supplier sends only the CNPJ. A finding blocks until a person reviews it (CA-071-06).

A run with nothing new writes nothing (P15).
"""

import base64
import binascii
import datetime
import hashlib
import json
import re

GROUP = "supply"
OPEN_ORDER = ("draft", "sent", "partially_received")
CERT_STATUS = {"pending_review": "aguarda conferência", "valid": "válida", "rejected": "recusada", "revoked": "cassada",
               "replaced": "substituída"}
PORTAL_KIND = "certification"


def today():
    """The business date — the database's, as in the block (supplier.block_reason uses current_date)."""
    return ana.sql_value("SELECT current_date")


def can_manage():
    return ana.context.role == "admin" or bool(ana.sql_value("SELECT supplier.can_manage($1)", ana.context.user))


def require_manage():
    if not can_manage():
        raise ana.Error("FORBIDDEN", "só Compras (grupo supply) ou administradores mantêm certificações e exceções")


def party(party_id, kind_check=True):
    p = ana.sql_one("SELECT id, name, kind, tax_id, email, supplier_group, active FROM base.party WHERE id = $1", int(party_id))
    if not p:
        raise ana.Error("PARTY_NOT_FOUND", f"fornecedor {party_id} não existe")
    if kind_check and p["kind"] not in ("supplier", "both"):
        raise ana.Error("INVALID_PARAMETER", f"{p['name']} não é fornecedor")
    return p


def block_reason(party_id, product_id, stage):
    return ana.sql_value("SELECT supplier.block_reason($1, $2, $3)", int(party_id), int(product_id), stage)


def blocked_lines(order_id, stage=None):
    """[{line, code, reason}] of an order: the stage by the order's state (draft → purchase, else receipt)."""
    return ana.sql(
        "SELECT l.line, pr.code, supplier.block_reason(o.supplier_id, l.product_id, "
        "  COALESCE($2, CASE WHEN o.status = 'draft' THEN 'purchase' ELSE 'receipt' END)) AS reason "
        "FROM supply.purchase_order o JOIN supply.purchase_order_line l ON l.order_id = o.id "
        "JOIN base.product pr ON pr.id = l.product_id WHERE o.id = $1 "
        "AND supplier.block_reason(o.supplier_id, l.product_id, "
        "  COALESCE($2, CASE WHEN o.status = 'draft' THEN 'purchase' ELSE 'receipt' END)) IS NOT NULL ORDER BY l.line",
        int(order_id), stage)


def requirements_of(party_id):
    """What the policy asks of this supplier (by its group and the items it sells or was ordered), with the situation."""
    return ana.sql(
        "WITH items AS (SELECT DISTINCT pr.code, pr.item_group FROM base.product pr WHERE pr.id IN ("
        "    SELECT product_id FROM supply.supplier_item WHERE supplier_id = $1 UNION "
        "    SELECT l.product_id FROM supply.purchase_order_line l JOIN supply.purchase_order o ON o.id = l.order_id "
        "     WHERE o.supplier_id = $1 AND o.status IN ('draft', 'sent', 'partially_received'))) "
        "SELECT DISTINCT ON (q.cert_type) q.cert_type, t.name, q.scope, q.scope_value, q.reason, "
        "  (SELECT max(c.valid_until) FROM supplier.certification c WHERE c.party_id = $1 AND c.cert_type = q.cert_type "
        "    AND c.status = 'valid') AS valid_until "
        "FROM supplier.requirement q JOIN supplier.cert_type t ON t.code = q.cert_type "
        "WHERE q.active AND (q.scope = 'all' "
        "  OR (q.scope = 'supplier_group' AND q.scope_value = (SELECT supplier_group FROM base.party WHERE id = $1)) "
        "  OR (q.scope = 'item_group' AND q.scope_value IN (SELECT item_group FROM items)) "
        "  OR (q.scope = 'product' AND q.scope_value IN (SELECT code FROM items))) "
        "ORDER BY q.cert_type, q.id", int(party_id))


# ---------------------------------------------------------------- tasks for open orders (D7, CA-071-03)

def _create_task(name, entity, key, instructions, program, params, context, actions, priority=2):
    return ana.sql_value(
        "SELECT automation.create_task($1, 'human', $2, $3, NULL, NULL, $4, $5, $6, $7::jsonb, $8::jsonb, $9::jsonb, NULL, "
        "$10, $11)", name, entity, str(key), GROUP, instructions, program, json.dumps(params), json.dumps(context, default=str),
        json.dumps(actions), priority, ana.context.user)


def _close_task(task, outcome, comment):
    ana.sql_exec("UPDATE bpm.task SET status = 'done', how = 'auto', done_by = $2, outcome = $3, comment = $4, "
                 "finished_at = now() WHERE id = $1 AND status IN ('ready', 'waiting')",
                 int(task), ana.context.user, outcome, comment[:1000])


def order_tasks(party_id=None):
    """Opens a task per open order with a blocked line (one open task per order) and closes the tasks whose order closed
    or whose block ended. Returns {"opened": [order numbers], "closed": [order numbers]}."""
    opened, closed = [], []
    rows = ana.sql(
        "SELECT o.id, o.number, o.status, p.id AS party_id, p.name AS supplier, "
        "  (SELECT supplier.block_reason(o.supplier_id, l.product_id, "
        "      CASE WHEN o.status = 'draft' THEN 'purchase' ELSE 'receipt' END) AS r "
        "     FROM supply.purchase_order_line l WHERE l.order_id = o.id AND l.received_qty < l.quantity "
        "      AND supplier.block_reason(o.supplier_id, l.product_id, "
        "          CASE WHEN o.status = 'draft' THEN 'purchase' ELSE 'receipt' END) IS NOT NULL "
        "     ORDER BY l.line LIMIT 1) AS reason "
        "FROM supply.purchase_order o JOIN base.party p ON p.id = o.supplier_id "
        "WHERE o.status = ANY($1) AND ($2::int IS NULL OR o.supplier_id = $2) "
        "  AND NOT EXISTS (SELECT 1 FROM supplier.order_task t WHERE t.order_id = o.id AND t.closed_at IS NULL) "
        "  AND (EXISTS (SELECT 1 FROM supplier.requirement WHERE active) "
        "       OR EXISTS (SELECT 1 FROM supplier.list_hit h WHERE h.party_id = o.supplier_id AND h.status IN ('open', 'confirmed'))) "
        "ORDER BY o.number LIMIT 500", list(OPEN_ORDER), int(party_id) if party_id else None)
    for o in rows:
        if not o["reason"]:
            continue
        task = _create_task(
            f"Ordem de compra {o['number']}: fornecedor bloqueado ({o['supplier']})", "purchase_order", o["number"],
            f"{o['reason']}. Decida: cancelar a ordem, pedir uma exceção (outra pessoa aprova) ou regularizar o fornecedor. "
            "A tarefa se conclui sozinha quando o bloqueio acabar ou a ordem fechar.",
            "supplier.certifications", {"supplier": o["party_id"]},
            {"order": o["number"], "supplier": o["supplier"], "reason": o["reason"]},
            [{"label": "Abrir o fornecedor", "program": "supplier.certifications", "params": {"supplier": o["party_id"]}},
             {"label": "Pedir exceção", "program": "supplier.request_exception", "params": {"supplier": o["party_id"]}},
             {"label": "Cancelar a ordem", "program": "supply.cancel", "params": {"kind": "order", "number": o["number"]}}])
        # ana:lint-ok sql_in_loop — one row per order that just became blocked
        ana.sql_exec("INSERT INTO supplier.order_task (order_id, task, reason) VALUES ($1, $2, $3)", o["id"], task, o["reason"])
        opened.append(o["number"])
    for t in ana.sql("SELECT t.order_id, t.task, o.number, o.status FROM supplier.order_task t "
                     "JOIN supply.purchase_order o ON o.id = t.order_id "
                     "WHERE t.closed_at IS NULL AND ($1::int IS NULL OR o.supplier_id = $1) ORDER BY t.order_id",
                     int(party_id) if party_id else None):
        done = t["status"] not in OPEN_ORDER
        if not done:
            # ana:lint-ok sql_in_loop — one check per open task (a handful)
            done = not blocked_lines(t["order_id"])
        if done:
            _close_task(t["task"], "resolved", "ordem fechada" if t["status"] not in OPEN_ORDER else "bloqueio encerrado")
            # ana:lint-ok sql_in_loop — one row per task closed
            ana.sql_exec("UPDATE supplier.order_task SET closed_at = now() WHERE order_id = $1 AND task = $2",
                         t["order_id"], t["task"])
            closed.append(t["number"])
    return {"opened": opened, "closed": closed}


# ---------------------------------------------------------------- renewal (D8, CA-071-05)

def step_due(valid_until, warn_days, warned, today):
    """The smallest step of warn_days already reached and not warned yet, or None (one warning per step; a step skipped
    while the routine was off is folded into the next one)."""
    left = (valid_until - today).days
    if left < 0:
        return None
    reached = [d for d in sorted(warn_days) if left <= d and d not in (warned or [])]
    return reached[0] if reached else None


def portal_url():
    base = (ana.context.public_url or "").rstrip("/")
    return f"{base}/portal" if base else "o portal do ANA"


def email_ready():
    return bool(ana.sql_value("SELECT EXISTS (SELECT 1 FROM integration.connector WHERE active AND kind = 'smtp' "
                              "AND default_email)"))


def warn_expiring(on=None):
    day = on or today()
    rows = ana.sql(
        "SELECT c.id, c.party_id, c.cert_type, c.number, c.valid_until, c.warned, t.name AS type_name, t.warn_days, "
        "  p.name AS supplier, p.email FROM supplier.certification c JOIN supplier.cert_type t ON t.code = c.cert_type "
        "JOIN base.party p ON p.id = c.party_id "
        "WHERE c.status = 'valid' AND c.valid_until BETWEEN $1::date AND $1::date + (SELECT max(d) FROM supplier.cert_type, "
        "  unnest(warn_days) d) "
        "  AND NOT EXISTS (SELECT 1 FROM supplier.certification n WHERE n.party_id = c.party_id "
        "                   AND n.cert_type = c.cert_type AND n.id <> c.id AND n.valid_until > c.valid_until "
        "                   AND n.status IN ('valid', 'pending_review')) "
        "ORDER BY c.valid_until, c.id LIMIT 1000", day)
    mail = email_ready()
    out = []
    for c in rows:
        step = step_due(c["valid_until"], c["warn_days"], c["warned"], day)
        if step is None:
            continue
        days = (c["valid_until"] - day).days
        asked = None
        if mail and c["email"]:
            # ana:lint-ok external_in_loop — one e-mail per certification that crossed a step
            asked = ana.send_email(
                c["email"], f"Renovação: {c['type_name']} vence em {c['valid_until']:%d/%m/%Y}",
                text=(f"Olá, {c['supplier']}.\n\nO documento {c['type_name']}"
                      + (f" nº {c['number']}" if c["number"] else "")
                      + f" que temos de vocês vence em {c['valid_until']:%d/%m/%Y} ({days} dia(s)).\n"
                      f"Envie o documento renovado pelo portal ({portal_url()}), em Certificações.\n\nObrigado."))
        # ana:lint-ok sql_in_loop — one task per certification that crossed a step
        task = _create_task(
            f"{c['type_name']} de {c['supplier']} vence em {days} dia(s)", "none", c["id"],
            "Acompanhe a renovação: o fornecedor envia o documento novo pelo portal e Compras confere e aprova. "
            + ("Pedido de renovação enviado por e-mail." if asked else
               "Sem e-mail enviado (fornecedor sem e-mail ou sem conector de e-mail): peça a renovação por outro meio."),
            "supplier.certifications", {"supplier": c["party_id"]},
            {"certification": c["id"], "valid_until": c["valid_until"], "step": step},
            [{"label": "Abrir o fornecedor", "program": "supplier.certifications", "params": {"supplier": c["party_id"]}}],
            priority=2 if step <= 7 else 3)
        # The larger steps are folded into this one: a routine that was off never warns a step already passed.
        # ana:lint-ok sql_in_loop — the step is recorded once per certification that crossed it
        ana.sql_exec("UPDATE supplier.certification SET warned = ARRAY(SELECT DISTINCT x FROM unnest(warned || $2::int[]) x "
                     "ORDER BY x), renewal_asked = CASE WHEN $3 THEN now() ELSE renewal_asked END WHERE id = $1",
                     c["id"], [d for d in c["warn_days"] if d >= step], asked is not None)
        out.append({"certification": c["id"], "supplier": c["supplier"], "type": c["type_name"], "days": days,
                    "step": step, "email": asked, "task": task})
    return out


def submission_folder(party_id):
    return int(ana.files.partner_folder(PORTAL_KIND, int(party_id))["folder"])


def replace_older(cert):
    """A certification approved now replaces the older valid ones of the same type of the same supplier — a footprint
    declaration (spec 071, D2) only the one of the same item."""
    ana.sql_exec("UPDATE supplier.certification SET status = 'replaced' WHERE party_id = $1 AND cert_type = $2 "
                 "AND status = 'valid' AND id <> $3 AND valid_until <= $4 AND product_id IS NOT DISTINCT FROM $5",
                 cert["party_id"], cert["cert_type"], cert["id"], cert["valid_until"], cert.get("product_id"))


DECLARATION = "CARBON_DECL"
DECLARED_PER = ("kg", "unit", "brl")


def declaration(cert_type, product, declared_kg_co2e, declared_per):
    """Spec 071 (D2): a footprint declaration names the item and the declared value; other documents do not."""
    if cert_type != DECLARATION:
        if product is not None or declared_kg_co2e is not None or declared_per is not None:
            raise ana.Error("INVALID_PARAMETER", "item e valor declarado só valem para a declaração de pegada (CARBON_DECL)")
        return None, None, None
    if product is None or declared_kg_co2e is None or not declared_per:
        raise ana.Error("INVALID_PARAMETER", "a declaração de pegada pede o item, o valor (kg CO₂e) e a unidade (kg, unit ou brl)")
    per = str(declared_per).strip().lower()
    if per not in DECLARED_PER:
        raise ana.Error("INVALID_PARAMETER", "unidade da declaração: kg, unit (unidade) ou brl (real)")
    if declared_kg_co2e < 0:
        raise ana.Error("INVALID_PARAMETER", "o valor declarado não pode ser negativo")
    pid = ana.sql_value("SELECT id FROM base.product WHERE code = upper(btrim($1::text)) OR id::text = btrim($1::text) "
                        "ORDER BY code = upper(btrim($1::text)) DESC LIMIT 1", str(product))
    if not pid:
        raise ana.Error("INVALID_PARAMETER", f"item {product} não existe")
    return pid, declared_kg_co2e, per


# ---------------------------------------------------------------- public lists (D9, CA-071-06)

def tax_id_digits(v):
    return re.sub(r"[^0-9A-Z]", "", str(v or "").upper())


def found_in_text(text, tax_ids, match="cnpj"):
    """The suppliers of `tax_ids` ({party_id: CNPJ}) whose CNPJ (or root, match="root") appears in the list text —
    formatted or not, alphanumeric CNPJ included. A match must stand alone (not inside a longer number)."""
    flat = re.sub(r"[.\-/]", "", str(text or "").upper())
    tokens = set(re.findall(r"(?<![0-9A-Z])[0-9A-Z]{8,14}(?![0-9A-Z])", flat))
    out = {}
    for pid, doc in tax_ids.items():
        d = tax_id_digits(doc)
        if len(d) != 14:
            continue
        if d in tokens or (match == "root" and (d[:8] in tokens or any(t.startswith(d[:8]) for t in tokens if len(t) == 14))):
            out[pid] = d
    return out


def _text(resp):
    if resp.get("text") is not None:
        t = str(resp["text"])
        compact = re.sub(r"\s+", "", t)
        if compact and len(compact) % 4 == 0 and re.fullmatch(r"[A-Za-z0-9+/]+={0,2}", compact) and not compact.isdigit():
            try:
                raw = base64.b64decode(t, validate=False)
                try:
                    return raw.decode("utf-8")
                except UnicodeDecodeError:
                    return raw.decode("latin-1")
            except (ValueError, binascii.Error):
                return t
        return t
    if resp.get("json") is not None:
        return json.dumps(resp["json"])
    return ""


def _json(resp):
    if isinstance(resp.get("json"), (dict, list)):
        return resp["json"]
    try:
        return json.loads(_text(resp))
    except ValueError:
        return None


def pick(data, path):
    cur = data
    for k in str(path).split("."):
        cur = cur.get(k) if isinstance(cur, dict) else None
    return cur


def due_sources(window_minutes, now=None, code=None, every=False):
    """The active lists due now (no state written for that, as in spec 070); `code` or `every`: without the schedule."""
    rows = ana.sql("SELECT code, name, connector, mode, path, config, domains, every_minutes, per_run, last_hash, failures "
                   "FROM supplier.list_source WHERE active AND ($1::text IS NULL OR code = $1) ORDER BY code LIMIT 200", code)
    if code or every:
        return rows
    now = now or datetime.datetime.now(datetime.timezone.utc)
    minute = int(now.timestamp() // 60)
    return [s for s in rows if minute % int(s["every_minutes"]) < int(window_minutes)]


def _base(source):
    base = ana.sql_value("SELECT supplier.connector_url($1)", source["connector"])
    if not base:
        raise ana.Error("SUPPLIER_LIST", f"o conector {source['connector']} da lista não existe ou está inativo")
    m = re.match(r"^https?://([^/:?#]+)", base, re.I)
    host = m.group(1).lower() if m else ""
    if not any(host == d or host.endswith("." + d) for d in source["domains"]):
        raise ana.Error("SUPPLIER_LIST", f"o conector aponta para {host}, fora dos domínios da lista")
    return base


def _open_hit(source, party_id, supplier, detail, raw=None):
    """A finding: kept with its proof and a review task; never twice while one is standing (unique index)."""
    if ana.sql_value("SELECT EXISTS (SELECT 1 FROM supplier.list_hit WHERE party_id = $1 AND source = $2 "
                     "AND status IN ('open', 'confirmed'))", party_id, source["code"]):
        return None
    sha = hashlib.sha256(raw).hexdigest() if raw else None
    hit = ana.sql_value("INSERT INTO supplier.list_hit (party_id, source, detail, sha256) VALUES ($1, $2, $3, $4) "
                        "RETURNING id", party_id, source["code"], detail[:500], sha)
    task = _create_task(
        f"Revisar {supplier}: encontrado na lista {source['name']}", "none", hit,
        f"{detail[:300]}. O fornecedor está bloqueado para compras e recebimentos até a revisão: confirme o achado ou "
        "libere com o motivo.", "supplier.list_hits", {"hit": hit},
        {"hit": hit, "supplier": supplier, "source": source["name"]},
        [{"label": "Revisar o achado", "program": "supplier.list_hits", "params": {"hit": hit}}], priority=1)
    ana.sql_exec("UPDATE supplier.list_hit SET task = $2 WHERE id = $1", hit, task)
    return hit


def _suppliers(party_id=None):
    return ana.sql("SELECT id, name, tax_id FROM base.party WHERE active AND kind IN ('supplier', 'both') "
                   "AND tax_id IS NOT NULL AND person_kind = 'company' AND ($1::int IS NULL OR id = $1) ORDER BY id",
                   int(party_id) if party_id else None)


def check_bulk(source, party_id=None):
    """The whole list is read and compared here: no CNPJ leaves the company. Unchanged list (same hash) → nothing to do
    unless one supplier is asked for (a new supplier is compared with the list as it is)."""
    _base(source)
    resp = ana.http(source["connector"], "GET", source["path"] or "")
    if not resp.ok:
        raise ana.Error("SUPPLIER_LIST", f"a lista respondeu HTTP {resp.get('status')}")
    text = _text(resp)
    raw = text.encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    hits = []
    if digest != source["last_hash"] or party_id:
        sups = _suppliers(party_id)
        found = found_in_text(text, {s["id"]: s["tax_id"] for s in sups}, (source["config"] or {}).get("match", "cnpj"))
        names = {s["id"]: s["name"] for s in sups}
        for pid in sorted(found):
            # ana:lint-ok sql_in_loop — one finding per supplier found in the list (rare)
            h = _open_hit(source, pid, names[pid], f"CNPJ {found[pid]} consta da lista {source['name']}", raw)
            if h:
                hits.append(h)
    if digest != source["last_hash"] or source["failures"]:
        ana.sql_exec("UPDATE supplier.list_source SET last_hash = $2, last_run = now(), last_ok = now(), last_error = NULL, "
                     "failures = 0 WHERE code = $1", source["code"], digest)
    return {"hits": hits, "changed": digest != source["last_hash"]}


def check_per_tax_id(source, party_id=None, now=None):
    """One query per supplier, sending only the CNPJ in the path (RNF-071-03). config: {"field": dotted path of the
    answer, "regular": [values that mean regular], "on_404": "regular" | "hit"}. Without `field`, an answer with
    content means "found in the list"."""
    _base(source)
    cfg = source["config"] or {}
    sups = ana.sql(
        "SELECT p.id, p.name, p.tax_id, s.checked_at, s.result_hash FROM base.party p "
        "LEFT JOIN supplier.check_state s ON s.party_id = p.id AND s.source = $1 "
        "WHERE p.active AND p.kind IN ('supplier', 'both') AND p.tax_id IS NOT NULL AND p.person_kind = 'company' "
        "  AND ($2::int IS NULL OR p.id = $2) "
        "  AND ($2::int IS NOT NULL OR s.checked_at IS NULL OR s.checked_at < now() - make_interval(mins => $3)) "
        "ORDER BY s.checked_at NULLS FIRST, p.id LIMIT $4",
        source["code"], int(party_id) if party_id else None, int(source["every_minutes"]), int(source["per_run"]))
    hits = []
    regular = {str(v).strip().upper() for v in cfg.get("regular") or []}
    for s in sups:
        doc = tax_id_digits(s["tax_id"])
        # ana:lint-ok external_in_loop — one query per supplier due (per_run at most): the CNPJ is all that is sent
        r = ana.http(source["connector"], "GET", source["path"].replace("{cnpj}", doc))
        status = r.get("status")
        if status == 404:
            hit = cfg.get("on_404") == "hit"
            detail = f"CNPJ {doc} não encontrado em {source['name']}"
        elif not r.ok:
            raise ana.Error("SUPPLIER_LIST", f"a lista respondeu HTTP {status}")
        else:
            data = _json(r)
            if cfg.get("field"):
                value = pick(data, cfg["field"]) if isinstance(data, dict) else None
                value = "" if value is None else str(value).strip()
                hit = bool(value) and value.upper() not in regular
                detail = f"{cfg.get('label') or cfg['field']}: {value}"
            else:
                hit = bool(data)
                detail = f"CNPJ {doc} consta de {source['name']}"
        result = hashlib.sha256(f"{hit}|{detail}".encode()).hexdigest()
        if hit:
            # ana:lint-ok sql_in_loop — one finding per supplier found (rare)
            h = _open_hit(source, s["id"], s["name"], detail, json.dumps(r.get("json") or _text(r), default=str).encode())
            if h:
                hits.append(h)
        # ana:lint-ok sql_in_loop — the state of each supplier queried (one row, only when due)
        ana.sql_exec("INSERT INTO supplier.check_state (party_id, source, checked_at, result_hash) VALUES ($1, $2, now(), $3) "
                     "ON CONFLICT (party_id, source) DO UPDATE SET checked_at = now(), result_hash = EXCLUDED.result_hash",
                     s["id"], source["code"], result)
    if sups and source["failures"]:
        ana.sql_exec("UPDATE supplier.list_source SET last_run = now(), last_ok = now(), last_error = NULL, failures = 0 "
                     "WHERE code = $1", source["code"])
    return {"hits": hits, "checked": len(sups)}


def list_failed(source, error):
    ana.sql_exec("UPDATE supplier.list_source SET last_run = now(), last_error = $2, failures = failures + 1 WHERE code = $1",
                 source["code"], str(error)[:500])


def check_lists(party_id=None, source=None, window_minutes=15):
    """Every source due (or the one asked), each apart: a list down is recorded without stopping the others."""
    report = []
    for s in due_sources(window_minutes, code=source, every=bool(party_id)):
        try:
            with ana.savepoint():
                r = check_bulk(s, party_id) if s["mode"] == "bulk" else check_per_tax_id(s, party_id)
            report.append({"source": s["code"], "name": s["name"], "hits": r["hits"], "error": None})
        except ana.Error as e:
            list_failed(s, f"{e.code}: {e.message}")
            report.append({"source": s["code"], "name": s["name"], "hits": [], "error": f"{e.code}: {e.message}"})
    return report
