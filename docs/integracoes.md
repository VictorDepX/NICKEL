# Integrações

Todas são opcionais. As chaves ficam no `.env`, que não vai para o git. Depois de preencher, reinicie o NICKEL e use *Conectores → Conectar*. `nickel doctor` mostra o que falta.

## Google (Gmail + Agenda)

1. No Google Cloud Console, crie um projeto e ative a Gmail API e a Google Calendar API.
2. Crie um *OAuth client ID* do tipo **Web application**, com o redirect `http://localhost:8000/auth/google/callback`.
3. Coloque o ID e o segredo no `.env`.
4. Na tela de consentimento, adicione seu e-mail como usuário de teste.

## Spotify

1. Crie um app em developer.spotify.com.
2. Cadastre o redirect **`http://127.0.0.1:8000/auth/spotify/callback`**. O Spotify não aceita `localhost`.
3. Coloque o ID e o segredo no `.env`.
4. O app fica em Development Mode, ligado à sua conta Premium.

Se ele responder "Nenhum dispositivo", abra o Spotify em algum aparelho ou defina `SPOTIFY_DEVICE_NAME`.

## Obsidian

As notas vão para `Pessoal/Pensamentos/` no vault (`OBSIDIAN_NOTES_DIR`).

- Cada nota tem frontmatter (`type: pensamento`, `categoria`, `fonte`, `status: inbox`) e guarda o texto original num callout recolhido.
- O NICKEL só **cria** arquivos, nunca edita os existentes, para não gerar conflito no Syncthing.
- O índice `Pessoal/Pensamentos/Pensamentos.md` usa Dataview.

## WhatsApp

A ponte (`whatsapp-bridge/`) usa o open-wa, um cliente não oficial, e abre um Chromium: some isso à RAM do modelo. O NICKEL lê só a conversa com você mesmo. O pareamento está no [guia do Linux](deploy/linux.md#instalar).

## Voz

- **Edge TTS** (`TTS_PROVIDER=edge`): voz neural fixa, ~2 s por frase. Precisa de internet e ffmpeg, e o texto falado vai para a Microsoft.
- **VoiceStudio/OmniVoice**: voz local, com perfil próprio. Veja o [guia](deploy/voicestudio.md).
- **Piper**: voz local e leve (`TTS_VOICE_PATH`).
