"""CLI: `nickel up | down | serve | listen | chat | keys | doctor | audit | eval`."""

from __future__ import annotations

import argparse
import asyncio
import secrets
import shutil
import sys

import httpx

from nickel.config import load_settings


def _base_url(settings) -> str:
    return f"http://{settings.host}:{settings.port}"


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    from nickel.app import SHUTDOWN

    class Server(uvicorn.Server):
        def handle_exit(self, sig, frame) -> None:
            SHUTDOWN.set()  # streams SSE abertos fecham sozinhos, sem esperar o teto abaixo
            super().handle_exit(sig, frame)

    settings = load_settings()
    config = uvicorn.Config(
        "nickel.app:main_app",
        factory=True,
        host=args.host or settings.host,
        port=args.port or settings.port,
        log_level="info",
        # Uma aba com o Monitor aberto mantém o SSE vivo: sem este teto, o Ctrl+C ficava em
        # "Waiting for connections to close" e o segundo Ctrl+C pulava o shutdown.
        timeout_graceful_shutdown=2,
    )
    server = Server(config)
    try:
        server.run()
    except KeyboardInterrupt:  # o uvicorn reenvia o SIGINT capturado após o shutdown; `uvicorn.run` faz o mesmo
        pass
    return 0 if server.started else 3  # como `uvicorn.run`: 3 quando o startup falha


def cmd_listen(_args: argparse.Namespace) -> int:
    """Atalho de teclado: alterna gravar/parar no serviço em execução."""
    settings = load_settings()
    try:
        response = httpx.post(f"{_base_url(settings)}/voice/toggle", timeout=5)
        print(response.json().get("state"))
        return 0
    except httpx.HTTPError as exc:
        print(f"NICKEL não está rodando em {_base_url(settings)}: {exc}", file=sys.stderr)
        return 1


def cmd_chat(_args: argparse.Namespace) -> int:
    settings = load_settings()
    url = f"{_base_url(settings)}/api/chat"
    print("Conversa com o NICKEL (Ctrl+D para sair).")
    while True:
        try:
            text = input("> ").strip()
        except EOFError:
            print()
            return 0
        if not text:
            continue
        try:
            response = httpx.post(url, json={"text": text}, timeout=settings.llm_timeout_seconds + 10)
            print(response.json().get("text"))
        except httpx.HTTPError as exc:
            print(f"Erro: {exc}", file=sys.stderr)


def _say(text: str) -> None:
    if sys.stdout is not None:  # `pythonw.exe` (tarefa de logon) não tem saída
        print(text)


def cmd_up(args: argparse.Namespace) -> int:
    from nickel.launcher import up

    return up(load_settings(), browser=not args.no_browser, model=args.model, bridge=not args.no_bridge, say=_say)


def cmd_down(args: argparse.Namespace) -> int:
    from nickel.launcher import down

    return down(load_settings(), keep_model=args.keep_model, say=_say)


def cmd_eval(args: argparse.Namespace) -> int:
    from nickel.evals import main as run_evals

    return run_evals(load_settings(), only=args.only, repeat=args.repeat, compare=args.compare, out=args.out)


def cmd_notes(args: argparse.Namespace) -> int:
    from nickel.notes_cli import main as run_notes

    return run_notes(load_settings(), query=" ".join(args.query), index=args.index, check=args.check)


def cmd_keys(_args: argparse.Namespace) -> int:
    from cryptography.fernet import Fernet

    print(f"OAUTH_TOKEN_KEY={Fernet.generate_key().decode()}")
    print(f"BRIDGE_TOKEN={secrets.token_urlsafe(32)}")
    return 0


def _has_cuda() -> bool:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count() > 0
    except Exception:  # biblioteca ausente ou sem suporte: para o STT dá no mesmo
        return False


