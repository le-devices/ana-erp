# 059 — Plano

A nota é um documento do ANA (esquema `fiscal`) montado pelos programas Python a partir da fatura. Quem assina,
transmite, consulta antes de repetir e guarda é o canal da spec 072 (núcleo Erlang). Este plano não cria outro
caminho até o órgão: cada leiaute novo é um **perfil de mensagem** do canal mais um **montador** do documento.

## Fases

| Fase | O quê | Tarefas | Depende de |
|---|---|---|---|
| **1** | NFS-e do padrão nacional, ponta a ponta contra o simulador | T-059-01..04, a parte da NFS-e das T-059-09 e 13 | 072 fase 1 (feita), 049 fase 1 (feita) |
| **1h** | Homologação real da NFS-e (CA-059-01 no ambiente de produção restrita) | T-059-11 para a NFS-e | certificado ICP-Brasil (o e-CPF da 072 fase 2, T-072-13) |
| **2** | NF-e modelo 55, eventos e contingência | T-059-05..07 | 049 fase 2 (feita), pacotes de leiaute da 072 (T-072-04, 05) |
| **3** | NFC-e, notas e CT-e de entrada, reforma tributária, painel completo, uso simulado | T-059-08, 10, 12, 13, 14 | fase 2 |

A fase 1 é inteira testável no CI, como a 072 fase 1: certificados gerados na hora do teste e o simulador local
(`tests/integration/gov_sim.py`) respondendo como a Sefin Nacional. Ela não depende do certificado real; só a
homologação (fase 1h) depende.

## O que a fonte oficial diz (conferido em 22/12/2026)

Do manual dos contribuintes da API do Emissor Público Nacional (v1.2), com a documentação de produção restrita de
dezembro de 2026:
- `POST /nfse` gera a NFS-e de forma **síncrona** a partir da DPS. Rejeita com o motivo, ou devolve o XML da NFS-e.
  Uma DPS que traz a chave de uma NFS-e a substituir gera também o evento de cancelamento por substituição;
- `GET /nfse/{chaveAcesso}` consulta a NFS-e;
- `GET /dps/{id}` devolve a chave da NFS-e gerada por uma DPS, se quem consulta for prestador, tomador ou
  intermediário. `HEAD /dps/{id}` diz só se foi gerada. É a **consulta antes de repetir** do canal (CA-072-01);
- o id da DPS é "DPS" + município emissor (7) + tipo de inscrição (1) + CNPJ, ou CPF com zeros à esquerda (14) +
  série (5) + número (15): 45 posições;
- `POST /nfse/{chaveAcesso}/eventos` registra eventos (cancelamento e outros). `GET` na mesma rota os consulta;
- as mensagens da API são JSON, e o documento é XML assinado por quem o emite;
- a conexão é identificada pelo certificado digital, também em produção restrita: sem certificado ICP-Brasil não há
  homologação real (por isso a fase 1h).

Os nomes exatos dos campos JSON, os códigos de rejeição e o leiaute da DPS (versão, grupos, regras) estão no Swagger de
produção restrita (`adn.producaorestrita.nfse.gov.br/contribuintes/docs`), no Anexo I (DPS e NFS-e), no Anexo II
(eventos) e nos esquemas XSD. Eles entram como **dados** no pacote do leiaute (T-072-04), nunca no código (P21). A
etapa 2 conferiria esses dados contra o Swagger, mas a documentação de produção restrita recusou a leitura automática
(403 e falha de TLS, 22/12/2026). Por isso os nomes dos campos JSON e os códigos de "DPS já convertida" ficaram como
**dados do serviço** (`gov.service.options`: `fields`, `duplicate_codes`, `nfse_url`), com os nomes do manual como
padrão. A homologação real (fase 1h) confere e, se precisar, corrige por dado, sem mudar código.

## Fase 1 em etapas (uma PR cada)

### Etapa 1 — Documento fiscal, série e numeração (T-059-01, RF-059-06, D6, CA-059-06)

Migração `fiscal`:
- `fiscal.series`: empresa, estabelecimento (CNPJ ou CPF do emitente), modelo (`nfse`, `nfe`, `nfce`), série, próximo
  número e ambiente (`test`, `production`);
