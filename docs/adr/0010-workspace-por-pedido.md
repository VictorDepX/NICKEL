# ADR 0010: O NICKEL escolhe o workspace de cada pedido

30/12/2026 · aceita. Completa o roteamento do [ADR 0003](0003-workspaces-e-modelo-local.md), que deixava a escolha por embeddings para depois.

## Decisões

- **Quem escolhe é um classificador, não o Gemma.** Uma chamada a mais ao modelo custaria segundos em cada pedido. O e5 da busca nas notas já está no PC: um classificador linear, treinado na hora com os `examples:` de cada arquivo, responde em milissegundos (`core/routing.py`).
- **Continuação é uma classe.** "Explique melhor" e "e o outro?" não têm assunto. Sem essa classe, comparar só a semelhança trocava de workspace nelas; com ela, as 8 frases de continuação do último conjunto ficaram no lugar, partindo de qualquer um dos quatro.
- **Na dúvida, fica onde está.** Numa conversa nova, dúvida quer dizer workspace padrão, que atende qualquer assunto. Ir para um especializado exige mais certeza do que ir para o padrão.
- **Ferramenta vence assunto.** "Me lembra de revisar o deploy" fala de código, mas quem cria lembretes é o Geral. Pedidos de lembrete, Spotify, agenda e e-mail nunca ficam num workspace sem a ferramenta.
- **A escolha do usuário vence.** `/nome`, o workspace escolhido numa conversa e *Refazer em* não passam pelo classificador. A escolha automática vale por 30 minutos para as continuações; a do usuário, até um pedido de outro assunto.
- **A conversa é arquivada pelo primeiro pedido** e fica lá. Um pedido de outro assunto no meio dela é respondido pelo workspace certo, sem mudar o arquivo. Cada mensagem guarda quem respondeu (`messages.workspace`).
- **O WhatsApp tem o próprio workspace ativo.** Uma mensagem do celular não muda a conversa aberta no PC.
- **Lembretes e chamadas pelo MCP usam o padrão.** O workspace ativo, agora, é só o assunto do último pedido.

## Medição

Frases escritas à mão, em quatro conjuntos; as do último não foram usadas para ajustar nada. Com o e5 real, em conversa nova:

| Conjunto | Certo | Ficou no Geral | Errado |
|---|---|---|---|
| Último (33 pedidos) | 26 | 5 | 2 |

São poucas frases e de uma pessoa só: servem para comparar versões, não para prever o uso. Para corrigir um erro que se repete, acrescente o pedido aos `examples:` do workspace certo.

## Descartado

- **Só palavras-chave.** Fica como reserva, enquanto o e5 não foi baixado.
- **Comparar com o exemplo mais parecido.** Acertava 85% sem margem e trocava de workspace em todas as continuações.
- **Mover a conversa quando o assunto muda.** O usuário não acharia mais a conversa onde a deixou.
