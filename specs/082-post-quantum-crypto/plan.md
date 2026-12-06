# 082 — Plano

## Fases
- **Fase 1 — agilidade e borda** (T-082-01..04): inventário, `alg`/`kid` nos formatos, lista de algoritmos aceitos
  por configuração e HTTPS híbrido na borda. Não depende de OTP nova: o Caddy 2.10 em diante (Go 1.24) já
  negocia X25519MLKEM768 por padrão; falta atualizar a imagem (hoje 2.8) e conferir o Ingress.
- **Fase 2 — assinaturas e ligações internas** (T-082-05..08): depende de OpenSSL 3.5 ou mais nova sob a OTP (a
  imagem final é Debian bookworm, OpenSSL 3.0, sem ML-KEM/ML-DSA) e de uma OTP com ML-DSA e ML-KEM no `crypto` e
  no `ssl`. Conferir as versões no começo da fase; combinar com a atualização do sistema (26.04) e da imagem base.

## Riscos
- Tamanho das assinaturas (licença e manifesto crescem ~3 kB, irrelevante) e das chaves públicas embutidas.
- Clientes e intermediários antigos que falham com o ClientHello maior: medir e manter o recuo clássico.
- Algoritmos novos em bibliotecas novas: só versões estáveis, nunca implementação própria (RNF-082-02).
