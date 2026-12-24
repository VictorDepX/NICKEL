# ADR 0005: Busca nas notas, arquivos no chat e memória por relevância

22/12/2026 · aceita. Origem: [plano](../superpowers/plans/2026-12-22-busca-arquivos-memoria.md).

## Decisões

- **Um índice só** (`data/index.db`), separado do banco principal e recriável: FTS5 para palavras e `multilingual-e5-small` int8 na CPU para significado, com a comparação direta em numpy.
- **Notas fora da nuvem** por padrão (`NOTES_IN_CLOUD`). A regra vale na lista de ferramentas e na execução.
- **Conversas antigas não são memória** e não há busca automática nelas.
- **Anexos duram 30 dias.** "Salvar no vault" cria uma cópia e uma nota, sem sobrescrever nada.

## O que os testes mudaram no plano

- **PDF com pdfium, não MarkItDown.** Num contrato de teste, o MarkItDown embaralhou a tabela do anexo; o pdfium manteve as linhas, dá o número da página e leu 300 páginas em 0,2 s, contra 22 s. O MarkItDown continua para DOCX, XLSX e PPTX.
- **Estimativa de tokens própria** (`core/tokens.py`). O Gemma gasta um token por algarismo: contar 4 caracteres por token errava planilhas em 3 vezes.
- **Uma segunda chance para a busca nas notas.** O Gemma 4 E2B respondia "preciso de mais informações" sem procurar (0 de 5). Pedir a busca uma vez, só quando a pergunta é sobre algo do usuário, levou a 5 de 5.
- **Vetores um a um.** Lotes foram mais lentos e gastaram mais RAM na CPU.

## Medidas

Busca, em 50 perguntas reais em português (Quati, 1.896 trechos já julgados):

| Método | 1ª resposta boa | Boa entre as 3 primeiras |
|---|---|---|
| Só palavras | 28% | 58% |
| Só significado | 50% | 80% |
| **Os dois (adotado)** | **62%** | **78%** |

Memória, em 50 memórias e 60 pedidos: a certa entrou em 29 de 30, como planejado. A meta de 9 em 10 pedidos sem relação ficarem limpos **não foi atingida**: 23 de 30. O custo é uma ou outra linha a mais no prompt.