- `fiscal.document`:
  - modelo, série e número, emitente, destinatário (`party_id`), origem (o tipo e a chave do documento da spec 035,
    como `field_invoice`/`OS-12`), valor e data;
  - `status` (a resposta do órgão: `draft`, `queued`, `authorized`, `rejected`, `cancelled`, `denied`, e `voided`
    para o número inutilizado), código e
    motivo do último retorno, chave de acesso, protocolo e `transmission_id` (a comunicação fica na
    `gov.transmission` e é lida de lá, sem cópia — D11);
- `fiscal.document_event`: a linha do tempo (envio, retorno, cancelamento, correção), com hora, quem, código e
  descrição em termos de negócio. Só acréscimo: um gatilho recusa `UPDATE` e `DELETE` dentro da guarda legal
  (CA-059-10), como a `gov.archive`.

**Numeração no banco.** `fiscal.next_number(series)` faz `UPDATE … SET next = next + 1 RETURNING` na transação da
emissão:
- dois nós na mesma série esperam a trava da linha e nunca repetem o número (CA-059-06);
- se a emissão desfaz, o número volta junto, e não fica buraco;
- um documento numerado nunca é apagado: o abandonado vira `voided`, que é a inutilização na NF-e (fase 2). Na NFS-e
  nacional não há inutilização: a DPS rejeitada é corrigida e reenviada com o mesmo número.

**Teste:** 2 × 200 numerações em paralelo por duas conexões, sem repetição nem buraco.

### Etapa 2 — Perfil NFS-e nacional no canal (072) e simulador

- `gov.service.profile` aceita `nfse_rest`. O módulo `ana_gov_nfse` monta as requisições como o `ana_gov_nfe` faz para
  o SOAP:
  - envio: `POST /nfse` com a DPS assinada, comprimida e em base64 no JSON;
  - consulta: `GET /dps/{id}` e depois `GET /nfse/{chave}`;
  - estado do serviço: a consulta de parâmetros do convênio do município (`GET /parametros_municipais/{cMun}/convenio`);
- o `ana_gov_worker` escolhe o módulo pelo perfil;
- o `ana_gov_http` ganha `GET` e `HEAD`;
- a assinatura usa o algoritmo do serviço (`sign_alg`) sobre o `infDPS`;
- o simulador ganha as mesmas rotas, com os cenários de sempre: autorizar, rejeitar com código, fora do ar e resposta
  perdida (a consulta por `/dps/{id}` acha a nota e não reenvia).

**Testes:** integração contra o simulador, nos mesmos moldes da `TestGovernmentChannel`, e EUnit do montador de
requisições.

**Feito (22/12/2026):** migração 120 (`profile` aceita `nfse_rest`), `ana_gov_nfse`, `ana_gov_http:request/6` (GET e
HEAD), o worker escolhe o módulo pelo perfil (`http/3` e `answer/4` iguais nos dois perfis; a consulta da NFS-e segue em
dois passos: a DPS dá a chave e a chave dá a nota), as opções do serviço gravadas pela administração, e o simulador com
as rotas `/sefin/...`. A resposta HTTP 503 no envio vira "sem resposta": consulta pela DPS e só reenvia se a Sefin não
a conhece. O que se guarda como resposta é o XML da NFS-e, não o JSON. Os códigos de rejeição do simulador são dele
(`SIM…`), nunca os da Sefin.

### Etapa 3 — DPS a partir das faturas de serviço (T-059-02, RF-059-01, 02, D1, D2)

- Programa de biblioteca `fiscal.nfse`. Monta a DPS a partir de:
  - a fatura da OS (`field.invoice_orders`), do projeto (`projects.invoice_project`) e a de venda de serviços
    (`sales.invoice_order`);
  - os impostos já calculados e gravados pelo motor (`tax.calculation` do documento, spec 049, RF-049-11): ISS,
    retenções e Simples, sem recalcular;
  - o prestador (empresa e estabelecimento, inscrição municipal) e o tomador (cadastro fiscal da spec 043);
  - o serviço: código de tributação nacional, NBS e município de incidência, dos atributos fiscais do item (spec 049).
- **Pendências antes de faturar** (T-059-04): o que falta no cadastro (inscrição municipal, código do serviço,
  endereço do tomador) é recusado com a mensagem e o link para o cadastro, antes de numerar.
- **Teste:** cada origem gera uma DPS que passa no esquema do pacote, com os valores dos casos de teste do motor.

**Feito (22/12/2026):**
- **Montador.** Biblioteca `fiscal.nfse`. Lê:
  - as linhas de serviço da fatura (as peças e mercadorias ficam para a NF-e);
  - o cálculo gravado da parte `service_sale` (o mais recente, porque um pedido refaturado guarda os antigos);
  - o cadastro da empresa, da série e do tomador;
  - os atributos fiscais.
