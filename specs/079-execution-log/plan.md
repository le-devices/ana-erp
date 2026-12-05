# 079 — Plano

## Fases
- **Fase 1 — o registro** (T-079-01..06): mensagens estruturadas no runtime, guardadas na própria linha da
  execução, contagens e pior nível, API, telas (rotina, painel inicial, Auditoria, agendamento) com os contadores
  que filtram e os detalhes técnicos sob demanda.
- **Fase 2 — documentos e rotinas do produto** (T-079-07..09): do documento às mensagens (D6) e as rotinas em lote
  do produto passando a usar o registro (RF-079-08).

## Onde as mensagens ficam (D3, spec 063)
A execução já é gravada **uma vez no fim** (`ana_execution:audit_end/5`, um `INSERT … ON CONFLICT`), com a saída em
texto (`output`). As mensagens vão **na mesma linha**, em colunas novas de `ana_system.execution`:

| coluna | tipo | conteúdo |
|---|---|---|
| `messages` | jsonb | lista `[{"level", "text", "object"?, "key"?, "detail"?, "at_ms"}]`, na ordem em que saíram |
| `level_counts` | jsonb | `{"error": n, "warning": n, "success": n, "info": n}` — contando também as que passaram do teto |
| `worst_level` | text | `error`, `warning`, `success`, `info` ou NULL (nenhuma mensagem); uma execução com status `error`/`timeout` conta como `error` |
| `summary` | jsonb | `[{"label", "value"}]` de `ana.log_summary`, na ordem dada |
| `doc_refs` | text[] | `objeto:chave` das mensagens que citam documento (fase 2 usa; a fase 1 já grava) |

Nenhuma tabela nova e **nenhuma escrita a mais**: só bytes a mais na linha que já é gravada, e só quando o programa
emite mensagens. Os mesmos prazos de guarda das execuções valem (Retenção, `retention_execution_days`).

Índices:
- `execution_attention_idx ON (program, started_at DESC) WHERE worst_level IN ('error', 'warning')` — parcial: só as
  execuções com aviso ou erro entram, para o filtro "só com erro ou aviso" (RF-079-04) não varrer o registro.
- `execution_doc_refs_idx USING gin (doc_refs) WHERE doc_refs IS NOT NULL` — parcial; criado na fase 2, medido antes.

Medição (CA-079-02): bytes de WAL por execução sem mensagens, com 10 e com o teto, antes × depois, no teste de escrita
da spec 063. Meta: execução sem mensagens igual a hoje; com 10 mensagens, só o tamanho delas.

## Tetos (RNF)
- 500 mensagens por execução; acima disso, só contadas (`level_counts` continua exato) e um aviso final "mais N
  mensagens não guardadas".
- 1.000 caracteres por texto; 2 KB por `detail` (JSON); 64 caracteres em `object`, 200 em `key`.
- 20 linhas de resumo.
- A saída em texto (`output`) continua igual (compatibilidade com quem a lê), com o mesmo teto de hoje.

## Runtime (RF-079-01, RF-079-02, CA-079-04)
- `ana.log(message, level="info", object=None, key=None, detail=None)`. Níveis aceitos: `error`/`erro`,
  `warning`/`warn`/`aviso`, `success`/`sucesso`, `info`; qualquer outro vira `info`. A chamada atual
  (`ana.log(texto)`, `ana.log(texto, "warning")`) continua igual — 67 programas a usam.
- `ana.log_summary({"Processados": 2, "Com êxito": 2})` ou `ana.log_summary(processados=2)`; chamada de novo,
  substitui.
- O evento `log` que já existe passa a levar `object`, `key`, `detail`; o novo evento `summary` leva as linhas. O
  núcleo (`record_output/2`) acumula, conta e aplica os tetos — o programa não consegue passar deles.

## API
- `GET /api/executions` e `GET /api/admin/audit/executions`: mais `worst_level` e `level_counts`; filtro
  `attention=1` (só erro ou aviso).
- `GET /api/executions/{id}` e o detalhe da Auditoria: mais `messages`, `summary`, `level_counts`.
- Permissão (D8): a mesma da execução hoje (dono ou administrador). Na fase 2, as mensagens no documento seguem a
  permissão do programa (quem pode executá-lo) e a permissão por dado do documento.

## Telas
- **Componente único** `AnaUI.executionLog(x)`: resumo em destaque, faixa de contadores
  "⛔ erro N · ⚠ aviso N · ✓ sucesso N · ℹ info N" (ícone e texto; cada um é um botão que filtra; clicar de novo
  mostra todas), lista de mensagens com ícone e nível por extenso, documento como link (fase 2), botão
  "Detalhes técnicos" (duração, tempo no programa, comandos SQL, linhas lidas, CPU, memória, nó, versão, variante).
- **Tela da rotina:** a saída ao vivo usa o mesmo ícone por nível; ao terminar, o bloco de registro aparece com os
  contadores; o histórico ganha a coluna do pior nível e abre o registro (hoje mostra o JSON cru).
- **Painel inicial** ("Minhas últimas execuções"), **Auditoria → Execuções** e **Agendamento → Histórico**: coluna do
  pior nível com as contagens; a Auditoria ganha o filtro "só com erro ou aviso".

## Testes
- Runtime (`tests/runtime`): níveis e sinônimos, compatibilidade da chamada antiga, resumo.
- EUnit: acumulação, contagens, tetos e pior nível em `ana_execution` (função pura).
- Integração: CA-079-01 (1 erro, 3 avisos, resumo; contador filtra pela API), CA-079-02 (teto e excesso contado;
  bytes de WAL), CA-079-04 (programa antigo), CA-079-05 (outro usuário não vê). Fase 2: CA-079-03.
- Estúdio: smoke da rotina com registro (contadores, filtro, detalhes técnicos) e da Auditoria com o filtro.