async def _doctor() -> int:
    from nickel.core.host import is_oracle_cloud, memory_used_percent
    from nickel.core.llm import LLMError, make_llm
    from nickel.services import module_available

    settings = load_settings()
    problems = 0
    windows = sys.platform == "win32"

    def hint(on_windows: str, elsewhere: str) -> str:
        return on_windows if windows else elsewhere

    def extra(name: str) -> str:
        # Aspas duplas valem no PowerShell, no cmd e no bash; o venv do projeto fica explícito.
        return hint(f'.\\.venv\\Scripts\\pip install -e ".[{name}]"', f'pip install -e ".[{name}]"')

    def line(ok: bool, label: str, hint: str = "") -> None:
        nonlocal problems
        problems += 0 if ok else 1
        print(f"[{'ok' if ok else '!!'}] {label}" + (f" — {hint}" if hint and not ok else ""))

    provider = settings.llm_provider.lower()
    health: dict = {}
    try:
        client = make_llm(settings)
    except LLMError as exc:
        line(False, f"LLM ({provider})", str(exc))
    else:
        health = await client.health()
        await client.aclose()
    if provider == "ollama":
        line(health.get("ok", False), f"Ollama em {settings.llm_base_url}", "rode `ollama serve`")
        line(bool(health.get("model_present")), f"Modelo {settings.llm_model}", f"rode `ollama pull {settings.llm_model}`")
    elif health and health.get("provider") == "llamacpp":
        from nickel.core.llama_runtime import missing_files, start_command

        managed = start_command(settings) is not None
        if managed and not health.get("ok"):
            reason = missing_files(settings)
            line(reason is None, f"llama-server em {settings.llm_base_url} (desligado; liga no primeiro pedido)", reason or "")
        else:
            line(
                health.get("ok", False),
                f"llama-server em {settings.llm_base_url}",
                health.get("detail") or "rode scripts/windows/start-llama.ps1",
            )
        if health.get("ok") and health.get("detail"):
            print(f"     {health['detail']}")
    elif health:
        label = "Endpoint RunPod" if health.get("provider") == "runpod" else f"Provedor em {settings.llm_base_url}"
        line(health.get("ok", False), f"{label} ({settings.llm_model})", health.get("detail") or "confira LLM_BASE_URL e LLM_API_KEY")
        if health.get("ok") and health.get("detail"):
            print(f"     {health['detail']}")
        if health.get("provider") == "openai":
            line(bool(health.get("model_present")), f"Modelo {settings.llm_model} no provedor", "confira LLM_MODEL")

    from nickel.core.workspaces import load_workspaces

    spaces = load_workspaces(settings.workspaces_dir, settings.workspace_default)
    names = ", ".join(w.name for w in spaces.values())
    line(len(spaces) > 1, f"Workspaces ({names})", f"crie arquivos .md em {settings.workspaces_dir} (veja workspaces/)")
    if any(w.backend == "cloud" for w in spaces.values()):
        line(
            bool(settings.llm_cloud_base_url),
            "Backend cloud (LLM_CLOUD_BASE_URL)",
            "há workspace com `backend: cloud`; sem isso ele usa o modelo local",
        )

    line(bool(settings.oauth_token_key), "OAUTH_TOKEN_KEY", "gere com `nickel keys`")
    line(bool(settings.bridge_token), "BRIDGE_TOKEN", "gere com `nickel keys`")
    vault_ok = bool(settings.obsidian_vault_path and settings.obsidian_vault_path.is_dir())
    line(vault_ok, f"Vault Obsidian ({settings.obsidian_vault_path})", "a pasta não existe; ajuste OBSIDIAN_VAULT_PATH no .env")
    if vault_ok:
        from nickel.core.embedder import Embedder

        if not settings.semantic_search:
            line(True, "Busca nas notas só por palavras (SEMANTIC_SEARCH=false)")
        elif missing := Embedder.missing_packages():
            line(False, f"Busca por significado (falta {', '.join(missing)})", extra("search"))
        else:
            ready = Embedder(settings.data_dir / "models" / "e5-small").downloaded
            line(ready, "Modelo de busca (e5-small, ~130 MB)", "o NICKEL baixa sozinho ao subir, ou rode `nickel notes --index`")
    from nickel.core.maintenance import backups

    if settings.backup_keep > 0:
        copies = backups(settings.backup_dir)
        line(bool(copies), f"Cópia do banco ({copies[0].name})" if copies else "Cópia do banco", "o NICKEL faz a primeira ao subir")
    if settings.remote_host:
        line(bool(settings.remote_user), f"Celular: https://{settings.remote_host}", "falta a conta; rode scripts\\windows\\celular.ps1")
    from nickel.core.files import missing_packages

    line(not missing_packages(), "Leitura de PDF, DOCX, XLSX e PPTX", extra("files"))
    stt_ok = module_available("faster_whisper")
    if settings.web_search:
        line(module_available("ddgs") and module_available("trafilatura"), "Pesquisa na internet", extra("web"))
    line(stt_ok, f"faster-whisper (STT {settings.stt_model}, {settings.stt_device})", extra("voice"))
    if stt_ok and settings.stt_device == "cuda" and not _has_cuda():
        line(False, "GPU NVIDIA para a transcrição", "não há CUDA aqui: use STT_DEVICE=cpu e STT_COMPUTE_TYPE=int8 no .env")
    if settings.voice_enabled and module_available("sounddevice"):
        from nickel.speech.recorder import has_microphone

        line(has_microphone(), "Microfone", "nenhum ligado; conecte um (não precisa reiniciar o NICKEL)")
    # A GUI fala mesmo sem VOICE_ENABLED/WA_VOICE_REPLIES: a voz de saída é sempre checada.
    from nickel.services import TTS_CHOICES, resolve_tts_provider

    choice = (settings.tts_provider or "auto").lower()
    if choice not in TTS_CHOICES:
        line(False, f"TTS_PROVIDER inválido: {settings.tts_provider} (use {'|'.join(TTS_CHOICES)})")
    provider = resolve_tts_provider(settings)
    if provider == "voicestudio":
        from nickel.speech.voicestudio import VoiceStudioSpeaker

        speaker = VoiceStudioSpeaker(settings, settings.data_dir / "tmp")
        try:
            tts_health = await asyncio.wait_for(speaker.health(), 5)
        except Exception:
            tts_health = {"ok": False, "offline": True, "detail": "sem resposta em 5 s"}
        finally:
            await speaker.aclose()
        url = settings.voicestudio_url or "http://127.0.0.1:3900"
        if tts_health.get("ok"):
            line(True, f"VoiceStudio em {url} (voz: {settings.voicestudio_voice})")
        elif tts_health.get("offline"):
            line(False, f"VoiceStudio em {url}", "abra o app VoiceStudio")
        else:
            line(False, f"VoiceStudio em {url}", tts_health.get("detail") or "resposta inesperada")
    elif provider == "edge":
        line(module_available("edge_tts"), f"edge-tts (voz {settings.edge_tts_voice})", "pip install edge-tts")
        line(bool(shutil.which("ffmpeg")), "ffmpeg (converte a voz do Edge)", hint("winget install Gyan.FFmpeg", "sudo apt install ffmpeg"))
    elif provider == "piper":
        line(module_available("piper"), "piper-tts (TTS)", extra("voice"))
        voice_ok = bool(settings.tts_voice_path and settings.tts_voice_path.exists())
        line(voice_ok, f"Voz do Piper ({settings.tts_voice_path})", "baixe a voz (veja o README)")
    elif choice == "none":
        line(True, "Voz desligada (TTS_PROVIDER=none)")
    elif choice == "piper":
        line(False, "Voz", "configure TTS_VOICE_PATH")
    else:
        line(False, "Voz", "configure VOICESTUDIO_URL ou TTS_VOICE_PATH")
    if settings.voice_enabled:
        line(module_available("sounddevice"), "sounddevice (microfone)", extra("voice"))
        if windows:
            from nickel.channels.hotkey import parse_hotkey

            try:
                parse_hotkey(settings.voice_hotkey)
                line(True, f"Atalho de voz ({settings.voice_hotkey})")
            except ValueError as exc:
                line(False, "Atalho de voz", f"{exc}; ajuste VOICE_HOTKEY")
    if settings.voice_notify:
        from nickel.core.desktop import notifications_available

        line(
            notifications_available(),
            hint("Notificações do Windows", "notify-send"),
            hint("powershell.exe não está no PATH", "sudo apt install libnotify-bin"),
        )
    line(module_available("shazamio"), "shazamio (música)", extra("music"))
    line(module_available("yt_dlp"), "yt-dlp (YouTube)", extra("music"))
    line(bool(shutil.which("ffmpeg")), "ffmpeg", hint("winget install Gyan.FFmpeg", "sudo apt install ffmpeg"))
    try:
        response = httpx.get(f"{settings.wa_bridge_url}/health", timeout=3)
        ready = response.json().get("ready", False)
    except (httpx.HTTPError, ValueError):
        ready = False
    line(
        ready,
        f"Bridge WhatsApp ({settings.wa_bridge_url})",
        hint(
            "instale com `npm ci` em whatsapp-bridge, rode `nickel up` e escaneie o QR em data\\logs\\bridge.log",
            "veja `journalctl --user -u nickel-whatsapp`",
        ),
    )

    if is_oracle_cloud():
        used = memory_used_percent()
        if used is not None:
            line(
                used >= 25,
                f"Memória em uso na VM Oracle: {used:.0f}%",
                "abaixo de 20% por 7 dias (com CPU e rede baixas) a Oracle pode recuperar a VM; "
                "reduza a RAM da instância ou veja docs/deploy/oracle-runpod.md",
            )

    print("\nTudo certo." if problems == 0 else f"\n{problems} item(ns) pendente(s).")
    return 0 if problems == 0 else 1


