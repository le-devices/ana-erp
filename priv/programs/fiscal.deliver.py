# ana:description Entrega as NFS-e autorizadas: DANFSE e XML na pasta do cliente (portal) e por e-mail ao tomador
# ana:menu no
# ana:category Fiscal/Documentos fiscais
"""Spec 059 (D7, RF-059-07; etapa 5). Run by the core (ana_fiscal_delivery, as the robot "system") when a note is
authorized — never by a click on each note. For each authorized note not yet delivered:

  * the authorized XML is read from the legal archive (spec 072: what the government returned, compressed);
  * the DANFSE is drawn from that XML (fiscal.danfse) — never from today's registry;
  * both go to the customer's folder "Notas fiscais" (spec 037: only that customer's portal accounts reach it);
  * the taker gets them by e-mail (spec 044, in this transaction: sent only if the delivery commits), at the e-mail the
    note carries or, without one, the e-mail of the registry; without any, the note says so in its timeline.

A failure is recorded on the note and tried again by the safety timer of the follow-up (about every 5 minutes), up to
ATTEMPTS; the last one becomes a task for group fiscal whose action calls this program with the note, which tries
again at once. `document` given (that action, or a person): only that note, whatever its attempts."""

import json
import zlib

from ana_lib.fiscal import danfse
from ana_lib.fiscal import documents as fd
from ana_lib.util.pdf import company as letterhead_company

PARAMS = {
    "document": {"type": "int", "label": "nota fiscal (vazio = as autorizadas ainda não entregues)"},
    "limit": {"type": "int", "default": 20, "label": "no máximo"},
}
RESULT = {"keys": ["delivered", "failed", "more"]}
ATTEMPTS = 3

EMAIL_HTML = ("<p>Olá, $name.</p><p>$company emitiu a NFS-e número $number, no valor de $amount.</p>"
              "<p>O DANFSE (PDF) e o XML seguem anexos. A autenticidade pode ser conferida pela chave de acesso "
              "<b>$key</b> no QR Code do DANFSE.</p>")


def pending(document, limit):
    """The notes to deliver now, locked for this run (SKIP LOCKED: a second runner never takes the same one)."""
    if document:
        ana.sql_exec("UPDATE fiscal.document SET delivery_attempts = 0, delivery_error = NULL "
                     "WHERE id = $1 AND status = 'authorized' AND delivered_at IS NULL", int(document))
    return ana.sql(
        "SELECT d.id, d.number, d.party_id, d.amount, d.access_key, d.transmission_id, d.delivery_attempts, d.created_by, "
        "  s.series, p.name AS party, p.email AS party_email, a.file_id AS response_file "
        "FROM fiscal.document d JOIN fiscal.series s ON s.id = d.series_id "
        "LEFT JOIN base.party p ON p.id = d.party_id "
        "LEFT JOIN gov.archive a ON a.transmission_id = d.transmission_id AND a.kind = 'response' "
        "WHERE d.status = 'authorized' AND d.delivered_at IS NULL AND d.delivery_attempts < $3 "
        "  AND ($1::bigint IS NULL OR d.id = $1) "
        "ORDER BY d.id LIMIT $2 FOR UPDATE OF d SKIP LOCKED",
        int(document) if document else None, max(1, min(int(limit), 200)), ATTEMPTS)


