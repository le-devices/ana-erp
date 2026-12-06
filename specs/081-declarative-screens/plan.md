# 081 — Plano

## Fases
- **Fase 1 — regras declaradas** (T-081-01..07): campos que dependem, limites, conferência só leitura, faixa,
  verificador ao salvar, esquema para o assistente e a API, aplicação nas rotinas do produto.
- **Fase 2 — acréscimos do cliente** (T-081-08..10): campos da empresa em documentos, preenchidos por ponto de
  extensão, seção na tela do produto, mantidos na atualização.

## Lições aplicadas (P22)
- L-005: a tela lê a forma real da resposta de `check`; o smoke usa a resposta real.
- L-002: erros com "CÓDIGO: mensagem" — `PARAM_HIDDEN` não existe (descartar não é erro); `INVALID_PARAMETER` com o
  rótulo do campo.
- L-013/L-020: a regra de quem decide é uma só (o runtime); a tela só antecipa.
- L-019: `check` tem teto de tempo; nunca trabalho sem limite dentro da requisição.

## Runtime (Python, `ana_runtime.validate_params`)
Ordem, uma passada sobre a declaração:
1. converter os tipos (como hoje);
2. avaliar `show_when` com os valores já convertidos; escondido → descarta o valor recebido e usa o padrão;
3. obrigatório: `required` ou `required_when` verdadeiro;
4. limites (`min`/`max` fixos ou `{"field"}`, comprimentos, `pattern` com `re.fullmatch`, padrão de até 200
   caracteres compilado uma vez por processo);
5. opções (como hoje).
O avaliador de condições do runtime é uma cópia pequena de `util.conditions.holds` (o runtime não importa
bibliotecas do cliente); o arquivo `tests/fixtures/conditions_cases.json` confere runtime, `util.conditions`,
`ana_flows:condition/2` e o navegador.

`check`: depois de `validate_params`, se o módulo tem `check`, o runtime pede ao núcleo uma transação somente
leitura (`SET TRANSACTION READ ONLY`) e um teto de 2 s, chama `check(**params)` e lê `{errors, warnings}`. Erros →
`ParamError` com o primeiro erro e a lista em `data`; avisos → evento `warnings` na execução. Rota nova
`POST /api/programs/:name/check` roda só `validate_params` + `check` (sem `main`), com as mesmas permissões de
executar, e não cria execução no registro (é leitura).

Faixa: tipo `range` → `{"include": [v | {"from": a, "to": b}], "exclude": [...]}` (também lista simples = valores).
`ana.range_sql(column, value, params)` acrescenta os valores a `params` e devolve o texto com `$n`; coluna validada
como identificador simples (`^[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)?$`).

## Tela (Estúdio, `runner.js`)
- avaliador `AnaConditions.holds` (mesma regra), reavaliado a cada mudança; campo escondido some com
  `hidden` + aviso para leitor de tela; não é enviado;
- limites viram atributos nativos (`min`, `max`, `minlength`, `maxlength`, `pattern`) e mensagem em
  `aria-describedby`; referência a outro campo reavaliada quando ele muda;
- `check`: espera de 600 ms depois da última digitação, cancela a anterior, mostra erros nos campos e avisos acima
  do botão; o botão continua habilitado (o runtime decide);
- faixa: componente de etiquetas com "valor", "de–até", "exceto", com a consulta (lookup) do campo.

## Verificador (spec 064, `lint_program`)
Regras novas: campo citado inexistente, ciclo entre `show_when`, `required_when` em campo `required`, `pattern`
inválido/longo, `min` > `max` fixos, `check` com escrita (mesmo detector de escrita da spec 056).

## Assistente e API (RF-081-06)
`ana_assistant` e a descrição da API pública passam `show_when`, `required_when` e limites no esquema do
parâmetro (texto em português na descrição; limites como `minimum`/`maximum`/`pattern` do JSON Schema).

## Aplicação nas rotinas do produto (T-081-07)
Rotinas com início/fim recebem `min: {"field": início}`; relatórios com filtro de cliente, produto ou documento
ganham faixa onde hoje há texto separado por vírgula; rotinas com campo que só vale numa escolha ganham
`show_when`. Lista no fim da tarefa, com o antes e o depois.

## Testes
- Integração: CA-081-01..04 e 06 com programas de teste; `check` só leitura; faixa contra linhas reais.
- Casos comuns (CA-081-05): runtime, biblioteca, núcleo (EUnit lendo o mesmo JSON) e navegador (Node + jsdom).
- Smoke do Estúdio: campo que aparece, erro antes do envio, etiquetas da faixa.
- Medida: custo de `validate_params` com e sem regras (RNF-081-01) na bateria.
