# 081 — Telas declarativas: campos que dependem, conferência antes de rodar, faixas e acréscimos do cliente

Situação: fase 1 implementada (PR #64, 05/12/2026); fase 2 (T-081-08..10) em andamento (08/12/2026, antes da 072 fase 2,
que espera o e-CPF).

## Problema
Toda rotina declara seus parâmetros (`PARAMS`) e o Estúdio monta o formulário a partir deles: tipos, opções,
consultas que seguem outros campos, grupos, ajuda e variantes com campos fixos, travados e ocultos (spec 045). Isso
evita desenhar tela por posição, e a mesma declaração vale para a tela, a API, o agendador e o assistente.

Faltam quatro coisas que a pessoa sente no uso:

- **campo que depende de outro.** "Transportadora" só faz sentido quando a entrega é por transporte; "motivo" só é
  obrigatório quando a situação é "recusado". Hoje o campo aparece sempre e a regra fica dentro do programa — a
  pessoa só descobre depois de enviar;
- **conferência antes de rodar.** "Fim" antes de "início", valor negativo, código fora do padrão: o erro só vem
  depois do envio, às vezes depois de segundos de processamento, e cada rotina escreve a sua conferência;
- **faixas e listas num filtro.** Relatórios e rotinas em massa pedem "clientes de A até M, exceto o 120", "estes
  cinco produtos", "vencimento entre 01/12 e 15/12". Hoje um parâmetro recebe um valor só, e cada rotina inventa
  um texto separado por vírgulas;
- **acréscimo do cliente na tela do produto.** O cliente já acrescenta lógica (pontos de extensão, spec 009) e
  campos em clientes e produtos (spec 040), mas não acrescenta um campo ou uma seção num documento do produto —
  pedido, fatura, título, recebimento — sem copiar o programa.

## Decisões
- **D1 — Uma declaração, um efeito em todo lugar.** As regras novas ficam no próprio `PARAMS` (literal, conferido
  ao salvar) e são aplicadas **pelo runtime** antes de `main`, valendo igual para a tela, a API, o agendador, as
  variantes, as regras de automação e o assistente. A tela aplica as mesmas regras enquanto a pessoa digita, só
  para avisar cedo; quem decide é o runtime. Nenhuma tela guarda estado no servidor entre um envio e outro.
- **D2 — Condições no formato que já existe.** `show_when` e `required_when` usam a regra restrita do construtor de
  condições (spec 020, RF-020-14) — lista de regras ou `{any, except}`, sem código — sobre os outros parâmetros.
  Há três avaliadores (núcleo, Python, navegador); um único arquivo de casos é conferido pelos três na bateria.
- **D3 — Campo escondido não leva valor.** Quando `show_when` não vale, o valor recebido é descartado e o programa
  recebe o padrão (ou nada): um valor que ficou do preenchimento anterior nunca chega ao programa sem ser visto.
- **D4 — Limites declarados.** `min` e `max` (número, data, data e hora; valor fixo ou outro campo: `{"field":
  "start"}`), `min_length`, `max_length`, `pattern` (expressão regular inteira, tamanho limitado) e `message` com a
  frase para a pessoa. Erros dizem o campo pelo rótulo e o que fazer.
- **D5 — Conferência da própria rotina, só leitura.** Uma rotina pode declarar `check(**params)`, que devolve
  avisos e erros por campo. Roda **só lendo**: num ponto de salvamento sempre desfeito, com teto de 2 s por comando
  (`statement_timeout`); toda chamada que grava ou age fora (`sql_exec`, `send_email`, `schedule_job`…) é recusada
  na entrada (`CHECK_READ_ONLY`) e uma linha gravada por SQL comum é percebida e recusada (`CHECK_WRITES`). Roda
  quando a pessoa para de digitar (sem `main` e sem registro de execução) e de novo antes de `main`; erro impede a
  execução, aviso só informa e fica no registro.
- **D6 — Faixa como tipo.** Tipo `range`: valores, intervalos ("de… até…") e exceções, guardado como JSON e
  convertido pelo runtime numa condição SQL **com parâmetros** (`ana.range_sql`) — nunca texto colado na consulta.
  Na tela, uma linha de etiquetas: "valor", "de–até" e "exceto", com a consulta do campo (lookup) para escolher.
- **D7 — Acréscimos do cliente em documentos (fase 2).** Os campos do cliente (spec 040) passam a valer para os
  documentos do produto; o programa do cliente registrado num ponto de extensão (spec 009) os preenche e confere;
  a tela do produto mostra a seção "Campos da empresa" sem mudar o programa do produto, e uma atualização do produto
  os mantém.
