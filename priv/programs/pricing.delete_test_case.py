# ana:description Preço: apaga um caso de teste de preço
# ana:exposed yes
# ana:category Vendas/Preços
# ana:confirm O caso deixa de ser conferido antes das próximas mudanças de preço. Não há desfazer: para voltar, guarde o caso de novo.
"""Spec 078 (T-078-04). Only who keeps prices."""

PARAMS = {"id": {"type": "int", "required": True, "label": "caso de teste"}}
NEXT = [{"label": "Rodar os casos de teste", "program": "pricing.run_tests", "params": {}, "open": True}]


def main(id):
    if not ana.sql_value("SELECT pricing.can_change($1)", ana.context.user):
        raise ana.Error("FORBIDDEN", "só quem cuida dos preços (grupo pricing) ou um administrador")
    name = ana.sql_value("DELETE FROM pricing.test_case WHERE id = $1 RETURNING name", id)
    if name is None:
        raise ana.Error("NOT_FOUND", "caso de teste não encontrado")
    return {"removed": id, "name": name}
