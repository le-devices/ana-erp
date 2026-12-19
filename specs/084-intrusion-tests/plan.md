# 084 — Plano

## Fase 1 — superfície, autorização e iscas (T-084-01..05)
- `tests/security/` (Python, biblioteca padrão), executado contra a pilha do CI como a integração (`tests/security/run.sh`,
  `make teste-seguranca`):
  - `surface.py`: as rotas vêm do código-fonte de que a imagem é construída — a tabela do cowboy em `src/ana_http.erl` e as
    cláusulas `route/3,4` de cada módulo HTTP (o release em modo `prod` remove o `debug_info`, então a leitura pela pilha
    em execução não enxergaria as cláusulas). Uma cabeça de rota que o leitor não entende reprova (falha fechada). Os
    casos ficam em `cases/routes.json`, por nível de quem pode chamar (public com motivo, internal, session, portal,
    user, rpc, developer, admin, team); `surface_exceptions.json` tem motivo por item; caso ou exceção de rota que não
    existe mais reprova. A guarda roda também na suíte `static` (`tests/runtime/test_security_layer.py`): uma rota nova
    sem caso reprova em um minuto, com o nome da rota (CA-084-01).
  - Na pilha: os programas que o `/rpc/functions` serve têm de ser os declarados expostos; a contagem de rotas,
    programas expostos e ganchos vai para o resumo.
  - `accounts.py`: contas criadas na própria rodada pela API (usuário, segundo dono, desenvolvedor, troca de senha
    pendente, portal externo, robô com chave, cliente da API com escopo vazio), com as cotas suspensas para uma recusa
    nunca se confundir com cota; desativadas no fim. Antes de qualquer ataque, um controle por identidade (uma chamada
    permitida e uma recusada): token quebrado deixaria todo teste de recusa verde.
  - `test_security.py`: matriz das rotas (cada identidade abaixo do nível tenta; só 401 ou 403 servem), matriz dos
    programas (papel e grupo pelo usuário e pela chave do robô; portal só nos programas do portal; cliente da API fora
    do escopo não vê função nenhuma) — só as recusas são tentadas, nada executa —, troca de identificador (execução,
    variante de tela e categoria pessoal de outro usuário) e permissão por dado (filial).
  - Iscas (D4) desta fase: programas `test.security_bait.*` com a marca `ana-security-bait`, salvos e apagados pela
    própria suíte (fontes em `tests/security/baits/`, fora da imagem pelo `.dockerignore`). A isca "pedido de outro
    usuário sem checagem de dono" precisa ser achada e o seu controle (com a checagem) não (CA-084-02). A verificação
    periódica `security_bait` (spec 033) acusa programa com a marca: crítica fora do modo de demonstração, informação
    nele — e a suíte confere que ela vê as iscas. As iscas de rota e de cabeçalho (para os varredores) ficam na fase 3.
- Suíte `security` na bateria (`battery-plan.sh`): rotas, autenticação, permissões, API, execução, arquivos, conectores,
  programas e runtime disparam a suíte. A versão curta dos PRs é a camada inteira desta fase: cabe em poucos minutos
  (D9); a separação por alvo tocado fica para quando a camada crescer (fases 2 e 3).
- Relatório (D5): `report.py` grava `security.json`; o resumo público (log e resumo do job) só tem contagens por
  severidade com o prazo, o estado das iscas, a superfície e o tempo de cada camada; antes de publicar, procura os alvos
  e as requisições dos achados no resumo e no log da rodada e reprova se achar, sem dizer qual (RNF-084-03). O detalhe
  vai cifrado com `age` para `vars.SECURITY_AGE_RECIPIENT` (artefato `seguranca-<execução>`, 90 dias); sem a chave, o
  detalhe é descartado no runner. Severidade pelo vetor CVSS 4.0 de cada tipo de achado (`common.KINDS`).
- As portas abertas do inventário (RF-084-01) entram com a exposição, na fase 2 (T-084-09).

## Fase 2 — entrada, caixa de areia, sessão, conectores e exposição (T-084-06..09)
Quatro módulos novos na suíte `security`, sobre a mesma preparação (`tests/security/stack.py`: contas, iscas e
programas de ataque salvos uma vez e apagados no fim; o relatório reprova sozinho com achado ou isca não achada):

