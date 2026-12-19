# Política de segurança

O ANA guarda dados financeiros, fiscais e pessoais de empresas. Levamos relatos de vulnerabilidade a sério e
agradecemos a quem os faz com responsabilidade.

## Como relatar
- **Não abra issue pública** nem pull request com detalhes da falha.
- Use o relato privado do GitHub: aba **Security → Report a vulnerability** deste repositório.
- Inclua: versão ou commit, o que é afetado, como reproduzir, o impacto que você vê e, se tiver, a sugestão de
  correção. Não inclua dados reais de terceiros.

## O que esperar
- Confirmação do recebimento em até **3 dias úteis**.
- Avaliação inicial (gravidade e versões afetadas) em até **10 dias úteis**.
- Correção das falhas graves ou críticas o quanto antes; para as demais, na próxima versão. Combinamos com você a
  data da divulgação, normalmente até **90 dias** após o relato ou quando a correção sair, o que vier primeiro.
- Crédito no aviso de segurança, se você quiser.

## Versões cobertas
Recebem correção de segurança: a versão mais recente da linha `master` e a anterior a ela. Instalações com
contrato de suporte recebem os avisos antes da divulgação.

## Escopo
- Dentro: o núcleo, o runtime, os programas do produto, o Estúdio, a instalação (`deploy/`) e as APIs.
- Fora: programas escritos por clientes, configurações inseguras feitas pelo administrador da instalação,
  ataques que exigem acesso físico ou credenciais de administrador já comprometidas, e negação de serviço por
  volume.

## Como o ANA se testa
- **Toda semana**, no CI, a pilha com dados de demonstração é atacada de fora (spec 084): matriz de autorização por
  papel, dono e filial; entrada e injeção em todos os programas; caixa de areia; sessão; conectores e ganchos;
  exposição; e os varredores ZAP, nuclei, testssl e trivy. Cada detector tem uma isca que precisa achar.
- **O detalhe nunca é público.** O repositório é aberto: em público aparecem só as contagens por severidade e, na
  issue "Teste de intrusão — achados abertos", códigos opacos com a data e o prazo. O alvo e a carga de cada achado
  vão cifrados para a chave do titular.
- **Prazos** a partir da primeira vez que o achado aparece: crítica 7 dias, alta 30, média 90; baixa na fila comum.
  Crítica ou alta aberta passa à frente de qualquer outro trabalho.
- **Achado corrigido vira ataque permanente**: a correção acrescenta o caso que o teria pego e a lição da causa; se
  o mesmo achado voltar, a rodada avisa.
- **Teste por pessoas**: antes de cada versão maior recomenda-se um teste externo. O escopo está em
  [`specs/084-intrusion-tests/escopo-teste-humano.md`](specs/084-intrusion-tests/escopo-teste-humano.md), gerado
  do mesmo inventário que a rodada ataca.

## Boa-fé
Pesquisa feita de boa-fé, dentro desta política, sem acessar ou alterar dados de terceiros e sem interromper
serviços, não será objeto de ação do titular do ANA ERP.