- **D7a — Como a fase 2 funciona (detalhe de D7, 08/12/2026).**
  - Documentos: pedido de venda, ordem de compra, fatura de projeto, recebimento de compra e título. Os campos
    são definidos como os de clientes e itens (Cadastros → Configuração: nome, rótulo, tipo, opções,
    classificação) e guardados na coluna `custom` do documento.
  - Quem confere é o banco: um gatilho recusa campo inexistente, tipo errado e opção fora da lista, venha a
    gravação da tela, da API, de uma rotina ou de SQL comum. Um campo desativado guarda os valores antigos e não
    aceita novos.
  - Preenchimento: ao criar o documento, o programa do produto chama o ponto `before_fields_<documento>`
    (spec 009) com o documento e os campos atuais. O programa do cliente devolve `{"fields": {...}}` ou recusa
    (ana.Error), e a recusa desfaz a criação inteira. O título nasce de muitas rotinas; nele o ponto roda quando
    a pessoa salva a seção.
  - Campo de documento não é "obrigatório" pela definição: obrigatoriedade num documento depende do caso e é
    conferida pelo programa do cliente no ponto. Assim, um campo novo nunca trava as rotinas do produto.
  - Tela: o visualizador de documentos (spec 035) mostra a seção "Campos da empresa" com os valores e a ação
    "Alterar campos da empresa", que roda o mesmo ponto antes de gravar. O portal mostra só campos de
    classificação comum.
  - Atualização: os campos e os valores são dados do cliente, fora dos programas do produto; aceitar uma
    atualização (spec 028) não os toca.
- **D8 — Conferido ao salvar.** O verificador dos programas (spec 064) recusa condição sobre campo inexistente,
  dependência circular, `required_when` em campo já obrigatório, `pattern` que não compila ou longo demais, `min`
  maior que `max` e `check` que grava.

## Requisitos
- **RF-081-01** `show_when`/`required_when` em qualquer parâmetro, avaliados pelo runtime antes de `main` e pela
  tela ao vivo; campo escondido não é enviado nem recebido (D1–D3).
- **RF-081-02** Limites `min`, `max`, `min_length`, `max_length`, `pattern`, `message`, com referência a outro campo
  (D4); a tela mostra o erro no campo antes do envio.
- **RF-081-03** `check(**params)` opcional, só leitura, com tempo limite, chamado pela tela (com espera depois da
  digitação) e antes de `main`; resposta `{errors: [{field, message}], warnings: [...]}` (D5).
- **RF-081-04** Tipo `range` com valores, intervalos e exceções; `ana.range_sql(coluna, faixa, params)` devolve a
  condição e os parâmetros; etiquetas na tela; variantes e agendamentos guardam a faixa (D6).
- **RF-081-05** Verificador ao salvar (D8).
- **RF-081-06** O assistente (spec 052) e a API pública descrevem as regras: campo condicional e limites aparecem
  no esquema do parâmetro.
- **RF-081-07** (fase 2) Campos da empresa em documentos, preenchidos e conferidos por ponto de extensão, mostrados
  na tela do produto e mantidos na atualização (D7).
- **RNF-081-01** Custo do runtime: < 1 ms por execução sem `check`; `check` com teto de 2 s e transação somente
  leitura; a tela não chama `check` mais de uma vez por pausa de digitação.
- **RNF-081-02** Acessibilidade: campo que aparece ou some avisa o leitor de tela; erro ligado ao campo
  (`aria-describedby`) e anunciado.

## Critérios de aceite
- **CA-081-01** Uma rotina com "entrega" e "transportadora" (`show_when` entrega = transporte): pela API, enviar
  transportadora com entrega = retirada faz o programa receber nada nesse campo; com entrega = transporte e
  `required_when`, faltar a transportadora é recusado com a frase do campo — igual na tela, na API e no agendador.
- **CA-081-02** "fim" com `min: {"field": "start"}`: fim antes do início é recusado pelo runtime com o rótulo dos
  dois campos; a tela mostra o erro antes do envio.
- **CA-081-03** `check` que tenta gravar falha pelo banco (somente leitura) e a rotina não roda; `check` que avisa
  mostra o aviso e deixa rodar; `check` lento é cortado no teto.
- **CA-081-04** Faixa "A–M, exceto 120, mais 900" vira uma condição SQL com parâmetros que devolve exatamente as
  linhas esperadas; texto malicioso na faixa não muda a consulta.
- **CA-081-05** Os três avaliadores de condição dão o mesmo resultado em todos os casos do arquivo comum.
- **CA-081-06** Salvar um programa com condição sobre campo inexistente, ciclo ou `pattern` inválido é recusado com
  a linha e o motivo.
- **CA-081-07** (fase 2) Um campo da empresa num pedido de venda, preenchido por um programa do cliente, aparece na
  tela do pedido e continua lá depois de aceitar uma atualização do produto.
