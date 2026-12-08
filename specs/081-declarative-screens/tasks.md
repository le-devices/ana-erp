# 081 — Tarefas

Plano em plan.md (fase 1: T-081-01..07; fase 2: T-081-08..10).

- [x] T-081-01 Casos comuns de condição (`tests/fixtures/conditions_cases.json`) conferidos por `ana_flows:condition/2`, `util.conditions` e o avaliador novo do runtime e do navegador (D2, CA-081-05)
- [x] T-081-02 Runtime: `show_when`, `required_when`, descarte do escondido, limites com referência a outro campo, mensagens pelo rótulo (D1–D4, RF-081-01, RF-081-02, CA-081-01, CA-081-02)
- [x] T-081-03 `check` só leitura com teto: antes de `main` e pela rota `POST /api/programs/:name/check` (D5, RF-081-03, CA-081-03)
- [x] T-081-04 Tipo `range` e `ana.range_sql` (D6, RF-081-04, CA-081-04)
- [x] T-081-05 Tela: condições ao vivo, limites nativos, `check` com espera, etiquetas da faixa, acessibilidade (RF-081-01..04, RNF-081-02)
- [x] T-081-06 Verificador ao salvar; assistente e API descrevem as regras (D8, RF-081-05, RF-081-06, CA-081-06)
- [x] T-081-07 Rotinas do produto com as regras (início/fim, faixas, campos que dependem) e medida do custo no runtime (RNF-081-01)
- [x] T-081-08 Campos da empresa em documentos do produto (D7, D7a, RF-081-07): pedido, ordem de compra, fatura de projeto, recebimento e título; conferidos pelo banco (migração 108)
- [x] T-081-09 Preenchimento e conferência pelos pontos de extensão (`before_fields_*`); seção "Campos da empresa" no visualizador de documentos, com alteração por formulário na própria seção (`ask_into`)
- [x] T-081-10 Mantidos na atualização do produto (CA-081-07)
