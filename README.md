# ANA ERP

ERP com núcleo em **Erlang/OTP**, dados em **PostgreSQL** (com armazenamento
**colunar** para análise) e regras de negócio em **Python** — guardadas,
versionadas, executadas e **depuradas dentro do próprio ERP**, e chamáveis
remotamente por JSON-RPC. Software livre sob a **GNU AGPL-3.0** (spec 066), com
[permissão adicional para os programas do cliente](NOTICE) — programas próprios do
cliente (fora dos namespaces do produto) e os pontos de extensão não obrigam a abrir o
código; alterar os programas do produto, sim — e licença comercial, suporte, módulos premium e SaaS
oferecidos pelo titular (André Luis Pereira dos Santos; a LE Devices,
quando constituída).

**Licença:** [LICENSE](LICENSE) (AGPL-3.0-or-later) · [NOTICE](NOTICE) ·
[Como contribuir](CONTRIBUTING.md) e [Termo de contribuição](CLA.md) ·
[Segurança](SECURITY.md) · [Código de conduta](CODE_OF_CONDUCT.md) · [Marca](TRADEMARKS.md).

Desenvolvido com **Spec Driven Development**: tudo começa em
[`specs/`](specs/README.md). Código em inglês; telas e documentação em português.

```
┌────────── Navegador: Início · Operação · Desenvolvimento · Administração ──────────┐
└───────────────────────────────────────┬─────────────────────────────────────────────┘
                                        │ HTTP (cowboy) · JSON-RPC 2.0 · nó Erlang
┌───────────────────────────────────────▼─────────────────────────────────────────────┐
│ Núcleo Erlang/OTP supervisionado                                                    │
│  ana_execution: 1 processo por execução = 1 transação (Unidade de Trabalho)         │
│  limites efetivos (tempo, CPU, memória, SQL, linhas, concorrência, cotas)           │
│  pools: ana_db (dono) · ana_db_exec (login ana_exec, sem acesso ao interno)         │
└──────────────┬──────────────────────────────────────┬──────────────────────────────┘
               │ protocolo JSON {packet,4}            │
   processos Python isolados e pré-aquecidos    PostgreSQL 16 + Citus (colunar),
   (sem credenciais, rlimits por execução)      pg_prewarm, visões materializadas
```

## Subir

Requer Docker.

```bash
docker compose up -d --build
```

Abra <http://localhost:8080> e entre com `admin` / `admin`. O ambiente vem com
dados de demonstração (`ANA_DEMO=true`): comércio e o caso de P&D em
eletrônica/firmware (projeto `PRJ-001`). Em produção, defina `ANA_DEMO=false`,
`ANA_ADMIN_PASSWORD`, `ANA_DB_PASSWORD`, `POSTGRES_PASSWORD` e `ANA_TIMEZONE`.

## Linguagem visual "Linha ANA" (spec 029)

Identidade própria (logotipo, ícones em SVG, paleta, fonte do sistema),
inspirada em páginas analíticas de ERPs corporativos sem usar fonte, ícones,
temas ou marcas de terceiros. Barra superior compacta (conta, voltar, marca,
áreas como abas sempre visíveis, busca e avisos); cada rotina é uma página
analítica — faixa de cabeçalho com filtros em linha, indicadores como chips
de estado, gráficos lado a lado em cartões e tabelas em cartão com
"Título (N)" e exportação; início em blocos. Tema claro e escuro, sem
rolagem horizontal no celular.

Formulários (spec 031): cliente, depósito, OS, técnico, conta, condição etc.
são listas; linhas (itens de pedido, componentes, operações, faixas de frete,
lançamentos) são grades com "Adicionar linha"; datas e horas têm botão de
calendário/relógio e "hoje"/"agora"; números aceitam vírgula decimal. Todo
campo tem rótulo em português (verificado por teste).

## Áreas da interface (spec 020)

| Área | Para quem | O que tem |
|------|-----------|-----------|
| **Início** | todos | favoritos, rotinas recentes, minhas últimas execuções |
| **Operação** | todos | rotinas agrupadas por módulo (Cadastros, Vendas, Estoque, Projetos, Financeiro…), cada uma com formulário, resultado e histórico na mesma tela |
| **Desenvolvimento** | `developer`+ | programa com abas Código (editor + executar/depurar), Propriedades e limites, Versões, Execuções, Agendamentos; Dados (catálogo + console SQL) |
| **Administração** | `admin` | Pessoas e acesso (usuários, grupos, limites e cotas); Sistema (empresa, parâmetros, contas padrão, comandos, sistemas remotos); Operação do sistema (agendamento, monitor, consumo, auditoria) |

A barra **Ir para…** abre rotinas por comando (`hello`, `balance`, `logtime`),
programas, tabelas e seções administrativas. O endereço (`#/ops/projects/…`)
pode ser favoritado e compartilhado.

## Escrevendo um programa

```python
"""Total vendido por cliente no período."""

from ana_lib.util.format import money          # Biblioteca guardada no ERP

PARAMS = {                                      # validado antes de executar
    "start": {"type": "date", "required": True},
    "customer": {"type": "int"},
}


def main(start, customer=None):
    rows = ana.sql(
        "SELECT c.name, sum(o.total) AS total FROM sales.sales_order o "
        "JOIN base.party c ON c.id = o.customer_id "
        "WHERE o.order_date >= $1 AND ($2::int IS NULL OR c.id = $2) GROUP BY c.name",
        start, customer)
    ana.table([{**r, "total": money(r["total"])} for r in rows], title="Vendas")
    if not rows:
        raise ana.Error("NO_SALES", "nenhuma venda no período")   # desfaz tudo
    return rows
```

| API `ana` | |
|-----------|---|
| `sql`, `sql_one`, `sql_value`, `sql_exec`, `sql_batch` | SQL parametrizado (`$1…`), resultados tipados (`Decimal`, `date`…) |
| `call(program, **p)` | outro programa, mesma transação, isolado por savepoint |
| `parallel`, `map`, `spawn`/`gather` | partes em paralelo (cada uma com processo, transação, limites e auditoria próprios), resultados na ordem; modo atômico (tudo ou nada, two-phase commit) e instantâneo compartilhado |
| `remote(system, function, **p)` | programa exposto de um sistema remoto cadastrado |
| `savepoint()` | `with`: falha no bloco desfaz só o bloco |
| `log`, `table`, `print` | saída na tela e na auditoria |
| `metrics`, `board`, `gantt`, `tabs`, `actions` | indicadores, quadro, linha do tempo, abas e ações (próximo passo, formulário em linha) |
| `chart` | gráficos: linha, área, colunas, empilhadas, barras e rosca (paleta validada para daltonismo, legenda, dicas, tabela) |
| `context` | usuário, papel, execução, versão, origem |
| `Error(code, message, data)` | erro de negócio estruturado |
| `SqlError` | erro do banco (`sqlstate`); regra de gatilho que levanta `'CODIGO: mensagem'` (check_violation) chega a quem chamou com esse código |

Toda execução é **uma Unidade de Trabalho**: sucesso → COMMIT; erro, prazo
estourado ou parada → ROLLBACK. Depuração sempre desfaz, salvo se marcado
"confirmar gravações".

## Módulos de negócio entregues

- **Cadastros**: partes (clientes/fornecedores), itens (`goods` com estoque e
  `service` sem estoque), listagem `products`.
- **Estoque, Vendas, Financeiro**: pedido → faturamento atômico (baixa,
  título, partidas dobradas), balancete; contas parametrizáveis.
- **Projetos (P&D)**: perfis e valor-hora, colaboradores e custo-hora
  (confidencial), projetos com tarefas e equipe, apontamento com limite diário,
  aprovação que congela valores, despesas e materiais de protótipo (com baixa
  de estoque), marcos, fatura de serviço com imposto retido, cancelamento com
  estorno, painel orçado × realizado e extrato para o cliente.
- **Analítico**: visões materializadas e tabela fato **colunar**.
- **Centros de custo** (spec 027): cada lançamento de receita e despesa tem
  centro de custo (garantido no banco para qualquer programa), vindo do
  pedido, do depósito, do projeto ou do padrão da empresa; hierarquia com
  consolidação, orçamento × realizado, **rateio** de custos compartilhados
  (prévia, uma vez por mês), lançamento manual e resultado gerencial por
  centro com gráficos (`centros`); balancete filtrável por centro.
- **Suprimentos** (spec 013): catálogo de fornecimento (preço, prazo, lote,
  preferencial), solicitação de compra com **alçadas** por papel ou grupo
  (quem pede não aprova), ordens por fornecedor, recebimento parcial ou
  aceite de serviço numa só transação (estoque ou despesa do projeto,
  lançamento com centro de custo e título a pagar; o banco recusa receber
  acima da tolerância), sugestão de reposição por conjunto (saldo + em
  pedido − reservado), desempenho de fornecedores e confirmação de prazo
  exposta para integração. Tudo começa na bancada `compras`.

## Consultoria: projetos de clientes (spec 021)

