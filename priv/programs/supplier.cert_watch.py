# ana:description Fornecedores certificados: avisa as certificações a vencer, pede a renovação e transforma ordens de quem ficou bloqueado em tarefas
# ana:exposed yes
# ana:category Compras/Fornecedores certificados
"""Spec 071 (T-071-02, T-071-03; D7, D8, CA-071-05). Scheduled every day (routine "fornecedores.certificacoes"):
certifications at 60, 30 and 7 days (each step once) become a task for Purchasing and a renewal request to the supplier;
open orders of suppliers that became blocked become tasks, and those whose block ended close. Nothing to do, nothing
written."""

from ana_lib.supplier import policy

PARAMS = {}


def main():
    warned = policy.warn_expiring()
    tasks = policy.order_tasks()
    ana.table([{"fornecedor": w["supplier"], "certificação": w["type"], "vence em (dias)": w["days"],
                "renovação pedida": "por e-mail" if w["email"] else "sem e-mail"} for w in warned],
              title="Avisos de vencimento", empty="Nenhuma certificação cruzou um aviso hoje", empty_good=True)
    if tasks["opened"] or tasks["closed"]:
        ana.table([{"ordem": n, "tarefa": "aberta (fornecedor bloqueado)"} for n in tasks["opened"]]
                  + [{"ordem": n, "tarefa": "concluída (bloqueio encerrado ou ordem fechada)"} for n in tasks["closed"]],
                  title="Ordens de compra")
    ana.actions([{"label": "Situação dos fornecedores", "program": "supplier.overview", "open": True}],
                title="Próximos passos")
    return {"warned": warned, "order_tasks": tasks["opened"], "closed_orders": tasks["closed"]}
