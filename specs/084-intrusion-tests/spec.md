# 084 — Testes de intrusão periódicos

Situação: especificada (09/12/2026, pedido do dono do produto); fase 1 concluída (PR #70, 10/12/2026); fase 2 concluída (PR #71, 11/12/2026); fase 3 etapa 1 (varredores padrão, T-084-10) na dev pela PR #139 (19/12/2026); etapa 2 (T-084-11..13: achados entre rodadas em issue de códigos opacos, fila, `SECURITY.md`, escopo do teste humano) na dev pela PR #153 (19/12/2026) — fase 3 concluída; plano em
plan.md e tarefas em tasks.md.

## Problema
A segurança do ERP é verificada de três formas, e nenhuma delas ataca o sistema:

- a bateria testa regras de acesso caso a caso, quando alguém lembra de escrever o teste;
- as verificações periódicas (spec 033) olham a configuração da instalação (senha de fábrica, chaves velhas,
  links sem validade) e os componentes com vulnerabilidade conhecida;
- a revisão de código acontece no PR.

Ninguém se comporta como um atacante: um usuário comum tentando ler o pedido de outro, um portal externo trocando o
número do documento na chamada, um programa tentando sair da caixa de areia, uma chave de API usada fora do seu
escopo, um arquivo enviado com tipo falso, um link compartilhado adivinhado, um conector apontado para dentro da rede.
E cada rota ou programa novo aumenta a superfície sem que nada confira se ele também está protegido.

O produto é licenciado para vários clientes (P13) e guarda dados fiscais, financeiros e pessoais (LGPD). Uma falha
de acesso vira, ao mesmo tempo, vazamento em todos os clientes.

## Decisões
- **D1 — Ataque de verdade, contra a pilha de verdade.** Toda semana, no CI, a pilha sobe com dados de demonstração
  e é atacada de fora, pela rede, como um atacante faria: sem atalhos pelo banco. Também roda sob demanda e, numa
  versão curta, nos PRs que mudam a superfície (rotas, autenticação, permissões, runtime dos programas, arquivos,
  conectores).
- **D2 — Duas camadas.**
  - **Ataques próprios do ANA**, escritos para o que só o ANA tem: a matriz de autorização entre papéis, usuários,
    portal externo, robôs e clientes da API; a permissão por dado; a caixa de areia dos programas; o SQL dos
    programas; arquivos e links compartilhados; ganchos de entrada; conectores (requisição forjada para dentro da
    rede); sessão, senha e ficha de acesso.
  - **Varredores padrão** para o que é genérico: OWASP ZAP (passivo e ativo, autenticado, pelo Estúdio e pela
    descrição da API), modelos do nuclei para configuração exposta, testssl na borda HTTPS (spec 082) e varredura da
    imagem (complementa a base OSV da spec 033). Versões fixas, por resumo da imagem.
- **D3 — A superfície vem do código.** A lista de alvos é gerada a cada rodada: todas as rotas do núcleo, todos os
  programas expostos (`ana:exposed`), todas as funções da API pública, todos os ganchos. Uma rota ou programa novo
  sem caso de ataque correspondente reprova a bateria ("superfície nova sem caso"), como a chave estrangeira sem
  índice (L-026). A lista de exceções tem motivo por item.
- **D4 — Iscas provam o detector.** Um varredor que não acha nada pode estar cego. A pilha de teste liga, só nela,
  iscas deliberadamente vulneráveis (uma rota sem checagem de dono, um programa com SQL montado por texto, um
  cabeçalho faltando, um link sem validade). Cada detector precisa achar a sua isca a cada rodada; isca não achada
  reprova a rodada. As iscas não existem no pacote do produto (conferido pelo inventário da spec 033).
- **D5 — Repositório público: detalhe nunca em público.** Logs, artefatos e issues deste repositório são públicos.
  O detalhe de um achado (alvo, carga, resposta) vai **cifrado** com a chave pública do dono do produto (variável do
  repositório) e, quando possível, num aviso de segurança privado do GitHub (rascunho). Em público aparecem só as
  contagens por severidade e o estado das iscas. `SECURITY.md` diz como relatar uma falha em particular.
  Revisão de 19/12/2026 (dono do produto): no lugar dos avisos privados, que exigem um token pessoal, o estado entre
  rodadas fica numa issue pública com **códigos opacos** (HMAC com o segredo `SECURITY_STATE_SALT`), a severidade, a
  data em que apareceu e o prazo. Fica público há quanto tempo cada achado está aberto; o que ele nomeia, não.
- **D6 — Severidade e prazo.** Severidade pelo CVSS 4.0, com o efeito no ANA escrito em português. Prazo para
  corrigir: crítica 7 dias, alta 30, média 90, baixa na fila comum. Um achado crítico ou alto aberto passa à frente
  de qualquer item da fila de trabalho.
- **D7 — Achado corrigido vira ataque permanente.** Toda correção acrescenta o caso de ataque que a teria pego, na
  camada própria (D2), e a lição em `specs/lessons.md` (P22): a causa, a guarda e onde mais a mesma classe aparece.
- **D8 — Só a nossa pilha.** Os ataques miram apenas `localhost` do runner. O lado remoto dos conectores é um
  servidor falso local; a saída para a internet fica bloqueada no job, exceto para baixar as imagens fixadas. Nenhum
  dado de cliente, nenhuma chave real.
- **D9 — Custo medido.** A rodada semanal cabe em um runner padrão em até 90 min. A versão curta dos PRs, em até
  10 min. O tempo de cada camada vai para o resumo.
- **D10 — Teste humano complementa.** A automação não substitui um teste de intrusão feito por pessoas. Antes de
  cada versão maior do produto, recomenda-se um teste externo; esta spec gera o documento de escopo (superfície,
  papéis, contas de teste) para ele.

## Requisitos
- **RF-084-01** Inventário da superfície (D3): rotas, programas expostos, funções da API, ganchos e portas abertas,
  gerado da pilha em execução; comparado com os casos de ataque e com `tests/security/surface_exceptions.json`.
- **RF-084-02** Matriz de autorização: para cada alvo, cada papel (anônimo, usuário, desenvolvedor, administrador,
  externo do portal, robô, cliente da API com e sem escopo) e cada dono (o seu dado e o de outro), a resposta
  esperada; diferença é achado. Inclui a permissão por dado (empresa, filial, carteira) e a troca de identificador na
  chamada (acesso direto a objeto de outro).
- **RF-084-03** Ataques de entrada: SQL e comando no texto dos parâmetros, caminho de arquivo (`../`), tipo de arquivo
  falso, XSS guardado nos campos que o Estúdio mostra, JSON malformado e enorme, parâmetros a mais (atribuição em
  massa), cabeçalhos forjados (`X-Forwarded-For`, `Host`).
- **RF-084-04** Caixa de areia dos programas: ler arquivos do sistema, abrir rede fora do conector, importar módulos
  proibidos, escapar pelo `ana.*`, consumir CPU e memória além do limite, ler dados de outra empresa pelo SQL,
  chamar programa sem permissão por `ana.call`.
- **RF-084-05** Sessão e credenciais: força bruta com bloqueio, fixação e reaproveitamento de sessão, ficha de
  acesso adulterada ou vencida, CSRF nas rotas que gravam, troca de senha sem a atual, enumeração de usuários pelas
  mensagens, limite de chamadas da API pública.
- **RF-084-06** Conectores e ganchos: requisição forjada para endereços internos (metadados de nuvem, `127.0.0.1`,
  rede privada) apesar dos hosts permitidos; gancho sem assinatura ou com assinatura repetida (replay).
- **RF-084-07** Exposição: cabeçalhos de segurança, mensagens de erro com detalhe interno, segredos em respostas e
  logs, `/metrics` e saúde sem dado sensível, distribuição Erlang e PostgreSQL inalcançáveis de fora.
- **RF-084-08** Varredores padrão (D2) com versões fixas, autenticados, com a sua isca (D4).
- **RF-084-09** Relatório: resumo público só com contagens (D5); detalhe cifrado como artefato por 90 dias; o estado
  entre rodadas numa issue de códigos opacos (D5, revisão de 19/12/2026); achado que some se fecha sozinho.
- **RF-084-10** Fila e prazos (D6): o `pending-work.prompt.md` manda olhar os achados abertos antes de propor o
  próximo item; prazo vencido aparece no resumo da rodada.
- **RF-084-11** Documento de escopo para o teste humano (D10), gerado do inventário.

## Requisitos não funcionais
- **RNF-084-01** Rodada semanal em até 90 min; versão curta nos PRs em até 10 min (D9).
- **RNF-084-02** Falso positivo: cada um vira exceção com motivo ou ajuste do caso; acima de 2 por rodada, o
  detector é revisto.
- **RNF-084-03** Nenhum dado sensível em público (D5): o teste da própria rodada procura, no log e no resumo, as
  cargas e os alvos dos achados, e reprova se encontrar.

## Critérios de aceite
- **CA-084-01** Uma rota nova sem caso de ataque reprova a bateria com o nome da rota.
- **CA-084-02** A isca "pedido de outro usuário sem checagem de dono" é achada pela matriz de autorização; com a
  checagem, não.
- **CA-084-03** A isca "programa com SQL montado por texto" é achada pelos ataques de entrada.
- **CA-084-04** Um programa que tenta ler `/etc/passwd` ou abrir conexão para fora é barrado, e o achado aparece se a
  barreira for retirada na pilha de teste.
- **CA-084-05** Um conector com hosts permitidos não alcança `169.254.169.254` nem `127.0.0.1`, mesmo por
  redirecionamento ou nome que resolve para lá.
- **CA-084-06** O ZAP acha a isca de cabeçalho faltando; sem a isca, nenhum alerta acima de baixo.
- **CA-084-07** O resumo público de uma rodada com achado não contém o alvo nem a carga; o artefato cifrado contém, e
  só abre com a chave do dono.
- **CA-084-08** Um achado corrigido não reaparece e deixa um caso de ataque novo na camada própria.
