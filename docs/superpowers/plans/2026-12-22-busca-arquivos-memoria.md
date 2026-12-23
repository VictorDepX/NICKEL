# Busca semântica, arquivos no chat e memória por relevância

22/12/2026. **Implementado no mesmo dia.** O que mudou em relação ao plano está na [ADR 0005](../../adr/0005-busca-arquivos-memoria.md).

Os três recursos usam o mesmo índice local. A ordem é busca nas notas, arquivos no chat e memória por relevância. A memória fica por último porque o banco do PC tinha 0 memórias em 28/11: escolher entre elas não muda nada hoje.

## O que o teste mostrou

A busca híbrida acertou mais que as palavras sozinhas, com um modelo de 130 MB na CPU. Foram 10 perguntas parafraseadas sobre 150 trechos da documentação do NICKEL, em 2 núcleos. A amostra é pequena e não usa o seu vault.

| Método | Certo em 1º | Certo entre os 3 primeiros | Indexar 1 trecho | Pico de RAM ao indexar |
| --- | --- | --- | --- | --- |
| Palavras com peso | 6 de 10 | 7 de 10 | — | — |
| e5-small | 5 de 10 | 6 de 10 | 65 ms | ~1 GB |
| **Palavras + e5-small** | **8 de 10** | **8 de 10** | 65 ms | ~1 GB |
| EmbeddingGemma 300M | 6 de 10 | 7 de 10 | 312 ms | 2,7 GB |
| Palavras + EmbeddingGemma | 7 de 10 | 7 de 10 | 312 ms | 2,7 GB |

A busca atual (`ObsidianVault.search`) é mais fraca que a primeira linha: só acha a frase exata, na ordem em que foi escrita, e diferencia acentos.

## 1. Índice e busca nas notas

- **Arquivo:** `data/index.db`, separado do banco principal. Tudo nele vem de outra fonte, então pode ser apagado e refeito.
- **Trechos:** cada nota é dividida por título, com até 1.500 caracteres. A nota original nunca é alterada.
- **Palavras:** FTS5 do SQLite, sem diferenciar acentos.
- **Significado:** `multilingual-e5-small` int8 pelo `onnxruntime`, que já vem com o faster-whisper. O vetor fica no próprio SQLite e a comparação é direta em numpy: 10 mil trechos ocupam ~15 MB.
- **Atualização:** ao subir e antes de uma busca, se a última varredura tiver mais de 60 s. Só o que mudou é refeito. A primeira carga leva ~1 min a cada mil trechos, em segundo plano.
- **Ferramentas:** `notes_search` passa a devolver até 5 trechos com nota e título (~600 tokens). `notes_read`, nova, abre uma nota inteira.
- **Sem o modelo de embeddings:** a busca funciona só com palavras.

Código: `nickel/core/index.py` (trechos, FTS5, vetores, fusão), `nickel/core/embedder.py` (ONNX), mudanças em `integrations/obsidian.py`, `skills/notes.py`, `config.py` e `doctor`.

**Pronto quando:** 30 perguntas suas sobre o Archive tiverem a nota certa entre as 3 primeiras em pelo menos 24.

## 2. Arquivos no chat

- **Envio:** o mesmo anexo das fotos passa a aceitar PDF, DOCX, XLSX, PPTX, CSV, TXT e MD, até 20 MB.
- **Conversão:** MarkItDown num processo à parte, com limite de 60 s, para um arquivo defeituoso não travar o servidor. Ele instala junto com os pacotes de voz sem conflito (versões conferidas para Windows e Python 3.12).
- **Arquivo curto**, até ~6 mil tokens: vai inteiro na mensagem. O contexto configurado é de 16 mil.
- **Arquivo longo:** entra no índice. O modelo recebe a lista de títulos e os trechos ligados à pergunta, e lê o resto por partes com `file_read`.
- **PDF escaneado:** sem texto, o NICKEL avisa. Ler as páginas pela visão fica para depois de medir a visão no PC.
- **Segurança:** o texto do arquivo entra marcado como dado. E-mail, agenda e memória continuam pedindo confirmação.

Limite conhecido: resumir um arquivo longo inteiro exige várias chamadas ao modelo. A primeira versão responde sobre partes e diz quais leu.

Código: `nickel/core/files.py`, `skills/files.py`, rota de anexo em `app.py`, `use-image-draft.ts` e `image-draft.tsx` generalizados, extra `files` no `pyproject.toml`.

**Pronto quando:** um contrato em PDF, uma planilha e um DOCX seus renderem 5 respostas certas cada, com a parte de origem citada.

## 3. Memória por relevância

- **Até ~30 memórias:** todas continuam no prompt. Elas saem do prompt de sistema e vão para a mensagem atual, ao lado de `[agora: …]`. Salvar uma memória deixa de invalidar o cache do prompt.
- **Acima disso:** entram as marcadas como *sempre* e as 5 mais ligadas ao pedido.
- **Corte:** calibrado com frases reais no `nickel eval`, para não trazer memória sem relação só porque foi a menos distante.
- **Regra atual mantida:** só guarda com o seu sim, nunca emoções nem traços psicológicos (`policy_memory.md`).
- **Na GUI:** o Monitor mostra quais memórias entraram em cada resposta.

Código: colunas `pinned` e `last_used_at` em `memory`, `MemoryStore.relevant()`, `core/persona.py`, `core/agent.py`.

**Pronto quando:** com 50 memórias de teste, a certa entrar em 9 de 10 pedidos e nenhuma entrar em 9 de 10 pedidos sem relação.

## Decisões em aberto

1. **Pastas fora da busca.** Trechos vão para a nuvem quando o workspace usa um modelo de nuvem. Recomendação: uma lista `OBSIDIAN_SEARCH_EXCLUDE` e, por padrão, notas só no modelo local.
2. **Conversas antigas.** Recomendação: deixá-las fora da memória automática e, se fizer falta, criar uma busca que só roda quando você pede.
3. **Prazo dos anexos.** Recomendação: apagar arquivo e índice após 30 dias, com um botão para salvar no vault.

## A medir no PC

- Tamanho do Archive em trechos.
- RAM livre com o Gemma, o Whisper e o e5-small carregados ao mesmo tempo. Se faltar, o e5-small sai da memória depois de cada uso.
