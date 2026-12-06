# ana:description Governo: busca na guarda legal — documentos assinados e retornos por chave, período, CNPJ e situação
# ana:exposed yes
# ana:read_only yes
# ana:category Fiscal/Governo
"""Spec 072 (T-072-10). The signed documents and the answers of the government are kept compressed in the file
repository ("Governo/<obrigação>/<ano>"), with the sha256 and the date until which they cannot be deleted. The search
reads only the metadata; the files open with the repository's permissions (group gov and administrators)."""

import datetime

PARAMS = {
    "key": {"type": "str", "label": "chave do documento (ou parte dela)", "order": 1},
    "cnpj": {"type": "str", "label": "CNPJ do emitente", "order": 2},
    "date_from": {"type": "date", "label": "de", "order": 3},
    "date_to": {"min": {"field": "date_from"}, "type": "date", "label": "até", "order": 4},
    "status": {"type": "str", "label": "situação", "order": 5,
               "choices": [["authorized", "autorizado"], ["rejected", "rejeitado"], ["failed", "não pôde ir"]]},
    "obligation": {"type": "str", "label": "obrigação (nfe, nfse…)", "order": 6},
}

STATUS = {"authorized": "autorizado", "rejected": "rejeitado", "failed": "não pôde ir", "processing": "em processamento",
          "unknown": "consultando", "queued": "na fila", "signed": "assinado", "sent": "enviando",
          "unavailable": "aguardando o serviço"}


def main(key=None, cnpj=None, date_from=None, date_to=None, status=None, obligation=None):
    end = date_to or ana.sql_value("SELECT current_date")
    start = date_from or (end - datetime.timedelta(days=90))
    if start > end:
        raise ana.ParamError("o fim vem antes do início")
    digits = "".join(ch for ch in (cnpj or "") if ch.isdigit())
    if cnpj and len(digits) != 14:
        raise ana.ParamError("CNPJ com 14 dígitos")
    # The CNPJ of the issuer is in the access key of the fiscal documents (positions 7 to 20). The part of a key is
    # searched inside the period only (the created_at range narrows it first).
    rows = ana.sql(
        "SELECT t.id, t.obligation, t.doc_key, t.status, t.protocol, t.code, t.message, t.created_at, t.done_at, "
        "  s.file_id AS signed_file, s.sha256 AS signed_sha256, s.retain_until, r.file_id AS response_file "
        "FROM gov.transmission t "
        "LEFT JOIN gov.archive s ON s.transmission_id = t.id AND s.kind = 'signed' "
        "LEFT JOIN gov.archive r ON r.transmission_id = t.id AND r.kind = 'response' "
        "WHERE t.created_at >= $1 AND t.created_at < $2::date + 1 "
        # ana:lint-ok leading_wildcard — a part of the key, within the period (created_at range first)
        "  AND ($3::text IS NULL OR t.doc_key ILIKE '%' || $3 || '%') "
        "  AND ($4::text IS NULL OR substr(t.doc_key, 7, 14) = $4) "
        "  AND ($5::text IS NULL OR t.status = $5) AND ($6::text IS NULL OR t.obligation = $6) "
        "ORDER BY t.created_at DESC LIMIT 500",
        start, end, key or None, digits or None, status or None, obligation or None)
    ana.table([{"documento": r["doc_key"], "obrigação": r["obligation"], "situação": STATUS.get(r["status"], r["status"]),
                "protocolo": r["protocol"] or "—", "código": r["code"] or "—", "motivo": r["message"] or "—",
                "enviado em": r["created_at"], "guardado até": r["retain_until"] or "—",
                "sha256 do assinado": r["signed_sha256"] or "—",
                "arquivos": ", ".join(f for f in (f"assinado nº {r['signed_file']}" if r["signed_file"] else "",
                                                  f"retorno nº {r['response_file']}" if r["response_file"] else "") if f)
                or "—"} for r in rows],
              title=f"Guarda legal de {start:%d/%m/%Y} a {end:%d/%m/%Y}", empty="Nenhum documento guardado no período",
              empty_good=True)
    return {"count": len(rows), "items": [{"id": r["id"], "doc_key": r["doc_key"], "status": r["status"],
                                           "signed_file": r["signed_file"], "response_file": r["response_file"],
                                           "sha256": r["signed_sha256"], "retain_until": r["retain_until"]} for r in rows]}
