# 085 — Compatibilidade para trás

Situação: especificada (14/12/2026, pedido do dono do produto); plano em plan.md e tarefas em tasks.md; especificação e princípio P23 na dev pela PR #111 (14/12/2026). Fase 1 na dev pela PR #138 (19/12/2026): inventário do contrato lido do código e do banco, retrato `contract/`, guarda na suíte `static` em modo de aviso até a `1.0` e registro de quebras. Vale por
inteiro a partir da **primeira versão estável** (D2); até lá, o contrato é inventariado e conferido em modo de aviso,
para a versão estável já nascer com a guarda funcionando.

## Problema
O ANA é um produto licenciado para muitos clientes (P13), e cada cliente constrói em cima dele:

- **sistemas externos** chamam a API pública (spec 010): loja virtual criando pedidos, portal consultando horas,
  outro ERP integrando faturas; recebem webhooks (spec 068); abrem links de documentos (spec 037);
- **usuários internos** trabalham pelas telas, mas também guardam coisas que dependem do produto: favoritos, comandos
  (`link_doc`), filtros e visões salvos, regras "quando… então…" (spec 051), condições das esteiras (spec 030),
  cenários "e se" (spec 069), modelos de importação, conectores configurados;
- **desenvolvedores do cliente** escrevem e alteram programas no Estúdio (spec 005) usando a API de programação
  (`ana.sql`, `ana.files`, `ana.table`, `ana.Error`, `PARAMS`, cabeçalhos `# ana:`…), as bibliotecas do produto
  (`ana_lib`), as rotinas do catálogo chamadas por `ana.call` e as tabelas do banco que o SQL dos programas lê;
- **operadores** instalam, atualizam, fazem cópia de segurança e restauram (specs 028, 036) com variáveis de ambiente,
  arquivos de configuração e scripts.

Uma atualização que renomeia um parâmetro, tira uma coluna do resultado, muda o formato de um webhook ou remove uma
função do `ana` quebra, em silêncio, a integração de um cliente — que só descobre em produção, depois de atualizar, e
paga para corrigir algo que funcionava. Com muitos clientes, cada quebra vira muitas quebras. E um cliente que tem
medo de atualizar fica para trás em segurança (spec 033) e em legislação (P21).

Hoje nada impede isso: a bateria confere o comportamento atual, não o que uma versão anterior prometia.

## Decisões
- **D1 — Contrato é tudo com que alguém de fora do núcleo interage.** O contrato público do ANA é:
  1. **API HTTP**: rotas, métodos, autenticação (sessão, OAuth, chave publicável, assinatura), cabeçalhos, códigos de
     estado, formato do corpo e dos erros (`/rpc`, `/rpc/functions`, `/api/…`, `/oauth/…`, `/hooks/…`, `/share/…`,
     `/files/d/…`, `/health…`, `/metrics`, eventos em `/api/events`);
  2. **rotinas do catálogo**: nome, parâmetros (`PARAMS`: nome, tipo, obrigatório, padrão, valores aceitos), chaves
     do resultado e seus tipos, **códigos** de erro (`ana.Error("CODIGO", …)`), efeito (só leitura ou grava), exposição
     (`# ana:exposed`, `# ana:portal`, papel), comando (`# ana:command`);
  3. **API de programação**: o módulo `ana` do runtime (funções, argumentos, retornos, exceções, `ana.context`), os
     cabeçalhos `# ana:` e a declaração `PARAMS` (spec 081), as bibliotecas do produto que programas do cliente
     importam, e o comportamento do verificador (spec 064) — um programa que passava continua passando;
  4. **mensagens para fora**: webhooks e eventos (nome, carga, assinatura), e-mails com link, arquivos gerados para
     outros sistemas (exportações, remessas, XML fiscal — este segue a lei, D5);
  5. **dados que o usuário criou**: formato guardado de regras, condições, cenários, filtros, visões, favoritos,
     comandos, modelos de importação, conectores, campos da empresa (spec 040); e os **endereços** que ele guardou
     (links de telas, links de download ainda válidos);
  6. **esquema do banco lido pelos programas**: as tabelas e colunas que o SQL dos programas do cliente lê (pelo
     papel `ana_read` e pelo runtime); tabelas internas do núcleo (`ana_system`, filas, controle) ficam fora, e o
     verificador avisa o desenvolvedor que as lê;
  7. **operação**: variáveis de ambiente e configuração da instalação, scripts de instalação, atualização, cópia de
     segurança e restauração; **toda** cópia de segurança de uma versão estável restaura numa versão posterior, e
     toda versão estável atualiza para qualquer posterior (P16).

  **Não** são contrato: a disposição das telas (a experiência premium, P18, continua evoluindo — mas cada coisa salva
  e cada endereço continuam funcionando), o texto das mensagens (o código do erro é o contrato; o texto pode
  melhorar), a ordem das chaves e das linhas sem ordenação declarada, o desempenho para pior dentro das metas (spec
  083), e o que é marcado como experimental (D6).
