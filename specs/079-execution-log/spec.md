# 079 — Registro da execução

Situação: especificada (04/12/2026); plano em plan.md e tarefas em tasks.md (05/12/2026); fase 1 (T-079-01..06) implementada e integrada em 05/12/2026 (PR #61); fase 2 (T-079-07..09) na fila.

## Problema
Um programa conta o que fez com `ana.log(mensagem, nível)`. Hoje o núcleo
achata essas mensagens no texto de saída da execução, uma linha
`[nível] mensagem` cada (`ana_execution:record_output/2`). Por isso:

- não dá para **filtrar** uma execução pelas mensagens de erro ou de aviso, nem
  **contar** quantas houve de cada nível;
- a lista de execuções (Auditoria → Execuções, histórico das rotinas
  agendadas, esteiras) não mostra **quais terminaram com aviso ou erro**: uma
  rotina noturna que importou 980 de 1.000 registros parece igual a uma que
  importou todos;
- a mensagem não diz **a que documento** se refere (a NF-e de chave tal, o
  pedido tal, a linha tal do arquivo), então ninguém chega da mensagem ao
  documento nem do documento às mensagens que falam dele;
- o resumo do lote ("processados: N, com êxito: M") é só mais uma linha de
  texto.

Com as rotinas em segundo plano crescendo (canal com o governo, documentos
fiscais, importações, conciliação, uso simulado), o registro da execução vira
a primeira tela de quem pergunta "o que aconteceu esta noite?".

## Decisões
- **D1 — Mensagem estruturada.** `ana.log` passa a aceitar, além do texto e
  do nível, o **objeto** e a **chave** do documento a que se refere
  (`ana.log("Rejeitada: 225", "erro", objeto="nfe", chave="3526…")`) e um
  **detalhe** opcional (dicionário pequeno). Níveis: `erro`, `aviso`,
  `sucesso`, `info` (os nomes antigos em inglês continuam aceitos). A
  chamada antiga, só com texto e nível, segue valendo.
- **D2 — Resumo do lote.** `ana.log_summary(processados=N, com_exito=M,
  ...)` grava as contagens finais da execução. A tela destaca o resumo.
- **D3 — Guardado por execução, com teto.** As mensagens ficam numa tabela
  própria ligada à execução, com um teto de mensagens por execução e de
  bytes por mensagem (o excesso vira uma contagem "mais N mensagens"). A
  gravação é **em lote no fim** (ou a cada bloco), nunca uma escrita por
  mensagem: o orçamento de escrita da spec 063 é medido na bateria. A
  retenção segue a das execuções (spec de retenção).
- **D4 — Pior nível na lista.** A execução guarda as contagens por nível e
  o pior nível, para listar sem ler as mensagens. Auditoria → Execuções, o
  histórico das rotinas agendadas e as esteiras mostram o ícone do pior nível
  e as contagens.
- **D5 — Contadores que filtram.** Na tela da execução, a faixa
  "erro N · aviso N · sucesso N · info N" mostra as contagens e cada contador
  filtra a lista de mensagens por aquele nível. Ícone **e** texto, nunca só a
  cor.
- **D6 — Do documento às mensagens.** Uma mensagem com objeto e chave abre
  o documento (navegação da spec 035); o documento mostra "mensagens das
  execuções" que falam dele.
- **D7 — Detalhes técnicos sob demanda.** Um botão "Detalhes técnicos" mostra
  tempo de resposta, tempo no programa, chamadas ao banco, nó, versão do
  programa e variante usada — fora da tela principal.
- **D8 — Quem vê.** As mensagens seguem a permissão da execução: o dono, os
  administradores e quem tem acesso ao programa; a chave do documento segue
  a permissão por dado.

## Requisitos
- **RF-079-01** — `ana.log` com objeto, chave e detalhe; níveis `erro`,
  `aviso`, `sucesso`, `info`; compatível com a chamada atual.
- **RF-079-02** — `ana.log_summary` com contagens nomeadas.
- **RF-079-03** — Mensagens guardadas por execução, com tetos e gravação em
  lote; contagens por nível e pior nível na execução.
- **RF-079-04** — Lista de execuções (Auditoria, rotinas agendadas, esteiras)
  com o pior nível e as contagens, e filtro "só com erro ou aviso".
- **RF-079-05** — Tela da execução com o resumo, os contadores que filtram e
  as mensagens; mensagem com documento abre o documento.
- **RF-079-06** — No documento, as mensagens das execuções que falam dele.
- **RF-079-07** — Detalhes técnicos sob demanda.
- **RF-079-08** — As rotinas do produto que rodam em lote passam a usar o
  registro estruturado (governo, legislação vigiada, conciliação, importações,
  uso simulado).

## Critérios de aceite
- **CA-079-01** — Uma rotina que grava 1 erro, 3 avisos e o resumo aparece na
  lista de execuções com o ícone de erro e as contagens; o contador "aviso"
  mostra só os 3 avisos.
- **CA-079-02** — Uma execução que emite mais mensagens que o teto guarda o
  teto e a contagem do excesso; a escrita medida fica dentro do orçamento da
  spec 063.
- **CA-079-03** — Uma mensagem com objeto e chave abre o documento, e o
  documento lista a mensagem.
- **CA-079-04** — Programas antigos, que chamam `ana.log(texto, nível)`,
  continuam funcionando sem mudança.
- **CA-079-05** — Quem não tem acesso à execução ou ao documento não vê as
  mensagens.