Tudo de um projeto numa tela com abas (`proj PRJ-001` na barra Ir para):
visão geral com o **fluxo guiado** (proposta → aprovação → execução →
medições → faturamento → encerramento) e o próximo passo; **viabilidade**;
estrutura em fases e atividades com dependências (a partir de modelos);
**alocação de pessoal** por semana ou distribuída no período, com
capacidade (jornada, ausências, feriados), sobrealocação entre projetos e
sugestão de redistribuição; quadro do fluxo; linha do tempo com **caminho
crítico** e linha de base; andamento com valor agregado (IDP, IDC,
estimativa no término); mudanças de escopo com nova linha de base; riscos;
faturamento; relatórios de status agendáveis e sem custos para o cliente.

**Viabilidade e lucro**: desde a proposta, faturamento, impostos, custo
(pessoal pela alocação de cada pessoa, despesas previstas únicas ou mensais,
despesas gerais), lucro, margem e mês a mês — sempre nos cenários **base,
otimista e pessimista**, mais simulações e cenários salvos. A política de
margem da empresa classifica o projeto e exige justificativa para aprovar
abaixo da mínima. Em execução, o lucro previsto soma o realizado ao que
ainda está alocado. Custos e margens só para o gestor do projeto.

**Minha semana** (`semana`): o consultor vê suas atividades e alocação e
aponta horas ou atualiza o andamento ali mesmo. **Portfólio**
(`portfolio`) e **quadro de alocação** (`alocacao`) para a direção.

Os programas desenham com saídas ricas que qualquer programa pode usar:
`ana.metrics`, `ana.board`, `ana.gantt`, `ana.tabs`, `ana.actions` e ações
por linha em `ana.table` (abrir rotina com parâmetros, ou pedir campos e
executar na própria tela). O endereço `#/ops/<módulo>/<rotina>?param=valor`
abre e executa a rotina.

A **Operação** agrupa as rotinas por **área do negócio** (Vendas, Compras,
Estoque, Produção, Financeiro, Contabilidade, Processos…) e **categoria**
(declarada no programa: `# ana:category Financeiro/Conciliação bancária`).
Marque uma ou mais rotinas e use **Copiar para categoria…** para montar as
suas categorias (pessoais) — o administrador cria as **da empresa**, para
todos ou para grupos. A categoria guarda atalhos: a rotina continua uma só;
o atalho pode ter nome e parâmetros próprios. As categorias aparecem também
no **Início**, com arrastar para ordenar e mover.

O próximo passo do processo pode ser declarado no programa (spec 020):

```python
NEXT = [{"label": "Faturar este pedido", "program": "sales.invoice_order",
         "params": {"number": "{{result.number}}"}, "confirm": "Faturar o pedido {{result.number}}?"}]
```

e `ana.steps` mostra as etapas de um processo; `etapas` (`flows.guide`) faz
isso para venda, compra, atendimento e produção de qualquer documento.

## Execução paralela (spec 022)

```python
results = ana.map("finance.close_customer", [{"customer": c} for c in ids], max_workers=8)
total = sum(r["result"] for r in results if r["ok"])
```

Cada parte é uma execução própria com o mesmo usuário (processo Python,
transação, limites, auditoria ligada à principal). `mode="atomic"` confirma
todas as partes e a principal juntas ou nenhuma (two-phase commit, com
recuperação de transações preparadas órfãs na partida do nó);
`snapshot=True` dá a todas o mesmo instantâneo do banco; `fail_fast=True`
cancela as demais na primeira falha. O paralelismo é limitado por
`max_parallel_parts` (limites da spec 012); se a principal termina ou falha,
as partes são canceladas; em depuração, rodam uma por vez e são desfeitas
junto com a depuração.

## Agendamento de rotinas (spec 018)

