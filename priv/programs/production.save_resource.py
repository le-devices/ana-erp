# ana:description Recurso de produção (máquina, bancada, linha ou pessoas) com capacidade e exceções
# ana:exposed yes
# ana:category Produção/Engenharia do produto
"""RF-014-03. Exceptions override the hours of a day (holiday, maintenance, vacation)."""

PARAMS = {
    "code": {"type": "str", "required": True, "label": "código"},
    "name": {"type": "str", "required": True, "label": "nome"},
    "kind": {"type": "str", "default": "bench", "label": "tipo",
             "choices": [["machine", "Máquina"], ["bench", "Bancada"], ["line", "Linha"], ["people", "Pessoas"]]},
    "daily_hours": {"type": "decimal", "default": 8, "label": "horas por dia"},
    "efficiency_pct": {"type": "decimal", "default": 100, "label": "eficiência %"},
    "cost_per_hour": {"type": "decimal", "default": 0, "label": "custo por hora"},
    "profile": {"type": "str", "label": "perfil (pessoas)", "lookup": {"program": "projects.lookup", "params": {"kind": "profiles"}}},
    "exceptions": {"type": "list", "label": "exceções", "help": '[{"day": "2026-12-24", "hours": 4, "reason": "véspera"}]'},
    "active": {"type": "bool", "default": True, "label": "ativo"},
    "power_kw": {"type": "decimal", "label": "potência média em uso, kW (energia da rede; ausente mantém)"},
    "fuel": {"type": "str", "label": "combustível próprio (diesel, gasoline, lpg; vazio apaga; ausente mantém)",
             "lookup": {"program": "carbon.lookup", "params": {"kind": "fuels"}}},
    "fuel_l_per_h": {"type": "decimal", "label": "consumo de combustível, litros por hora"},
}


def main(code, name, kind="bench", daily_hours=8, efficiency_pct=100, cost_per_hour=0, profile=None, exceptions=None,
         active=True, power_kw=None, fuel=None, fuel_l_per_h=None):
    code = code.strip().upper()
    if power_kw is not None and power_kw < 0:
        raise ana.ParamError("potência não pode ser negativa")
    fuel = None if fuel is None else (fuel.strip().lower() or "")
    if fuel and fuel_l_per_h is None:
        raise ana.ParamError("informe o consumo em litros por hora do combustível")
    if fuel and not ana.sql_value("SELECT EXISTS (SELECT 1 FROM carbon.factor_key WHERE basis = 'fuel' AND key = $1)", fuel):
        raise ana.ParamError(f"combustível {fuel} não está no catálogo de emissões")
    # Spec 071: kW and fuel feed the emission of each hour reported (scope 2 and 1); absent keeps what is there.
    ana.sql_exec("INSERT INTO production.resource (code, name, kind, daily_hours, efficiency_pct, cost_per_hour, profile, active, "
                 "  power_kw, fuel, fuel_l_per_h) "
                 "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, NULLIF($10, ''), CASE WHEN NULLIF($10, '') IS NOT NULL THEN $11::numeric END) "
                 "ON CONFLICT (code) DO UPDATE SET name = EXCLUDED.name, "
                 "kind = EXCLUDED.kind, daily_hours = EXCLUDED.daily_hours, efficiency_pct = EXCLUDED.efficiency_pct, "
                 "cost_per_hour = EXCLUDED.cost_per_hour, profile = EXCLUDED.profile, active = EXCLUDED.active, "
                 "power_kw = COALESCE($9::numeric, production.resource.power_kw), "
                 "fuel = CASE WHEN $10::text IS NULL THEN production.resource.fuel ELSE EXCLUDED.fuel END, "
                 "fuel_l_per_h = CASE WHEN $10::text IS NULL THEN production.resource.fuel_l_per_h ELSE EXCLUDED.fuel_l_per_h END",
                 code, name, kind, daily_hours, efficiency_pct, cost_per_hour, profile.upper() if profile else None, active,
                 power_kw, fuel, fuel_l_per_h)
    if exceptions:
        ana.sql_batch("INSERT INTO production.resource_calendar (resource_code, day, hours, reason) VALUES ($1, $2::text::date, $3, $4) "
                      "ON CONFLICT (resource_code, day) DO UPDATE SET hours = EXCLUDED.hours, reason = EXCLUDED.reason",
                      [[code, str(e["day"]), e.get("hours", 0), e.get("reason") or ""] for e in exceptions])
    return {"code": code}
