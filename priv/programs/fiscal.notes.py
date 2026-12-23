# ana:description Notas fiscais: situação no órgão e na comunicação lado a lado, entrega ao cliente, reenvio e conferência
# ana:exposed yes
# ana:read_only yes
# ana:command notas
# ana:category Fiscal/Documentos fiscais
"""Spec 059 (D11, RF-059-11; fase 1, etapa 5b — the minimal panel). One line per note of the period: the authority's
answer (authorized, rejected…) and the communication (in the queue, sent and waiting, no answer, authority down)
side by side, and whether the customer already got the DANFSE and the XML. What needs a person comes first, with the
action on the line: a rejected note is checked and sent again; a delivery that kept failing is delivered again. Each
note opens with its timeline (docs.view). The full panel — batches, the assistant, filters by the parts of the key —
is fase 3."""

import datetime

from ana_lib.docs.common import link as doc_link
from ana_lib.fiscal import documents as fd
from ana_lib.util.format import money

PARAMS = {
    "date_from": {"type": "date", "label": "emitidas de", "order": 1},
    "date_to": {"type": "date", "label": "até", "min": {"field": "date_from"}, "order": 2},
    "show": {"type": "str", "default": "all", "label": "mostrar", "order": 3,
             "choices": [["all", "todas"], ["attention", "só as que pedem ação"], ["queued", "enviadas, sem resposta"],
                         ["authorized", "autorizadas"], ["rejected", "rejeitadas"], ["undelivered", "autorizadas não entregues"],
                         ["cancelled", "canceladas e inutilizadas"]]},
    "customer": {"type": "int", "label": "tomador (cliente)", "order": 4},
    "number": {"type": "int", "label": "número da nota", "order": 5},
}
RESULT = {"keys": ["count", "counts", "items"]}

# The communication, in business terms (spec 059 D11: never the transport's technical text).
TRANSPORT = {"queued": "na fila de envio", "signed": "assinada, indo ao órgão", "sent": "enviada, aguardando o retorno",
             "processing": "em processamento no órgão", "unknown": "sem resposta: consultando o órgão",
             "unavailable": "órgão fora do ar: aguardando para enviar", "authorized": "respondida", "rejected": "respondida",
             "failed": "não pôde ir: veja a mensagem"}


def actions(d):
    """What a person does on the line."""
    acts = []
    if d["status"] == "rejected":
        acts.append({"label": "Conferir", "program": "fiscal.dps_check",
                     "params": {"origin": d["origin_kind"], "key": d["origin_key"]}, "open": True})
        acts.append({"label": "Reenviar", "program": "fiscal.resend", "params": {"document": d["id"]},
                     "confirm": f"Reenviar a nota {d['number']} ao órgão, com o mesmo número?"})
    if d["status"] == "authorized" and not d["delivered_at"] and d["delivery_attempts"] >= 3:
        acts.append({"label": "Entregar de novo", "program": "fiscal.deliver", "params": {"document": d["id"]}})
    if d["danfse_file"]:
        acts.append({"label": "DANFSE", "program": "fiscal.note_file", "params": {"document": d["id"], "kind": "danfse"},
                     "download": True})
    return acts


def delivery(d):
    if d["status"] != "authorized":
        return "—"
    if d["delivered_at"]:
        return f"{d['delivered_at']:%d/%m %H:%M}"
    return f"falhou: {d['delivery_error']}" if d["delivery_attempts"] >= 3 else "a caminho"