Qualquer programa pode ser agendado com cron (fuso do cliente, só dias
úteis), intervalo, data única, calendário ("último dia útil", "n-ésimo dia
útil", com feriados) ou "após outra rotina" (recebendo o resultado dela).
Políticas de concorrência (pular, enfileirar, paralelo), execuções perdidas
(ignorar, uma vez, todas), novas tentativas com espera exponencial, janela de
horário, pausa automática e avisos de falha, atraso e duração anômala. Em
cluster, cada ocorrência roda exatamente uma vez e outro nó assume se o líder
cair.

## Usuários robô e dono de toda execução

Nada roda sem um dono: toda execução de programa (tela, RPC, agendamento,
chamadas aninhadas) e toda tarefa interna tem um usuário ativo responsável,
pessoa ou **robô**, garantido no banco. Robôs são contas não interativas
(sem senha, nunca `admin`) criadas em Administração → Usuários; servem de
"executar como" em rotinas agendadas e de chamador de integrações, com
**chaves de API** (exibidas uma vez, guardadas só como hash, com validade,
IPs permitidos, último uso e revogação). O que o próprio ERP dispara
(sementes, atualização do analítico) pertence ao robô interno `system` e
aparece em Auditoria → Tarefas internas.

```bash
curl -s -XPOST localhost:8080/rpc -H "Authorization: Bearer ana_rk_…" \
  -d '{"jsonrpc":"2.0","method":"demo.hello","params":{},"id":1}'
```

## Trilha de auditoria e retenção (spec 024)

Tudo o que pessoas e robôs fazem fica rastreável em Administração →
Auditoria: cada requisição (quem, como se autenticou, chave, IP, caminho,
status, duração; texto dos comandos do console SQL), logins, execuções (IP,
chave, nó, tempo, CPU, memória, SQL, stack trace Python e trace interno do
núcleo), tarefas internas e alterações administrativas. A ficha de cada
usuário abre a **trilha** dele numa linha do tempo. Em **Retenção** o
administrador define por quantos dias guardar cada categoria (com mínimos
que protegem a auditoria) e vê volume, espaço e expurgos; o expurgo roda todo
dia, em lotes, uma vez por cluster.

## Amigo de SSD (spec 025)

O ERP evita escrita desnecessária: o analítico só recalcula se as vendas ou o
estoque mudaram; acessos são gravados em lote e particionados por dia
(expurgo descarta partições inteiras); execuções curtas geram uma única
escrita; atualizações frequentes não reescrevem índices; sessões e caches
ficam fora do WAL ou em memória; o PostgreSQL usa WAL comprimido e
checkpoints espaçados; logs de contêiner têm rotação. `fsync` e
`full_page_writes` continuam ligados. Na implantação, recomenda-se montar o
disco de dados com `noatime`, manter o TRIM periódico (`systemctl enable
--now fstrim.timer`), não usar swap no SSD de dados e acompanhar o desgaste
(`smartctl -a` / `nvme smart-log`).

## Chamada remota

```bash
TOKEN=$(curl -s -XPOST localhost:8080/api/session -d '{"username":"admin","password":"admin"}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
curl -s -XPOST localhost:8080/rpc -H "Authorization: Bearer $TOKEN" \
  -d '{"jsonrpc":"2.0","method":"projects.log_time","params":{"project":"PRJ-001","task":"4","hours":2,"description":"Driver do rádio"},"id":1}'
```

```python
from ana_client import Ana, AnaRemoteError      # clients/python/ana_client.py
ana = Ana("http://localhost:8080").login("admin", "admin")
order = ana.call("sales.create_order", customer=1, items=[{"product": "CAFE-500", "quantity": 2}])
```

## Segurança, robustez e performance

| | Como |
|---|---|
| Isolamento | cada execução num processo Python próprio: ambiente limpo, sem credenciais, `python -I -S`, sem fork |
| Governança (spec 012) | limites por programa, papel e grupo, sempre abaixo de tetos globais: tempo, CPU (`ITIMER_PROF` + `RLIMIT_CPU`), memória (`RLIMIT_AS`), tempo por SQL, espera por trava, saída, linhas, comandos SQL, concorrência; cotas por usuário; medição de CPU/memória/SQL por execução e ranking de consumo |
| Menor privilégio | SQL de programas em conexões **autenticadas** como `ana_exec` (sem DDL, sem esquema interno; `RESET ROLE` não escala); console como `ana_read` somente leitura e sem custo-hora; núcleo sem superusuário |
| Dono | toda execução e tarefa interna tem um usuário ativo (pessoa ou robô); robôs autenticam por chave de API com hash, validade e IPs permitidos |
| Rastreabilidade | acessos, execuções, CPU e stack traces de pessoas e robôs; trilha por usuário; retenção configurável por categoria |
| Disco | amigo de SSD: escrita só do que mudou, em lote, partições descartáveis, HOT, WAL comprimido |
| Acesso | PBKDF2, sessões UNLOGGED, bloqueio de força bruta, troca de senha obrigatória, grupos de acesso com programas restritos, último admin protegido, auditoria de logins e de alterações |
| HTTP | CSP estrita sem CDN, `nosniff`, `DENY`, limite de corpo, token fora de cookies |
| Prazos e contrapressão | SQL em andamento é cancelado no servidor ao estourar o prazo; limite global de execuções → 503; cotas → 429 |
| Em memória | caches ETS (programas, parâmetros, sessões, perfis, statements preparados), processos Python pré-aquecidos (~10–15 ms por execução simples), PostgreSQL com `shared_buffers`/`work_mem` ajustáveis, `pg_prewarm` com aquecimento automático, JIT |
| Analítico | tabela fato colunar (Citus), visões materializadas com refresh concorrente, BRIN em datas |
| Fuso horário | `ANA_TIMEZONE` aplicado ao banco e aos programas ("hoje" é o do cliente) |

## Testes

```bash
make eunit             # núcleo Erlang
make dialyzer          # análise estática
make teste-runtime     # runtime Python, depurador e limites (sem banco)
make teste-integracao  # testes contra o ambiente, rastreados a CA-xxx-nn
make teste-trilhas     # trilhas de processo de ponta a ponta: conciliações de controle iguais antes e depois
make teste-estudio     # interface num DOM real (jsdom): áreas, rotina, depurador, administração
make teste-cluster     # dois nós: agendamento exatamente uma vez, troca de líder, erpc
make teste-pg-ha       # PostgreSQL primário + réplica: promoção com carga, console na réplica, primário antigo recusado
make teste-caos        # dois nós + HAProxy: programas que falham, nó derrubado, desligamento
                       # gracioso, atualização rolling, banco reiniciado, restauração a um instante
make licencas          # linhas SPDX em todo arquivo de código, licenças das dependências, credenciais
```

## Estrutura

```
specs/              especificações (constituição + specs com spec/plan/tasks)
src/                núcleo Erlang
priv/migrations/    SQL versionado          priv/demo/      dados de demonstração (ANA_DEMO)
priv/programs/      programas-semente       priv/python/    runtime isolado + depurador
priv/www/           interface (HTML/CSS/JS, sem dependências)
clients/python/     cliente JSON-RPC        tests/          runtime, integration, studio
```

## Observabilidade e desempenho do SQL (spec 019)

- **Desempenho do SQL** (Administração → Observabilidade): cada comando de
  cada programa é medido (tempo, linhas, linha do programa) e agregado; os
  lentos ganham plano (`EXPLAIN`, sem executar) e sugestão concreta, como o
  `CREATE INDEX CONCURRENTLY` com as colunas do filtro.
- **Análise do SQL do código** (aba Desempenho do programa): `SELECT *`,
  `LIKE '%…'`, função sobre coluna no filtro, `UPDATE`/`DELETE` sem `WHERE`,
  paginação por `OFFSET`, `NOT IN (SELECT…)`, SQL montado com valores
  recebidos (injeção) e SQL dentro de laço (N+1) — com a linha e a correção.
- **Dicas de otimização**: N+1 observado, varredura completa lenta,
  **crescimento** (a consulta rápida hoje que vai ficar lenta com a tabela
  crescendo, com projeção de 6 meses), FK sem índice, índice nunca usado,
  espaço morto, programa perto do limite, prazos estourados. Dispensar por
  30 dias ou sempre; resolvidas somem sozinhas.
- **Saúde e incidentes**: componentes verificados a cada 10 s, incidentes
  abertos/fechados automaticamente (inclusive com o banco fora), webhook
  de contingência opcional (`ANA_ALERT_WEBHOOK`).
- **E-mail (SMTP)**: conector de e-mail com TLS/STARTTLS verificado e senha no cofre; `ana.send_email`
  só envia se a execução confirmar, com modelo HTML escapado e anexos do repositório; novas tentativas,
  recusas permanentes em paradas; "Testar conexão" e "Enviar e-mail de teste".
- **Alertas**: regras sobre a saúde dos componentes e as métricas de cada nó
  (limiar, janela, gravidade), avisos no Estúdio e por conector de integração
  (webhook ou e-mail via gateway, com novas tentativas) e silêncios com motivo
  e prazo para manutenções.
- **Execução detalhada**: linha do tempo do SQL, quadros e variáveis do erro
  (só para desenvolvedores, nomes sensíveis mascarados) e **perfil** sob
  demanda ("Perfilar uma execução").
- **Métricas** em `/metrics` (Prometheus, autenticado) e logs JSON com
  `ANA_LOG_FORMAT=json`.

## Produção e capacidade (spec 014)

Bancada `producao`: estruturas em versões (componentes, perda, fantasmas; o
banco recusa ciclos), roteiros com recursos (máquina, bancada, linha,
pessoas; h/dia, eficiência, exceções, custo/h) e parâmetros de item (fazer
ou comprar, prazo, lote, segurança, custo padrão).

- **Planejamento de necessidades** (`mrp`): explode as estruturas nível a
  nível em lote, desconta saldo, ordens e compras em aberto e propõe ordens
  de produção e solicitações de compra com as datas deslocadas pelos
  prazos; idempotente por cenário; 10 mil itens × 5 níveis em ~2 s.
- **Ordem de produção**: liberar (reserva), requisitar (baixa, D produtos
  em elaboração), apontar horas (custo do recurso), entregar (entrada do
  acabado) e encerrar com custo real imutável e variação contra o padrão;
  ordem de protótipos de um projeto vira despesa do projeto.
- **Carga × capacidade** (`carga`) por recurso e semana, com sobrecarga e
  data sugerida por capacidade finita; **capacidade de serviços**
  (`capacidade`) por colaborador e perfil a partir da alocação dos projetos.

## Logística e serviços em campo (spec 015)

- **Logística** (bancada `expedicao`): transferências entre depósitos com
  trânsito e divergência registrada; expedição total ou parcial (separar,
  embalar, despachar, entregar ou voltar) com transportadora, rastreio e
  frete pela tabela (UF, peso); baixa do estoque no faturamento ou na
  expedição (`logistics.policy.stock_out_on`), frete cobrado vai à fatura;
  devoluções para o estoque ou a quarentena, com crédito ao cliente.
- **Campo** (bancada `campo`): ordem de serviço com prazo de SLA (por
  prioridade ou contrato do cliente), aberta também pelo cliente no portal;
  agenda sem sobreposição garantida no banco e respeitando ausências; rota do
  dia; apontamento de deslocamento e horas, peças do estoque do técnico,
  checklist e aceite — tudo idempotente pela chave do app; faturamento
  (horas × valor do perfil, deslocamento, peças) ou lançamento no projeto;
  indicadores (`sla`): SLA cumprido, atrasadas, resposta, horas em campo,
  visitas e retornos.

## Instalação em produção (spec 036)

Guia completo: [deploy/INSTALL.md](deploy/INSTALL.md) — servidor próprio,
VM em qualquer nuvem ou Kubernetes. Em resumo:

```bash
sudo ./deploy/install.sh --domain erp.empresa.com.br --email ti@empresa.com.br
sudo /opt/ana-erp/ana-ctl doctor
```

O instalador confere os requisitos, gera todas as senhas e chaves, sobe banco
(com arquivamento contínuo), dois nós e o proxy HTTPS, faz a primeira cópia e
agenda as cópias; o admin troca a senha inicial no primeiro acesso.
`ana-ctl upgrade --source <pacote novo>` atualiza nó a nó sem parar (e volta
atrás se falhar). O `docker-compose.yml` da raiz é o ambiente de
**desenvolvimento** (senhas de exemplo, dados de demonstração).

## Documentos navegáveis (spec 035)

Onde uma lista mostra um documento — faturas, pedidos, OS, solicitações e
ordens de compra, ordens de produção, expedições, transferências — a linha é
clicável (ou Enter pelo teclado) e abre o documento (`doc`): cabeçalho,
itens, valores, situação, histórico, documentos ligados (que também abrem) e
o próximo passo. No portal, o cliente abre só os próprios pedidos, faturas e
OS. A fatura de pedido ou de OS tem PDF (itens, parcelas, vencimentos e dados
de pagamento), gerado no faturamento e guardado na pasta "Faturas" do
cliente — o título e Minhas faturas abrem o PDF numa aba.

## Processos — BPM (spec 039)

A área **Processos** mostra o **mapa** da empresa (cadeias de valor →
processos → subprocessos) com dono, situação, casos abertos e atrasos. Cada
processo tem as abas:

- **Diagrama** — editor visual próprio (SVG): elementos com o significado da
  notação BPMN (início/fim, tarefa de pessoa, aprovação, tarefa automática
  que chama um programa do ERP, envio, regra, espera por tempo ou por fato
  do ERP, subprocesso, decisão, paralelo, inclusivo), raias por papel ou
  grupo, condições montadas sem código, validação enquanto se desenha,
  desfazer/refazer, teclado completo, zoom, alinhamento automático,
  exportação SVG/PNG/PDF e **BPMN 2.0** (importar e exportar). Seis
  **modelos prontos**: do pedido ao recebimento, da compra ao pagamento,
  atendimento em campo, produção, projeto de P&D com protótipo e fechamento
  do mês. Rascunho → publicada → aposentada.
- **Simulação** — chegadas, durações, caminhos, pessoas por raia e custo;
  prazo médio e de 90 %, custo por caso, vazão, ocupação e gargalo, com
  animação; cenários guardados lado a lado; **calibração** pelos casos reais.
- **Casos**, **Painel** (prazo × meta, vazão semanal, **mapa de calor** no
  diagrama), **Descoberta** (variantes reais, etapas puladas, retrabalho,
  ordem fora do modelo; criar um modelo da variante principal) e
  **Versões** (comparação visual, migração de casos).

O motor executa o processo publicado: casos começam sozinhos quando o
documento é criado (pedido, solicitação de compra, OS, ordem de produção,
projeto) ou manualmente; tarefas automáticas rodam como o robô do processo;
tarefas de pessoa aparecem em **Minhas tarefas** (também no Início e no
sino de avisos) com prazo em horas úteis, aviso e escalonamento; tarefas
podem concluir sozinhas quando o ERP registra o resultado. As **esteiras**
(spec 030) rodam no mesmo motor e aparecem no mapa.

## Cadastros (spec 040)

A área **Cadastros** reúne os dados mestres — clientes e fornecedores, itens,
depósitos, centros de custo, contas bancárias, condições de pagamento,
transportadoras, colaboradores, perfis, técnicos e recursos de produção —
todos com a **mesma lista** (busca enquanto digita, ativos/inativos,
exportar, desativar em lote) e a **mesma ficha** (abas, validação no campo,
Salvar só quando algo mudou, histórico campo a campo e onde o cadastro é
usado). Atalhos iguais em todos: `/` busca, `N` novo, `Ctrl+S` salva, `Esc`
volta.

- CPF/CNPJ conferido pelo dígito verificador e formatado — na tela, na API,
  na importação e pelo banco.
- Possível duplicado avisado antes de criar; o administrador **mescla**
  duplicados (move pedidos, títulos e demais referências).
- Desativar em vez de apagar; apagar só o que nunca foi usado.
- Campos sensíveis (preço, custo, limite de crédito, dados bancários) podem
  exigir **aprovação de outra pessoa** (Cadastros → Configuração).
- **Importar planilha** (CSV): prévia linha a linha, gravação só das linhas
  válidas; reimportar não duplica. Exportar gera o mesmo formato.
- **Qualidade dos cadastros**: incompletos, sem custo, sem fornecedor… com a
  lista para corrigir; a verificação periódica avisa.
- **Campos próprios** da empresa em clientes e itens, sem mudar o banco.
- API: `master.describe`, `master.search`, `master.get`, `master.save`,
  `master.lookup` e demais `master.*` (mesmas regras da tela).

## Processos integrados e conciliações (spec 038)

Princípio P17: um fato de negócio é registrado uma vez e gera, na mesma
transação, tudo o que dele decorre. O estoque tem **valor** (custo médio
ponderado móvel por item): cada movimentação informa só o motivo (compra,
venda, peça de OS, material de projeto, devolução, ajuste, perda, descarte,
produção, transferência) e o **banco** calcula o custo e faz o lançamento
contábil, por documento — inclusive o custo das mercadorias vendidas. Nenhum
caminho, nem SQL direto, cria movimentação sem lançamento; movimentação
gravada não se altera nem se apaga.

- **Inventário físico** (`contagem`): digite o contado, veja saldo,
  diferença e valor, confirme — sobras e faltas são lançadas sozinhas.
  `baixa_estoque` (perda/descarte) e `quarentena` (liberar ou descartar
  devoluções em inspeção).
- **Frete**: a transportadora é também fornecedor; o frete da expedição vira
  título a pagar e despesa; o frete cobrado do cliente vai para a receita de
  frete.
- **Conciliações** (`conciliacoes`): clientes, fornecedores, créditos de
  clientes, estoque, recebimentos a faturar, produtos em elaboração e
  documentos sem lançamento, cada um contra a contabilidade — verde quando
  bate; quando não, o detalhe mostra os documentos e os lançamentos manuais
  que explicam a diferença. A verificação periódica de integridade avisa o
  administrador na hora.
- **Fechamento** (`fechamento`, administrador): lançamentos com data até o
  mês fechado são recusados pelo banco; reabrir pede motivo e fica no
  histórico.
- **Baixas exatas**: o que entra no extrato ou no gateway baixa o título
  mais antigo primeiro; diferença dentro da tolerância (padrão R$ 1) vai para
  juros ou tarifa; pagar menos deixa um **título residual** (`/R`); pagar a
  mais vira **crédito** do cliente (ou adiantamento ao fornecedor). Créditos
  de devolução e de pagamento a mais **compensam sozinhos** os títulos em
  aberto do mesmo parceiro (`compensar`; política em
  `finance.settlement_policy`).
- **Extrato**: importar já concilia o que é certo; o saldo final (OFX ou
  informado) é conferido com a conta contábil; **regras do extrato**
  (`finance.statement_rules`) lançam tarifas, IOF e rendimentos; a
  transferência entre contas próprias é casada sozinha. Formatos: OFX,
  CNAB 240 (FEBRABAN, com o saldo final) e CSV — reconhecidos pelo conteúdo.
- **Extrato sem ninguém importar** (`extratos_fontes`): cada conta escolhe a
  fonte — **pasta de arquivos** (OFX ou CNAB 240 enviados por qualquer
  pessoa ou sistema à pasta `/Extratos/<conta>` da área Arquivos; cada
  arquivo é lido uma vez, arquivo com defeito fica registrado com o motivo)
  ou **API do banco** (conector da spec 017 + programa adaptador; o genérico
  lê JSON ou OFX, e cada banco pode ter o seu). A rotina `extratos.buscar`
  (de hora em hora nos dias úteis, nasce desligada) ou "Buscar agora" lê
  todas as fontes e concilia.
- **Gateway**: a cobrança paga fica em "valores a receber do gateway" (líquido
  da tarifa) até o **repasse** aparecer no extrato, que é casado sozinho.
- **Cancelar fatura** (`cancelar_fatura` para pedido; `field.cancel_invoice`
  para OS avulsa): estorno do lançamento, títulos e cobranças cancelados,
  estoque de volta pelo mesmo custo.
- **Nota do fornecedor por confronto** (opção em Suprimentos → política):
  o recebimento só credita "recebimentos a faturar"; a nota (`nota_fornecedor`)
  dentro da tolerância vira título; acima, fica pendente para outra pessoa
  decidir (`supply.invoices`). **Devolução ao fornecedor**
  (`supply.return_to_supplier`) sai pelo preço da compra e vira crédito
  compensado nos títulos. Despesa de projeto com fornecedor gera o título.
- **Projetos**: `projects.appropriate_labor` lança o custo das horas aprovadas
  do mês; o marco ligado a um entregável fica pronto para faturar quando o
  cliente aceita, e o modelo de processo "Faturamento do projeto" fatura
  sozinho.
- **Rotinas prontas** (Agendamento, nascem desligadas): conciliação bancária
  diária, compensação de créditos, apropriação de mão de obra, rateio,
  faturamento mensal de projetos e sugestão de reposição.
- Instalação existente: depois de atualizar, rode uma vez
  `finance.inventory_opening_adjustment` (ajuste inicial do estoque).

## Licença (spec 009)

Cada cliente tem a sua instância (banco próprio, local ou nuvem). A licença é
um texto **assinado pelo fornecedor** (Ed25519) que funciona sem internet:
o administrador cola em Administração → Licença, ou indica o arquivo em
`ANA_LICENSE_FILE` (vale o mais novo; conferido na partida e a cada hora).

- **Módulos**: o núcleo (plataforma, Estúdio, cadastros, financeiro, estoque,
  agendamento, integrações e os programas do próprio cliente) está sempre
  incluído; vendas, suprimentos, produção, logística e campo, projetos, BPM,
  analítico, API pública e portal são contratados. Programa de módulo não
  contratado responde `NOT_LICENSED`; as tabelas continuam legíveis.
- **Usuários nomeados**: só pessoas internas ativas contam (robôs e contas do
  portal não). No limite, criar ou reativar usuário é recusado.
- **Vencimento**: aviso 30 dias antes, 15 dias de carência e depois **somente
  consulta** — o banco recusa gravações, mas consultas, relatórios e
  exportação continuam. Instalar a licença nova volta tudo na hora. Sem
  licença: avaliação de 30 dias. Relógio do servidor atrasado não estende
  nada.
- **Versão**: a licença cobre versões até `max_version`; uma versão acima não
  sobe (para antes das migrações) até a licença renovada ser indicada.
- **Testes**: licença `non_production` para a instância de desenvolvimento e
  testes (faixa na tela). Licenças da chave de teste valem só assim.
- **Programas**: namespaces do produto (`sales`, `projects`, `finance`…) são
  reservados; crie os seus em outro (ex.: `cli.*`). Programa do produto
  editado aparece como **customizado — fora do suporte padrão**.
- Fornecedor: `scripts/license.py keygen` gera o par de chaves (a privada
  **fica fora do repositório**; a pública vai em `priv/license/keys.json`),
  `issue` emite e `verify` confere uma licença.

## Extensões e permissão por dado (spec 009, fase 2)

- **Extensões** (Administração → Extensões): ligue um programa seu
  (`main(point, data)`) a um ponto dos programas do produto — faturar
  pedido, receber compra, aprovar compra, faturar projeto, baixar títulos —
  sem copiar o programa. Os de "antes" recusam com `ana.Error` (nada é
  gravado) ou ajustam os campos permitidos; os de "depois" recebem o
  resultado, na mesma transação.
- **Permissão por dado** (Administração → Grupos de acesso): limite os
  membros a centros de custo (com os filhos), à própria carteira de clientes
  (vendedor no cadastro do cliente) ou aos próprios projetos. O banco aplica
  a regra (RLS) em qualquer programa; gravar fora dela é recusado
  (`DATA_SCOPE`). Administradores veem tudo.

## Marca e telemetria (spec 009, fase 3)

- **Marca** (Administração → Empresa): nome de exibição e logotipo aparecem
  ao lado da marca do ANA no topo do Estúdio e no timbre dos PDFs
  (pedidos, faturas, recibos…); toda página termina com "Emitido com ANA
  ERP". Qualquer imagem serve: o navegador reduz e converte.
- **Telemetria** (Administração → Telemetria): desligada por padrão. Ligada,
  envia uma vez por dia, pelo conector `telemetry`, só versões, situação da
  licença, saúde e contagens de execuções e de códigos de erro — a tela
  mostra exatamente o conteúdo e o último envio.

## API pública (spec 010)

Sites e sistemas de terceiros chamam programas **expostos** por `/rpc`
(JSON-RPC 2.0). O administrador cadastra o cliente em Administração → API
pública, escolhendo o **usuário robô** em nome de quem ele roda (papel e
grupos do robô valem) e o **escopo** (`vendas.criar_pedido` ou `vendas.*`;
cliente sem escopo não alcança nada):

- **Servidor (segredo)** — o segredo `ana_sk_…` aparece uma única vez;
  `POST /oauth/token` (`grant_type=client_credentials`, Basic
  `client_id:segredo`) devolve um token de 10 minutos para
  `Authorization: Bearer`. Troca de segredo sem parada (o anterior vale até
  ser removido). Opcional: exigir requisição assinada (`X-Ana-Timestamp`,
  `X-Ana-Nonce`, `X-Ana-Signature` = HMAC-SHA256 de
  `método\ncaminho\ntimestamp\nnonce\nsha256(corpo)`; janela de 5 min,
  nonce não se repete).
- **Chave publicável (site)** — `X-Api-Key: ana_pk_…` no navegador, só das
  origens cadastradas (CORS) e só para programas marcados **Público** no
  programa.

Cada cliente tem limite por minuto (429 com `Retry-After`), cota diária,
lista de IPs, e `Idempotency-Key` evita pedido em dobro em repetições. As
chamadas públicas usam no máximo `ANA_PUBLIC_EXEC_SHARE` (50 %) da
capacidade. Em produção, `ANA_PUBLIC_MODE=true` recusa credenciais públicas
sem HTTPS (atrás de proxy, declare-o em `ANA_TRUSTED_PROXIES`) e liga HSTS.
Toda chamada fica em Administração → API pública → Chamadas. Teste de carga:
`python3 tests/load/public_api_load.py`.

## Documentos para clientes e fornecedores (spec 037)

Pedido, fatura, comprovante de entrega, relatório de atendimento da OS,
recibo, extrato e ordem de compra têm PDF, gerado nos eventos (pedido criado,
expedição, aceite da OS, ordem enviada, pagamento) ou sob demanda, e
**publicado** numa subpasta da pasta do parceiro feita para ele (Pedidos,
Faturas, Entregas, Atendimentos, Recibos, Extratos, Ordens de compra). No
portal, **Meus documentos** (`documentos`) lista e baixa esses PDFs; para
quem não tem conta, **Link para o cliente** (`link_doc`) cria um endereço de
download com validade, limite e senha; o endereço usado nos links é o
"Endereço público do ERP" (Administração → Empresa; valor inicial do
instalador, `ANA_PUBLIC_URL`).

**Regra**: clientes e fornecedores nunca alcançam documento interno. O núcleo
só publica tipos externos de uma lista fechada e recusa dar acesso a conta
externa — ou criar link de download — fora das pastas para parceiros. Só um
administrador marca outra pasta como "para parceiros" (Arquivos), e isso fica
na auditoria.

## Distâncias (spec 032)

Empresa (Administração → Empresa), depósitos (`inventory.save_warehouse`) e
clientes (`party`) têm latitude e longitude (vírgula ou ponto). `distancia`
mostra a distância em linha reta (haversine, no banco), a rodoviária
aproximada (reta × fator, padrão 1,3) e o tempo estimado (velocidade média,
padrão 50 km/h) — sem serviço externo; `clientes_distancia` lista clientes
por raio e quem ainda não tem coordenadas. Ao agendar uma OS sem informar
distância, o ERP calcula a partir da base do técnico; a tabela de frete pode
ter faixas de distância. Parâmetros e geocodificação opcional (por conector,
spec 017) em `base.geo_settings`.

## Esteiras de processos (spec 030)

Operação → Esteiras: cada documento segue sua esteira e a etapa seguinte
acontece sozinha quando a anterior termina — ou espera uma pessoa, conforme
a regra da empresa.

- **Venda**: pedido → expedição (baixa e movimentação do estoque) →
  faturamento (títulos por parcela) → cobrança (PIX/boleto/cartão pelo
  gateway) → recebimento. **Compras**: solicitação → aprovação → ordem ao
  fornecedor → recebimento → pagamento. **Campo**: chamado → agendamento →
  execução e aceite → faturamento → cobrança → recebimento. **Produção**:
  ordem → liberação → requisição dos componentes → fabricação →
  encerramento.
- Em `esteira_config` (administrador): ligar (nasce desligada), incluir os
  documentos em aberto, escolher o robô que executa e, por etapa, automática
  ou manual, com condições sobre o documento (ex.: faturar sozinho só até
  R$ 5.000; condição não cumprida = espera uma pessoa).
- O quadro (`esteiras`) mostra cada documento na sua etapa, por que espera,
  falhas com o motivo (cliente bloqueado, falta de estoque…) e as ações:
  fazer agora (abre a rotina com o documento preenchido), executar
  automaticamente, reprocessar, pular com motivo. O que alguém fizer à mão,
  fora da esteira, também a faz andar.
- **Recebimento e pagamento** são etapas automáticas: a esteira procura os
  títulos do documento no extrato (todas as contas) e baixa o que é certo
  (cobrança ou documento citado, valor exato); o resto espera dizendo o quê —
  o pagamento ainda não chegou, ou um crédito que pode ser dele para alguém
  confirmar na bancada. Pagamentos que chegam depois são baixados na
  importação do extrato e a esteira anda sozinha.
- A esteira começa na mesma transação que cria o documento; o motor roda no
  nó líder, com nova tentativa em falhas técnicas e retomada se um nó cair.

## Condições de pagamento e crédito (spec 031)

- **Condições** (`condicao`): forma (PIX, boleto, cartão de crédito/débito,
  crédito direto, dinheiro, transferência), prazos "30/60/90" ou parcelas com
  percentuais (o banco confere a soma de 100 %), entrada, desconto/acréscimo,
  taxa da operadora, valor mínimo e conector de cobrança (spec 017). O
  faturamento gera um título por parcela (centavos na última) e, com
  conector, a cobrança de cada parcela. Condições permitidas e padrão por
  cliente.
- **Crédito** (`credito`): limite por cliente, tolerância de atraso e
  bloqueio automático por inadimplência — **desligado de fábrica** (ligar de
  saída bloquearia clientes com títulos antigos); bloqueio manual com motivo
  e validade; liberação pontual de um pedido ou faturamento, usada uma vez.
  O bloqueio impede novos pedidos, faturamentos e ordens de serviço
  (`CUSTOMER_BLOCKED`); tudo registra quem, quando e por quê.
- **Tela de venda** (`order`): itens numa grade com saldo no depósito e nos
  outros; se faltar, só avisa (com "Transferir de X"), pede a transferência
  ou recusa; mostra as parcelas e leva a "Faturar agora" ou "Expedir".

## Verificações periódicas (spec 033)

Administração → Observabilidade → **Verificações**: o robô `system` confere,
no nó líder, a **segurança** da configuração (senha trivial em conta
privilegiada, chave mestra/senha do banco/cookie de exemplo, política de
senha e sessão, administradores demais, chaves de API paradas ou sem
validade, links abertos, conectores sem hosts permitidos, retenção curta), os
**componentes** com vulnerabilidade conhecida, a **integridade** dos arquivos
do produto (manifesto SHA-256 gerado na construção da imagem), a
**robustez** (arquivamento do WAL, idade da última cópia completa e do último
teste de restauração — registradas por `scripts/backup.sh` e
`scripts/restore-test.sh` —, filas de falha, disjuntores, falhas técnicas,
disco do repositório) e o **desempenho** (sondas a cada 5 min; aviso quando o
p95 da última hora passa do fator da linha de base de 7 dias). Segurança,
integridade e componentes rodam diariamente; robustez a cada 15 min;
desempenho a cada hora; e sob demanda. Achado crítico novo acende o sino dos
administradores; achados podem ser dispensados (voltam se piorarem).

O **inventário** lista ANA, OTP e bibliotecas, Python, PostgreSQL e
extensões e os pacotes Debian da imagem. A **base de vulnerabilidades** está
no formato OSV: baixe em osv.dev os avisos de Hex, Debian e PyPI e envie em
Verificações → Inventário (nada é consultado na internet sem o administrador
pedir). Avisos retirados (`withdrawn`) removem o aviso anterior.

## Desenvolvimento, testes e transporte para produção (spec 034)

Cada instalação tem um papel: `ANA_INSTANCE=production` (padrão), `test` ou
`development` (o `docker-compose.yml` deste repositório é `development`).
Fora da produção uma faixa "DESENVOLVIMENTO"/"TESTES" aparece em todas as
telas. Com o parâmetro `transport_required = 1`, a produção só aceita
mudanças de programas por pacote.

- **Transportes** (Administração → Sistema): na instância de desenvolvimento
  monte o pacote (programas, comandos, parâmetros, o que muda, testes feitos)
  e gere o arquivo assinado com a chave Ed25519 da instância (guardada no
  cofre). Na produção, cadastre a origem (nome + chave pública), receba o
  arquivo: assinatura, hashes e versão do produto são conferidos e a
  verificação prévia mostra o que é novo, igual, atualização ou **conflito**
  (programa alterado na produção depois da origem — só segue com aceite
  explícito, com comparação lado a lado) e dependências ausentes. Importar
  grava tudo numa transação, como versões novas, sem parar o sistema
  (execuções em andamento terminam na versão em que começaram); desfazer
  volta tudo ao estado anterior. Quatro olhos opcional
  (`transport_four_eyes`).
- **Cópia de dados para testes**: na produção, "Exportar dados mascarados"
  gera um retrato consistente dos esquemas de negócio com nomes, e-mails,
  telefones, documentos, endereços, coordenadas e observações **mascarados
  na origem** (determinístico dentro da cópia: o mesmo cliente é o mesmo em
  todas as tabelas), comprimido e cifrado; a chave aparece uma vez e o
  arquivo fica 48 h. Na instância de testes, envie o arquivo, ensaie (carga
  completa desfeita ao final) e importe: tudo numa transação, contagens e
  totais conferidos; depois os conectores são desligados e as chamadas
  externas bloqueadas (`outbound_blocked`). Tabelas do sistema, cofre,
  integrações, arquivos e senhas nunca entram. A aba Máscaras mostra e ajusta
  o catálogo por coluna.

## Repositório de arquivos e portal do cliente (spec 016)

**Arquivos** guarda documentos de projetos, clientes e fornecedores em pastas
com versões imutáveis. Acesso por usuário, grupo, papel ou **cliente**
(`ver` < `baixar` < `enviar` < `gerenciar`), herdado pelas pastas (a herança
pode ser interrompida) e com negação explícita; o que não pode ver é 404.
O conteúdo fica fora do banco (`ANA_FILES_DIR`, volume compartilhado pelos
nós), cifrado (AES-256-CTR + HMAC, chave derivada da `ANA_MASTER_KEY`) e
deduplicado pelo SHA-256; o nome nunca vira caminho no disco. Downloads só
por URL assinada de 5 min (`attachment`, `nosniff`, `Range`); links de
compartilhamento com validade, senha e limite de downloads; envio retomável;
tipo real conferido pela assinatura (um `.exe` renomeado é recusado);
auditoria de cada operação; verificação periódica de integridade.

- Contas de **portal** (papel `external`, ligadas a um cliente) veem só
  Arquivos e as consultas marcadas `# ana:portal yes`: **Minhas faturas**
  (`faturas`), **Meus projetos** (`meusprojetos`: andamento, marcos,
  próximos passos e riscos do último relatório de status, sem custos) e
  **Aprovações** (`aprovacoes`: aceite de entregáveis e aprovação de
  mudanças de escopo, que ajusta orçamento, prazo e linha de base).
- Faturas de serviço viram PDF em `Clientes/<cliente>/Faturas`, liberado ao
  cliente; projetos têm `Projetos/<código>/Entregáveis`.
- Programas: `ana.files.put/get/list/folder/grant` (com as permissões de quem
  executa); `util.pdf` gera PDFs simples.
- **Backup:** inclua o volume de arquivos junto com o do banco.

## Integrações e conciliação bancária (spec 017)

Programas nunca fazem rede nem veem segredos. Em **Administração → Operação
do sistema → Integrações** o administrador cadastra **conectores** (URL base,
hosts permitidos, autenticação, limite por minuto, programa de entrega e de
processamento, usuário dono); os segredos vão para um **cofre** cifrado
(AES-256-GCM, `ANA_MASTER_KEY` igual em todos os nós) e são só de escrita.

- `ana.http("banco_x", "GET", "/extratos", params={...})` — o núcleo põe a
  credencial, confere o host, aplica prazo, limite, disjuntor e registra.
- `ana.send("gateway", "charge.create", dados)` — caixa de saída na mesma
  transação: só sai se a execução confirmar; entrega com novas tentativas
  (10 s × 2ⁿ) e fila de mortos com reprocessar.
- Webhooks em `POST /hooks/<conector>` com HMAC-SHA256 de `carimbo.corpo`,
  janela anti-repetição e idempotência pelo id do evento.
- Extratos OFX/CSV sem duplicar (`extrato`), conciliação automática por
  cobrança, documento e valor + data, e bancada manual (`conciliar`) com
  baixa agrupada, juros/tarifas e estorno; cobrança por gateway
  (`finance.create_charge`) liquidada pelo aviso de pagamento.
- Modelo de conector de gateway: `integration.generic_gateway_out` / `_in`.

## Atualização dos programas do produto (spec 028)

As sementes (`priv/programs`) nunca sobrescrevem um programa instalado. Ao
subir, cada nó compara cada semente com o programa e com a versão do produto
em que ele se baseia: quando o produto traz versão nova, aparece em
**Administração → Sistema → Atualizações do produto** (com contador). O
administrador compara lado a lado (instalado × produto, o que foi alterado
aqui, o que o produto mudou) e aceita — vira nova versão, com histórico — ou
dispensa. Programa alterado nesta instalação só é sobrescrito com
confirmação explícita; "aceitar as não alteradas" atualiza o resto de uma vez.

## Operação 24/7 (spec 023)

- **Saúde**: `/health/live` (o processo está de pé) e `/health/ready` (banco,
  pools, Python, esquema compatível e não drenando) — o balanceador usa a
  prontidão; `/health` segue disponível.
- **Vários nós** atrás de um balanceador (sessões ficam no banco). Exemplo
  com HAProxy em `tests/chaos/`.
- **Desligamento gracioso**: no SIGTERM o nó sai da prontidão, espera o
  balanceador perceber (`ANA_DRAIN_DELAY_MS`), recusa novas execuções
  (`DRAINING`, 503), espera as em curso (`ANA_DRAIN_TIMEOUT_MS`) e encerra.
- **Atualização sem parada**: migrações expandir → migrar → contrair;
  uma migração que quebra a versão anterior começa com `-- ana:breaking` e
  tira da prontidão os nós antigos.
- **Banco**: `ANA_DB_HOST=pg1,pg2` encontra o primário e segue a réplica
  promovida sem reiniciar o núcleo (entre dois que se dizem primários, vale
  o da linha do tempo mais nova — um primário antigo que volte sem ser
  rebaixado nunca recebe gravações; testado com cluster local em
  `make teste-pg-ha`); `ANA_DB_READ_HOSTS` leva o console SQL
  às réplicas; banco fora → erro imediato (`DB_UNAVAILABLE`, 503 com
  `Retry-After`) e volta sozinho em segundos. Durante a queda ou a troca de
  primário ninguém é deslogado: sessão, chaves e tokens nunca viram
  "credencial inválida" (401) por falha momentânea do banco.
- **Execuções interrompidas** pela queda de um nó ficam registradas como
  `INTERRUPTED`; sistemas remotos com falha abrem um disjuntor
  (`REMOTE_UNAVAILABLE`) em vez de prender execuções.
- **Cópias de segurança**: `scripts/backup.sh enable` (arquivamento de WAL),
  `scripts/backup.sh base` (cópia base, diária) e `scripts/restore-test.sh
  "<instante>"` (restauração verificada num contêiner descartável). Copie o
  volume `wal_archive` para fora da máquina.

## Fluxo de versionamento (gitflow)

| Branch | Para quê | Recebe de |
|--------|----------|-----------|
| `master` | código de produção; cada versão liberada recebe uma tag `vX.Y.Z` | `qa` (liberação) e `hotfix/*` |
| `qa` | testes e homologação de uma versão candidata | `dev` |
| `dev` | integração do desenvolvimento | `feature/*`, e de volta de `hotfix/*` |
| `feature/NNN-assunto` | uma spec ou mudança (ex.: `feature/023-high-availability`) | criada a partir de `dev` |
| `hotfix/assunto` | correção urgente em produção | criada a partir de `master`; volta para `master` e `dev` |

Regras: nada é commitado direto em `master`, `qa` ou `dev`; cada spec nasce
numa `feature/*` a partir de `dev` e só é integrada com todas as suítes
verdes (`make testes`); `dev → qa` quando há uma versão candidata;
`qa → master` (com tag) só depois de homologada em `qa`. Commits assinados.

## Configuração (principais)

| Variável | Padrão | |
|----------|--------|---|
| `ANA_DB_HOST`, `ANA_DB_PORT`, `ANA_DB_NAME`, `ANA_DB_USER`, `ANA_DB_PASSWORD` | `localhost`, `5432`, `ana`, `ana`, `ana` | conexão do núcleo |
| `ANA_DB_POOL` / `ANA_DB_POOL_EXEC` | `10` / `20` | pools interno / programas |
| `ANA_DB_EXEC_PASSWORD`, `ANA_DB_READ_PASSWORD` | aleatória por partida | **defina em cluster** |
| `ANA_HTTP_PORT`, `ANA_HTTP_MAX_BODY` | `8080`, 2 MiB | |
| `ANA_ADMIN_PASSWORD` | `admin` | senha inicial do admin |
| `ANA_DEMO` | `false` (`true` no compose) | dados de demonstração |
| `ANA_TIMEZONE` | `UTC` (`America/Sao_Paulo` no compose) | fuso do cliente |
| `ANA_PY_PREWARM`, `ANA_PY_SITE` | `4`, `0` | processos Python pré-aquecidos (`ana_python_empty_checkouts_total` em `/metrics` conta as execuções que não encontraram um pronto); pacotes do site |
| `ANA_PG_SHARED_BUFFERS`, `ANA_PG_EFFECTIVE_CACHE`, `ANA_PG_WORK_MEM` | `512MB`, `1536MB`, `32MB` | memória do PostgreSQL (compose) |
| `ANA_NODE_NAME`, `ANA_COOKIE` | — | habilitam distribuição Erlang |
| `ANA_DB_HOST` (lista), `ANA_DB_READ_HOSTS` | `localhost`, — | primário com troca automática; réplicas de leitura |
| `ANA_DRAIN_DELAY_MS`, `ANA_DRAIN_TIMEOUT_MS` | `2000`, `25000` | desligamento gracioso |
| `ANA_BREAKER_OPEN_MS` | `30000` | tempo do disjuntor aberto |
| `ANA_API_BREAKER_FAILURES`, `ANA_API_BREAKER_RATIO`, `ANA_API_BREAKER_OPEN_S` | `20`, `50`, `120` | disjuntor por cliente da API pública (padrões; ajustáveis em Parâmetros) |

Prazos, limites, tetos, cotas, sessão e política de senha são **parâmetros**
editáveis em Administração → Sistema → Parâmetros (as variáveis `ANA_*`
correspondentes são só o valor inicial).

## Situação das specs

Implementadas: 001–008, 011 (com usuários robô e dono obrigatório), 012, 018, 021, 019 (com regras de alerta e silêncios; falta OpenTelemetry), 013, 014, 015, 016 (faltam S3 e antivírus), 017 (faltam SFTP/pasta/e-mail, mTLS, CNAB e pacotes de modelos), 022, 023, 024, 025, 026, 027, 028, 029, 030, 031, 032, 033, 035, 036, 037 (falta base OSV por conector), 034 (faltam agendamentos e migrações no pacote, envio por conector), 039 (BPM: modelar, simular, executar e acompanhar processos), 040 (cadastros padronizados; falta importação em lote rápida), 038 (processos integrados: estoque valorizado com lançamento automático, inventário, frete, conciliações, fechamento, baixas exatas e compensação, extrato completo, gateway, cancelamento de faturas, nota do fornecedor por confronto, custo das horas, rotinas prontas), 009 (licença assinada, módulos, usuários nomeados, modo somente consulta, namespaces do produto, pontos de extensão, permissão por dado, marca conjunta, telemetria opcional), 010 (com disjuntor por cliente; faltam PKCE com consentimento, TOTP, HTTP/2 e cache; vazão de 1.000 chamadas/s aguarda decisão), 020 (próxima ação declarada nos programas, etapas do processo, acessibilidade auditada, rotinas por área e categoria, barra de tabela com variantes, construtor de condições, simulação ao lado, grade de planejamento com gráfico), 063 (vida útil do disco: orçamento de escrita testado na bateria, painel Disco com projeção de desgaste do SSD, alertas de salto de escrita com tabela e programa, desgaste lido pelo ana-ctl; revisão de escrita de tudo o que existe — banco ocioso de ~44 para ~4 transações/s, fato de vendas acrescentado em vez de refeito, arquivo de WAL comprimido), 062 (núcleo por áreas supervisionadas, eventos no lugar de consultas repetidas, telas ao vivo, um processo por conector, tela Núcleo; revisão de todos os subsistemas medida antes × depois na mesma máquina — agendador e prazos do BPM por temporizador, conectores em memória com aviso a todos os nós, registro de chamadas em lote, sessão encerrada vale em todos os nós), 050 fases 1, 2 e 3 (experiência premium verificada nos testes, todas as telas alcançáveis percorridas por um rastreador sem linha de base, ações irreversíveis com confirmação, listas vazias com a ação que as preenche, mensagens de erro claras, desempenho das telas medido; paleta de comandos Ctrl+K com rotinas, ações da tela, documentos pelo número e clientes pelo CNPJ; atalhos com ?; desfazer padronizado — cancelar pedido e desfazer restaura por documento; confirmação dizendo a consequência; valores pelo contexto e último uso; código de barras e QR pela câmera), 044 (e-mail por SMTP: conector, `ana.send_email` na transação, anexos, alertas e links de documentos por e-mail), 049 fases 1, 2 e 3 (motor de impostos genérico — legislação é dado: tributos, atributos com vigência, tabelas, faixas, indicadores da contabilidade e fórmulas fechadas; Simples Nacional com fator R, ISS e retenções em pacote de regras; casos de teste antes de cada mudança; fatura de projeto pelo motor; reforma tributária — CBS e IBS de 2026 a 2033, por fora, com créditos nas compras — só como pacote de regras; mercadorias — ICMS próprio, ST, DIFAL e FCP, IPI, PIS/COFINS e Simples, com a transição do ICMS até 2033 — também como pacote, com vendas, compras, notas de fornecedor e devoluções pelo motor e os tributos na fatura; falta o pagamento dividido), 064 fases 1 e 2 (portão de qualidade dos programas: testes declarados no programa rodados em ensaio com cobertura, desempenho comparado com a versão anterior, falhas por versão e pacote, aba Qualidade; inspeção por categoria enquanto se digita, aceite no código com motivo, linha de base, isenções aprovadas por outra pessoa, relatório do portão assinado no pacote de transporte e exigível na produção), 045 (variantes de execução: parâmetros com nome, pessoais ou da empresa com publicação e versão anterior, campos com valor fixo, expressão ou valor da empresa resolvidos a cada execução, campos travados e ocultos respeitados na tela, na API e no agendamento, padrão por usuário e da empresa, conferidas a cada mudança do programa), 065 fases 1 e 2 (valores da empresa: valores com nome, tipo, vigência, ambiente e empresa — simples, lista, seleção ou referência a cadastro — lidos da memória por `ana.value` e `base.company_value`, sem escrita; expressões de lista fechada num só lugar, também no agendador; tela com linha do tempo, prévia e histórico; permissão por área, quatro olhos para valores sensíveis e recusa de credenciais; valores mantidos por rotinas com `ana.set_value` depois do COMMIT — período aberto no fechamento, último inventário na contagem; `{{valor:nome}}` em agendamentos, esteiras, processos e limites de alerta; `company_value` nas fórmulas de impostos; onde é usado, nomes desconhecidos e constantes no portão de qualidade; transporte da definição e do conteúdo; aviso de vigência próxima e de valor sem uso; falta assistente, paleta e autocompletar), 056 (ensaio universal: toda rotina que grava pode ser ensaiada — roda inteira e é desfeita, com o efeito em nomes de negócio e documentos para abrir, e-mails, conectores, arquivos e agendamentos retidos e listados; o catálogo sabe quais rotinas gravam), 043 (cadastro fiscal: CNPJ alfanumérico, CPF, inscrições, contribuinte e regime, filiais, consulta de CNPJ por conector; falta dígito da IE por UF), 052 (assistente que executa com segurança: só as rotinas que a pessoa pode executar, consultas somente leitura, o que grava é ensaiado e só executa quando a pessoa confirma na tela, dados mascarados, tudo registrado; Claude por conector ou modelo local sem internet), 048 (painel inicial: busca no topo, espaços da empresa por grupo de acesso com indicadores ao vivo — executados como o usuário, somente leitura, em cache na memória —, personalização com restauração do padrão, centro de avisos, variantes e títulos na paleta), 066 fase 1 (núcleo aberto: AGPL-3.0 com permissão para os programas do cliente, linhas SPDX, termo de contribuição verificado nos pull requests, licenças das dependências e credenciais conferidas em todo pull request; falta a publicação), 051 (automação por padrão, com a auditoria por área — rotinas do produto sugeridas quando executadas à mão: regras "quando… então…" sem código — documento criado, mudança de situação, horário, limite de métrica ou mensagem recebida; condições do construtor; tarefa, rotina, aviso, e-mail ou conector como o dono — ensaiadas antes de ligar e bloqueadas se dispararem a si mesmas ou passarem do limite; central com tudo o que roda sozinho, dono, último resultado e falhas; toda rotina agendável e disparável por regra; sugestões de agendar e de salvar variante a partir do uso, recusadas não voltam; etapa de esteira parada vira tarefa que se conclui sozinha), 067 fase 1 (uso simulado contínuo: personas como usuários robô percorrem esteiras inteiras de venda, compra, campo, produção, projeto e estoque a partir de uma semente, com erros humanos; oráculos de automação e de contas; achados com impressão digital, passos para reproduzir e tendência; rotina agendada recusada na produção; workflow noturno no GitHub Actions com uma issue por achado; noite de 10 dias × 40 cenários com disparo de reserva e a cobertura das rotinas do menu e das que gravam no resumo; fase 2 em andamento — guarda na bateria: toda rotina do menu ou que grava num cenário ou numa exceção com motivo, e a cobertura da noite nunca cai; visita noturna às consultas do menu pela persona de cada área; mês financeiro com a persona contador, da preparação ao fechamento; mês do fiscal com a persona fiscal e um processo com aprovação; ficha de cadastro, preço com aprovação e fornecedor certificado com a persona precos; venda, compras, estoque, campo e fábrica além do caminho feliz; um projeto do começo ao fim; os recursos transversais — documentos, carbono, esteiras, cenários "e se" — com nenhuma rotina mais em cenário planejado; semana de 35 dias com relógio simulado que fecha o mês; catálogo de erros humanos por persona, cada um com a recusa esperada, e duas ações ao mesmo tempo no mesmo documento sem estado intermediário — fase 2 concluída), 041 (atendimento do pedido pela política da empresa: recusar, reter, comprar, produzir com compra de insumos, conforme o item ou aceitar; exceções por item, grupo, cliente e cliente + item; reserva por linha; suprimento vinculado e rastreável; liberação automática; cancelamento com efeito mostrado), 068 (mudanças vigiadas: gatilho "alterado" em cadastros e documentos a partir de um catálogo, sem escrita a mais quando nenhuma regra vigia, origem e filtros, disparo por registro ou agrupado, dono e escopo de dados, campo sigiloso nunca sai, saída por conector uma vez e em ordem, "Avisar quando mudar" no histórico e sugerido pelo uso, ensaio sobre as mudanças reais, conferido pelo uso simulado; falta T-068-12b), 069 (cenários "e se…": projeção de caixa, entregas e margem pelas regras do ERP, somente leitura e com atrasos medidos; onze choques como dado — câmbio, preço de compra, atraso ou parada de fornecedor e de cliente, prazos, volume, capacidade, regra de imposto em rascunho, valor da empresa — combinados e guardados; caminho do efeito até o choque, o que mais pesa e o que fazer; escopo de quem simula e caixa só para quem vê o extrato; cenários vigiados com aviso e métrica para as regras; pergunta pelo assistente com as premissas para conferir; moeda nas compras com cotação como valor da empresa; falta venda em outra moeda), 077 fase 1 (central técnica: o trabalho técnico em abas — Agora, Rotina, Capacidade, Mudanças, Segurança técnica, Registro — com o quê, por quê, efeito e próximo passo; ações técnicas como catálogo, com o rito do risco também pela API, segunda pessoa no que é arriscado e permissão por grupo; parâmetros com escopo, motivo, versões e mudança temporária; console de diagnóstico só de leitura, com limites e máscara; roteiros guiados; modos somente leitura e manutenção; o plantão vê a Central; faltam o modo de socorro e o ana-ctl rescue), 078 fase 1 (formação de preço na venda: componentes, esquema e regras de preço como dado, com vigência, critérios e especificidade pela mesma escolha de regra do motor de impostos; tabela de preço em grade, importação, reajuste em lote ensaiado e quatro olhos acima do limite; nova vigência sem editar a regra anterior; casos de teste antes de valer e "qual preço vale?"; pedido de venda com preço calculado e explicado, limite de desconto por grupo com aprovação, margem mínima e registro do cálculo; acréscimo financeiro e frete informando, cobrados uma vez só; faltam compra, campanhas e o frete cobrado na fatura), 070 (legislação vigiada: fontes oficiais como dado — Confaz, Receita, DOU, portais da NF-e e da NFS-e — e fontes da empresa, por conector só para domínios oficiais em https; coleta incremental agendada que não grava nada sem novidade e vira apontamento quando a fonte falha; filtragem pelo perfil fiscal da empresa com o motivo de cada descarte; prova guardada com SHA-256; proposta sobre rascunhos de regra com os casos de teste na data da norma e o impacto mês a mês pela projeção de cenários; quatro olhos e vigência exatamente na data da norma; a regra aponta para a proposta, a publicação e a prova; leitura da norma por modelo de linguagem como sugestão validada contra as regras da empresa, aplicada por uma pessoa e aprovada por outra; conciliação com o pacote fiscal oficial — igual aposenta a regra local, diferente retém o item e abre tarefa; tarefa com prazo pela vigência e escalonamento ao responsável fiscal; quadro "A vigorar" no espaço Fiscal do painel inicial), 071 fase 1 (fornecedores certificados: certificações com documento, validade e revisão; exigências como política — por item, grupo de itens ou grupo de fornecedores, na compra, no recebimento ou em ambos; bloqueio no próprio banco, valendo também para a API e as integrações, com o motivo e o que fazer; exceção pedida por uma pessoa e aprovada por outra, com prazo de até 90 dias; pedidos abertos afetados viram tarefa que se fecha sozinha; avisos de renovação aos 60, 30 e 7 dias, por e-mail quando houver, e envio do documento novo pelo portal do fornecedor; listas públicas por conector — lista inteira comparada aqui ou consulta só pelo CNPJ — agendadas e na criação do fornecedor, com revisão por uma pessoa) e fase 2 (carbono: fatores de emissão como dado com vigência e fonte, importados a cada ano e nunca editados; declaração de pegada do fornecedor que prevalece enquanto válida; emissão calculada pelo banco no recebimento, no apontamento de horas e na expedição, por escopo, sem escrita a mais; pegada carregada pelo estoque como o custo, da compra à produção e à venda; totais incrementais por mês, escopo e item; recálculo do passado com prévia e motivo; pegada por escopo, item e cliente com as fontes, ficha da ordem de produção, espaço Emissões no painel inicial e PDF da pegada do pedido; falta lote e número de série, com a 054), 072 fase 1 (canal com o governo: certificado A1 carregado pela tela Administração → Governo, cifrado no cofre e aberto só na memória do núcleo — nenhum programa o lê; teste do certificado novo contra cada serviço antes de substituir o atual e avisos de vencimento aos 60, 30, 15 e 7 dias; leitura do PKCS#12 e assinatura XML no núcleo, conferidas por uma implementação independente; HTTPS com certificado do cliente; fila por serviço que consulta antes de repetir, com novas tentativas espaçadas e retomada em outro nó; estado dos serviços em memória; guarda legal com trava contra apagar antes do prazo; simulador dos serviços do governo na bateria; faltam leiautes em pacote, validação local e homologação real), 079 fase 1 (registro da execução: mensagens com nível e documento, contagens exatas e pior nível, resumo do lote, tetos aplicados pelo núcleo, tudo na própria linha da execução sem nenhuma escrita a mais; filtro "só com erro ou aviso" na Auditoria; contadores que filtram e detalhes técnicos na rotina, no Início e no agendamento; falta ir do documento às mensagens), 080 fase 1 (recebimentos identificados: um registro por transação — webhook repetido e extrato depois do gateway completam o mesmo, sem escrita quando nada muda; identificação em camadas com a explicação gravada — cobrança emitida pelo ERP, documento do pagador, documento do título no extrato, valor e data; motivo da parada com a ação que resolve na linha; associar o pagador vira regra e lança os parados dele na hora; cadastro, associação, bloqueio liberado e título novo reprocessam sozinhos pelo evento, no líder, como o robô `system`; importação grande identificada em segundo plano, em lotes; tela Recebimentos com contadores que filtram, 10 mil em ~100 ms, CPF mascarado para quem não é do financeiro; faltam retorno de boleto e cartão, saídas, seleção em massa e navegação título ↔ recebimento), 081 (telas declarativas, fases 1 e 2: campos da empresa nos pedidos de venda e de compra, faturas de projeto, recebimentos e títulos, conferidos pelo programa da empresa e pelo banco; campos que aparecem e ficam obrigatórios conforme outros, limites com referência a outro campo, conferência só leitura da rotina antes de rodar e enquanto se digita, faixas de valores, intervalos e exceções como tipo com SQL por parâmetros — a mesma regra na tela, na API, no agendador e no assistente; falta a fase 2: campos da empresa em documentos do produto), 084 fase 1 (testes de intrusão: superfície lida do código, com rota nova sem caso de ataque reprovando a bateria; matriz de autorização por papel, dono, portal, robô, cliente da API e filial; iscas que provam o detector; resumo público só com contagens e detalhe cifrado), 085 fase 1 (compatibilidade para trás: o contrato — rotas e quem as chama, rotinas com parâmetros, códigos de erro, resultado e se gravam, bibliotecas, API de programação, colunas lidas, valores aceitos e mudanças vigiáveis — lido do código e do banco num retrato `contract/` que a bateria confere; cada diferença classificada como acréscimo, compatível ou quebra; quebra só avisa até a `1.0`, depois exige registro aprovado) e 084 fase 2 (ataques de entrada, injeção de SQL em todos os programas, caixa de areia com barreira no runtime, sessão e credenciais, conectores que conferem o endereço resolvido, ganchos sem repetição e busca de segredos no log) e fase 3 etapa 1 (rodada semanal com ZAP, nuclei, testssl e varredura da imagem, cada um com a sua isca e versão fixa, sem saída para a internet durante o ataque; a borda HTTPS passou ao Caddy 2.11.9 com troca de chave pós-quântica X25519MLKEM768) e etapa 2 (achados entre rodadas numa issue só com códigos opacos, prazo pela severidade, fechamento sozinho quando somem, correção que exige caso de ataque permanente e lição, fila que olha os achados antes do próximo item, `SECURITY.md` com como o ANA se testa e escopo do teste humano gerado do inventário).
Na fila (ordem em [scripts/pending-work.prompt.md](scripts/pending-work.prompt.md)):
as tarefas adiadas (T-…b).
