# Escopo do teste de intrusão humano

Gerado por `python3 tests/security/scope.py` (spec 084, RF-084-11, D10) a partir do mesmo inventário que a rodada automática ataca; a bateria reprova se ele estiver desatualizado. Não edite à mão.

A automação não substitui pessoas. Antes de cada versão maior, recomenda-se um teste externo com este escopo.

## Regras
- Só num ambiente de teste instalado para isso, com dados de demonstração (`ANA_DEMO=true`). Nunca numa instalação com dados de cliente, nunca com chave real (D8).
- O dono do produto cria as contas de teste de cada identidade abaixo e as entrega em particular; nenhuma senha vai neste documento.
- Negação de serviço por volume está fora. Achados são relatados em particular, como diz `SECURITY.md`.

## Superfície
313 rotas HTTP, por quem pode chamar:

| Nível | Quem passa | Rotas |
|---|---|---:|
| `public` | sem credencial | 13 |
| `internal` | qualquer credencial que não seja do portal externo, mesmo com troca de senha pendente | 1 |
| `session` | qualquer credencial, inclusive portal externo e troca de senha pendente | 5 |
| `portal` | qualquer credencial, sem troca de senha pendente | 18 |
| `user` | papel usuário ou acima | 56 |
| `rpc` | papel usuário ou cliente da API pública | 2 |
| `developer` | papel desenvolvedor ou acima | 38 |
| `admin` | papel administrador | 174 |
| `team` | equipe técnica (administradores e grupos das políticas técnicas) | 6 |

322 rotinas no contrato (`contract/routines.json`), 215 delas gravam.

## Identidades

| Identidade | Quem é | Níveis que passa |
|---|---|---|
| `anonymous` | sem credencial | só public |
| `garbage` | ficha inválida ou adulterada | só public |
| `pending` | usuário que ainda precisa trocar a senha | internal, session |
| `external` | conta do portal externo (cliente ou fornecedor) | session, portal |
| `user` | usuário comum | internal, session, portal, user, rpc |
| `owner` | usuário dono de documentos (dois, para testar objeto de outro) | internal, session, portal, user, rpc |
| `robot` | usuário robô (execuções automáticas) | internal, session, portal, user, rpc |
| `developer` | desenvolvedor | internal, session, portal, user, rpc, developer |
| `admin` | administrador | internal, session, portal, user, rpc, developer, admin, team |
| `api_token` | cliente da API pública (OAuth, credencial do cliente) | rpc |

## O que a rodada semanal já ataca

| Camada | O quê |
|---|---|
| Matriz de autorização | toda rota com cada identidade abaixo do nível; objeto de outro dono e de outra filial |
| Entrada | injeção de SQL em todos os programas expostos, tamanhos, tipos, caminhos, cabeçalhos |
| Caixa de areia | programa que tenta ler arquivo, abrir rede, criar processo, código nativo, estourar limites |
| Sessão e credenciais | força bruta, enumeração, ficha adulterada, saída, troca de senha, limite da API |
| Conectores e ganchos | destino interno (metadados, loopback) inclusive por nome e redirecionamento; assinatura e repetição dos ganchos |
| Exposição | cabeçalhos de segurança, dado sensível em saúde e métricas, portas, segredos no log |
| Varredores padrão | ZAP (Estúdio passivo, API ativa autenticada), nuclei, testssl na borda, trivy na imagem |

## Onde o teste humano rende mais

- Lógica de negócio: aprovações e quatro olhos contornados, limites de desconto e de crédito, estorno e cancelamento fora de ordem, documentos de outra empresa ou filial por caminhos indiretos.
- Cadeias: um achado baixo que, junto com outro, leva a mais acesso (por exemplo portal externo → arquivo compartilhado → dado de outro cliente).
- Programas da empresa: o que um desenvolvedor mal-intencionado consegue fazer com a API de programação (spec 085, `contract/programming.json`) além do que a caixa de areia já barra.
- Estúdio no navegador: XSS armazenado em campos livres, abuso do assistente, ações sem confirmação.
- Instalação: `deploy/` com os valores padrão, atualização do produto, cópia de segurança e restauração.

## Rotas por nível

### `public` — sem credencial

- `* /`
- `* /files/d/:token`
- `* /health`
- `* /health/live`
- `* /health/ready`
- `* /hooks/:connector`
- `* /oauth/token`
- `* /share/:token`
- `* /studio/:file`
- `DELETE /api/session`
- `GET /api/company/logo`
- `GET /api/mode`
- `POST /api/session`

### `internal` — qualquer credencial que não seja do portal externo, mesmo com troca de senha pendente

- `* /api/events`