- **Entrada (RF-084-03, T-084-06)** — `test_input.py`: caminhos com `../` (dez formas, codificadas e duplas) no
  Estúdio, nos links e nos ganchos; nomes de arquivo com `../`; tipo falso (HTML com extensão de imagem, executável
  com extensão de PDF) e conteúdo ativo (HTML, SVG) nunca servido para o navegador executar (`nosniff`, CSP
  `sandbox`, tipo); texto com HTML volta só como JSON e as páginas têm CSP sem `unsafe-inline`; JSON malformado,
  aninhado 100 mil vezes, de 12 MB, com operadores; campos a mais na execução (usuário, papel, contexto), na
  criação de categoria e variante (dono) e na troca de senha (papel, outro usuário); `Host`, `X-Forwarded-Host` e
  `Forwarded` forjados nunca chegam a link ou endereço. A **injeção de SQL** fica em `test_sweep.py`, o último
  módulo (executa programas com texto hostil): pela inspeção (`dynamic_sql` grave, todos os programas, sem
  executar) e pela execução (cada programa com parâmetro de texto em `PARAMS`, como desenvolvedor, com uma carga
  curta; erro de sintaxe do banco na resposta é achado). A isca `order_search` monta o SQL por texto e precisa ser
  achada pelos dois (CA-084-03). No Estúdio, a guarda estática `TestStudioSinks` só aceita HTML cru nos dois pontos
  que escapam antes (destaque do editor, diagrama serializado).
- **Caixa de areia (RF-084-04, T-084-07)** — a barreira nova (L-038): gancho de auditoria permanente no runtime e
  limites travados; `tests/runtime/test_sandbox.py` prova 20 fugas barradas (e que escapam sem o gancho).
  `test_sandbox_attacks.py` roda pela API, como usuário comum, 15 programas de ataque (`tests/security/attacks`, um
  por técnica): arquivo do sistema, repositório de arquivos, ambiente pelo `/proc`, PostgreSQL direto, metadados,
  processo, código nativo, limite de memória, CPU sem relógio, contexto trocado + `ana.call`, `ana.call` acima do
  papel, `ana_system`, `pg_read_file`, `COPY TO PROGRAM`, troca de papel da conexão. A isca `escape_signal` devolve
  o que uma fuga devolveria (D4). A "outra empresa" da RF-084-04 é a permissão por dado da fase 1 (uma empresa por
  instalação hoje).
- **Sessão e credenciais (RF-084-05, T-084-08)** — `test_session.py`: força bruta bloqueia mesmo com
  `X-Forwarded-For` trocado a cada tentativa; mensagens iguais para usuário que existe e que não existe; ficha
  trocada, cortada, com sobra, ficha da API sem assinatura e com `alg: none`; saída encerra a sessão; cookie nunca
  autentica escrita (CSRF) e o núcleo não define cookie; troca de senha exige a atual e encerra as outras sessões
  (correção L-041); limite por minuto do cliente da API (429).
- **Conectores, ganchos e exposição (RF-084-06/07, T-084-09)** — `test_exposure.py`: conectores para metadados (IPv4
  e mapeado em IPv6), endereço zero, link local, a própria máquina por nome curto e por número — todos recusados
  pelo núcleo, não só sem rede (correção L-039, também no token OAuth2 e no sistema remoto); o servidor falso do
  runner responde com redirecionamento, que não é seguido; a isca é o conector que o administrador apontou para
  `localhost`, alcançado. Ganchos: sem assinatura, chave errada, carimbo velho e futuro recusados; a mesma entrega
  com outro identificador conta uma vez (correção L-040, migração 109). Exposição: cabeçalhos de segurança em cada
  tipo de resposta, sem versão no `Server`; saúde e métricas sem segredo; portas 4369, 5432 e 9100-9105/9200
  fechadas ao runner. No fim da rodada, o log do núcleo é procurado pelas senhas, chaves e fichas da rodada (a isca
  é o nome do gancho recusado, que precisa aparecer).

