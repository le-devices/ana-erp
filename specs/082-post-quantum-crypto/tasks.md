# 082 — Tarefas

Plano em plan.md (fase 1: T-082-01..04; fase 2: T-082-05..08).

- [ ] T-082-01 Inventário criptográfico gerado e conferido na bateria; seção na tela de segurança (RF-082-01, CA-082-05)
- [ ] T-082-02 `alg` e `kid` na licença, nos pacotes, nas atualizações, nas fichas da API e nos textos do cofre; leitura dos formatos antigos (RF-082-02, D2)
- [ ] T-082-03 Lista de algoritmos aceitos por configuração e por pacote do produto (D2, CA-082-04)
- [ ] T-082-04 Borda com X25519MLKEM768: Caddy atualizado, Ingress conferido, grupo negociado no registro, medida do aperto de mão (RF-082-03, CA-082-01, RNF-082-01)
  - Parcial (19/12/2026, PR #139 da spec 084): Caddy 2.11.9 na produção, X25519MLKEM768 conferido pelo testssl na rodada semanal de intrusão. Falta: Ingress, grupo negociado no registro, medida do aperto de mão.
- [ ] T-082-05 Plataforma: OpenSSL 3.5+ e OTP com ML-KEM/ML-DSA na imagem; `cryptography` no Python (RNF-082-02)
- [ ] T-082-06 Assinatura dupla Ed25519 + ML-DSA-65 na licença, nas atualizações e nos pacotes; modos "transição" e "exigir híbrido" (RF-082-04, D4, CA-082-02, CA-082-03)
- [ ] T-082-07 Ligações internas híbridas (PostgreSQL, distribuição Erlang, conectores) e o grupo negociado na tela (RF-082-05)
- [ ] T-082-08 Verificações periódicas (spec 033) avisam o que ainda é só clássico; custo medido na bateria (RF-082-06, RNF-082-01)