def main(date_from=None, date_to=None, show="all", customer=None, number=None):
    end = date_to or ana.sql_value("SELECT current_date")
    start = date_from or (end - datetime.timedelta(days=30))
    if start > end:
        raise ana.ParamError("o fim vem antes do início")
    rows = ana.sql(
        "SELECT d.id, d.number, d.status, d.amount, d.code, d.message, d.issued_on, d.origin_kind, d.origin_key, "
        "  d.delivered_at, d.delivery_attempts, d.delivery_error, d.danfse_file, s.series, s.model, s.environment, "
        "  p.name AS party, t.status AS transport "
        "FROM fiscal.document d JOIN fiscal.series s ON s.id = d.series_id "
        "LEFT JOIN base.party p ON p.id = d.party_id LEFT JOIN gov.transmission t ON t.id = d.transmission_id "
        "WHERE d.issued_on BETWEEN $1 AND $2 AND d.status <> 'draft' "
        "  AND ($3::int IS NULL OR d.party_id = $3) AND ($4::bigint IS NULL OR d.number = $4) "
        # The filter is a parameter of one fixed query (never SQL built from text), the same conditions the metrics count.
        "  AND ($5::text = 'all' "
        "   OR ($5::text = 'queued' AND d.status = 'queued') OR ($5::text = 'authorized' AND d.status = 'authorized') "
        "   OR ($5::text = 'rejected' AND d.status IN ('rejected', 'denied')) "
        "   OR ($5::text = 'undelivered' AND d.status = 'authorized' AND d.delivered_at IS NULL) "
        "   OR ($5::text = 'cancelled' AND d.status IN ('cancelled', 'voided')) "
        "   OR ($5::text = 'attention' AND (d.status IN ('rejected', 'denied') "
        "       OR (d.status = 'authorized' AND d.delivered_at IS NULL AND d.delivery_attempts >= 3) "
        "       OR (d.status = 'queued' AND t.status IN ('unknown', 'failed'))))) "
        "ORDER BY d.issued_on DESC, d.id DESC LIMIT 500",
        start, end, customer, number, show or "all")
    counts = ana.sql_one(
        "SELECT count(*) FILTER (WHERE status = 'queued') AS queued, count(*) FILTER (WHERE status = 'authorized') AS authorized, "
        "  count(*) FILTER (WHERE status IN ('rejected', 'denied')) AS rejected, "
        "  count(*) FILTER (WHERE status = 'authorized' AND delivered_at IS NULL) AS undelivered, "
        "  count(*) FILTER (WHERE status IN ('cancelled', 'voided')) AS cancelled "
        "FROM fiscal.document WHERE issued_on BETWEEN $1 AND $2 AND status <> 'draft' "
        "  AND ($3::int IS NULL OR party_id = $3)", start, end, customer)
    ana.metrics([{"label": "Enviadas, sem resposta", "value": counts["queued"]},
                 {"label": "Autorizadas", "value": counts["authorized"], "status": "ok" if counts["authorized"] else None},
                 {"label": "Rejeitadas", "value": counts["rejected"], "status": "bad" if counts["rejected"] else None},
                 {"label": "Autorizadas não entregues", "value": counts["undelivered"],
                  "status": "warn" if counts["undelivered"] else None},
                 {"label": "Canceladas ou inutilizadas", "value": counts["cancelled"]}],
                title=f"Notas fiscais de {start:%d/%m/%Y} a {end:%d/%m/%Y}")
    order = {"rejected": 0, "denied": 0, "queued": 1, "authorized": 2, "cancelled": 3, "voided": 3}
    rows.sort(key=lambda d: (order.get(d["status"], 4), -d["issued_on"].toordinal(), -d["id"]))
    ana.table([{"nota": f"{fd.MODELS.get(d['model'], d['model'])} {d['number']}", "_open": doc_link("fiscal_document", d["id"]),
                "série": d["series"], "tomador": d["party"] or "—", "valor": money(d["amount"]), "emitida": d["issued_on"],
                "no órgão": fd.STATUS.get(d["status"], d["status"]) + (f" ({d['code']})" if d["status"] in ("rejected", "denied")
                                                                       and d["code"] else ""),
                "comunicação": TRANSPORT.get(d["transport"], "—") if d["transport"] else "—",
                "entregue ao cliente": delivery(d),
                "motivo": (d["message"] or "—") if d["status"] in ("rejected", "denied") else "—",
                "_actions": actions(d)} for d in rows],
              title="Notas", empty="Nenhuma nota no período com esse filtro", empty_good=True)
    ana.actions([{"label": "Séries e \"faturar emite\"", "program": "fiscal.series", "open": True},
                 {"label": "Guarda legal", "program": "gov.archive_search", "open": True},
                 {"label": "Painel do Governo (certificado e serviços)", "program": "gov.panel", "open": True}],
                title="Relacionados")
    return {"count": len(rows), "counts": {k: int(v) for k, v in counts.items()},
            "items": [{"id": d["id"], "number": d["number"], "status": d["status"], "transport": d["transport"],
                       "delivered": d["delivered_at"] is not None, "actions": [a["label"] for a in actions(d)]} for d in rows]}
