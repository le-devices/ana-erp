# ana:description Emissões: atualiza os totais por mês, escopo e item com os fatos novos (nada novo, nada gravado)
# ana:exposed yes
# ana:category Produção/Emissões
"""Spec 071 (T-071-08, D5, RNF-071-02). Scheduled every 15 minutes (routine "carbono.totais"): the months of the facts
after the last mark are read again and written only when what they hold changed (P15)."""

PARAMS = {}
# Spec 085 (T-085-04): what main returns, as contract — the reader of the contract cannot tell it from the code.
RESULT = {"keys": ["status", "months"]}


def main():
    out = ana.sql_value("SELECT carbon.refresh()")
    months = (out or {}).get("months") or {}
    ana.log("totais de emissões atualizados: " + ", ".join(f"{k} ({v} mês(es))" for k, v in months.items())
            if months else "nenhum fato novo: nada gravado")
    ana.actions([{"label": "Pegada e emissões", "program": "carbon.footprint", "open": True}], title="Próximos passos")
    return out