### `session` — qualquer credencial, inclusive portal externo e troca de senha pendente

- `GET /api/license`
- `GET /api/me`
- `GET /api/portal/programs`
- `POST /api/me/password`
- `POST /api/programs/:name/run`

### `portal` — qualquer credencial, sem troca de senha pendente

- `DELETE /api/files/files/:id`
- `DELETE /api/files/grants/:id`
- `DELETE /api/files/links/:id`
- `GET /api/files/files/:id`
- `GET /api/files/folders`
- `GET /api/files/search`
- `GET /api/files/uploads/:id`
- `POST /api/files/files/:id/download`
- `POST /api/files/files/:id/links`
- `POST /api/files/folders`
- `POST /api/files/folders/:id/zip`
- `POST /api/files/grants`
- `POST /api/files/upload`
- `POST /api/files/uploads`
- `POST /api/files/uploads/:id/complete`
- `PUT /api/files/files/:id`
- `PUT /api/files/folders/:id/external`
- `PUT /api/files/uploads/:id`

### `user` — papel usuário ou acima

- `DELETE /api/categories/:id`
- `DELETE /api/me/favorites/:program`
- `DELETE /api/programs/:name/variants/:id`
- `DELETE /api/shortcuts/:id`
- `DELETE /api/ui/variants/:id`
- `GET /api/assistant`
- `GET /api/assistant/conversations/:id`
- `GET /api/categories`
- `GET /api/commands`
- `GET /api/executions`
- `GET /api/executions/:id`
- `GET /api/executions/:id/events`
- `GET /api/home/blocks/:id/indicator`
- `GET /api/home/spaces`
- `GET /api/me/favorites`
- `GET /api/programs/:name/variants`
- `GET /api/programs/:name/variants/:id/preview`
- `GET /api/routines`
- `GET /api/scheduler/notifications`
- `GET /api/suggestions`
- `GET /api/tech/actions`
- `GET /api/tech/requests`
- `GET /api/ui/settings`
- `GET /api/ui/variants`
- `GET /api/values`
- `GET /api/values/:name`
- `GET /api/values/meta`
- `GET /api/variants`
- `POST /api/assistant/actions/:id/:decision`
- `POST /api/assistant/ask`
- `POST /api/categories`
- `POST /api/categories/:id/shortcuts`
- `POST /api/executions/:id/command`
- `POST /api/programs/:name/check`
- `POST /api/programs/:name/variants`
- `POST /api/programs/:name/variants/:id/:action`
- `POST /api/programs/:name/variants/clear_default`
- `POST /api/scheduler/notifications/:id/read`
- `POST /api/suggestions/:id/accept`
- `POST /api/suggestions/:id/decline`
- `POST /api/tech/actions/:code`
- `POST /api/tech/requests/:id/approve`
- `POST /api/tech/requests/:id/reject`
- `POST /api/ui/perf`
- `POST /api/ui/variants`
- `POST /api/undo/:id`
- `POST /api/values`
- `POST /api/values/:name/versions`
- `POST /api/values/:name/versions/:id/:action`
- `POST /api/values/preview`
- `PUT /api/categories/:id`
- `PUT /api/categories/order`
- `PUT /api/me/favorites/:program`
- `PUT /api/shortcuts/:id`
- `PUT /api/ui/settings`
- `PUT /api/values/:name`

### `rpc` — papel usuário ou cliente da API pública

- `* /rpc`
- `* /rpc/functions`

### `developer` — papel desenvolvedor ou acima

- `* /metrics`
- `DELETE /api/commands/:code`
- `DELETE /api/programs/:name`
- `DELETE /api/scheduler/holidays/:day`
- `DELETE /api/scheduler/jobs/:id`
- `GET /api/catalog`
- `GET /api/catalog/:schema/:table`
- `GET /api/programs`
- `GET /api/programs/:name`
- `GET /api/programs/:name/limits`
- `GET /api/programs/:name/performance`
- `GET /api/programs/:name/quality`
- `GET /api/programs/:name/versions`
- `GET /api/programs/:name/versions/:v`
- `GET /api/quality/exemptions`
- `GET /api/quality/gate`
- `GET /api/scheduler/holidays`
- `GET /api/scheduler/jobs`
- `GET /api/scheduler/jobs/:id`
- `GET /api/scheduler/jobs/:id/occurrences`
- `GET /api/scheduler/jobs/:id/preview`
- `GET /api/scheduler/status`
- `POST /api/analytics/refresh`
- `POST /api/programs/:name/tests/run`
- `POST /api/programs/:name/versions/:v/restore`
- `POST /api/programs/inspect`
- `POST /api/quality/exemptions`
- `POST /api/quality/exemptions/:id/:decision`
- `POST /api/scheduler/jobs`
- `POST /api/scheduler/jobs/:id/pause`
- `POST /api/scheduler/jobs/:id/resume`
- `POST /api/scheduler/jobs/:id/run`
- `POST /api/scheduler/jobs/:id/skip-next`
- `POST /api/sql`
- `PUT /api/commands/:code`
- `PUT /api/programs/:name`
- `PUT /api/scheduler/holidays/:day`
- `PUT /api/scheduler/jobs/:id`

