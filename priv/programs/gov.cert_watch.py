# ana:description Governo: avisa o vencimento do certificado digital A1 aos 60, 30, 15 e 7 dias, cada degrau uma vez
# ana:exposed yes
# ana:category Fiscal/Governo
"""Spec 072 (T-072-02). Scheduled every day (routine "governo.certificado"): an active A1 certificate that crossed a step
of 60, 30, 15 or 7 days before it expires becomes a task for the group gov (and the administrators), each step once —
the larger steps are folded into the one crossed, so a routine that was off never warns a step already passed. The
task closes by itself when a new certificate becomes active. Nothing to do, nothing written."""

import json

PARAMS = {}

STEPS = (60, 30, 15, 7)


def main():
    rows = ana.sql("SELECT id, holder, document, not_after, warned_days, (not_after::date - current_date) AS days "
                   "FROM gov.certificate WHERE status = 'active' AND not_after::date - current_date <= 60 "
                   "ORDER BY not_after")
    warned = []
    for c in rows:
        crossed = [s for s in STEPS if c["days"] <= s and s not in (c["warned_days"] or [])]
        if not crossed:
            continue
        step = min(crossed)
        days = max(c["days"], 0)
        # ana:lint-ok sql_in_loop — one task per certificate that crossed a step (at most four a year)
        task = ana.sql_value(
            "SELECT automation.create_task($1, 'human', 'gov_certificate', $2, NULL, NULL, 'gov', $3, 'gov.panel', "
            "'{}'::jsonb, $4::jsonb, $5::jsonb, NULL, $6, $7)",
            f"Certificado digital de {c['holder']} vence em {days} dia(s)", str(c["id"]),
            "Emita o novo certificado A1 e carregue-o em Administração → Governo. Ele entra em teste, consulta os "
            "serviços e, se passar, substitui o atual sozinho. Sem certificado válido nada vai ao governo.",
            json.dumps({"certificate": c["id"], "not_after": c["not_after"], "step": step}, default=str),
            json.dumps([{"label": "Abrir o painel do Governo", "program": "gov.panel"}]),
            1 if step <= 7 else 2, ana.context.user)
        # ana:lint-ok sql_in_loop — the steps crossed are recorded once per certificate
        ana.sql_exec("UPDATE gov.certificate SET warned_days = warned_days || $2::int[] WHERE id = $1", c["id"], crossed)
        # ana:lint-ok sql_in_loop — the audit of the certificate keeps the warning
        ana.sql_exec("INSERT INTO gov.certificate_use (certificate_id, kind, username, detail) VALUES ($1, 'warn', $2, $3::jsonb)",
                     c["id"], ana.context.user, json.dumps({"step": step, "task": task}))
        warned.append({"certificado": c["holder"], "vence em (dias)": days, "aviso": f"{step} dias", "tarefa": task})
    ana.table(warned, title="Avisos de vencimento do certificado", empty="Nenhum certificado cruzou um aviso hoje",
              empty_good=True)
    ana.actions([{"label": "Abrir o painel do Governo", "program": "gov.panel", "open": True}], title="Próximos passos")
    return {"warned": [w["tarefa"] for w in warned]}
