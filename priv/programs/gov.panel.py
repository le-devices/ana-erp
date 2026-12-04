# ana:description Governo: certificado digital, estado dos serviços, fila de transmissões e os últimos resultados
# ana:exposed yes
# ana:read_only yes
# ana:command governo
# ana:category Fiscal/Governo
"""Spec 072 (T-072-01, T-072-06, T-072-07; phase 1). What is on the way to the government and what came back: the
certificate (validity and situation — never the file), the state of each service as the core sees it, what waits in
the queue and why, and the latest results. Loading a certificate is done in Administração → Governo (the file goes to
the core, never to a program)."""

PARAMS = {}

STATUS = {"queued": "na fila", "signed": "assinado", "sent": "enviando", "unknown": "enviado sem resposta (consultando)",
          "processing": "em processamento no órgão", "unavailable": "serviço fora do ar (aguardando)",
          "authorized": "autorizado", "rejected": "rejeitado", "failed": "não pôde ir"}
CERT = {"testing": "em teste", "active": "ativo", "replaced": "substituído", "revoked": "revogado"}
HEALTH = {"up": "no ar", "slow": "lento", "down": "fora do ar"}


def main():
    certs = ana.sql("SELECT holder, document, document_kind, issuer, not_after, status, status_reason, "
                    "  (not_after::date - current_date) AS days FROM gov.certificate "
                    "WHERE status IN ('active', 'testing') ORDER BY status, not_after DESC")
    active = [c for c in certs if c["status"] == "active"]
    queue = ana.sql("SELECT status, count(*) AS n FROM gov.transmission WHERE status IN "
                    "('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable', 'failed') "
                    "AND (status <> 'failed' OR created_at > now() - interval '30 days') GROUP BY status")
    waiting = sum(q["n"] for q in queue if q["status"] != "failed")
    failed = sum(q["n"] for q in queue if q["status"] == "failed")
    today = ana.sql_one("SELECT count(*) FILTER (WHERE status = 'authorized') AS ok, "
                        "  count(*) FILTER (WHERE status = 'rejected') AS bad FROM gov.transmission "
                        "WHERE done_at >= current_date")
    ana.metrics([
        {"label": "Certificado", "value": f"vence em {active[0]['days']} dia(s)" if active else "nenhum ativo",
         "status": "bad" if not active or active[0]["days"] <= 7 else ("warn" if active[0]["days"] <= 30 else "ok")},
        {"label": "Na fila", "value": waiting},
        {"label": "Autorizados hoje", "value": today["ok"]},
        {"label": "Rejeitados hoje", "value": today["bad"], "status": "bad" if today["bad"] else "ok"},
        {"label": "Não puderam ir (30 dias)", "value": failed, "status": "bad" if failed else "ok"},
    ], title="Canal com o governo")
    ana.table([{"titular": c["holder"], "documento": c["document"], "emissor": c["issuer"],
                "vence em": c["not_after"], "situação": CERT[c["status"]], "observação": c["status_reason"] or "—"}
               for c in certs],
              title="Certificado digital", empty="Nenhum certificado carregado: o administrador carrega o A1 em Administração → Governo",
              empty_good=True)
    services = ana.sql("SELECT s.code, s.description, s.obligation, s.environment, st.state, st.since, st.detail "
                       "FROM gov.service s LEFT JOIN gov.service_state st ON st.service = s.code WHERE s.active "
                       "ORDER BY s.obligation, s.code")
    ana.table([{"serviço": s["description"] or s["code"], "obrigação": s["obligation"],
                "ambiente": "produção" if s["environment"] == "production" else "homologação",
                "estado": HEALTH.get(s["state"], "sem uso recente"), "desde": s["since"] or "—", "detalhe": s["detail"] or "—"}
               for s in services],
              title="Serviços", empty="Nenhum serviço cadastrado: o administrador cadastra em Administração → Governo",
              empty_good=True)
    pending = ana.sql("SELECT id, obligation, doc_key, status, attempts, next_at, message, created_at FROM gov.transmission "
                      "WHERE status IN ('queued', 'signed', 'sent', 'unknown', 'processing', 'unavailable', 'failed') "
                      "AND (status <> 'failed' OR created_at > now() - interval '30 days') ORDER BY created_at LIMIT 100")
    ana.table([{"documento": p["doc_key"], "obrigação": p["obligation"], "situação": STATUS[p["status"]],
                "tentativas": p["attempts"], "próxima tentativa": p["next_at"] if p["status"] != "failed" else "—",
                "motivo": p["message"] or "—"} for p in pending],
              title="A caminho", empty="Nada esperando", empty_good=True)
    done = ana.sql("SELECT doc_key, obligation, status, code, message, protocol, done_at FROM gov.transmission "
                   "WHERE status IN ('authorized', 'rejected') ORDER BY done_at DESC LIMIT 30")
    ana.table([{"documento": d["doc_key"], "obrigação": d["obligation"], "resultado": STATUS[d["status"]],
                "código": d["code"], "motivo": d["message"], "protocolo": d["protocol"] or "—", "quando": d["done_at"]}
               for d in done],
              title="Últimos resultados", empty="Nenhum resultado ainda", empty_good=True)
    ana.actions([{"label": "Buscar na guarda legal", "program": "gov.archive_search", "open": True}], title="Próximos passos")
    return {"active_certificate": bool(active), "waiting": waiting, "failed": failed}