def deliver(d, company, mailer):
    """Delivers one note: {"danfse", "xml", "email"}. Raises ana.Error when it cannot."""
    if not d["response_file"]:
        raise ana.Error("FISCAL_XML", "o XML autorizado não está na guarda legal")
    if not d["party_id"]:
        raise ana.Error("FISCAL_PARTY", "a nota não tem tomador cadastrado")
    raw = ana.files.get(d["response_file"])["data"]
    xml = zlib.decompress(raw, 16 + zlib.MAX_WBITS)          # the archive keeps it gzip-compressed (spec 072)
    nfse = danfse.parse(xml)
    nfse["key"] = d["access_key"] or nfse["key"]
    pdf = danfse.render(nfse, company)
    pdf_name, xml_name = danfse.file_names(d)
    comment = f"NFS-e {d['number']} série {d['series']}"
    danfse_file = ana.files.publish("fiscal", d["party_id"], pdf_name, pdf, comment=comment)["file"]
    xml_file = ana.files.publish("fiscal", d["party_id"], xml_name, xml, comment=comment)["file"]
    to = nfse["fields"].get("DPS/infDPS/toma/email") or d["party_email"]
    email = None
    if to and not mailer:
        why = "não há conector de e-mail padrão (Integrações): nada foi enviado"
    elif not to:
        why = "o tomador não tem e-mail: nada foi enviado"
    else:
        why = f"enviados por e-mail a {to}"
        name = company.get("display_name") or company.get("legal_name") or "A empresa"
        amount = danfse.value(nfse["fields"], ["DPS/infDPS/valores/vServPrest/vServ"], "money") or ""
        try:
            email = ana.send_email(
                to, f"{name}: NFS-e {d['number']}", attachments=[danfse_file, xml_file],
                text=(f"Olá, {d['party']}.\n\n{name} emitiu a NFS-e número {d['number']}, no valor de {amount}.\n\n"
                      f"O DANFSE (PDF) e o XML seguem anexos. Chave de acesso: {nfse['key']}.\n"),
                html_template=EMAIL_HTML,
                data={"name": d["party"], "company": name, "number": d["number"], "amount": amount, "key": nfse["key"]})
        except ana.Error as e:
            if e.code != "INVALID_EMAIL":                     # checked before anything is written: the folder stays
                raise
            why = f"e-mail do tomador inválido ({to}): nada foi enviado; corrija o cadastro"
    ana.sql_exec("UPDATE fiscal.document SET danfse_file = $2, xml_file = $3, delivered_at = now(), delivery_error = NULL "
                 "WHERE id = $1", d["id"], danfse_file, xml_file)
    fd.note(d["id"], f"DANFSE e XML na pasta do cliente; {why}", code="delivered")
    return {"danfse": danfse_file, "xml": xml_file, "email": email}


def failed(d, message):
    """Records the failure; the last attempt becomes a task for group fiscal."""
    attempts = d["delivery_attempts"] + 1
    ana.sql_exec("UPDATE fiscal.document SET delivery_attempts = $2, delivery_error = $3 WHERE id = $1",
                 d["id"], attempts, message[:500])
    fd.note(d["id"], f"entrega não feita (tentativa {attempts} de {ATTEMPTS}): {message}", code="delivery_failed")
    if attempts < ATTEMPTS:
        return None
    task = ana.sql_value(
        "SELECT automation.create_task($1, 'human', 'fiscal_delivery', $2, $3, NULL, 'fiscal', $4, 'fiscal.deliver', "
        "$5::jsonb, $5::jsonb, $6::jsonb, NULL, 2, $7)",
        f"NFS-e {d['number']} autorizada e não entregue ao cliente", str(d["id"]), d["created_by"],
        f"A nota está autorizada, mas o DANFSE e o XML não chegaram ao cliente depois de {ATTEMPTS} tentativas: "
        f"{message}. Corrija a causa e entregue de novo.",
        json.dumps({"document": d["id"]}),
        json.dumps([{"label": "Entregar de novo", "program": "fiscal.deliver", "params": {"document": d["id"]}}]),
        ana.context.user)
    # The task closes by itself when the note is delivered (trigger fiscal.close_delivery_task).
    ana.sql_exec("UPDATE fiscal.document SET task_id = $2 WHERE id = $1", d["id"], task)
    return task


def main(document=None, limit=20):
    rows = pending(document, limit)
    company = letterhead_company() if rows else {}
    # Spec 044: the e-mail goes through the default SMTP connector; without one the note is delivered to the folder only.
    mailer = bool(rows) and ana.sql_value("SELECT EXISTS (SELECT 1 FROM integration.connector "
                                          "WHERE active AND kind = 'smtp' AND default_email)")
    delivered, failures = [], []
    for d in rows:
        try:
            with ana.savepoint():
                r = deliver(d, company, mailer)
            delivered.append({"nota": d["number"], "cliente": d["party"], "e-mail": "enviado" if r["email"] else "sem e-mail"})
        except Exception as e:      # noqa: BLE001 — any failure is recorded and counted, never retried forever unseen
            message = e.message if isinstance(e, ana.Error) else f"erro interno ({type(e).__name__}: {e})"
            task = failed(d, message)
            failures.append({"nota": d["number"], "cliente": d["party"], "motivo": message, "tarefa": task or "—"})
    if delivered:
        ana.table(delivered, title="Notas entregues")
    if failures:
        ana.table(failures, title="Notas não entregues")
    more = not document and len(rows) >= max(1, min(int(limit), 200))
    return {"delivered": len(delivered), "failed": len(failures), "more": bool(more)}
