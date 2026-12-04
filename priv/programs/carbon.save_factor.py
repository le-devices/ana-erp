# ana:description Emissões: registra ou ajusta um fator de emissão, com fonte, vigência e motivo
# ana:exposed yes
# ana:menu no
# ana:category Produção/Emissões
"""Spec 071 (T-071-05, RF-071-01, D1, CA-071-07). A factor in force is never edited: a new one closes the validity of the
one before it (the day before) and starts with its own source and reason. The facts already written keep the factor
they used; recalculating the past is a separate, explicit routine (carbon.recalculate)."""

from ana_lib.carbon import common

PARAMS = {
    "basis": {"type": "str", "required": True, "label": "fator de", "order": 1,
              "choices": [["product", "Item"], ["ncm", "NCM"], ["item_group", "Grupo de itens"],
                          ["transport_mode", "Modal de transporte"], ["energy", "Energia"], ["fuel", "Combustível"]]},
    "key": {"type": "str", "required": True, "label": "código (item, NCM, grupo, modal, grid ou combustível)", "order": 2,
            "lookup": {"program": "carbon.lookup", "params": {"kind": "keys"}}},
    "kg_co2e": {"type": "decimal", "required": True, "label": "kg CO₂e", "order": 3},
    "per": {"type": "str", "required": True, "label": "por", "order": 4,
            "choices": [["kg", "kg do item"], ["unit", "unidade"], ["brl", "real (R$)"], ["t_km", "t·km"],
                        ["kwh", "kWh"], ["l", "litro"]]},
    "valid_from": {"type": "date", "required": True, "label": "vale a partir de", "order": 5},
    "source": {"type": "str", "required": True, "label": "fonte (publicação, ano, tabela)", "order": 6},
    "reason": {"type": "str", "required": True, "label": "motivo", "order": 7},
    "source_url": {"type": "str", "label": "endereço da fonte", "order": 8},
    "region": {"type": "str", "label": "UF (vazio = nacional)", "order": 9},
}


def main(basis, key, kg_co2e, per, valid_from, source, reason, source_url=None, region=None):
    common.require_manage()
    fid, closed, key, start = common.create_factor(basis, key, kg_co2e, per, valid_from, source, reason,
                                                   source_url=source_url, region=region)
    ana.log(f"fator de {common.BASIS[basis]} {key}: {kg_co2e} kg CO₂e {common.PER[per]} a partir de {start:%d/%m/%Y}"
            + (f" (encerra o fator {closed})" if closed else ""))
    ana.actions([{"label": "Ver os fatores", "program": "carbon.factors", "open": True},
                 {"label": "Recalcular o passado com este fator", "program": "carbon.recalculate",
                  "params": {"date_from": str(start)}}], title="Próximos passos")
    return {"factor": fid, "closed": closed}
