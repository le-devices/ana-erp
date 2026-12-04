# ana:description Emissões: ficha da ordem de produção — a pegada do que foi produzido, parcela a parcela, com as fontes
# ana:exposed yes
# ana:read_only yes
# ana:menu no
# ana:category Produção/Emissões
"""Spec 071 (T-071-08, T-071-10, CA-071-01, RNF-071-04). The footprint of a work order — what is produced together, the
"lot" until spec 054 brings lots and serial numbers (T-071-08b): the components issued (carried by the stock, with the
factors of the receipts behind them), the energy and the fuel of each hour reported (with their factors) and what each
good unit carries."""

from decimal import Decimal

from ana_lib.carbon import common

PARAMS = {"order": {"type": "int", "required": True, "label": "ordem de produção",
                    "lookup": {"program": "production.lookup", "params": {"kind": "orders"}}}}


def main(order):
    o = ana.sql_one("SELECT o.id, o.number, o.quantity, o.good_qty, o.scrap_qty, o.status, o.co2e_delivered_kg, "
                    "  p.code, p.description FROM production.work_order o JOIN base.product p ON p.id = o.product_id "
                    "WHERE o.number = $1", int(order))
    if not o:
        raise ana.Error("NOT_FOUND", f"ordem de produção {order} não encontrada")
    doc = f"OP-{o['number']}"
    comps = ana.sql("SELECT p.id AS product_id, p.code, p.description, -sum(m.quantity) AS qty, -sum(m.co2e_kg) AS kg "
                    "FROM inventory.stock_movement m JOIN base.product p ON p.id = m.product_id "
                    "WHERE m.document = $1 AND m.reason = 'production_issue' GROUP BY p.id, p.code, p.description "
                    "ORDER BY p.code", doc)
    # Where the footprint of each component comes from: the factors and declarations of its receipts.
    origin = {r["product_id"]: r["sources"] for r in ana.sql(
        "SELECT l.product_id, string_agg(DISTINCT COALESCE(f.source || ' (' || f.kg_co2e || ' kg CO₂e ' || f.per || ')', "
        "  'declaração do fornecedor nº ' || rl.co2e_declaration), '; ') AS sources "
        "FROM supply.receipt_line rl JOIN supply.receipt rc ON rc.id = rl.receipt_id "
        "JOIN supply.purchase_order_line l ON l.order_id = rc.order_id AND l.line = rl.order_line "
        "LEFT JOIN carbon.factor f ON f.id = rl.co2e_factor "
        "WHERE l.product_id = ANY($1) AND (rl.co2e_factor IS NOT NULL OR rl.co2e_declaration IS NOT NULL) "
        "GROUP BY l.product_id", [c["product_id"] for c in comps])} if comps else {}
    reports = ana.sql(
        "SELECT r.reported_at, r.seq, op.resource_code, r.hours, res.power_kw, res.fuel, res.fuel_l_per_h, "
        "  r.energy_kg, r.fuel_kg, fe.source AS energy_source, fe.kg_co2e AS energy_factor, "
        "  ff.source AS fuel_source, ff.kg_co2e AS fuel_factor "
        "FROM production.operation_report r "
        "JOIN production.order_operation op ON op.order_id = r.order_id AND op.seq = r.seq "
        "JOIN production.resource res ON res.code = op.resource_code "
        "LEFT JOIN carbon.factor fe ON fe.id = r.energy_factor LEFT JOIN carbon.factor ff ON ff.id = r.fuel_factor "
        "WHERE r.order_id = $1 ORDER BY r.id", o["id"])
    comp_kg = sum((Decimal(c["kg"]) for c in comps if c["kg"] is not None), Decimal(0))
    energy_kg = sum((Decimal(r["energy_kg"]) for r in reports if r["energy_kg"] is not None), Decimal(0))
    fuel_kg = sum((Decimal(r["fuel_kg"]) for r in reports if r["fuel_kg"] is not None), Decimal(0))
    total = comp_kg + energy_kg + fuel_kg
    per_unit = (total / o["good_qty"]) if o["good_qty"] else None
    ana.metrics([{"label": "Pegada da ordem", "value": common.kg(total)},
                 {"label": "Componentes", "value": common.kg(comp_kg)},
                 {"label": "Energia (escopo 2)", "value": common.kg(energy_kg)},
                 {"label": "Combustível (escopo 1)", "value": common.kg(fuel_kg)},
                 {"label": "Por unidade boa", "value": common.kg(per_unit) if per_unit is not None else "—"}],
                title=f"Ordem {o['number']} — {o['code']} {o['description']}")
    ana.table([{"componente": f"{c['code']} — {c['description']}", "quantidade": c["qty"],
                "pegada por unidade": common.kg(Decimal(c["kg"]) / Decimal(c["qty"])) if c["kg"] is not None and c["qty"] else "—",
                "pegada": common.kg(c["kg"]),
                "origem": "média do estoque do item; " + origin[c["product_id"]] if c["product_id"] in origin else
                ("média do estoque do item" if c["kg"] is not None else "sem fator para o item")} for c in comps],
              title="Componentes requisitados", empty="Nenhum componente requisitado", empty_good=True)
    ana.table([{"quando": r["reported_at"], "operação": r["seq"], "recurso": r["resource_code"], "horas": r["hours"],
                "energia": f"{r['hours'] * r['power_kw']} kWh × {r['energy_factor']} = {common.kg(r['energy_kg'])}"
                if r["energy_kg"] is not None else ("sem potência no recurso" if r["power_kw"] is None else "sem fator da rede"),
                "combustível": f"{r['hours'] * r['fuel_l_per_h']} l × {r['fuel_factor']} = {common.kg(r['fuel_kg'])}"
                if r["fuel_kg"] is not None else "—",
                "fonte": "; ".join(s for s in (r["energy_source"], r["fuel_source"]) if s) or "—"} for r in reports],
              title="Horas apontadas", empty="Nenhuma hora apontada", empty_good=True)
    ana.table([{"produzido": f"{o['good_qty']} boas, {o['scrap_qty']} refugo", "entregue ao estoque com": common.kg(o["co2e_delivered_kg"]),
                "ainda na ordem": common.kg(total - Decimal(o["co2e_delivered_kg"]))}],
              title="Produto acabado")
    ana.actions([{"label": "Pegada e emissões", "program": "carbon.footprint", "open": True}], title="Próximos passos")
    return {"order": o["number"], "total_kg": total, "components_kg": comp_kg, "energy_kg": energy_kg, "fuel_kg": fuel_kg,
            "per_unit_kg": per_unit}