- **Leiaute como dado.** O pacote `fiscal.nfse_layout` traz os elementos, a ordem, os formatos, os limites, as
  condições ("quando", "a menos que", "padrão") e, para cada fato, o rótulo e o lugar de correção. O montador não
  escreve nenhum elemento nem nomeia nenhum tributo, e um teste confere isso (P21). A vigência do pacote numa tabela
  continua na T-072-04.
- **Tributo no leiaute.** Coluna `tax.tax.layout_code` (migração 121), com os valores iss, irrf, pis, cofins, csll,
  inss e simples. Vem do pacote de regras (`br_services` 2026.12.1), do cadastro do tributo (`tax.save_tax`) e do ISS
  criado pela alíquota do projeto. Dois tributos com o mesmo código somam.
- **Código do serviço.** Os atributos `national_service_code` (código de tributação nacional, 6 dígitos) e `nbs`
  valem para item, contrato e empresa. A busca segue essa ordem: primeiro o item, depois o contrato, por fim a
  empresa. Itens com códigos diferentes na mesma fatura viram pendência, porque uma NFS-e leva um serviço.
- **Pendências (T-059-04).** Cada uma vem com a rotina que corrige:
  - o tomador abre `base.save_party`;
  - o código abre `tax.set_attribute` no item, no contrato ou na empresa;
  - a série abre `fiscal.save_series`;
  - a inscrição municipal da empresa aponta para "Administração → Empresa", porque ainda não há rotina para isso.

  O tomador no exterior também é pendência, porque a NFS-e de exportação vem depois. O endereço do tomador não
  entrou como pendência: para um tomador no Brasil, o leiaute nacional o trata como opcional. Se a homologação
  (fase 1h) mostrar o contrário, basta marcá-lo como obrigatório no pacote, sem mudar o programa.
- **Rotina `fiscal.dps_check`.** É só leitura e está na visita de consultas da simulação. Mostra o que vai na DPS e
  o que falta, sem reservar número: o número exibido é o próximo da série.

### Etapa 4 — Faturar e emitir num passo (T-059-03, RF-059-03, D3, RNF-059-02)

- **Política.** Liga por operação (`fiscal.policy`: tipo de documento de origem → modelo e série). Desligada, faturar
  continua como hoje.
- **Ligada, a fatura nasce retida.** Os títulos são gravados com `fiscal_hold`: não são cobrados, não vão ao portal e
  não entram na identificação de recebimentos (spec 080). A nota vai para a fila do canal na mesma transação
  (`ana.gov.submit`).
- **Autorizada.** Um gatilho na `gov.transmission` atualiza o `fiscal.document` e solta a retenção dos títulos, na
  mesma transação em que o resultado é gravado (D3: pelo banco, nunca por conciliação depois). A cobrança e o e-mail
  seguem pelo `on_result`, que só lê.
- **Rejeitada.** A fatura fica "aguardando autorização", com o motivo e a correção ao lado. Corrigido o cadastro, a
  mesma DPS (mesmo número) é montada de novo e reenviada. Desistir é cancelar a fatura pelo caminho de hoje, e a
  retenção impede baixa em duplicidade.
- **Teste:** com a política ligada, autorizada solta e rejeitada segura. Também a invariante (RNF-059-02): nenhum
  título solto sem nota autorizada, e nenhuma nota autorizada com fatura cancelada.

**Feito (22/12/2026).**

- **Política e emissão.** `fiscal.policy` liga por tipo de fatura (projeto, OS, venda) a série da NFS-e e o serviço do
  canal; `fiscal.save_policy` liga e confere série ativa e serviço ativo, e a tela das séries mostra o que emite. Os três
  faturamentos chamam `fiscal.emission.on_invoice` na própria transação: numera, monta a DPS, põe na fila do canal e
  retém os títulos. Uma pendência recusa o faturamento inteiro, com a lista e onde corrigir, e o número volta. Fatura
  sem serviço (só mercadoria) não emite aqui: é a NF-e.
- **Pelo banco.** A resposta gravada na `gov.transmission` move o `fiscal.document` (autorizada, com a chave de 50
  posições; rejeitada ou falha, com o motivo) e a nota autorizada solta os títulos, na mesma transação. Título retido não
  é baixado, não é liberado sem nota autorizada e não é cobrado (gatilhos); fatura com nota na fila ou autorizada não é
  cancelada. Os caminhos automáticos (identificação de recebimentos, conciliação automática, compensação de créditos,
  portal) deixam o retido de fora; na liberação, os recebimentos parados que o título explica são lidos de novo, pela
  mesma regra do título novo (L-091).
