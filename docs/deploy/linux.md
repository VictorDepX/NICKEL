# Instalação no Linux

Para um Linux com GPU NVIDIA, com o modelo no Ollama. Para uma VM sem GPU, veja o [guia da Oracle com RunPod](oracle-runpod.md).

## Requisitos

- Linux com GPU NVIDIA de 24 GB (o `qwen3.6:27b` ocupa ~19 GB).
- Python 3.11+, Node.js 20+, ffmpeg.
- Spotify Premium: o Development Mode da API exige isso desde fev/2026.
- Vault do Obsidian nesta máquina (sincronizado, se for o caso).

## Instalar

```bash
./scripts/install.sh          # pacotes, Ollama + modelo, .venv, voz do Piper, bridge, .env com chaves
$EDITOR .env                  # OBSIDIAN_VAULT_PATH, Google, Spotify
./scripts/install-services.sh # serviços systemd de usuário + comando nickel-listen
```

Depois:

1. **Pareie o WhatsApp.** Rode `journalctl --user -fu nickel-whatsapp` e escaneie o QR em *WhatsApp → Aparelhos conectados → Conectar um aparelho*. A sessão fica em `data/wa-session/`.
2. **Converse.** No celular, abra a conversa *"Você"* (mensagem para você mesmo). O NICKEL lê só esse chat e responde nele.
3. **Conecte Google e Spotify.** Abra `http://127.0.0.1:8000` e use *Conexões → Conectar*.
4. **Configure o atalho de voz.**
   - GNOME: *Configurações → Teclado → Atalhos personalizados*, comando `~/.local/bin/nickel-listen`.
   - KDE: *Atalhos personalizados*, mesmo comando.
   - Uso: aperte uma vez para falar. Ele para sozinho após 1,5 s de silêncio, ou quando você aperta de novo. Enquanto ele fala, apertar interrompe.
5. **Confira.** `nickel doctor` lista o que falta.

Google, Spotify e Obsidian: [`docs/integracoes.md`](../integracoes.md).

## Problemas comuns

- **Primeira resposta demora (modo servidor).** É a partida a frio do worker no RunPod. O WhatsApp avisa depois de `WA_SLOW_NOTICE_SECONDS`. Para respostas mais rápidas, aumente o *Idle timeout* do endpoint (custa mais).
- **Falta VRAM (CUDA OOM).** Reduza `LLM_NUM_CTX` ou mova o STT para a CPU com `STT_DEVICE=cpu` e `STT_COMPUTE_TYPE=int8`.
- **WhatsApp desconectou.** Rode `systemctl --user restart nickel-whatsapp` e, se pedir, escaneie o QR de novo. O open-wa é um cliente não oficial: use com moderação.
- **Notificação ou áudio não saem pelo serviço.** Rode `systemctl --user import-environment DISPLAY WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS` e reinicie o `nickel`.