- **D2 — A partir da primeira versão estável.** O dono do produto declara a versão estável (`1.0.0`); a partir dela,
  o produto segue versionamento semântico: correção (`1.0.x`) e versão menor (`1.x`) **nunca** quebram o contrato;
  versão maior (`2.0`) só quebra o que passou pelo caminho de exceção (D4). Antes da `1.0`, a guarda roda em modo de
  aviso e o inventário já é mantido, para que a declaração da versão estável seja só ligar a guarda.
- **D3 — Só acrescentar.** Mudança compatível é a que um cliente antigo não percebe:
  - pode: rota, rotina, parâmetro **opcional** (com padrão que mantém o comportamento antigo), chave nova no
    resultado, código de erro novo para situação nova, valor novo numa lista aberta, evento novo, coluna nova,
    tabela nova, função nova no `ana`, argumento opcional novo;
  - não pode: remover ou renomear qualquer item do contrato; tornar obrigatório o que era opcional; mudar tipo,
    unidade, formato (data, número, moeda) ou significado de um campo; mudar o padrão de um parâmetro; restringir os
    valores aceitos; trocar o código de um erro existente; recusar o que antes era aceito (salvo D4); mudar a
    assinatura de webhook; deixar de ler um formato guardado.

  Quando o produto precisa mudar, ele **acrescenta** a forma nova e mantém a antiga funcionando (rotina nova ao lado
  da antiga, parâmetro novo com o antigo traduzido, coluna nova com a antiga mantida por visão ou gatilho, versão
  nova do evento ao lado da anterior). A forma antiga pode ser marcada **obsoleta** (D7), nunca removida numa versão
  menor.
- **D4 — Quebrar só sem outra alternativa.** Uma quebra do contrato só é aceita quando **não existe** forma
  compatível, e só por um destes motivos:
  1. **segurança**: manter a forma antiga expõe dados ou permite ataque (spec 084) e não há como protegê-la;
  2. **lei**: a legislação obriga a mudança (P21) — e mesmo assim a mudança vai, sempre que possível, nos dados
     (pacotes de legislação), não no contrato;
  3. **integridade dos dados**: a forma antiga grava ou mostra dado errado e não há como corrigi-la mantendo-a;
  4. **dependência retirada**: um sistema externo de que a forma depende deixou de existir (ex.: o governo desligou
     um serviço).

  Custo de manutenção, elegância ou preferência **não** são motivos. Cada quebra exige um **registro de quebra**
  (`specs/085-backward-compatibility/breaks.md`): o que quebra, o motivo (um dos quatro), as alternativas compatíveis
  consideradas e por que não servem, quem é afetado (medido, D8), o caminho de migração e a data; e a **aprovação
  explícita do dono do produto**. Uma correção de segurança urgente pode quebrar numa versão de correção, com o
  registro feito junto e o aviso aos clientes no mesmo dia.
- **D5 — Formatos de lei seguem a lei.** XML, leiautes e arquivos exigidos por órgão público (NF-e, NFS-e, SPED,
  eSocial…) mudam quando o órgão muda; isso não é quebra do ANA. O que o ANA controla em volta (as rotinas que os
  geram, os parâmetros, onde ficam) segue D3.
- **D6 — Experimental é declarado.** Uma rotina, rota, função ou campo novo pode nascer **experimental**
  (`# ana:experimental` no programa; marca equivalente nas rotas e no `ana`), visível como tal na documentação, no
  catálogo e no Estúdio. O experimental pode mudar ou sair numa versão menor; ele deixa de ser experimental numa
  decisão registrada e, a partir daí, é contrato. Nada do que existe na versão estável nasce experimental por
  omissão: o inventário da `1.0` inteiro é contrato, salvo o que for marcado antes dela.
- **D7 — Obsoleto avisa, mede e espera.** Uma forma substituída é marcada obsoleta com data: continua funcionando;
  a resposta HTTP leva os cabeçalhos `Deprecation` e `Sunset` (RFC 9745 e RFC 8594) e um `Link` para a forma nova; o
  Estúdio e o verificador avisam o desenvolvedor que a usa, com a troca sugerida; o administrador vê quem usa
  (cliente da API, programa, regra, usuário). A remoção só acontece numa versão maior, depois de **pelo menos 12
  meses** da marcação e de o uso medido de cada instalação ter sido mostrado ao administrador; enquanto houver uso,
  a remoção pede o registro de D4.
- **D8 — Uso medido, não suposto.** Cada instalação conta, sem dados pessoais, o uso de cada item obsoleto do
  contrato (rota, rotina, parâmetro, função do `ana`, formato guardado) por quem chama; a atualização de versão maior
  mostra ao administrador o que dele vai quebrar **antes** de aplicar, e oferece a migração automática do que for
  migrável (programas, regras e formatos guardados reescritos para a forma nova, com histórico e volta — spec 028).
