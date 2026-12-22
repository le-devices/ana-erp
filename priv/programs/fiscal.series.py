# ana:description Séries de documentos fiscais: emitente, modelo, ambiente, próximo número e notas por situação
# ana:command series
# ana:category Fiscal/Documentos fiscais
"""Spec 059 (T-059-01, D6). Each series with its next number — the database's — and how many documents it has in
each situation."""

from ana_lib.fiscal import documents as fd
from ana_lib.fiscal import nfse

PARAMS = {
    "model": {"type": "str", "label": "modelo",
              "choices": [["nfse", "NFS-e"], ["nfe", "NF-e"], ["nfce", "NFC-e"]]},
}
RESULT = {"value": "as séries com o próximo número e a contagem por situação"}


def main(model=None):
    rows = ana.sql("SELECT s.id, s.issuer_document, s.model, s.series, s.environment, s.municipality, s.next_number, "
                   "  s.retention_years, s.active, "
                   "  (SELECT jsonb_object_agg(status, n) FROM (SELECT status, count(*) AS n FROM fiscal.document d "
                   "     WHERE d.series_id = s.id GROUP BY status) x) AS by_status "
                   "FROM fiscal.series s WHERE ($1::text IS NULL OR s.model = $1) "
                   "ORDER BY s.model, s.environment, s.issuer_document, s.series", model)
    ana.table([{"modelo": fd.MODELS[r["model"]], "série": r["series"], "emitente": r["issuer_document"],
                "ambiente": fd.ENVIRONMENTS[r["environment"]], "município": r["municipality"] or "—",
                "próximo número": r["next_number"],
                "notas": ", ".join(f"{fd.STATUS[k]} {v}" for k, v in sorted((r["by_status"] or {}).items())) or "nenhuma",
                "guarda": f"{r['retention_years']} anos", "situação": "ativa" if r["active"] else "desativada",
                "_actions": [{"label": "Editar", "program": "fiscal.save_series", "open": True,
                              "params": {"_form": "1", "model": r["model"], "series": r["series"], "environment": r["environment"],
                                         "municipality": r["municipality"], "issuer_document": r["issuer_document"],
                                         "retention_years": r["retention_years"], "active": r["active"]}}]}
               for r in rows], title="Séries de documentos fiscais",
              empty="Nenhuma série ainda: cadastre a da NFS-e para emitir pelo ANA.",
              empty_action={"label": "Nova série", "program": "fiscal.save_series"})
    # Spec 059 (D3): which invoices issue the note in the same step, and by which series.
    policies = ana.sql("SELECT p.origin_kind, p.obligation, p.service, p.active, s.id AS series_id, s.series, s.environment "
                       "FROM fiscal.policy p JOIN fiscal.series s ON s.id = p.series_id ORDER BY p.origin_kind")
    ana.table([{"fatura": nfse.ORIGINS.get(p["origin_kind"], p["origin_kind"]), "faturar emite": "sim" if p["active"] else "não",
                "série": f"{p['series']} (id {p['series_id']}, {fd.ENVIRONMENTS[p['environment']]})",
                "canal": p["service"] or f"o serviço ativo de {p['obligation']}",
                "_actions": [{"label": "Alterar", "program": "fiscal.save_policy", "open": True,
                              "params": {"_form": "1", "origin": p["origin_kind"], "series": p["series_id"],
                                         "obligation": p["obligation"], "service": p["service"], "active": p["active"]}}]}
               for p in policies], title="Faturar emite",
              empty="Nenhuma fatura emite nota ainda: faturar continua como antes.",
              empty_action={"label": "Ligar a emissão", "program": "fiscal.save_policy"})
    ana.actions([{"label": "Nova série", "program": "fiscal.save_series", "style": "primary"},
                 {"label": "Faturar emite", "program": "fiscal.save_policy"}], title="Séries")
    return {"series": len(rows), "policies": len(policies)}
