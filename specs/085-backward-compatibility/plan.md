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

### Como ficou (fase 1, 18/12/2026)
- `scripts/contract.py write` gera do código, sem pilha, quatro arquivos:
  - `routes.json`: cada rota com quem pode chamar, dos casos da spec 084;
  - `routines.json`: cada rotina com os cabeçalhos que são contrato, o `PARAMS`, os códigos de erro, o resultado e se
    grava;
  - `libraries.json`: as funções públicas de cada biblioteca, com a assinatura e os códigos de erro;
  - `programming.json`: os membros do `ana` com a assinatura, os campos de `ana.context`, os tipos de parâmetro, os
    cabeçalhos e as declarações do programa.
- Cabeçalhos: só `kind`, `exposed`, `portal`, `public`, `role`, `command` e `read_only` são contrato. Descrição,
  categoria, menu, confirmação e indicador são da tela (D1). Um cabeçalho novo que ninguém classificou reprova o
  inventário.
- Resultado: o leitor segue só o que é certo de seguir, e escreve `{"keys": […]}` para um dicionário ou `{"rows": […]}`
  para uma lista de dicionários. Segue:
  - nomes atribuídos na própria função;
  - funções do próprio programa e das bibliotecas `ana_lib`;
  - `{**x, …}` com `x` conhecido, e `if/else` com as duas formas iguais;
  - `ana.sql`/`ana.sql_one` com `SELECT` literal de colunas nomeadas.
- T-085-04: as 21 rotinas que o leitor não entende declaram `RESULT` no programa — 7 expostas e 14 internas, chamadas
  por `ana.call`. A declaração é `{"keys": […]}`, `{"rows": […]}` ou, quando a forma depende do pedido,
  `{"value": "descrição"}`. Rotina nova sem resultado inventariado reprova a suíte `static`.
- Efeito: grava ou só lê, pelo mesmo caminho do catálogo da spec 056 (`ana_system.writing_programs()`). As funções do
  banco que gravam vêm do retrato do banco, e a integração confere que o retrato e o catálogo concordam.
- Banco: `schema.json` é gerado por `scripts/check-local.sh` no banco descartável em que todas as migrações acabaram de
  ser aplicadas (`contract.py write-db`). Guarda quatro coisas:
  - as tabelas e colunas que o papel `ana_read` lê, com o tipo;
  - os valores que cada `CHECK` aceita nos esquemas de negócio — os tipos do que o usuário guarda, inclusive o gatilho
    das regras;
  - o catálogo do que uma regra pode vigiar (spec 068);
  - as funções do banco que gravam.
- O retrato do banco guarda o nome da última migração. Migração nova sem retrato refeito reprova a suíte `static`, e a
  integração confere que o banco da pilha tem tudo o que o retrato promete.
- `contract/meta.json` traz `stable: null`. Até a `1.0`, uma quebra só avisa; o retrato desatualizado reprova sempre.
- Ficam para a fase 3 (testes de contrato da versão estável):
  - a forma interna dos JSON guardados (condições, choques, filtros), conferida guardando um de cada e lendo na versão
    nova (CA-085-06);
  - os eventos e webhooks com carga;
  - as variáveis da instalação.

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