- **D9 — A guarda é automática.** O contrato fica num **retrato** versionado no repositório
  (`contract/`, gerado do código e da pilha: rotas, rotinas com `PARAMS` e chaves do resultado, códigos de erro,
  funções do `ana`, cabeçalhos, eventos e webhooks, formatos guardados, colunas lidas por programas). A bateria
  compara o código com o retrato da última versão estável: acréscimo atualiza o retrato; qualquer remoção ou mudança
  incompatível **reprova**, salvo se estiver no registro de quebra com aprovação. Além do retrato, a bateria roda os
  **testes de contrato** da última versão estável contra o código novo (chamadas, programas de exemplo do cliente,
  regras e cenários guardados, cópia de segurança restaurada), e uma atualização a partir de cada versão estável
  anterior.
- **D10 — Para trás também no cliente do produto.** Os programas do produto que o cliente alterou (spec 028)
  continuam rodando sem a oferta de atualização ser aceita: a rotina alterada pelo cliente usa o mesmo contrato que
  um programa escrito do zero.

## Requisitos
- **RF-085-01** Inventário do contrato (D1, D9): gerador que lê o código e a pilha e escreve `contract/` em arquivos
  ordenados e legíveis (um por superfície), sem dado de instalação; o inventário de rotas reaproveita o da spec 084
  (`tests/security/surface.py`).
- **RF-085-02** Comparação com o retrato (D3, D9): classifica cada diferença em acréscimo, mudança compatível ou
  quebra, com o item e a regra de D3 que a quebra; reprova a bateria na quebra sem registro aprovado; antes da `1.0`,
  só avisa.
- **RF-085-03** Registro de quebra (D4): `breaks.md` com os campos de D4; a guarda confere que toda quebra do código
  tem registro e todo registro tem a quebra correspondente.
- **RF-085-04** Experimental (D6): marca nos programas, rotas, funções do `ana` e campos; mostrada no catálogo, no
  Estúdio e na documentação da API; o retrato separa o experimental.
- **RF-085-05** Obsoleto (D7): marca com data e substituto; cabeçalhos `Deprecation`, `Sunset` e `Link` nas
  respostas HTTP; aviso no Estúdio e no verificador; lista na documentação da API.
- **RF-085-06** Uso de obsoletos (D8): contagem por item e por quem chama, sem dado pessoal, guardada com o mesmo
  cuidado de disco da spec 063; tela do administrador "O que a próxima versão maior muda para você".
- **RF-085-07** Migração automática (D8, D10): para cada quebra migrável, a migração dos programas, regras e
  formatos guardados da instalação, com prévia, histórico e volta (spec 028).
- **RF-085-08** Testes de contrato (D9): conjunto versionado por versão estável (`tests/contract/<versão>/`),
  rodado contra o código novo na bateria; inclui um programa de cliente de exemplo por função do `ana`, chamadas da
  API pública com os três tipos de credencial, webhooks recebidos e assinados, formatos guardados de cada tipo e a
  restauração de uma cópia de segurança da versão.
- **RF-085-09** Atualização de qualquer versão estável (D1.7, P16): a bateria instala cada versão estável anterior,
  grava dados, atualiza para o código novo e confere os dados e o contrato.
- **RF-085-10** Versão do produto (D2): versão semântica única do produto (núcleo, programas, banco), exposta em
  `/health`, no Estúdio e no cabeçalho das respostas; notas de versão geradas do retrato (acréscimos, obsoletos,
  quebras com motivo).

## Requisitos não funcionais
- **RNF-085-01** A guarda do retrato roda na suíte `static` (em um minuto, sem pilha), para reprovar cedo; os testes
  de contrato e a atualização entre versões rodam na integração e na bateria semanal.
- **RNF-085-02** Manter a forma antiga não pode custar desempenho à forma nova: a tradução da forma antiga fica na
  borda (rota ou rotina antiga chamando a nova), medida pela spec 083.
- **RNF-085-03** A contagem de uso de obsoletos não grava no disco a cada chamada (P15): acumula em memória e grava
  em lote, como as métricas.

## Critérios de aceite
- **CA-085-01** Remover um parâmetro de uma rotina exposta, renomear uma chave do resultado ou trocar um código de
  erro reprova a bateria, com o item e a regra; o mesmo com o registro de quebra aprovado passa.
- **CA-085-02** Acrescentar um parâmetro opcional, uma chave no resultado ou uma rotina passa e atualiza o retrato.
- **CA-085-03** Um programa de cliente escrito para a versão estável anterior, sem alteração, roda na versão nova
  com o mesmo resultado.
- **CA-085-04** Uma chamada a item obsoleto funciona, leva `Deprecation`, `Sunset` e `Link`, e aparece na contagem de
  uso do administrador.
- **CA-085-05** Uma cópia de segurança da versão estável anterior restaura na nova, e uma instalação da anterior
  atualiza para a nova com os dados e o contrato conferidos.
- **CA-085-06** Uma regra, uma condição de esteira e um cenário guardados na versão anterior continuam valendo na
  nova sem ação do usuário.

## Fora do escopo
- A disposição das telas (D1): continua evoluindo pela experiência premium (P18).
- Compatibilidade **para a frente** (um cliente novo chamando um ANA antigo): não é garantida.
- Versões antigas recebendo correções em paralelo (ramos de manutenção): decisão comercial separada, quando houver
  clientes em versões maiores diferentes.
