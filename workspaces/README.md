# Workspaces

Cada arquivo `.md` aqui é um workspace: um perfil de trabalho (o equivalente local de um Projeto do Claude) sobre o **mesmo modelo**. O nome do arquivo vira o identificador (`rpg-coc.md` → `/rpg-coc`).

O NICKEL escolhe o workspace pelo assunto de cada pedido e diz qual usou. Para escolher você, pelo WhatsApp, pela voz ou pela interface:

| Comando | Efeito |
|---|---|
| `/ws` | Lista os workspaces e mostra o ativo |
| `/rpg` | Ativa o workspace `rpg` (por id ou apelido) |
| `/rpg texto…` | Ativa e já envia a mensagem |
| `/ws rpg texto…` | Igual ao anterior |

O que você escolhe vale até um pedido de outro assunto. Com *Configurações → Escolher o workspace sozinho* desligado, vale até você trocar. Cada workspace tem a própria conversa contínua e as conversas guardadas nele; a memória de preferências (`memory_*`) é global.

## Formato

```markdown
---
name: RPG CoC
description: Guardião de Chamado de Cthulhu 7e
aliases: [rpg, coc]
examples:               # pedidos típicos: é por eles que o NICKEL reconhece o assunto
  - descreva a cena no porão
  - qual teste de perícia o investigador faz?
keywords: [investigador, sanidade, guardião]   # reserva, para quando o assunto não ficou claro
tools: [notes_*]        # padrões fnmatch; omitido = todas as ferramentas; [] = nenhuma
backend: local          # local | cloud (RunPod, via LLM_CLOUD_*)
think: false            # raciocínio do modelo (mais lento, mais cuidadoso)
temperature: 0.8
max_tokens: 1500
history: 24             # mensagens de histórico enviadas ao modelo
notes_dir: Pessoal/Pensamentos/RPG CoC   # pasta (dentro do vault) usada por notes_capture e notes_search
---
Instruções do workspace, em Markdown. Entram no system prompt, depois da persona base.
```

Todos os campos do frontmatter são opcionais. Edições nos arquivos valem na mensagem seguinte, sem reiniciar.

## Para a escolha acertar

Escreva de 10 a 20 pedidos em `examples:`, do jeito que você fala e variados. Se um pedido for para o lugar errado, acrescente-o ao arquivo do workspace certo. Assuntos do dia a dia ficam no `geral.md`: quanto mais exemplos ele tiver, menos pedidos comuns vão parar num especializado. Pedidos de lembrete, Spotify, agenda e e-mail só vão para quem tem a ferramenta.

## Dica: editar pelo Obsidian

Aponte `WORKSPACES_DIR` para uma pasta dentro do vault (por exemplo `WORKSPACES_DIR=C:\Users\voce\Documents\MeuVault\NICKEL\Workspaces`). Assim você edita as instruções no Obsidian, e o Syncthing leva as mudanças para onde o NICKEL rodar.

## Os arquivos deste diretório são modelos

Substitua o corpo de cada um pelas instruções reais dos seus Projetos.
