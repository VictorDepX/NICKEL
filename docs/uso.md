# Uso do NICKEL

O que cada função faz, seus limites e onde ajustar. Para instalar, veja o [README](../README.md#instalação).

## Pedidos comuns

| Você diz/escreve | O que acontece |
|---|---|
| "me lembra de pagar a luz amanhã às 9" | Lembrete local + evento no Google Agenda. O celular avisa mesmo com o PC desligado; com o PC ligado, chega também no WhatsApp |
| *áudio de uma música tocando* | ShazamIO identifica e devolve o link do Spotify (ou do YouTube) |
| "que música é essa?" (pela voz, no PC) | Grava 10 s do microfone e identifica |
| "toca Clube da Esquina" | Busca e toca no dispositivo Spotify ativo |
| "anota: …" ou um pensamento solto | Nota organizada no Obsidian |
| *foto* + "o que é isso?" | O modelo analisa a imagem |
| "manda um e-mail pra Ana dizendo…" | Pede confirmação (*sim/não*) antes de enviar |

Confirmações podem ser respondidas no WhatsApp, pela voz ou na UI. Política completa: [`docs/Nickel/policy_confirmation.md`](Nickel/policy_confirmation.md).

## Comandos do terminal

| Comando | O que faz |
|---|---|
| `nickel up` | Sobe o servidor e a ponte do WhatsApp em segundo plano e abre a interface |
| `nickel down` | Encerra tudo, inclusive o modelo (`--keep-model` o deixa) |
| `nickel doctor` | Lista o que falta e como resolver |
| `nickel notes "assunto"` | Busca nas notas pelo terminal. `--index` indexa tudo agora; `--check perguntas.txt` mede a busca com perguntas suas (`pergunta ; título da nota` por linha) |
| `nickel eval` | Mede o modelo real num conjunto fixo de pedidos, sem tocar nos seus dados |
| `nickel chat` | Conversa por texto no terminal |
| `nickel listen` | Começa ou para a gravação de voz (para um atalho no Linux) |
| `nickel mcp` | Servidor MCP; `--instalar` o registra no app do Claude |
| `nickel keys` | Gera as chaves do `.env` |
| `nickel audit` | Relatórios e exportação da auditoria ([abaixo](#monitor-e-auditoria)) |

## Funções

- **Modelo sob demanda.** O NICKEL liga o `llama-server` no primeiro pedido (~30 s num SSD rápido, até 2 min num lento). Depois de `LLAMA_IDLE_MINUTES` sem uso (padrão: 20), o modelo sai da memória e volta no pedido seguinte. Com menos de `LLAMA_MIN_FREE_GB` livres (padrão: 12), ele não liga e diz o motivo. No painel *Recursos* há um botão para ligar e desligar na hora.
- **Voz.** Aperte **Ctrl+Alt+N** (`VOICE_HOTKEY`) em qualquer programa, espere o bipe e fale. Ele para sozinho após 1,5 s de silêncio; apertar enquanto ele fala interrompe. A transcrição roda na CPU (`STT_MODEL=small`, ~1 GB de RAM).
- **Fotos.** Anexe, cole ou solte até 4 imagens na Conversa. O módulo de visão ocupa ~1,5 GB a mais, então só é carregado quando chega uma foto: a primeira espera uma nova carga do modelo. As perguntas seguintes ainda enxergam a última foto.
- **Arquivos.** Anexe até 3 (PDF, DOCX, XLSX, PPTX, CSV, TXT, MD; 20 MB cada). Os curtos vão inteiros para o modelo; os longos ele lê por partes. São apagados em 30 dias; *Salvar no vault* guarda uma cópia em `Pessoal/Arquivos`.
- **Notas.** Pergunte sobre qualquer assunto do vault, com as suas palavras. O índice (`data/index.db`) é feito em segundo plano, com o NICKEL livre e pelo menos 1,5 GB de RAM sobrando. As notas não vão para modelos de nuvem, a menos que você ligue `NOTES_IN_CLOUD`; `OBSIDIAN_SEARCH_EXCLUDE` tira pastas da busca.
- **Grafo das notas.** O NICKEL segue os `[[links]]` do vault: a busca traz também as notas ligadas às que achou (as curtas vão inteiras para o modelo), e você pode perguntar o que tem a ver com uma nota ou qual o caminho entre duas. Quem monta o grafo é o [Graphify](https://github.com/Graphify-Labs/graphify), no PC, sem modelo e sem internet; ele grava só em `data/grafo` e se atualiza quando uma nota muda. O campo `summary` das notas também entra na busca. `NOTES_GRAPH=false` desliga.
- **Pastas.** Conecte a pasta de um projeto e peça mudanças nele. Na primeira vez o NICKEL lê o projeto e propõe o contexto (`conductor/`); depois, cada pedido vira uma especificação e um plano. Você corrige e aprova, e ele faz as tarefas, uma de cada vez, mostrando o arquivo que lê ou escreve. *Pausar* para na hora; *Desfazer* volta um arquivo ou o trabalho todo (cópias por 30 dias). Em *Opções* ficam a permissão de escrita e o comando de teste, que roda no PC depois de cada tarefa. `.env`, chaves e credenciais nunca são lidos. Decisões: [ADR 0009](adr/0009-pastas-conectadas.md).
- **Memória.** Até ~30 itens, todos acompanham a mensagem. Acima disso, só os marcados com o alfinete (*sempre*) e os ligados ao pedido. O Monitor mostra quais foram.
- **Workspaces.** Perfis como os Projetos do Claude, cada um com instruções, ferramentas e pasta de notas. O NICKEL escolhe pelo assunto de cada pedido, e a resposta diz qual usou (na tela, no WhatsApp e, quando muda, na voz). Errou? Clique no nome, embaixo da última resposta, e escolha *Refazer em*. Para escolher antes, use `/nome pedido` ou o menu ao lado do título. A página de cada um, no menu lateral, reúne as conversas guardadas nele. *Configurações → Escolher o workspace sozinho* desliga a escolha automática. Como criar os seus: [`workspaces/`](../workspaces/README.md). Decisões: [ADR 0010](adr/0010-workspace-por-pedido.md).
- **Conversas.** Cada workspace tem uma conversa contínua, que também recebe WhatsApp e voz; os lembretes ficam na do Geral. As conversas novas têm histórico próprio e ficam guardadas no workspace do primeiro pedido (em *⋯ → Mover para* você muda); **Ctrl+K** busca em todas. A resposta aparece enquanto é escrita, *Parar* guarda o que já saiu, e *Repetir* e *Editar* refazem a última pergunta.
- **Internet.** O NICKEL pesquisa sem chave (`ddgs`) e lê páginas públicas. Ele só abre links que você mandou ou que a pesquisa trouxe, e nunca endereços da sua rede. `WEB_SEARCH=false` desliga.
- **Rotinas.** Pedidos em horário fixo, como um briefing às 8h. Cada rotina tem a própria conversa, avisa quando termina e desliga o modelo se foi ela que o ligou. Sem RAM ou com um vídeo renderizando, ela tenta de novo a cada 10 min, por até 3 h.
- **Vídeos.** Quando um `ffmpeg` de outro programa começa a renderizar, o modelo sai da memória (`LLAMA_YIELD_TO`), e não liga até ele acabar.
- **Cópia do banco.** Uma por dia em `data/backups`, com 7 guardadas (`BACKUP_DIR`, `BACKUP_KEEP`). Para restaurar: `nickel down`, copie o arquivo escolhido para `data/nickel.db` e apague `data/nickel.db-wal` e `data/nickel.db-shm`. A auditoria guarda 30 dias (`AUDIT_DAYS`).
- **Início.** Mostra o que toca no Spotify (se conectado), os lembretes e as rotinas de hoje e os quatro primeiros prompts salvos, que abrem a conversa com o texto no campo.
- **Lembretes.** Avisam por notificação do Windows, na interface aberta, em voz alta (`REMINDER_SPEAK`) e no WhatsApp. O que vencer com o NICKEL desligado aparece como *perdido*.
- **Prompts salvos.** Digite `/` no campo da conversa e escolha. Crie e edite em *Configurações*. Um trecho entre colchetes já vem selecionado.
- **Conversa temporária.** Em *Nova conversa*, ligue *Temporária*. As mensagens ficam só na RAM, a memória não é lida nem gravada, e sair da tela apaga tudo, inclusive o rastro no Monitor. Ações confirmadas (um lembrete criado, por exemplo) continuam valendo.
- **Configurações.** Os ajustes do dia a dia, gravados em `data/ajustes.json` por cima do `.env`. Chaves, pastas e endereços continuam só no `.env`.

## No celular

Com o Tailscale instalado no PC e no celular, na mesma conta:

```powershell
.\scripts\windows\celular.ps1            # liga e mostra o endereço
.\scripts\windows\celular.ps1 -Desligar  # tira do ar
```

Reinicie o NICKEL, abra o endereço no Chrome do celular e use *Adicionar à tela inicial*. O endereço existe só na sua rede privada e só abre com a sua conta. O PC precisa estar ligado e acordado.

No celular, "Ouvir" usa a voz do próprio aparelho. O microfone e "Falar respostas" somem, porque ligariam os do PC: para ditar, use o microfone do teclado.

## No Claude

O NICKEL também é um servidor MCP: com ele, o app do Claude neste PC lista, cria e cancela lembretes, busca, lê e cria notas, e vê a sua memória. O modelo local não é ligado.

```powershell
.venv\Scripts\python.exe -m nickel mcp --instalar   # registra no app do Claude (guarda uma cópia do arquivo)
.venv\Scripts\python.exe -m nickel mcp --remover    # tira o registro
```

Feche e abra o app do Claude depois. O NICKEL precisa estar aberto. O que o Claude ler vai para os servidores da Anthropic, como qualquer mensagem da conversa.

## Monitor e auditoria

A tela **Monitor** tem duas vistas. **Memória viva** desenha as notas do vault como uma esfera, agrupadas por pasta e ligadas pelos `[[links]]`: quando o NICKEL lê, as notas acendem na ordem da leitura, e a lista ao lado diz quais foram, quando e por onde ele chegou a cada uma. *Rever* repete a leitura, e dá para escolher as anteriores. Tudo vem de eventos gravados; em repouso o desenho para, para não disputar a placa de vídeo com o modelo.

**Detalhes** mostra, ao vivo, a fase do agente (roteando, pensando, executando ferramenta etc.), o raciocínio do modelo, as ferramentas usadas e a linha do tempo de cada execução; na **Conversa**, a linha de status e a esfera seguem a mesma fase. Para o modelo pensar antes de responder, ative o botão **Pensar** no campo de mensagem da Conversa (ou do Início); sem mexer nele, vale o padrão do servidor (`think` do workspace ativo ou `LLM_THINK`). O monitor não tem senha. O servidor escuta só em `127.0.0.1`, e o endereço do celular ([veja acima](#no-celular)) só abre com a sua conta do Tailscale. O guia da Oracle ([seção 6](deploy/oracle-runpod.md#6-celular-opcional)) publica a UI, com o monitor, na sua tailnet com `tailscale serve`: qualquer aparelho da tailnet consegue abri-la.

Pela linha de comando:

- `nickel audit report <run_id>`: relatório em Markdown de uma execução.
- `nickel audit export [--since ISO] [--format jsonl|md]`: exporta os eventos.
- `nickel audit docs [--out docs/processos]`: regrava a documentação gerada do código.

Decisões: [`ADR-0004`](adr/0004-monitor-e-auditoria.md). Processos gerados: [`docs/processos/`](processos/catalogo-de-eventos.md) (catálogo de eventos e fluxo de um turno).
