# 085 — Plano

## Fase 1 — inventário, retrato e guarda em modo de aviso (T-085-01..04), antes da versão estável
- `scripts/contract.py` (Python, biblioteca padrão), sem pilha, lido do código:
  - rotas: reaproveita `tests/security/surface.py` (tabela do cowboy e cláusulas `route/3,4`), com método, nível de
    acesso e, onde a rota declara, o formato do corpo;
  - rotinas: de cada `priv/programs/*.py`, os cabeçalhos `# ana:`, o `PARAMS` (pela mesma leitura da AST que o
    verificador da spec 064 usa), os códigos de `ana.Error` e as chaves dos `return {…}` literais; rotina que devolve
    algo que a leitura não entende fica marcada "resultado não inventariado" e entra numa lista de pendências;
  - API de programação: os membros do módulo `ana` criados em `make_ana_module` (`priv/python/ana_runtime.py`) com a
    assinatura; os tipos aceitos no `PARAMS`; as bibliotecas do produto importáveis;
  - eventos e webhooks: os nomes e as cargas declarados (spec 068);
  - formatos guardados: o esquema de cada formato (regras, condições, cenários, filtros, visões, favoritos,
    comandos, modelos de importação, conectores, campos da empresa), lido de onde o produto o valida;
  - colunas lidas por programas: as tabelas e colunas visíveis ao papel `ana_read`, das migrações.
- `contract/` no repositório: um JSON por superfície, ordenado, indentado, sem dados de instalação.
- `tests/runtime/test_contract.py` na suíte `static`: gera o inventário, compara com `contract/` e classifica
  (acréscimo, compatível, quebra, pela regra de D3). Antes da `1.0`, quebra só imprime aviso; acréscimo sem retrato
  atualizado reprova (o retrato tem de acompanhar o código, para a `1.0` partir de um retrato fiel).
- `breaks.md` com o modelo do registro de D4; a guarda confere os dois lados.

## Fase 2 — experimental, obsoleto e versão (T-085-05..07)
- Marca `# ana:experimental` e `# ana:deprecated <data> <substituto>` nos programas; equivalentes nas rotas (tabela de
  metadados no módulo HTTP) e no `ana` (decorador no runtime).
- Cabeçalhos `Deprecation`, `Sunset` e `Link` no núcleo HTTP e no `/rpc`; aviso no Estúdio e no verificador (spec
  064) para o programa que usa obsoleto.
- Contagem de uso de obsoletos em memória (ETS), gravada em lote (RNF-085-03); tela do administrador.
- Versão semântica única (`ana.app.src`, programas e banco), em `/health`, no Estúdio e no cabeçalho `X-Ana-Version`;
  notas de versão geradas da diferença de retratos.

## Fase 3 — testes de contrato, atualização entre versões e migração (T-085-08..10), ao declarar a `1.0`
- `tests/contract/1.0/`: chamadas da API com as três credenciais, programas de cliente de exemplo (um por função do
  `ana`), webhooks, formatos guardados, cópia de segurança da versão; rodados contra o código novo na integração.
- Suíte de atualização: sobe a imagem de cada versão estável publicada, grava dados com os testes de contrato daquela
  versão, troca pela imagem nova, confere.
- Migrações automáticas por quebra registrada, com prévia, histórico e volta (spec 028).
- Ao declarar a `1.0`: a guarda passa de aviso a reprovação; `contract/` da `1.0` fica congelado como referência.

## Lições aplicadas (P22)
- L-058, L-060: a superfície sem teste quebra em silêncio; o retrato cobre toda rotina e todo parâmetro, não só os
  que alguém lembrou de testar.
- L-045 (lista obrigatória não vazia): restringir o que era aceito também é quebra (D3); correção de validação passa
  pelo critério de integridade de D4 e fica registrada.
