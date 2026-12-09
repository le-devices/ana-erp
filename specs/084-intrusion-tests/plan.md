# 084 — Plano

## Fase 1 — superfície, autorização e iscas (T-084-01..05)
- `tests/security/` (Python, biblioteca padrão), executado contra a pilha do CI como a integração:
  - `surface.py`: lê as rotas (`ana_http` e os `route/4` dos módulos HTTP, por uma rota de diagnóstico só para
    administrador que lista as rotas registradas), os programas com `ana:exposed`, as funções da API e os ganchos;
    compara com os casos (`cases/*.json`) e com `surface_exceptions.json` (motivo por item, sem itens velhos).
  - `matrix.py`: contas de teste criadas na própria rodada (um por papel, dois donos, um externo do portal, um robô,
    dois clientes da API com escopos diferentes, duas empresas); para cada alvo, a resposta esperada por papel e dono.
    Os casos declaram só o que foge da regra geral (administrador lê tudo; externo só o seu; anônimo nada).
  - Iscas (D4): programas e uma rota ligados por `ANA_SECURITY_BAITS=1` só na pilha de teste; o núcleo recusa a
    variável fora do modo de demonstração. O inventário (spec 033) confere que as iscas não estão no pacote.
- Suíte nova `security` na bateria (`battery-plan.sh`): `src/ana_http*`, `ana_security`, `ana_access`, `ana_api*`,
  `priv/python/ana_runtime.py`, `ana_files`, conectores e ganchos disparam a versão curta (matriz dos alvos tocados +
  superfície).
- Relatório (D5): `report.py` grava `security.json`; o resumo público só tem contagens e o estado das iscas;
  o detalhe vai cifrado com `age` para a chave pública em `vars.SECURITY_AGE_RECIPIENT`.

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
