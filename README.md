<div align="center">

<img src="web/public/icone-192.png" width="88" alt="">

# NICKEL

**Assistente pessoal de IA que roda no seu PC.**<br>
Um modelo de 26 bilhões de parâmetros em uma placa de 8 GB, com acesso às suas notas, lembretes, arquivos e rotinas.

![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab?logo=python&logoColor=white)
![React 19](https://img.shields.io/badge/React-19-149eca?logo=react&logoColor=white)
![llama.cpp](https://img.shields.io/badge/llama.cpp-Vulkan-3b3f46)
![Gemma 4 26B](https://img.shields.io/badge/modelo-Gemma%204%2026B--A4B-8e75f0)
![MCP](https://img.shields.io/badge/MCP-servidor-e7b16b)
[![Licença MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-4ade80)](LICENSE)

[Funções](#o-que-ele-faz) · [Telas](#telas) · [Instalação](#instalação) · [Como funciona](#como-funciona) · [Documentação](#documentação)

</div>

![Conversa em que o NICKEL responde com base nas notas do Obsidian](docs/imagens/conversa.png)

## O que ele faz

| Função | Como |
|---|---|
| **Responde com as suas notas** | Busca por significado no vault do Obsidian e segue os links entre as notas; a resposta mostra quando ele leu uma nota |
| **Pesquisa na internet** | Busca, abre páginas quando precisa e responde com o link das fontes |
| **Trabalha nos seus projetos** | Lê uma pasta conectada, planeja o que você pedir e muda os arquivos com cópia e desfazer |
| **Lembra e agenda** | Lembretes por texto ou voz, com aviso no Windows e repetição |
| **Trabalha sozinho** | Rotinas em horário fixo: ele liga o modelo, faz o pedido, avisa e desliga |
| **Lê arquivos e fotos** | PDF, Word, Excel, PowerPoint, CSV e imagens, direto na conversa |
| **Conversa por voz** | Um atalho do teclado em qualquer programa; a transcrição é local |
| **Vai junto no celular** | A mesma interface, como app, pela sua rede privada do Tailscale |
| **Atende o Claude** | Servidor MCP com lembretes, notas e memória |

Também toca Spotify, identifica músicas, envia e-mail, cria eventos na agenda e responde no WhatsApp, se você [conectar essas contas](docs/integracoes.md).

**Você continua no controle.** Enviar e-mail, criar evento ou rotina e gravar memória pedem um "sim" antes. O Monitor mostra quais notas ele leu, o que o modelo pensou, que ferramenta usou e quanto demorou.

## Telas

<table>
<tr>
<td width="50%"><img src="docs/imagens/monitor.png" alt="Monitor com o raciocínio do modelo e as ferramentas usadas"><br><b>Monitor:</b> raciocínio, ferramentas e tempo de cada resposta</td>
<td width="50%"><img src="docs/imagens/pesquisa.png" alt="Resposta com fontes da internet"><br><b>Pesquisa:</b> resposta com o link da fonte</td>
</tr>
<tr>
<td><img src="docs/imagens/rotinas.png" alt="Lista de rotinas agendadas"><br><b>Rotinas:</b> pedidos em horário fixo</td>
<td><img src="docs/imagens/configuracoes.png" alt="Tela de configurações"><br><b>Configurações:</b> ajustes sem editar arquivos</td>
</tr>
</table>

<p align="center"><img src="docs/imagens/celular.png" width="760" alt="Três telas do NICKEL no celular: início, conversa e prompts salvos"></p>

<p align="center"><sub>As respostas são do modelo local, sem edição. As notas e os lembretes foram inventados para a demonstração.</sub></p>

## Em números

Medido em dezembro de 2026 num PC com RX 6600 (8 GB), 20 GB de RAM e SSD NVMe:

| Medida | Resultado |
|---|---|
| Escrita | 17 a 20 tokens por segundo |
| Leitura do pedido | ~190 tokens por segundo |
| Ligar o modelo | ~27 s |
| Primeira palavra depois de ligar | 6,7 s |
| RAM livre com o modelo em uso | ~5 GB, com ~14 GB livres antes |
| `nickel eval` | 98% a 100% em 22 cenários |

O modelo só ocupa memória quando é usado: liga no primeiro pedido, sai depois de 20 minutos parado e cede a vez quando um vídeo começa a renderizar. As medições e o que foi preciso para chegar nelas estão no [guia do Windows](docs/deploy/local-windows-llamacpp.md).

## Instalação

**Você precisa de:** Windows 10 ou 11, placa de vídeo com 8 GB e suporte a Vulkan, 20 GB de RAM, ~20 GB livres em disco, Python 3.11+ e [ffmpeg](https://ffmpeg.org/).

```powershell
git clone https://github.com/VictorDepX/NICKEL.git
cd NICKEL
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[all]"

.\scripts\windows\get-llama.ps1                # llama.cpp
.\scripts\windows\get-model.ps1 -WithVision    # Gemma 4 em D:\models (~14 GB)
copy .env.example .env                          # ajuste conforme o guia

nickel doctor                                   # mostra o que falta
nickel up                                       # abre em http://127.0.0.1:8000
```

O [guia do Windows](docs/deploy/local-windows-llamacpp.md) traz os valores do `.env`, o início junto com o Windows e o ajuste para outras placas. Para atualizar: `.\scripts\windows\atualizar.ps1`.

| Outros modos | Onde roda o modelo | Guia |
|---|---|---|
| Linux com GPU NVIDIA de 24 GB | Ollama, na mesma máquina | [Linux](docs/deploy/linux.md) |
| Servidor 24 h | RunPod, pago por segundo | [Oracle + RunPod](docs/deploy/oracle-runpod.md) |

## Como funciona

```mermaid
flowchart LR
    subgraph canais [Canais]
        gui[Interface web]
        voz[Voz por atalho]
        cel[Celular]
        wa[WhatsApp]
    end
    subgraph pc [No seu PC]
        agente[Agente<br>FastAPI]
        modelo[Gemma 4 26B<br>llama.cpp]
        dados[(SQLite<br>conversas, lembretes, auditoria)]
        busca[(Índice de busca<br>notas e arquivos)]
    end
    subgraph ferramentas [Ferramentas]
        obs[Obsidian]
        web[Internet]
        contas[Google e Spotify]
    end
    claude[App do Claude] -- MCP --> agente
    canais --> agente
    agente <--> modelo
    agente <--> dados
    agente <--> busca
    agente --> ferramentas
```

Cada pedido passa pelo agente, que monta o contexto, chama o modelo e executa as ferramentas que ele pedir. E-mail, eventos da agenda, rotinas e memória esperam a sua confirmação. Tudo vira evento na auditoria, que alimenta o Monitor ao vivo.

- **Um modelo grande numa placa pequena.** O Gemma 4 26B é um MoE: parte das camadas fica na RAM e o resto na placa. Se a placa cair no meio de uma resposta, o NICKEL religa o modelo e refaz o pedido.
- **Workspaces.** Perfis em Markdown com instruções, ferramentas e pasta de notas próprias, sobre o mesmo modelo. O NICKEL escolhe um para cada pedido, diz qual usou e guarda a conversa nele. Veja [`workspaces/`](workspaces/README.md).
- **Decisões registradas.** Cada escolha de arquitetura tem um [ADR](docs/adr) com as alternativas descartadas.

### Privacidade

O modelo, as conversas, as notas e o índice ficam no PC, e o servidor escuta só em `127.0.0.1`. Alguns recursos usam serviços de fora:

| Recurso | O que sai do PC | Como desligar |
|---|---|---|
| Pesquisa na internet | O texto da busca e as páginas abertas | *Configurações → Pesquisar na internet* |
| Voz falada (Edge TTS) | O texto que ele fala, para a Microsoft | `TTS_PROVIDER=none`, ou uma [voz local](docs/integracoes.md#voz) |
| Servidor MCP | O que o Claude ler, para a Anthropic | Só existe se você registrar |
| Google, Spotify, WhatsApp e identificação de música | O necessário para cada pedido | Só com a conta conectada ou o recurso usado |

## Documentação

| Página | Conteúdo |
|---|---|
| [Uso](docs/uso.md) | Funções, comandos, celular, Claude e Monitor |
| [Integrações](docs/integracoes.md) | Google, Spotify, Obsidian, WhatsApp e vozes |
| [Windows](docs/deploy/local-windows-llamacpp.md) · [Linux](docs/deploy/linux.md) · [Servidor](docs/deploy/oracle-runpod.md) | Instalação e ajuste |
| [Desenvolvimento](docs/desenvolvimento.md) | Estrutura do código, testes e interface |
| [ADRs](docs/adr) | Decisões de arquitetura |
| [Processos](docs/processos/catalogo-de-eventos.md) | Eventos da auditoria e fluxo de um turno |

## Desenvolvimento

```bash
pip install -e ".[all,dev]"
pytest                              # agente, ferramentas, API
cd web && npm install && npm test   # interface
```

São 930 testes, sem GPU nem rede. Python com FastAPI e SQLite no servidor; React 19, Vite, Tailwind e shadcn/ui na interface.

## Licença

[MIT](LICENSE) © Victor Daniel
