# 072 — Plano

O canal é um serviço do **núcleo** (Erlang), porque a chave privada não pode sair dele (RNF-072-01): os programas
Python montam o conteúdo e chamam `ana.gov.*`; o núcleo assina, transmite, consulta e guarda. Duas fases:

- **Fase 1 — o canal** (T-072-01, 02, 03, 06, 07, 10, 12): certificado no cofre, leitura do PKCS#12 no núcleo,
  assinatura XML, conexão autenticada, fila confiável com consulta antes de repetir, estado dos serviços em memória,
  guarda legal e o simulador local que a bateria usa. Tudo testável no CI com certificados gerados na hora do teste.
- **Fase 2 — leiautes e homologação** (T-072-04, 05, 08, 09, 11, 13): pacotes de leiaute com vigência (XSD, regras,
  endereços e a cadeia ICP-Brasil), validação local com mensagem que aponta o cadastro, ambientes por obrigação com
  quatro olhos, bateria de homologação com evidências e o painel "Governo". O certificado e-CPF A1 do dono serve para
  rodar a bateria contra o ambiente de teste real de um órgão, no fim da fase 2.

## O que se reaproveita

| Precisa | Já existe |
|---|---|
| Cifra do segredo com chave mestra | `ana_vault:encrypt/decrypt` (AES-256-GCM, dado autenticado) — spec 017 |
| Fila com arrendamento, nova tentativa e ordem | o desenho de `integration.outbox` e `ana_connector_worker` (spec 062: um processo por serviço) |
| Tarefa que se conclui sozinha | `automation.create_task` (spec 051) |
| Guarda de arquivo com versão e hash | `ana_files` (spec 016) |
| Auditoria de uso | `ana_audit` (spec 024) |
| Estado em memória avisado a todos os nós | `pg` + ETS, como os conectores (spec 062, migração 095) |

## Leitura do certificado (T-072-01)

A imagem do núcleo não tem `openssl` de linha de comando, e a chave não pode ir a outro processo. Então o núcleo lê o
PKCS#12 sozinho (`ana_pkcs12`):

- DER do `PFX` → `AuthenticatedSafe` → `SafeContents` → `SafeBag`, com um decodificador DER mínimo (as estruturas são
  poucas e fixas);
- **cifras aceitas** (`ana_pkcs12`, conferido com arquivos do OpenSSL 3 e com os vetores da RFC 7292):
  - PBES2 (PBKDF2-HMAC-SHA1/SHA256 + AES-128/256-CBC), padrão do OpenSSL 3 e das ACs atuais;
  - PBE do PKCS#12 (RFC 7292, apêndice B) com 3DES e RC2-40, comuns em arquivos de ACs brasileiras e de navegadores
    antigos. O `crypto` do OTP 27 tem `des_ede3_cbc` e `rc2_cbc`;
