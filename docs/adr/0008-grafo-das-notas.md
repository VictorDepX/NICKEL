# ADR 0008: Grafo das notas com o Graphify

29/12/2026 · aceita. Origem: pedido de melhorar a base de conhecimento com o [Graphify](https://github.com/Graphify-Labs/graphify).

## O problema, medido

40 perguntas escritas para o vault real (379 notas), com as notas necessárias anotadas antes de rodar: 20 respondidas por uma nota só e 20 que precisam de duas ou mais notas ligadas. Conta como acerto trazer **todas** as notas necessárias.

| Busca | Uma nota | Notas ligadas |
|---|---|---|
| Como era (5 trechos) | 18/20 | 7/20 |
| 10 trechos | 18/20 | 11/20 |
| 5 trechos e 6 notas parecidas, sem links (controle) | 18/20 | 13/20 |
| 5 trechos e 6 vizinhas pelos links | 19/20 | 18/20 |
| `summary` no índice, 5 trechos | 18/20 | 10/20 |
| **`summary` e 6 vizinhas (adotado)** | **19/20** | **19/20** |

As vizinhas custam ~170 tokens por busca. As perguntas foram escritas por quem fez a mudança.

**Na resposta final o ganho é menor.** 10 das perguntas ligadas foram ao Gemma 4 26B com e sem as vizinhas (as duas com `summary`): duas respostas melhoraram (uma de errada para certa, outra de errada para incompleta), nenhuma piorou, e duas seguiram incompletas ou erradas nos dois casos. Sem as vizinhas, o modelo compensa em parte abrindo notas e buscando de novo. Tempo parecido: 20 s contra 19 s por pergunta.

Montagem no PC: ~6,5 s para o vault inteiro, em segundo plano e só quando uma nota muda.

## Decisões

- **O Graphify monta, o NICKEL consulta.** Ele resolve os `[[links]]` do Obsidian (com seção, texto alternativo ou só o nome da nota). Links pelo apelido de uma nota ficam de fora: são menos de 29 dos ~2.060 do vault. O NICKEL guarda um resumo (`data/grafo/notas.json`: links, `summary` e quais notas têm tags) e não importa nada dele no processo principal.
- **Sem modelo.** A extração por LLM do Graphify encontraria relações que não estão escritas, mas leria o vault inteiro com o Gemma, que ocupa o PC, e o vault já tem ~1.300 ligações feitas à mão.
- **Processo à parte, com ambiente mínimo.** As chaves do `.env` não são repassadas. `GRAPHIFY_NO_AUTO_REFRESH=1` é obrigatório: sem ela, qualquer comando reescreve a skill `graphify` instalada no Claude Code do usuário. Nos testes ele não gravou nada no vault.
- **Os links decidem, o significado desempata.** Ordenar as vizinhas só por proximidade com a pergunta trouxe 13/20; pelos links, 18/20. Notas que ligam tudo (índices, `Home`) pesam menos, e o caminho entre duas notas as evita.
- **Vizinhas vão como uma linha cada**, não como trechos: o modelo abre com `notes_read` a que interessar.
- **Versão fixa** (`graphifyy==0.9.138`). O projeto publica quase todo dia; ao subir, rode `tests/test_graph.py`.

## Entrega ao modelo (30/12)

O teste com o Gemma mostrou que a nota certa chegava, mas só um pedaço dela: as notas são curtas, cheias de títulos, e o índice corta em cada um. Desde então:

- **Nota de até 1.600 caracteres vai inteira**, uma vez por turno; nas longas, o trecho e as seções seguintes.
- **A primeira busca do turno junta a pergunta do usuário** às palavras-chave do modelo, que perdem parte do pedido. Fundir duas buscas separadas foi pior (14 a 15 de 18, contra 17) e ficou de fora.
- **O prompt pede para conferir cada parte da pergunta** antes de responder e dizer o que não achou.

Respostas completas e certas do Gemma, lidas uma a uma: nas 10 perguntas que originaram a mudança, de 7 para 8 (uma que era certa voltou incompleta); em 9 novas, de 7 para 8. Tempo parecido (~23 s contra ~22 s), porque ele abre menos notas depois da busca.

As tabelas acima usam a pergunta inteira como consulta. Com as consultas que o Gemma escreve, os fatos necessários chegam em 15 de 18 casos; sem os modelos e as listas de nomes do vault (`OBSIDIAN_SEARCH_EXCLUDE`), em 16.

### Resumos no vault

Com um `summary` no frontmatter das 104 notas que não tinham e só a nota-índice dos geradores na busca (294 notas), as mesmas 19 perguntas foram de 16 para 17 respostas completas e certas, no mesmo tempo (~23 s). Os resumos foram escritos por quem já conhecia essas perguntas, então o ganho nelas vale menos; em 8 perguntas novas, sobre detalhes que não estão nos resumos, foram 8 certas, sem medida anterior para comparar. O resumo ajuda mais quando a consulta do modelo é vaga (só o nome da campanha), porque é o que ele lê das notas ligadas.

## Fora desta etapa

- **Projetos de código.** O Graphify também lê código, e o mesmo grafo pode alimentar a tela de pastas conectadas.
- **Tela da memória viva.** O grafo e a proximidade por nota (`SearchIndex.closeness`) já existem; falta registrar cada leitura e desenhar.
