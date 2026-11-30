# 062 — Revisão dos subsistemas existentes (fase 3, RF-062-08)

Cada subsistema é revisto com D1–D9: o que já está certo fica como está; muda só o que fica mais rápido, mais
robusto ou mais vivo, com medição (D9). A medição de antes × depois roda **na mesma máquina** da bateria: a suíte
`baseline` (`tests/load/ab_baseline.sh`) mede a mudança e a base do pull request uma depois da outra no mesmo
runner, e `tests/load/ab_compare.py` recusa regressão clara (grande em proporção e em valor absoluto — os runners
compartilhados oscilam). A suíte entra sozinha quando o núcleo (`src/`) ou o runtime Python mudam.

## T-062-10 — Execução de programas e Python; API pública e chamadas remotas

### Execução e Python (specs 002, 012, 022)

| Achado | Antes | Agora |
|---|---|---|
| Fim de toda execução abria um shell para `kill -9` | Ao terminar, o núcleo rodava `os:cmd("kill -9 PID")` para o processo Python — que já tinha saído sozinho (o runtime faz `os._exit` depois de "end"). Um fork de shell por execução, com o processo da execução esperando; e o PID, já livre, podia ser de outro processo | Depois de "end" o núcleo só fecha a porta. O sinal fica para quem não terminou (tempo esgotado, parada, falha), enviado por um processo à parte (sem shell quando a imagem tem `/bin/kill`): quem responde ao cliente não espera o fork |
| Saída tardia lida como falha | Com a porta ainda aberta depois de "end", o `exit_status` do Python podia chegar enquanto a confirmação esperava partes atômicas (spec 022) e virar "processo Python encerrou" | A porta da raiz fecha ao receber "end": nenhuma mensagem tardia |
| Pool de Python pré-aquecido fixo em 4 — **tentado e recusado pela medição** | Uma sequência ou rajada acima de 4 esvazia o pool e a execução abre o próprio processo (30–80 ms) | Um alvo que dobrava com a demanda (até 16) foi medido na bateria: p95 de execução 118,6 → 256,2 ms no mesmo runner — aquecer mais processos ao mesmo tempo disputa CPU com as próprias execuções (abrir um Python custa ~50 ms de CPU; uma execução trivial, ~8 ms: nenhum pool acompanha uma sequência delas). Voltou ao alvo fixo; ficou a contagem `ana_python_empty_checkouts_total` em `/metrics`, para o administrador ver quando `ANA_PY_PREWARM` está curto |
| `inspect` (salvar programa, portão de qualidade) | Também matava com shell um processo que já tinha respondido e saído | Fecha a porta |

Mantido: um processo Python por execução (isolamento, RNF-002-01), aberto fora do processo do pool; uma
`gen_server` por execução sob supervisor dinâmico (D1, D4); ETS e `atomics` para contadores; conexão do banco
retirada do pool por execução; registro de início adiado (`START_RECORD_MS`) para execuções curtas não gravarem.

### API pública e chamadas remotas (specs 003, 010)

Revisado, sem mudança: admissão por minuto, cota diária e capacidade em `ets:update_counter` (sem ida ao banco
por chamada); cliente em cache com invalidação por `NOTIFY ana_api` em todos os nós; disjuntor por cliente com
contagem local e uma abertura por período decidida no banco; segredo do cliente com hash lento só na emissão do
token; registro das chamadas pela fila limitada (`ana_bounded`). O lote JSON-RPC já roda em paralelo, um
processo monitorado por chamada.

Visto e deixado: a mesma chave de idempotência chegando enquanto a primeira chamada roda espera relendo o banco a
cada 100 ms (até 30 s). É raro (cliente que repete antes da resposta) e, sem a distribuição Erlang, o evento não
cruza os nós — trocar por evento não ganharia nada mensurável e pioraria o caso entre nós.

### Medição