- **Rejeitada.** O próprio banco abre a tarefa para quem faturou e para o grupo fiscal, com o motivo do órgão, a
  conferência e "Reenviar" (`fiscal.resend`: a mesma DPS, mesmo número). A tarefa fecha sozinha quando a nota sai de
  rejeitada. Desistir é cancelar a fatura: o número é inutilizado.
- **Cobrança.** Na venda com condição de pagamento por conector, a cobrança sai depois da autorização
  (`finance.charge_after_note`, pelo `on_result` do canal, como quem faturou).
- **Fica para a etapa 5:** o PDF da fatura continua indo à pasta do cliente no faturamento (é a fatura, não a nota); a
  DANFSE e o e-mail ao tomador vêm com a entrega. A simulação de uso não tem o canal com o governo (sem certificado nem
  órgão simulado): a emissão fica coberta pela bateria, contra o simulador da Sefin.

### Etapa 5 — DANFSE, guarda e entrega; prévia e painel mínimo (T-059-09 e 13, parte NFS-e; RF-059-07, 11)

- **XML.** O XML autorizado já fica na guarda legal pelo canal (`gov.archive`).
- **DANFSE.** É gerado pelo ANA (`util.pdf`), no leiaute da nota técnica do DANFSE, e guardado no repositório (spec
  016). Vai ao cliente por e-mail (spec 044) e aparece no portal (spec 037) e na navegação (spec 035).
- **Prévia na fatura.** Mostra "vai sair assim": serviço, ISS, retenções com a explicação do motor e pendências.
- **Painel "Notas" mínimo.** Situação do órgão e da comunicação lado a lado, linha do tempo e reenvio. O painel completo,
  com lote, assistente e filtros pela chave, é da fase 3.
- **Teste:** e-mail no servidor de teste com o PDF, portal do cliente e verificador da spec 050.

**Feito, etapa 5a (22/12/2026): DANFSE, guarda e entrega.** A etapa 5 foi dividida: 5a, a entrega; 5b, a prévia na
fatura e o painel mínimo.
- **Quem entrega.** A autorização acorda a entrega depois do COMMIT (gatilho `fiscal.wake_delivery`, tópico `fiscal`).
  O núcleo (`ana_fiscal_delivery`, no líder) roda `fiscal.deliver` como o robô `system` até não sobrar nota. O
  trabalhador é o mesmo dos recebimentos parados, generalizado em `ana_followup`: tópico, programa, consulta de
  pendentes, rodadas e cronômetro de segurança.
- **O que entrega.** O XML autorizado sai da guarda legal (o que o órgão devolveu, comprimido). O DANFSE é desenhado a
  partir desse XML, nunca do cadastro de hoje (`fiscal.danfse`). Os blocos, os rótulos e o endereço do QR Code são
  dados do pacote do leiaute (`DANFSE` em `fiscal.nfse_layout`, P21).
- **QR Code.** Codificador próprio, em Python puro (`util.qr`, ISO/IEC 18004), desenhado pelo `util.pdf` (`qr`). O
  teste decodifica o símbolo de forma independente (formato, máscara, blocos e Reed-Solomon por síndromes) e confere
  as capacidades publicadas. Onde houver OpenCV, ele também lê o símbolo; o QR impresso no PDF foi lido assim.
- **Para onde vai.**
  - DANFSE e XML vão para a pasta do cliente "Notas fiscais" (`ana.files.publish("fiscal", …)`); só as contas do
    portal daquele cliente alcançam essa pasta.
  - O tomador recebe os dois arquivos por e-mail, na transação da entrega (spec 044), no endereço que a nota traz ou,
    sem ele, no do cadastro.
  - Sem conector de e-mail padrão, ou com e-mail inválido, a nota é entregue só na pasta, e a linha do tempo diz por
    quê.
- **Falha.** A entrega que falha é tentada de novo pelo cronômetro de segurança (cerca de 5 minutos), até 3 vezes. A
  última falha vira tarefa do grupo fiscal, com a ação "Entregar de novo". A tarefa fecha sozinha quando a nota é
  entregue (`fiscal.close_delivery_task`). O limite de tentativas está no índice parcial, no trabalhador e no programa;
  um teste confere que os três batem.
