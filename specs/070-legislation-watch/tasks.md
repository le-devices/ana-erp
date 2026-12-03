# 070 — Tarefas

Antes do código: plan.md com o formato de cada fonte inicial (DOU, Confaz, Receita, portais da NF-e e da NFS-e), o perfil fiscal usado na filtragem e o esquema da proposta sobre as regras da spec 049. — feito (`plan.md`, 3/12/2026).

**Fase 1** (T-070-01..06 e 10; proposta manual): coleta, filtragem, prova, proposta, impacto, quatro olhos, rastreabilidade.
**Fase 2** (T-070-07..09): extração por modelo, conciliação com o pacote oficial, tarefas e painel.

- [x] T-070-01 Catálogo de fontes como dado, conectores e coleta incremental (RF-070-01, D1, D8, RNF-070-02, RNF-070-03)
  - [x] T-070-01a Migração 099: esquema `legislation` (fonte, publicação, proposta), `tax.rule.proposal`, `tax.change` tipo `proposal`
  - [x] T-070-01b Adaptadores `rss`, `json` e `html_links` (biblioteca `legislation.adapters`), coleta incremental `legislation.collect` agendada, domínios e https
  - [x] T-070-01c Pacote de fontes `br_sources` (`tax.package_br_sources`), fontes da empresa (`legislation.save_source`); verificação `legislation_source` (spec 033)
- [x] T-070-02 Perfil fiscal da empresa e filtragem por relevância com descarte registrado (RF-070-02, D2, CA-070-02)
- [x] T-070-03 Prova da fonte no repositório de arquivos com resumo criptográfico (RF-070-07, D6)
- [x] T-070-04 Proposta como rascunho de regra com casos de teste afetados (RF-070-03, D3, CA-070-01)
- [x] T-070-05 Impacto financeiro por cenário da spec 069 (RF-070-03)
- [x] T-070-06 Aprovação por quatro olhos e entrada em vigor na data da norma (RF-070-04, RNF-070-01, CA-070-03, CA-070-04)
- [x] T-070-07 Extração assistida com fronteira de segurança; modo manual sem modelo (RF-070-06, D5, CA-070-05)
- [x] T-070-08 Conciliação com o pacote fiscal oficial (RF-070-05, D4, CA-070-06)
- [x] T-070-09 Tarefas com prazo pela vigência, escalonamento e quadro no painel inicial (RF-070-08, D7, CA-070-07)
- [x] T-070-10 Rastreabilidade da regra até a publicação (RNF-070-04)
