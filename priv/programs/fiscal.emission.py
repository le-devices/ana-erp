# ana:description Faturar e emitir num passo: com a política ligada, a fatura numera a nota, envia ao órgão e retém os títulos
# ana:kind library
"""Spec 059 fase 1, etapa 4 (T-059-03, RF-059-03, D3, RNF-059-02).

An invoicing program calls on_invoice() after writing the invoice, its bills and its tax calculation, in the same
transaction:

    from ana_lib.fiscal import emission
    fiscal = emission.on_invoice("project_invoice", inv["number"], [bill])

Without an active policy for that kind of invoice nothing happens (None). With one (the rehearsal of the invoicing
runs the same steps and is undone: it is the preview of the note, RF-059-11):
  1. the series gives the number (fiscal.next_number: two nodes never repeat it);
  2. the DPS is assembled from the invoice (fiscal.nfse); a pendência refuses the whole invoicing, with every pendência
     and where to fix it — the number goes back with the rollback, and nothing of the invoice stays;
  3. the note goes to the channel's queue in this transaction (ana.gov.submit): nothing is sent if the invoicing fails;
  4. the invoice's bills are held: not settled, not charged, not in the portal, until the note is authorized.
The authority's answer moves the note and releases the bills in the database (fiscal.follow_transmission,
fiscal.release_bills), never here; a rejected note becomes, also in the database, a task for who invoiced with the
action to send it again (resend). What must happen after the authorization outside the database (the charges of a
payment term with a connector) is the caller's on_result program.
"""

from ana_lib.fiscal import documents as fd
from ana_lib.fiscal import nfse


def policy(origin_kind):
    """The active policy of a kind of invoice, with its series; None when invoicing does not issue."""
    return ana.sql_one(
        "SELECT p.origin_kind, p.obligation, p.service, s.id, s.series, s.issuer_document, s.municipality, s.environment, "
        "  s.next_number, s.model FROM fiscal.policy p JOIN fiscal.series s ON s.id = p.series_id "
        "WHERE p.origin_kind = $1 AND p.active AND s.active", origin_kind)


def on_invoice(origin_kind, key, bills, services=True, on_result=None):
    """Issues the note of an invoice just written (see the module). bills: the ids of the invoice's bills to receive;
    services: False when the invoice has no service (goods go in the NF-e, a later phase); on_result: a program run
    after the authority's answer, as who invoiced. Returns {document, number, dps, transmission, held} or None when
    nothing is issued."""
    if not services:
        return None
    pol = policy(origin_kind)
    if not pol:
        return None
    if pol["model"] != "nfse":
        raise ana.Error("FISCAL_MODEL", f"a política da {nfse.ORIGINS.get(origin_kind, origin_kind)} aponta uma série de "
                                        f"{fd.MODELS[pol['model']]}: nesta versão a fatura emite NFS-e")
    key = nfse.origin_key(origin_kind, key)
    h, _ = nfse._origin(origin_kind, key)
    doc = fd.reserve(pol["id"], origin_kind, key, 0, party_id=h["party_id"])
    c = nfse.check(origin_kind, key, pol, doc["number"])
    # RF-059-11: the note as it goes — in the rehearsal of the invoicing (the preview: "vai sair assim", nothing stays)
    # and in the invoicing itself; the pendências with the action that fixes each one.
    nfse.show(c, (f"Vai sair assim: NFS-e {doc['number']} da {nfse.ORIGINS[origin_kind]} {key} (ensaio — nada foi enviado)"
                  if ana.context.rehearsal else f"NFS-e {doc['number']} da {nfse.ORIGINS[origin_kind]} {key} enviada ao órgão"))
    nfse.refuse_pending(origin_kind, c)                           # a pendência refuses here; the rollback gives the number back
    dps = {"id": c["id"], "xml": c["xml"], "facts": c["facts"]}
    tid = ana.gov.submit(pol["obligation"], dps["id"], dps["xml"], ref=dps["id"], service=pol["service"],
                         on_result=on_result)
    ana.sql_exec("UPDATE fiscal.document SET amount = $2 WHERE id = $1", doc["id"], dps["facts"]["amount.services"])
    fd.set_status(doc["id"], "queued", transmission_id=tid)
    held = ana.sql_exec("UPDATE finance.bill SET fiscal_hold = true, fiscal_document_id = $2 "
                        "WHERE id = ANY($1) AND kind = 'receivable' AND status = 'open'", [int(b) for b in bills], doc["id"])
    ana.log(f"NFS-e {doc['number']} da {nfse.ORIGINS[origin_kind]} {key} enviada ao órgão; "
            f"{held} título(s) retido(s) até a autorização", "info", object="fiscal_document", key=str(doc["id"]))
    return {"document": doc["id"], "number": doc["number"], "dps": dps["id"], "transmission": tid, "held": held}


def resend(document_id):
    """A rejected note, fixed in the registry: the same DPS (same series and number) assembled again from the invoice and
    queued again. Its bills stay held. Returns {document, number, dps, transmission}."""
    d = ana.sql_one("SELECT d.id, d.number, d.status, d.origin_kind, d.origin_key, p.obligation, p.service, s.id AS series_id, "
                    "  t.on_result FROM fiscal.document d JOIN fiscal.series s ON s.id = d.series_id "
                    "LEFT JOIN fiscal.policy p ON p.series_id = s.id AND p.origin_kind = d.origin_kind "
                    "LEFT JOIN gov.transmission t ON t.id = d.transmission_id "
                    "WHERE d.id = $1 FOR UPDATE OF d", int(document_id))
    if not d:
        raise ana.Error("FISCAL_NOT_FOUND", f"documento fiscal {document_id} não encontrado")
    if d["status"] != "rejected":
        raise ana.Error("FISCAL_STATUS", f"a nota {d['number']} está {fd.STATUS[d['status']]}: só a rejeitada é reenviada")
    if not d["obligation"]:
        raise ana.Error("FISCAL_POLICY", f"a série da nota {d['number']} não tem mais a política da "
                                         f"{nfse.ORIGINS.get(d['origin_kind'], d['origin_kind'])}: reative-a para reenviar")
    series = ana.sql_one("SELECT id, series, issuer_document, municipality, environment, next_number FROM fiscal.series "
                         "WHERE id = $1", d["series_id"])
    dps = nfse.build(d["origin_kind"], d["origin_key"], series, d["number"])
    tid = ana.gov.submit(d["obligation"], dps["id"], dps["xml"], ref=dps["id"], service=d["service"],
                         on_result=d["on_result"])
    ana.sql_exec("UPDATE fiscal.document SET amount = $2 WHERE id = $1", d["id"], dps["facts"]["amount.services"])
    fd.set_status(d["id"], "queued", transmission_id=tid)
    return {"document": d["id"], "number": d["number"], "dps": dps["id"], "transmission": tid}