def cmd_doctor(_args: argparse.Namespace) -> int:
    return asyncio.run(_doctor())


def cmd_audit(args: argparse.Namespace) -> int:
    import json
    from pathlib import Path

    if args.audit_command == "docs":
        from nickel.core.docs_gen import write_docs

        for path in write_docs(Path(args.out)):
            print(f"Gerado: {path}")
        return 0

    from nickel.core.db import Database
    from nickel.core.report import render_run_report
    from nickel.core.stores import AuditLog

    settings = load_settings()
    audit = AuditLog(Database(settings.db_path))
    if args.audit_command == "report":
        events = audit.run(args.run_id)
        if not events:
            print(f"Execução não encontrada: {args.run_id}", file=sys.stderr)
            return 1
        print(render_run_report(events), end="")
        return 0

    # export
    rows = audit.db.query(
        "SELECT run_id, MAX(id) AS last_id FROM audit WHERE run_id IS NOT NULL AND at >= ? GROUP BY run_id ORDER BY last_id DESC",
        (args.since or "",),
    )
    if args.format == "md":
        parts = []
        for row in rows:
            events = [e for e in audit.run(row["run_id"]) if e["at"] >= (args.since or "")]
            parts.append(render_run_report(events))
        print("\n".join(parts), end="")
        return 0
    events = audit.db.query("SELECT * FROM audit WHERE at >= ? ORDER BY id ASC", (args.since or "",))
    for event in events:
        event["detail"] = json.loads(event["detail"] or "{}")
        print(json.dumps(event, ensure_ascii=False))
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    """Sem opções, é o processo que o Claude abre: nada pode ir para o stdout além do protocolo."""
    from nickel import mcp_server

    if not (args.instalar or args.remover):
        mcp_server.run()
        return 0
    settings = load_settings()
    paths = mcp_server.desktop_configs()
    if not paths:
        print("Não achei o app do Claude neste computador.")
        return 1
    for path in paths:
        try:
            changed = mcp_server.register(path, f"http://127.0.0.1:{settings.port}", remove=args.remover)
        except (OSError, ValueError) as exc:
            print(f"Não mexi em {path}: {exc}")
            return 1
        print(f"{'Atualizado' if changed else 'Já estava certo'}: {path}")
    if args.instalar:
        print("Feche e abra o app do Claude. Com o NICKEL aberto, ele passa a ver lembretes, notas e memória.")
        print("O que o Claude ler vai para os servidores da Anthropic, como qualquer mensagem da conversa.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="nickel", description="Assistente pessoal local.")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve", help="Sobe a API, a UI e os serviços de fundo")
    serve.add_argument("--host")
    serve.add_argument("--port", type=int)
    serve.set_defaults(func=cmd_serve)
    up = sub.add_parser("up", help="Sobe o servidor e a ponte do WhatsApp em segundo plano e abre a GUI")
    up.add_argument("--no-browser", action="store_true", help="Não abre a GUI")
    up.add_argument("--no-bridge", action="store_true", help="Não sobe a ponte do WhatsApp")
    up.add_argument("--model", action="store_true", help="Já carrega o modelo (sem isto, ele liga no primeiro pedido)")
    up.set_defaults(func=cmd_up)
    down = sub.add_parser("down", help="Encerra o servidor, a ponte e o modelo")
    down.add_argument("--keep-model", action="store_true", help="Deixa o modelo carregado")
    down.set_defaults(func=cmd_down)
    evals = sub.add_parser("eval", help="Mede o modelo real num conjunto fixo de pedidos (não usa seus dados)")
    evals.add_argument("--only", help="Só os cenários com este texto no nome")
    evals.add_argument("--repeat", type=int, default=1, help="Repetições por cenário")
    evals.add_argument("--compare", help="JSON de uma avaliação anterior")
    evals.add_argument("--out", help="Onde gravar o JSON (padrão: data/evals/<data>.json)")
    evals.set_defaults(func=cmd_eval)
    notes = sub.add_parser("notes", help="Busca nas notas do vault, carrega o índice ou mede a busca")
    notes.add_argument("query", nargs="*", help="O que procurar")
    notes.add_argument("--index", action="store_true", help="Baixa o modelo de busca e indexa tudo agora")
    notes.add_argument("--check", metavar="ARQUIVO", help="Mede a busca com perguntas suas (`pergunta ; título da nota` por linha)")
    notes.set_defaults(func=cmd_notes)
    sub.add_parser("listen", help="Alterna gravar/parar (use num atalho de teclado)").set_defaults(func=cmd_listen)
    sub.add_parser("chat", help="Conversa por texto no terminal").set_defaults(func=cmd_chat)
    sub.add_parser("keys", help="Gera OAUTH_TOKEN_KEY e BRIDGE_TOKEN").set_defaults(func=cmd_keys)
    sub.add_parser("doctor", help="Verifica dependências e configuração").set_defaults(func=cmd_doctor)
    mcp = sub.add_parser("mcp", help="Servidor MCP: lembretes, notas e memória para o Claude")
    mcp.add_argument("--instalar", action="store_true", help="Registra o NICKEL no app do Claude deste computador")
    mcp.add_argument("--remover", action="store_true", help="Tira o registro")
    mcp.set_defaults(func=cmd_mcp)
    audit = sub.add_parser("audit", help="Documentação e relatórios de auditoria")
    audit.set_defaults(func=cmd_audit)
    audit_sub = audit.add_subparsers(dest="audit_command", required=True)
    docs = audit_sub.add_parser("docs", help="Regrava docs/processos a partir do catálogo de eventos")
    docs.add_argument("--out", default="docs/processos")
    report = audit_sub.add_parser("report", help="Imprime o relatório de uma execução")
    report.add_argument("run_id")
    export = audit_sub.add_parser("export", help="Exporta eventos de auditoria")
    export.add_argument("--since", help="Data/hora ISO; só eventos com at >= valor")
    export.add_argument("--format", choices=["jsonl", "md"], default="jsonl")
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