- confere o MAC do arquivo (HMAC-SHA1/SHA256 pela KDF do PKCS#12), então a senha errada é recusada com a mensagem
  "senha incorreta", e não "arquivo corrompido";
- devolve o certificado, a chave (`RSAPrivateKey`) e a cadeia.

**Conferências na carga:**
- a chave corresponde ao certificado;
- validade (não vencido; menos de 30 dias vira aviso);
- o titular: o CNPJ (OID 2.16.76.1.3.3) ou CPF (OID 2.16.76.1.3.1) do certificado ICP-Brasil, conferido com a empresa
  ou com o procurador informado;
- a cadeia vai junto, guardada.

**Carga.** O administrador envia o arquivo e a senha pela API de administração (`POST /api/admin/gov/certificates`), como
os segredos dos conectores: o arquivo vai direto ao núcleo e nunca passa pelo repositório de arquivos nem por um programa.

**Guarda.** Tabela `gov.certificate`:
- o arquivo e a senha cifrados pelo `ana_vault`, cada um com o seu dado autenticado (`gov-cert:<id>:file` e
  `gov-cert:<id>:password`): um valor trocado de linha ou de coluna não abre;
- metadados abertos: titular, documento, emissor, série, validade, obrigações que cobre e situação (`testing`,
  `active`, `replaced`, `revoked`).

Nenhuma função SQL nem programa lê o arquivo ou a senha. `ana.gov` só pede ao núcleo "assine" ou "transmita". Uma
tentativa de um programa de ler o certificado (`ana.files`, SQL nas colunas cifradas, `ana.gov.certificate_file`) é
recusada e auditada (CA-072-05). As colunas cifradas não têm `GRANT` para `ana_exec`/`ana_read`.

**Em memória.** A chave decifrada fica no estado de um processo do núcleo por certificado e nó (`ana_gov_cert`),
carregada no primeiro uso e descartada depois de 10 minutos sem uso (ou na hora, em todos os nós, quando o certificado é
substituído ou revogado). A assinatura é feita dentro dele; o único outro detentor é a conexão TLS que o núcleo abre
com ela até o serviço do governo.

## Vigilância (T-072-02)

A rotina diária `gov.cert_watch` avisa aos 60, 30, 15 e 7 dias com uma tarefa (grupo `gov`, mais o administrador),
cada degrau uma vez, como os avisos da spec 071.

O certificado novo entra como `testing` e faz uma consulta de status no serviço de cada obrigação que cobre:
- passou: vira `active` e o anterior vira `replaced`;
- não passou: fica `testing`, com o motivo, e o atual continua.

Arquivo inválido (senha errada, CNPJ diferente, vencido) nem é gravado (CA-072-02).

## Assinatura XML e conexão (T-072-03)

`ana_xmldsig` assina XML envelopado com:
- canonicalização C14N 1.0 (inclusiva, sem comentários) sobre um leitor de XML próprio e estrito (`ana_xml`: sem DTD,
  só as entidades da norma), que guarda a posição de cada elemento para inserir a assinatura no texto original. Os
  exemplos da própria recomendação do W3C estão nos testes;
- transformações `enveloped-signature` + `c14n`;
- `SignatureMethod` RSA-SHA1 (NF-e/NFS-e) ou RSA-SHA256 (eSocial, EFD-Reinf), conforme o pacote do serviço, e
  `X509Data` com o certificado.

A conferência é independente: os testes verificam a assinatura em Python com a canonicalização C14N 1.0 da libxml2
(`lxml`) e o RSA da `cryptography` (`tests/integration/xmldsig_verify.py`). A `ElementTree.canonicalize` da biblioteca
padrão não serve, porque é C14N 2.0.

A conexão é HTTPS com uma requisição por conexão (`ana_gov_http`), para separar as duas falhas que importam: "não saiu"
(conexão, aperto de mão, escrita), que pode ser reenviado, e "saiu sem resposta", que é consultado antes.

A conexão é HTTPS com o certificado do cliente (`ssl`, chave em memória) e a cadeia do servidor validada contra as raízes do
serviço: ICP-Brasil nos pacotes da fase 2, ou a raiz do simulador nos testes. Raiz própria só é aceita em serviço de
ambiente de teste.

**Medida (RNF-072-03).** O EUnit assina um documento de 50 itens 50 vezes e exige p95 < 150 ms.

## Transmissão confiável (T-072-06)

Tabela `gov.transmission`, uma linha por documento:
- `obligation`, `service`, `doc_key` (a chave do documento, única por obrigação), `ordering_key` e `status`;
- `status` vai de `queued` a `signed`, `sent` (gravado antes de os bytes saírem), `unknown` (enviado sem retorno),
  `authorized`, `rejected`, `processing` (com recibo), `unavailable` (o serviço não recebeu) ou `failed`;
- `attempts`, `next_at`, `lease_until` e `node`;
- `receipt` (recibo), `protocol`, `code`, `message`, `signed_file`, `response_file` e `sha256`.

`ana.gov.submit(obligation, doc_key, xml, …)` grava a linha na transação do programa: se o programa desfaz, nada vai.
Antes do envio, o núcleo assina e guarda o documento assinado (RNF-072-02); o XML sem assinatura sai da linha, e o
assinado fica só na guarda.

**Um processo por serviço** (`ana_gov_worker`, como os conectores da spec 062) pega as linhas vencidas com
arrendamento:
- `unknown` ou arrendamento vencido de outro nó → **consulta primeiro** pela chave ou pelo recibo e só reenvia se o
  órgão não conhece o documento (CA-072-01);
- espera crescente (30 s, 2, 10, 30 min…) e limite de vazão do serviço;
- ordem por `ordering_key` quando o órgão exige.

**Resultado padronizado** (D1): `authorized`, `rejected`, `processing` ou `unavailable`, com código, motivo e protocolo.
A obrigação (spec 059, 074…) recebe por `on_result`, um programa chamado depois do COMMIT do resultado.

## Estado dos serviços (T-072-07)

ETS por nó: `up`, `slow` ou `down`, com as falhas recentes e a última consulta de status. Uma consulta de status
periódica roda só para serviços com transmissões nas últimas 24 h ou na fila. `gov.service_state` é gravado só quando o
estado muda (RNF-072-03, spec 063). O estado é avisado aos outros nós pelo `pg`.

## Guarda legal (T-072-10)

Documento assinado e retorno vão ao repositório de arquivos (spec 016) numa pasta do sistema "Governo/<obrigação>/<ano>",
comprimidos, uma vez. Os metadados ficam em `gov.archive` (`sha256`, `retain_until` pela retenção legal da obrigação,
5 anos por padrão). Um gatilho recusa apagar antes do prazo, também para o administrador. A busca é por chave, número,
período, CNPJ e situação (`gov.archive_search`).

## Simulador (T-072-12)

`tests/integration/gov_sim.py` usa só a biblioteca padrão e roda num contêiner ao lado, na rede do `docker compose`
(apelido `gov-sim`), como o servidor de e-mail de teste da spec 044:
- HTTPS com certificado de cliente obrigatório;
- serviços no formato SOAP 1.2 da NF-e: status, autorização e consulta por chave. As respostas seguem o leiaute oficial
  (`cStat` 100 autorizado, 204 duplicidade, 225 falha no esquema, 108 fora do ar…);
- cenários escolhidos pelo documento (um campo de teste): autorizar, rejeitar, ficar fora do ar e perder a resposta,
  que processa e corta a conexão sem responder;
- registra o que recebeu, para os testes conferirem que não houve duplicidade.

Os testes geram a raiz, o certificado do servidor e os A1 do cliente (com o CNPJ no `otherName` 2.16.76.1.3.3, como os
da ICP-Brasil; um com 3DES e outro com AES) pelo `openssl` do executor. Nada de chave entra no repositório.

## Dados (migração 103, esquema `gov`)

- `gov.certificate` e `gov.certificate_use`: os eventos do certificado (carga, recusa, teste, ativação, substituição,
  revogação, leitura recusada, aviso). O uso em cada documento fica na própria transmissão (`certificate_id`,
  `signed_at`): uma escrita por documento, não duas (spec 063).
- `gov.service`: código, órgão, UF, ambiente e URLs (status, envio, consulta). Também o perfil de mensagem (`nfe_soap`,
  por enquanto), o algoritmo de assinatura, as raízes de confiança e o limite por minuto. Os serviços reais chegam em
  pacote na fase 2.
- `gov.transmission`, `gov.service_state` e `gov.archive`.
- Grupo de acesso `gov` (padrões `gov.*`).

## Testes

- **EUnit:**
  - C14N com namespaces, atributos e escapes;
  - KDF do PKCS#12 com os vetores conhecidos;
  - assinatura verificada pela própria verificação.
- **Integração (classe `TestGovernmentChannel`), contra o simulador:**
  - carga de A1 moderno (AES) e legado (3DES), com senha errada e CNPJ diferente recusados sem trocar o atual
    (CA-072-02);
  - programa que tenta ler o certificado é recusado e auditado (CA-072-05);
  - autorizado com protocolo;
  - rejeitado com código e motivo;
  - resposta perdida consultada e não reenviada: o simulador registra uma única recepção (CA-072-01);
  - fora do ar, a transmissão espera e depois vai;
  - assinatura verificada em Python;
  - guarda com hash e recusa de apagar.
- **Desempenho (`baseline`):** assinatura de 50 itens com p95 < 150 ms; 20 transmissões por segundo contra o
  simulador.