Primeira medição (bateria do PR #50, mesmo runner, antes = `dev`): fila de integração p95 18,3 → 10,9 ms e p50
11,5 → 8,4 ms; execução p50 9,3 → 8,1 ms; carga 8,2 → 9,0 ações/s; memória e processos iguais. A cauda da
execução piorou com o pool que crescia (acima) — recusado e desfeito. Os números finais ficam no fim deste
relatório.

## T-062-11 — Integração, conectores, webhooks e e-mail

| Achado | Antes | Agora |
|---|---|---|
| Registro de cada chamada de conector | Um processo novo e um `INSERT` (um COMMIT, uma descarga do WAL) por chamada; numa rajada, tantos processos esperando o banco quantas chamadas — sem limite | `ana_call_log`: as chamadas vão para um buffer e são gravadas juntas a cada segundo (ou a cada 500), por `unnest`; caixa de mensagens limitada (`ana_bounded`, 50 mil): acima disso o registro é descartado e contado, nunca a chamada. A tela de conectores descarrega antes de ler — mostra as chamadas já feitas no nó. Menos escrita (P15, spec 063) |
| Conector lido do banco em toda chamada | Toda chamada de saída (`ana.http`) e todo webhook recebido liam a linha do conector no banco antes de qualquer coisa | A linha (nunca os segredos, que seguem no cofre e são lidos a cada chamada) fica em memória em cada nó; o gatilho da migração 095 avisa todos os nós por `NOTIFY ana_connector` em qualquer mudança — pela tela, pela API, por transporte ou SQL —, e quem salvou limpa o próprio nó na hora. Rede de segurança: 60 s |

Revisto, sem mudança:
- **Fila de integração e um processo por conector** (fase 2, T-062-05/07): acorda por evento, temporizador na
  próxima nova tentativa, varredura de 10 s; 4 entregas simultâneas por conector.
- **Cliente HTTP**: o `httpc` já faz cada pedido num processo próprio; um destino lento não segura o gerenciador
  nem os outros conectores — um perfil por conector não ganharia nada mensurável.
- **E-mail (SMTP)**: uma conexão por mensagem. O volume é baixo, cada mensagem tem as próprias tentativas, e
  manter conexões abertas traria conexão velha como falha nova; fica como está.
- **Segredos**: lidos e decifrados a cada chamada, de propósito — não ficam decifrados em memória.

Medição: a referência ganhou `connector` (uma chamada de conector dentro de um programa, o próprio núcleo como
destino, p50/p95).

## T-062-12 — Agendamento, esteiras e BPM (com T-062-08b)

| Achado | Antes | Agora |
|---|---|---|
| Agendador lia as tabelas a cada segundo | O líder fazia três consultas por segundo (gatilhos vencidos, ocorrências pendentes, atrasos), com ou sem nada para fazer; uma rotina começava até 1 s depois da hora | Trabalha quando algo vence — um temporizador do Erlang na data mais próxima de gatilho, ocorrência pendente ou aviso de atraso —, quando o banco avisa que uma rotina, um gatilho ou uma ocorrência mudou (gatilhos da migração 096: `NOTIFY ana_wake "scheduler"`, por quem quer que mude — tela, API, programa, transporte), quando um trabalho termina (vaga livre) e a cada 10 s como rede de segurança. O que já venceu e espera (concorrência, janela, rotinas suspensas, spec 077) é olhado a cada 1 s, como antes. O tique de 1 s fica só para a liderança |
| Prazos do BPM e das esteiras (T-062-08b) | Temporizador de processo e nova tentativa de tarefa automática esperavam o tique (5 s); aviso de prazo e escalonamento esperavam a varredura (30 s em produção); nova tentativa de etapa de esteira, o tique | Depois de cada ciclo o motor lê a próxima data — temporizador ou nova tentativa (`bpm.task.next_at`), aviso (`warn_at`), prazo (`due_at`), etapa de esteira (`flow.instance_step.next_at`) — e arma um temporizador do Erlang para ela (leituras agrupadas: no máximo uma a cada 100 ms). Os prazos rodam num processo à parte (cada linha é marcada uma vez pelo `UPDATE … RETURNING`). O banco guarda as datas (P4); tique e varredura ficam como rede de segurança |
| Recuperação de execuções perdidas acima do limite (achado ao acelerar) | A recuperação calculava só `max_catchup + 1` horários vencidos; os mais recentes ficavam para a volta seguinte, que criava mais recuperações do que o limite (RF-018-04). O teste passava por sorte de tempo: com o tique de 1 s a contagem ficava em 3 tempo bastante para a sondagem ver | Todos os horários vencidos (até 1.000) entram numa volta só e o limite vale uma vez; o teste confere que não aparece uma quarta |
| Regras por horário (spec 051) | O tique de 60 s contava de quando o nó subiu: uma regra "às 08:00" podia rodar até 59 s depois | O tique cai na virada do minuto |

As duas leituras da próxima data usam os índices parciais que já existiam (`trigger_next_idx`,
`occurrence_pending_idx`, `task_due_idx`, `task_open_idx`, `instance_step_due_idx`): nenhum índice novo, nenhuma
escrita a mais (P15).

Revisto, sem mudança: o motor BPM já acordava por `NOTIFY ana_bpm`/`ana_flow`; um processo monitorado por tarefa e
por etapa, com limite de 8 simultâneas; a liderança por trava consultiva numa conexão própria (a queda do nó solta
a trava); o agendador e o motor rodam só no líder.

Medição: a referência ganhou `idle.db_tps` (transações por segundo no banco com o núcleo parado, por 20 s).

## T-062-13 — Observabilidade, alertas e verificações; arquivos; cache, permissões e sessões; alta disponibilidade

| Achado | Antes | Agora |
|---|---|---|
| Sessão encerrada valia nos outros nós | Cada nó guarda em memória por 30 s as sessões validadas, as chaves de API e os donos de execução; sair, revogar sessões, desativar um usuário, mudar o papel ou revogar uma chave limpava só a memória do nó que fez a mudança — os outros aceitavam a credencial antiga até a cópia expirar (e uma sessão apagada por SQL ou programa, em nenhum nó) | Gatilhos da migração 097 avisam todos os nós no COMMIT (`NOTIFY ana_session`): a sessão encerrada sai da memória de cada nó (pelo hash), e uma mudança em quem o usuário é (papel, ativo, senha, tipo, parte, nome — não a hora do último acesso) ou numa chave de API limpa a memória inteira. Segurança (spec 001/011) e robustez com vários nós (spec 023) |

Revisto, sem mudança:
- **Saúde e alertas** (spec 019): a verificação de 10 s lê as regras e os silêncios do banco a cada volta, de
  propósito — um silêncio criado um instante antes vale na volta seguinte (a correção da corrida do bugfix 019);
  guardar em memória com aviso abriria de novo essa janela. Se o banco cai, as últimas regras conhecidas
  continuam valendo e as escritas esperam em ordem.
- **Verificações, conselheiro e estatística de SQL**: 5 min, 15 min e lote de 60 s — já espaçados e em lote.
- **Arquivos** (spec 016): o download lê e decifra em blocos (`stream_body`), memória limitada a um bloco por
  pedido; o envio segue o mesmo caminho.
- **Permissões, valores da empresa, programas, configurações**: ETS com `read_concurrency` e invalidação por
  `NOTIFY` em todos os nós (já existiam).
- **Alta disponibilidade** (spec 023): a drenagem espera as execuções em andamento num processo próprio; a
  liderança por trava consultiva; a sessão do banco indisponível responde "tente de novo" (503), nunca "saia"
  (401).

## Medição final

Suíte `baseline` da bateria do PR #50 (execução 46344283819), mesmo runner, antes = `dev` (b62b4df), depois = a
fase 3 inteira (T-062-08b e T-062-10 a 13):

| Medida | Antes | Depois | Diferença |
|---|---:|---:|---:|
| Fila de integração p50 (ms) | 8,5 | 6,7 | −21% |
| Fila de integração p95 (ms) | 13,4 | 8,9 | −34% |
| Execução p50 (ms) | 5,7 | 4,0 | −30% |
| Execução p95 (ms) | 80,6 | 79,1 | −2% |
| Chamada de conector p50 (ms) | 0,5 | 0,4 | −20% |
| Chamada de conector p95 (ms) | 1,6 | 0,5 | −69% |
| Carga: ações/s | 7,9 | 8,3 | +5% |
| Carga: pior p95 interativo (ms) | 89,1 | 78,0 | −12% |
| Memória do BEAM ociosa (MB) | 69,3 | 66,4 | −4% |
| Processos do BEAM ociosos | 176 | 177 | = |
| Banco ocioso: transações/s | 47,9 | 43,7 | −9% |

Nenhuma medida piorou além da oscilação do runner; os erros da carga (74 → 81) oscilam de uma rodada para outra
no mesmo runner e ficam dentro da tolerância da comparação. O banco ocioso ainda faz ~44
transações/s — o que sobra vem de outros subsistemas e fica para a revisão de escritas da spec 063 (fase 2).

A revisão também achou e corrigiu um erro antigo, que o agendador mais rápido expôs: a recuperação de execuções
perdidas (spec 018) tomava só `max_catchup + 1` datas vencidas e criava execuções a mais nas voltas seguintes;
agora toma todas numa volta e respeita `max_catchup`.
