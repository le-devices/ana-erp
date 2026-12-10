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
- Ataques de entrada (RF-084-03) sobre cada parâmetro de cada alvo da superfície, com cargas fixas e curtas
  (sem dicionários enormes: o custo cabe em D9).
- Caixa de areia (RF-084-04): programas de ataque salvos e executados pela API, um por técnica.
- Sessão e credenciais (RF-084-05): bloqueio por tentativas, CSRF, ficha adulterada, enumeração.
- Conectores e ganchos (RF-084-06): servidor falso local que redireciona para endereços internos; nomes que
  resolvem para `127.0.0.1`; gancho repetido.
- Exposição (RF-084-07): cabeçalhos, erros, segredos no log do núcleo (procura pelas senhas das contas de teste),
  portas 4369/9100+/5432 inalcançáveis da rede do runner.

## Fase 3 — varredores padrão, rodada semanal e fila (T-084-10..13)
- `.github/workflows/intrusion.yml`: semanal (domingo, 03:00 de Brasília) e sob demanda; sobe a pilha com iscas,
  roda a camada própria completa, depois ZAP (imagem fixada por resumo, autenticado pela sessão de uma conta de
  teste, contexto com a descrição da API), nuclei (modelos de configuração exposta), testssl na borda HTTPS e a
  varredura da imagem; cada um com a sua isca.
- Avisos privados: por achado crítico ou alto, um aviso de segurança em rascunho pela API do GitHub (se a permissão
  do token não alcançar, o resumo diz que o dono precisa abrir o artefato cifrado).
- `SECURITY.md` na raiz; a fila (`pending-work.prompt.md`) passa a olhar os achados abertos e os prazos (D6).
- Documento de escopo do teste humano (RF-084-11), gerado da superfície como artefato.

## Lições aplicadas (P22)
- L-026: superfície nova sem caso reprova, como chave estrangeira sem índice.
- L-005/L-028/L-034: a forma das respostas é lida do núcleo, nunca suposta; a matriz usa as respostas reais.
- L-024: nada de ataque na máquina local além do banco; tudo no CI.
