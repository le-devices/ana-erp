# ana:description Indicador: mudanças de legislação a vigorar nos próximos 90 dias e o impacto mensal somado
# ana:menu no
# ana:indicator 900
"""Spec 070 (D7, T-070-09) on the home panel (spec 048): the proposals whose norm starts in 90 days — approved or still
open — and their monthly impact. Runs as the user, read-only."""

import json
from decimal import Decimal


def main():
    rows = ana.sql("SELECT id, status, valid_from, impact, escalated_at FROM legislation.proposal "
                   "WHERE status IN ('draft', 'submitted', 'approved') AND valid_from BETWEEN current_date AND current_date + 90 "
                   "ORDER BY valid_from LIMIT 200")
    undated = ana.sql_value("SELECT count(*) FROM legislation.proposal WHERE status = 'draft' AND valid_from IS NULL")
    if not rows:
        return {"value": 0, "status": "warning" if undated else "ok",
                "text": f"{undated} norma(s) sem vigência para revisar" if undated else "Nenhuma mudança a vigorar em 90 dias"}
    total = Decimal(0)
    for r in rows:
        imp = json.loads(r["impact"]) if isinstance(r["impact"], str) else r["impact"]
        if imp:
            total += Decimal(str(imp.get("monthly_avg") or 0))
    pending = [r for r in rows if r["status"] != "approved"]
    late = [r for r in pending if r["escalated_at"]]
    first = rows[0]["valid_from"]
    money = f"{float(total):+,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    text = f"próxima em {first:%d/%m}; impacto R$ {money}/mês"
    if pending:
        text = f"{len(pending)} sem aprovação; " + text
    return {"value": len(rows), "status": "critical" if late else ("warning" if pending else "ok"), "text": text}
