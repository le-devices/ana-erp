# ana:description Legislação vigiada: decide a conciliação com o pacote oficial — adotar a versão do pacote ou manter a da empresa
# ana:exposed yes
# ana:menu no
# ana:category Fiscal/Legislação
"""Spec 070 (D4, T-070-08, CA-070-06). The official package brought a change different from the one approved here: the
local one stayed in force and the package's was held. Adopting writes the package's (the local one is retired, the
cases run before and after); keeping ours is remembered for that content of the package, so the same version applied
again does not ask again."""

from ana_lib.legislation import official

PARAMS = {"reconciliation": {"type": "int", "required": True, "label": "conciliação"},
          "adopt": {"type": "bool", "default": True, "label": "adotar a versão do pacote (desmarque para manter a nossa)"},
          "comment": {"type": "str", "label": "comentário"}}


def main(reconciliation, adopt=True, comment=None):
    r = official.decide(reconciliation, adopt, comment)
    ana.log(("adotada a versão do pacote" if adopt else "mantida a regra aprovada na empresa")
            + (f"; {len(r['differences'])} caso(s) de teste mudaram" if adopt else ""))
    return r