- **Navegação e portal.**
  - `docs.view` ganhou o tipo "Nota fiscal": situação, chave, linha do tempo (só interna), DANFSE, XML, títulos e
    origem.
  - A fatura abre a sua nota e avisa quando o título está retido.
  - `files.my_invoices` lista as notas do cliente com DANFSE e XML.
  - `fiscal.note_file` abre os arquivos, também pela conta do portal, só para a própria empresa.
- **Teste.**
  - Na bateria (T-059-09), contra o simulador: a pasta e os nomes; o PDF lido da própria nota (chave, tomador, aviso de
    homologação); o XML; o e-mail na fila com os dois anexos.
  - Também na bateria: a navegação, o portal do cliente, a recusa a outra empresa, e as três falhas que viram tarefa e
    fecham com a nova entrega.
  - O e-mail é conferido na fila de saída; o envio pelo SMTP é coberto pela spec 044.

**Feito, etapa 5b (22/12/2026): prévia na fatura e painel mínimo.**
- **Prévia.** É o ensaio da fatura (spec 056): ensaiar o faturamento roda os mesmos passos da emissão, desfaz tudo e
  mostra "Vai sair assim".
  - Mostra o tomador, o serviço, os códigos, o valor, o número que a nota teria e cada imposto com a regra do motor
    que o produziu (`fiscal.nfse.rules_of`, lida da explicação do cálculo gravado).
  - Uma pendência no ensaio é a mesma recusa do faturamento, com onde corrigir.
  - O faturamento de verdade mostra a mesma tabela da nota enviada.
  - A exibição mora numa função só (`fiscal.nfse.show`), usada também por `fiscal.dps_check`.
- **Painel "Notas" mínimo (`fiscal.notes`).**
  - Uma linha por nota do período, com a situação no órgão e a da comunicação lado a lado, a última em termos de
    negócio.
  - Mostra também a entrega ao cliente e, na rejeitada, o motivo.
  - O que pede ação vem primeiro: a rejeitada com "Conferir" e "Reenviar"; a entrega que falhou de vez com
    "Entregar de novo".
  - Contadores do período e filtros: situação, "só as que pedem ação", tomador e número. O filtro é parâmetro de uma
    consulta fixa.
  - A linha abre a nota com a linha do tempo, que também ganhou as ações.
- **Fica para a fase 3:** lote, assistente, filtros pelas partes da chave, painel por estabelecimento e reenvio do
  e-mail.
- **Teste (bateria, T-059-04 e T-059-13).**
  - O ensaio mostra a nota, não deixa nota, número nem transmissão, e recusa a pendência.
  - O faturamento mostra a nota enviada.
  - O painel põe a rejeitada em "pedem ação" com as ações; reenviada, autorizada e entregue, ela sai de lá.

## Desempenho e escrita (RNF-059-01, RNF-059-03, spec 063)

| Operação | Meta | Medida em |
|---|---|---|
| Fatura de serviço → DPS na fila, parte do ANA | ≤ 300 ms no p95 com 50 itens | etapa 4 (`baseline` da bateria) |
| Escritas por NFS-e autorizada | 1 linha em `fiscal.document`; 2 eventos; 1 atualização de situação; 1 da série; o XML assinado e a resposta uma vez cada, comprimidos, na guarda | etapa 4, no orçamento por operação da spec 063 |
| Situação parada | nenhuma escrita: o estado só é gravado quando muda | etapa 4 |

## Segurança

- **Certificado.** O certificado nunca sai do núcleo (spec 072). O montador entrega XML sem assinatura.
- **Grupos de acesso.** Os programas `fiscal.*` ficam no grupo `fiscal`. Ver nota não dá acesso a emitir.
- **Dados pessoais.** O CPF do tomador pessoa física segue a máscara da spec 080 (D8) nas listas.
- **Rotinas.** As rotinas novas entram no inventário de segurança (spec 084) e no contrato (spec 085).

## Lições aplicadas (P22)

- **L-084.** Toda rotina nova que grava entra num cenário da simulação ou nas exceções com motivo, na mesma PR.
- **L-079.** As regras que existem no gatilho e no código são comparadas por teste.
- **L-011 e L-002.** Nomes reservados ficam fora das colunas. As regras do banco usam "CÓDIGO: mensagem".
- **L-001.** Datas e horas vão como `timestamptz`, no fuso da instalação.
