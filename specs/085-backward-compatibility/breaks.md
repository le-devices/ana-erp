# 085 — Registro de quebras do contrato

Spec 085, D4. Uma quebra do contrato só entra com uma entrada aqui, **aprovada pelo dono do produto**. A guarda
(`scripts/contract.py check`, na suíte `static`) confere os dois sentidos depois da versão estável: toda quebra do
código precisa de entrada aprovada, e toda entrada aprovada precisa da quebra correspondente no código.

O título de cada entrada (`### …`) é o item exatamente como a guarda o escreve (por exemplo,
`rotina sales.create_order: parâmetro customer`). A entrada só vale com a linha **Aprovação** preenchida (o texto
entre parênteses do modelo não conta).

## Modelo

```
### <item, como a guarda o escreve>
- **O que quebra:** …
- **Motivo (D4):** segurança | lei | integridade dos dados | dependência retirada — e por quê
- **Alternativas compatíveis consideradas:** … e por que não servem
- **Quem é afetado:** … (medido, D8)
- **Migração:** … (automática? com prévia e volta?)
- **Versão e data:** …
- **Aprovação:** (dono do produto, data)
```

## Quebras registradas

Nenhuma.