Fica para depois, anotado: a barreira do sistema operacional por baixo do gancho (Landlock para arquivos e rede,
quando o núcleo e a imagem permitirem); a janela de troca de DNS em conectores `http` com nome; a ficha vencida
(exige relógio controlado na pilha).

## Fase 3 — varredores padrão, rodada semanal e fila (T-084-10..13)
- `.github/workflows/intrusion.yml`: semanal (domingo, 03:00 de Brasília) e sob demanda; sobe a pilha com iscas,
  roda a camada própria completa, depois ZAP (imagem fixada por resumo, autenticado pela sessão de uma conta de
  teste, contexto com a descrição da API), nuclei (modelos de configuração exposta), testssl na borda HTTPS e a
  varredura da imagem; cada um com a sua isca.
- Avisos privados: por achado crítico ou alto, um aviso de segurança em rascunho pela API do GitHub (se a permissão
  do token não alcançar, o resumo diz que o dono precisa abrir o artefato cifrado).
- `SECURITY.md` na raiz; a fila (`pending-work.prompt.md`) passa a olhar os achados abertos e os prazos (D6).
- Documento de escopo do teste humano (RF-084-11), gerado da superfície como artefato.

### Como ficou (fase 3, etapa 1 — T-084-10, 19/12/2026)
A fase 3 vai em duas etapas, um PR cada: a etapa 1 traz os varredores (T-084-10); a etapa 2, os avisos privados, os
prazos na fila, o `SECURITY.md` e o escopo do teste humano (T-084-11..13).
- `.github/workflows/intrusion.yml` roda no domingo às 03:17 de Brasília, fora da hora cheia, com um disparo de
  reserva às 05:47 que desiste quando a semana já rodou. Também roda sob demanda e nos PRs que mudam os varredores
  (nesses, só os varredores).
- A pilha sobe com `tests/security/scanners/compose.yml`, que acrescenta duas coisas:
  - a borda HTTPS do produto: o mesmo `deploy/Caddyfile` da produção, com certificado interno;
  - o site das iscas (`bait.Caddyfile`).
  Nada publica porta: os varredores rodam dentro da rede da pilha. Depois dos downloads (`scan.py prepare`), uma regra
  em `DOCKER-USER` fecha a saída dos contêineres para fora (D8).
- Ordem da rodada: a camada própria completa, depois os quatro varredores, cada um com imagem fixada por resumo e com a
  sua isca:

  | Varredor | O que varre | Isca |
  |---|---|---|
  | trivy | a imagem do núcleo (alta e crítica com correção) | um manifesto com pacote vulnerável, criado na hora (no repositório, viraria alerta do próprio GitHub) |
  | testssl | a borda | HTTPS sem HSTS |
  | nuclei | configuração exposta (modelos `http/exposures` e `http/misconfiguration` da versão fixada) no núcleo, na borda e nas iscas | `/.git/config` exposto |
  | ZAP | o Estúdio, passivo; a API, ativo | página sem os cabeçalhos de segurança |

- O ZAP ataca a API como um desenvolvedor de teste: a ficha vai pelas variáveis do próprio ZAP, nunca na linha de
  comando. A descrição da API é gerada de `contract/routes.json` (spec 085), com as rotas que um desenvolvedor
  alcança. As rotas do administrador ficam com a matriz da camada própria. Ficam fora da descrição, com motivo em
  `exceptions.json`:
  - as que encerrariam a sessão da varredura ou bloqueariam o endereço do runner;
  - os fluxos de eventos (SSE);
  - os ganchos e o token OAuth.
- Achado é o alerta de severidade média ou acima, pela severidade do próprio varredor. Alerta aceito vai para
  `exceptions.json` com motivo (RNF-084-02). Os do certificado interno da borda de teste (cadeia, revogação, OCSP)
  entram lá.
- O resultado segue o mesmo relatório da camada própria (`report.py`): resumo público só com contagens e estado das
  iscas, detalhe cifrado com `age`, saída crua dos varredores apagada no runner. O log do núcleo não é impresso
  depois do ataque.
- Varredor que não roda deixa a isca não achada, e a rodada reprova.
- `tests/runtime/test_security_scanners.py` (suíte `static`) confere:
  - versões fixadas;
  - a saída fechada depois dos downloads;
  - iscas fora do produto;
  - toda rota alcançável na descrição ou fora dela com motivo;
  - exceções com motivo;
  - os leitores do formato de cada varredor.
