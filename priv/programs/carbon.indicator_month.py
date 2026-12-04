# ana:description Indicador: emissões do mês por escopo e a variação sobre o mês anterior
# ana:menu no
# ana:indicator 900
"""Spec 071 (D10, T-071-10) on the home panel (spec 048): reads the monthly totals only (never the facts). Runs as the
user, read-only."""


def main():
    rows = ana.sql("SELECT month, sum(co2e_kg) AS kg FROM carbon.period_total "
                   "WHERE month >= date_trunc('month', current_date) - interval '1 month' GROUP BY month ORDER BY month")
    if not ana.sql_value("SELECT carbon.enabled()"):
        return {"value": 0, "status": "warning", "text": "Sem fatores de emissão: traga os fatores do ano"}
    this_month = ana.sql_value("SELECT date_trunc('month', current_date)::date")
    cur = next((r["kg"] for r in rows if r["month"] == this_month), 0)
    prev = next((r["kg"] for r in rows if r["month"] != this_month), None)
    t = cur / 1000
    text = f"{float(t):,.2f} t CO₂e no mês".replace(",", "X").replace(".", ",").replace("X", ".")
    if prev:
        delta = (cur - prev) / prev * 100
        text += f"; {float(delta):+.0f}% sobre o mês anterior inteiro"
    return {"value": round(float(t), 2), "status": "ok", "text": text}