### `admin` — papel administrador

- `DELETE /api/admin/automations/rules/:id`
- `DELETE /api/admin/connectors/:name`
- `DELETE /api/admin/connectors/:name/personal-data`
- `DELETE /api/admin/connectors/:name/secrets/:key`
- `DELETE /api/admin/extensions/:id`
- `DELETE /api/admin/groups/:name`
- `DELETE /api/admin/home/blocks/:id`
- `DELETE /api/admin/home/spaces/:id`
- `DELETE /api/admin/keys/:id`
- `DELETE /api/admin/limit-profiles/:kind/:target`
- `DELETE /api/admin/observability/alerts/rules/:id`
- `DELETE /api/admin/transports/origins/:name`
- `DELETE /api/tech/console/queries/:code`
- `GET /api/admin/api-calls`
- `GET /api/admin/api-clients`
- `GET /api/admin/assistant`
- `GET /api/admin/assistant/conversations`
- `GET /api/admin/audit/access`
- `GET /api/admin/audit/changes`
- `GET /api/admin/audit/executions`
- `GET /api/admin/audit/executions/:id`
- `GET /api/admin/audit/logins`
- `GET /api/admin/audit/tasks`
- `GET /api/admin/audit/trail`
- `GET /api/admin/automations`
- `GET /api/admin/automations/rules`
- `GET /api/admin/automations/rules/:id`
- `GET /api/admin/automations/rules/catalog`
- `GET /api/admin/checks`
- `GET /api/admin/checks/config`
- `GET /api/admin/checks/inventory`
- `GET /api/admin/checks/notices`
- `GET /api/admin/company`
- `GET /api/admin/connectors`
- `GET /api/admin/consumption`
- `GET /api/admin/datacopy`
- `GET /api/admin/datacopy/:id/download`
- `GET /api/admin/datacopy/masking`
- `GET /api/admin/default-accounts`
- `GET /api/admin/extensions`
- `GET /api/admin/gov/certificates`
- `GET /api/admin/gov/services`
- `GET /api/admin/gov/states`
- `GET /api/admin/gov/transmissions`
- `GET /api/admin/groups`
- `GET /api/admin/home`
- `GET /api/admin/home/preview/:as`
- `GET /api/admin/instance`
- `GET /api/admin/integrations/messages`
- `GET /api/admin/integrations/stats`
- `GET /api/admin/license`
- `GET /api/admin/limit-profiles`
- `GET /api/admin/monitor`
- `GET /api/admin/observability/advice`
- `GET /api/admin/observability/alerts`
- `GET /api/admin/observability/budget`
- `GET /api/admin/observability/core`
- `GET /api/admin/observability/disk`
- `GET /api/admin/observability/health`
- `GET /api/admin/observability/perf`
- `GET /api/admin/observability/samples`
- `GET /api/admin/observability/sql`
- `GET /api/admin/observability/sql/:hash`
- `GET /api/admin/observability/ui`
- `GET /api/admin/product-updates`
- `GET /api/admin/product-updates/:name`
- `GET /api/admin/quotas/:name`
- `GET /api/admin/remote-systems`
- `GET /api/admin/retention`
- `GET /api/admin/settings`
- `GET /api/admin/simulation`
- `GET /api/admin/simulation/runs/:id`
- `GET /api/admin/telemetry`
- `GET /api/admin/transports`
- `GET /api/admin/transports/:id`
- `GET /api/admin/transports/key`
- `GET /api/admin/transports/origins`
- `GET /api/admin/users`
- `GET /api/admin/users/:name/keys`
- `GET /api/tech/console/core`
- `GET /api/tech/console/logs`
- `GET /api/tech/console/queries`
- `GET /api/tech/parameters`
- `GET /api/tech/parameters/:key/versions`
- `GET /api/tech/parameters/export`
- `GET /api/tech/runs`
- `POST /api/admin/api-clients`
- `POST /api/admin/api-clients/:id/drop-old-secret`
- `POST /api/admin/api-clients/:id/release-breaker`
- `POST /api/admin/api-clients/:id/rotate-secret`
- `POST /api/admin/api-clients/:id/signing-secret`
- `POST /api/admin/api-keys/rotate`
- `POST /api/admin/automations/:kind/:id/active`
- `POST /api/admin/automations/rules`
- `POST /api/admin/automations/rules/:id/rehearse`
- `POST /api/admin/automations/suggestions/analyze`
- `POST /api/admin/checks/feed/refresh`
- `POST /api/admin/checks/notices/:id/read`
- `POST /api/admin/checks/run`
- `POST /api/admin/checks/vulnerabilities`
- `POST /api/admin/connectors/:name/personal-data`
- `POST /api/admin/connectors/:name/personal-data/approve`
- `POST /api/admin/connectors/:name/smtp-test`
- `POST /api/admin/datacopy/:id/import`
- `POST /api/admin/datacopy/export`
- `POST /api/admin/datacopy/upload`
- `POST /api/admin/executions/:id/stop`
- `POST /api/admin/extensions`
- `POST /api/admin/gov/certificates`
- `POST /api/admin/gov/certificates/:id/revoke`
- `POST /api/admin/gov/certificates/:id/test`
- `POST /api/admin/groups/scope-preview`
- `POST /api/admin/home/spaces`
- `POST /api/admin/home/spaces/:sp/blocks`
- `POST /api/admin/integrations/:kind/:id/discard`
- `POST /api/admin/integrations/:kind/:id/reprocess`
- `POST /api/admin/license`
- `POST /api/admin/observability/advice/:id/dismiss`
- `POST /api/admin/observability/advice/run`
- `POST /api/admin/observability/alerts/rules`
- `POST /api/admin/observability/alerts/silences`
- `POST /api/admin/observability/alerts/silences/:id/end`
- `POST /api/admin/observability/disk/sample`
- `POST /api/admin/observability/health/check`
- `POST /api/admin/observability/sql/flush`
- `POST /api/admin/product-updates/:name/accept`
- `POST /api/admin/product-updates/:name/dismiss`
- `POST /api/admin/product-updates/accept-unmodified`
- `POST /api/admin/product-updates/check`
- `POST /api/admin/quality/baseline`
- `POST /api/admin/retention/purge`
- `POST /api/admin/security/unlock-ip`
- `POST /api/admin/simulation/run`
- `POST /api/admin/simulation/runs/:id/stop`
- `POST /api/admin/telemetry/send`
- `POST /api/admin/transports/:id/import`
- `POST /api/admin/transports/:id/refuse`
- `POST /api/admin/transports/:id/revert`
- `POST /api/admin/transports/export`
- `POST /api/admin/transports/receive`
- `POST /api/admin/users`
- `POST /api/admin/users/:name/keys`
- `POST /api/admin/users/:name/password`
- `POST /api/admin/users/:name/sessions/revoke`
- `POST /api/admin/users/:name/unlock`
- `POST /api/tech/console/queries`
- `POST /api/tech/console/queries/:code/run`
- `POST /api/tech/console/sql`
- `POST /api/tech/parameters/compare`
- `POST /api/tech/parameters/import`
- `POST /api/tech/parameters/versions/:id/restore`
- `PUT /api/admin/api-clients/:id`
- `PUT /api/admin/assistant`
- `PUT /api/admin/checks/config`
- `PUT /api/admin/company`
- `PUT /api/admin/company/logo`
- `PUT /api/admin/connectors/:name`
- `PUT /api/admin/connectors/:name/secrets/:key`
- `PUT /api/admin/datacopy/masking`
- `PUT /api/admin/default-accounts/:key`
- `PUT /api/admin/gov/services/:code`
- `PUT /api/admin/groups/:name`
- `PUT /api/admin/home/spaces/:id`
- `PUT /api/admin/home/spaces/:sp/blocks/:id`
- `PUT /api/admin/limit-profiles/:kind/:target`
- `PUT /api/admin/quotas/:name`
- `PUT /api/admin/remote-systems/:name`
- `PUT /api/admin/settings/:key`
- `PUT /api/admin/telemetry`
- `PUT /api/admin/transports/origins/:name`
- `PUT /api/admin/users/:name`
- `PUT /api/tech/parameters/:key`
- `PUT /api/tech/parameters/:key/risk`
- `PUT /api/tech/policies/:code`

### `team` — equipe técnica (administradores e grupos das políticas técnicas)

- `GET /api/tech/central/:tab`
- `GET /api/tech/runbooks`
- `GET /api/tech/runbooks/runs`
- `GET /api/tech/runbooks/runs/:id`
- `POST /api/tech/runbooks/:code/start`
- `POST /api/tech/runbooks/runs/:id/:what`