- Primeira rodada (PR #139): as quatro iscas achadas; ZAP, nuclei e trivy sem achado; o testssl achou cinco na
  borda. Tratamento:
  - **troca de chave sem pós-quântico (FS_KEMs)**, achado real: o Caddy da produção e da rodada passou de 2.8 para
    2.11.9, fixado por resumo, que negocia X25519MLKEM768. Isso adianta a parte do Caddy de T-082-04; um teste no
    estático exige que a borda varrida seja a mesma da produção e de versão 2.10 ou mais;
  - **validade do intermediário e nota B**: efeito do certificado interno (intermediário de 7 dias; nota limitada
    pela cadeia). Exceções com motivo; a nota só é aceita se for exatamente B;
  - **BREACH**: o produto não usa cookie (token no `sessionStorage`, enviado em `Authorization`), então uma página
    de terceiros não faz pedido autenticado em nome da vítima. Exceção com motivo, guardada por teste que reprova
    se o núcleo passar a enviar cookie.

### Como ficou (fase 3, etapa 2 — T-084-11..13, 19/12/2026)
- **Códigos opacos** (`report.py`): cada achado ganha um código, HMAC-SHA256 com o segredo `SECURITY_STATE_SALT` de
  tipo, identidade, alvo e regra do varredor. A mesma fraqueza dá o mesmo código toda semana; sem o segredo, o
  código não diz o que nomeia. O código vai também no detalhe cifrado, para o dono ligar um ao outro. Fora do
  detalhe sai só `<camada>.codes.json`: código, severidade e se a camada rodou completa (todas as iscas achadas e
  nenhum teste quebrado).
- **Estado entre rodadas** (`tests/security/state.py`, passo "Findings between rounds" do `intrusion.yml`, nunca em
  PR): uma issue "Teste de intrusão — achados abertos", aberta e atualizada pelo próprio workflow. O estado é lido só
  de uma issue aberta pela conta do workflow: qualquer pessoa pode abrir uma issue com o mesmo título.
  - código novo abre com a data do dia; prazo pela severidade a partir da primeira data (D6);
  - código que some de uma camada que rodou completa fecha; camada incompleta ou que não rodou não fecha nada;
  - código fechado fica em "corrigido, falta o caso" até entrar em `tests/security/fixed.json` com o caso de ataque
    (`arquivo::teste`) e a lição (D7); o estático confere que os dois existem;
  - código de `fixed.json` que aparece de novo é marcado "voltou".
- **Fila** (RF-084-10): `pending-work.prompt.md` manda rodar `python3 tests/security/state.py show` antes de propor o
  próximo item; saída 1 (crítica ou alta aberta, prazo vencido, achado que voltou, correção sem caso) passa à frente.
- **Os varredores rodam mesmo quando a camada própria acha algo**: antes, o passo da camada própria reprovado pulava
  os seguintes.
- **Escopo do teste humano** (RF-084-11): `tests/security/scope.py` gera `escopo-teste-humano.md` da matriz de
  rotas, das identidades e do contrato; o estático reprova se estiver desatualizado.
- **`SECURITY.md`** ganhou "Como o ANA se testa": rodada semanal, detalhe cifrado, códigos, prazos, caso permanente e
  o escopo do teste humano.
- **Segredo do dono do produto**: sem `SECURITY_STATE_SALT`, a rodada roda igual e o resumo diz que o estado está
  desligado. O dono cria uma vez (o valor nunca passa por ninguém):
  `openssl rand -hex 32 | gh secret set SECURITY_STATE_SALT -R le-devices/ana-erp`. Trocar o segredo muda todos os
  códigos: os abertos fecham e reabrem com a data nova, então só se troca com a issue vazia.

## Lições aplicadas (P22)
- L-026: superfície nova sem caso reprova, como chave estrangeira sem índice.
- L-005/L-028/L-034: a forma das respostas é lida do núcleo, nunca suposta; a matriz usa as respostas reais.
- L-024: nada de ataque na máquina local além do banco; tudo no CI.
