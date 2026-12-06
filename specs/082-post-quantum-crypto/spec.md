# 082 — Criptografia pós-quântica

Situação: planejada (06/12/2026, pedido do dono do produto); fase 1 na fila (item 21i), fase 2 depende da plataforma.

## Problema
Um computador quântico grande quebraria as assinaturas e as trocas de chave de curva elíptica e RSA que o ANA usa
hoje. Ele ainda não existe, mas há dois riscos que já valem agora:

- **guardar agora, decifrar depois.** Tráfego e cópias capturados hoje podem ser abertos daqui a anos. Dados de
  um ERP (folha, clientes, preços, fiscal) continuam sensíveis por mais de 5 anos;
- **assinaturas de vida longa.** Licença, pacotes de transporte e atualizações do produto são conferidos por uma
  chave pública Ed25519 embutida na instalação. Quando a troca da chave for urgente, as instalações antigas
  precisarão já aceitar a assinatura nova.

Inventário de 06/12/2026:

| Uso | Hoje | Risco quântico |
|---|---|---|
| HTTPS na borda (Caddy na produção, Ingress no k8s) | TLS 1.3, troca de chave X25519 | alto: guardar agora, decifrar depois |
| Assinatura da licença (`ana_license`) | Ed25519 | alto: vida longa, chave embutida |
| Pacotes de transporte entre instâncias (`ana_transport`) | Ed25519 | médio |
| Fichas da API pública (`ana_api`) | Ed25519 (JWS) | baixo: vida curta, chave trocável |
| Cofre e cópias de dados (`ana_vault`, `ana_datacopy`) | AES-256-GCM | baixo: 256 bits já resiste (Grover deixa ~128) |
| Repositório de arquivos (`ana_files_store`) | AES-256-CTR + HMAC-SHA256 | baixo |
| Senhas | PBKDF2-HMAC-SHA256 | baixo |
| Integridade (resumos, manifestos) | SHA-256 | baixo |
| Documentos fiscais (`ana_xmldsig`, e-CNPJ/e-CPF) | RSA-SHA256, ICP-Brasil | alto, mas o algoritmo é decidido pela ICP-Brasil e pelos órgãos, não pelo ANA |
| Ligações internas (PostgreSQL, distribuição Erlang, conectores) | TLS conforme a instalação | médio |

## Decisões
- **D1 — Híbrido, nunca só pós-quântico.** Troca de chave e assinatura combinam o algoritmo clássico com o
  pós-quântico padronizado pelo NIST (ML-KEM, FIPS 203; ML-DSA, FIPS 204; SLH-DSA, FIPS 205 como reserva). A
  proteção vale enquanto um dos dois resistir.
- **D2 — Algoritmo é dado.** Toda assinatura e todo texto cifrado guardado levam o identificador do algoritmo e da
  chave (`alg`, `kid`). Conferir aceita uma lista de algoritmos permitidos, mantida por configuração e por pacote
  do produto (como em P21), sem mudar o código para trocar ou aposentar um algoritmo.
- **D3 — Primeiro o que é guardado e o que vive muito.** Ordem: HTTPS da borda, licença, atualizações e pacotes de
  transporte, ligações internas; as fichas da API por último.
- **D4 — Transição sem quebra.** Durante a transição a instalação aceita a assinatura clássica e a híbrida e
  passa a exigir a híbrida por configuração. A licença e os pacotes passam a levar as duas assinaturas.
- **D5 — Fiscal segue o regulador.** As assinaturas ICP-Brasil e os leiautes do governo usam o que a norma mandar.
  O ANA só garante que o algoritmo é dado (D2), para adotar a mudança por pacote quando ela vier.
- **D6 — Medido.** Assinaturas e chaves pós-quânticas são maiores (ML-DSA-65: ~3,3 kB por assinatura) e o
  aperto de mão TLS cresce cerca de 1 kB. O custo é medido na bateria e fica dentro dos orçamentos de desempenho e
  de disco (P15, spec 063).
- **D7 — Conferido pelas verificações periódicas.** A spec 033 passa a avisar algoritmo fraco ou só clássico na
  borda e nas ligações, chave perto do fim e pacote assinado só com o algoritmo clássico depois do prazo.

## Requisitos
- **RF-082-01** Inventário criptográfico gerado pelo produto (algoritmo, tamanho, onde, risco), visível na tela de
  segurança e conferido na bateria contra o código.
- **RF-082-02** Formato de assinatura e de texto cifrado com `alg` e `kid`; lista de algoritmos aceitos por
  configuração (D2).
- **RF-082-03** HTTPS da borda com troca de chave híbrida X25519MLKEM768 (Caddy e Ingress), com recuo para a
  clássica em clientes antigos.
- **RF-082-04** Licença, atualizações do produto e pacotes de transporte com assinatura dupla Ed25519 + ML-DSA-65;
  a conferência aceita a clássica, a dupla, ou exige a dupla (D4).
- **RF-082-05** Ligações internas (PostgreSQL, distribuição Erlang, conectores de saída) com troca de chave
  híbrida quando os dois lados suportarem; a tela mostra o que cada ligação negociou.
- **RF-082-06** Verificações periódicas avisam algoritmo só clássico onde o híbrido é possível (D7).
- **RNF-082-01** Custo medido: aperto de mão, conferência da licença na partida, importação de pacote e tamanho
  das cópias, com linha de base na bateria (D6).
- **RNF-082-02** Somente bibliotecas da plataforma (OpenSSL pela OTP, pela biblioteca `cryptography` do Python e
  pelo Go do Caddy); nenhuma implementação própria de algoritmo.

## Critérios de aceite
- **CA-082-01** Um cliente TLS que oferece só X25519MLKEM768 conecta na borda e o grupo negociado aparece no
  registro; um cliente só clássico também conecta.
- **CA-082-02** Uma licença com assinatura dupla é aceita; com a parte ML-DSA adulterada é recusada mesmo com a
  Ed25519 válida, quando a configuração exige a dupla.
- **CA-082-03** Um pacote de transporte assinado só com Ed25519 é aceito em "transição" e recusado em "exigir
  híbrido", com a mensagem que diz o que fazer.
- **CA-082-04** Trocar o algoritmo aceito é uma mudança de configuração ou de pacote, sem nova versão do código.
- **CA-082-05** O inventário da tela confere com o uso real no código (a bateria falha se aparecer um uso novo não
  listado).
