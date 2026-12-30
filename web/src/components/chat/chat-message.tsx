import { useState } from "react";
import { ChevronDownIcon, CopyIcon, PencilIcon, RefreshCwIcon, Volume2Icon } from "lucide-react";
import { Message, MessageAction, MessageActions, MessageContent, MessageResponse } from "@/components/ai-elements/message";
import { SentFile, type SentFileData } from "@/components/chat/file-chips";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { WorkspaceTag, useWorkspaceLook } from "@/components/workspace-tag";
import { useWorkspaces } from "@/hooks/use-shell-data";
import type { MessageAttachment } from "@/lib/api";
import { messageTime } from "@/lib/chat-turn";
import { formatDuration, num } from "@/lib/monitor-core";
import { cn } from "@/lib/utils";

const CHANNELS: Record<string, string> = { whatsapp: "whatsapp", voice: "voz", ui: "ui", lembrete: "lembrete", rotina: "rotina" };
export const VOICE_OFF_TITLE = "Voz desligada: configure TTS_PROVIDER (edge, VoiceStudio ou Piper) para ouvir as respostas.";

export interface ChatMessageData {
  role: string;
  content: string;
  channel?: string;
  created_at: string;
  attachments?: MessageAttachment[];
  workspace?: string | null;
}

interface ChatMessageProps {
  message: ChatMessageData;
  /** Números do turno, quando esta é a resposta do turno atual. */
  durationMs?: number | null;
  tokensPerSecond?: number | null;
  voiceOn?: boolean;
  onListen?: (text: string) => void;
  onCopy?: (text: string) => void;
  /** Só na última resposta: gera outra para a mesma pergunta. */
  onRetry?: () => void;
  /** Só na última resposta: refaz a pergunta em outro workspace. */
  onRedoIn?: (workspace: string) => void;
  /** Só na última pergunta: volta com o texto para a caixa. */
  onEdit?: () => void;
  /** O turno atual já mostra os blocos de ferramenta desta resposta. */
  hideTools?: boolean;
  /** Há vault: arquivos enviados ganham "Salvar no vault". */
  canSaveFiles?: boolean;
}

const ACTION = "h-11 min-w-11 w-auto gap-1 px-2 text-xs md:h-8 md:min-w-0 text-muted-foreground";
const URL_RE = /(https?:\/\/[^\s<]+)/g;

function Linkified({ text }: { text: string }) {
  const parts = text.split(URL_RE);
  return (
    <p className="break-words whitespace-pre-wrap">
      {parts.map((part, i) =>
        i % 2 === 1 ? (
          <a key={i} href={part} target="_blank" rel="noopener noreferrer" className="text-ice underline-offset-2 hover:underline">
            {part}
          </a>
        ) : (
          part
        ),
      )}
    </p>
  );
}

function toolItems(attachments: MessageAttachment[] | undefined) {
  return (attachments ?? [])
    .filter((a): a is Extract<MessageAttachment, { type: "tools" }> => a.type === "tools")
    .flatMap((a) => a.items ?? []);
}

/** Texto que o servidor grava quando a foto vai sozinha: com a foto na tela, ele só repetiria o óbvio. */
export const NO_IMAGE_TEXT = "(imagem sem legenda)";
export const NO_FILE_TEXT = "(arquivo sem pergunta)";

function Photo({ url }: { url: string | undefined }) {
  const [gone, setGone] = useState(!url);
  if (gone) return <span className="text-xs text-subtle-foreground">[imagem não está mais disponível]</span>;
  return (
    <a href={url} target="_blank" rel="noopener noreferrer" className="block w-fit overflow-hidden rounded-xl">
      <img src={url} alt="Foto enviada" onError={() => setGone(true)} className="max-h-64 min-h-16 max-w-full bg-muted object-contain" />
    </a>
  );
}

/** Workspace que respondeu. Na última resposta, abre a lista para refazer em outro. */
function AnsweredBy({ id, onRedoIn }: { id: string; onRedoIn?: (workspace: string) => void }) {
  const { data } = useWorkspaces();
  const { name } = useWorkspaceLook(id);
  const others = data?.items.filter((ws) => ws.id !== id) ?? [];
  if (!onRedoIn || !others.length) return <WorkspaceTag id={id} className="text-muted-foreground" />;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          aria-label={`Respondido por ${name}. Refazer em outro workspace`}
          title="Refazer em outro workspace"
          className="-ml-2 h-11 gap-1.5 px-2 text-xs font-normal text-muted-foreground md:h-8"
        >
          <WorkspaceTag id={id} />
          <ChevronDownIcon className="size-3 opacity-70" aria-hidden="true" />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start">
        <DropdownMenuLabel className="text-xs font-normal text-muted-foreground">Refazer em</DropdownMenuLabel>
        {others.map((ws) => (
          <DropdownMenuItem key={ws.id} onSelect={() => onRedoIn(ws.id)}>
            <WorkspaceTag id={ws.id} />
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** Uma mensagem da conversa: usuário em balão à direita; NICKEL sem balão, em markdown, com meta e ações. */
export function ChatMessage({ message, durationMs, tokensPerSecond, voiceOn = true, onListen, onCopy, onRetry, onRedoIn, onEdit, hideTools = false, canSaveFiles = false }: ChatMessageProps) {
  const system = message.channel === "lembrete" || message.role === "system";
  const from = message.role === "user" && !system ? "user" : "assistant";
  const tools = hideTools ? [] : toolItems(message.attachments);
  const photos = (message.attachments ?? []).filter((a) => a.type === "image") as { url?: string }[];
  const files = (message.attachments ?? []).filter((a) => a.type === "file") as SentFileData[];
  const audio = (message.attachments ?? []).some((a) => a.type === "audio");
  const placeholder = (photos.length && message.content === NO_IMAGE_TEXT) || (files.length && message.content === NO_FILE_TEXT);
  const text = placeholder ? "" : message.content;
  const meta = [
    message.channel ? CHANNELS[message.channel] ?? message.channel : null,
    messageTime(message.created_at),
    durationMs != null ? formatDuration(durationMs) : null,
    tokensPerSecond != null ? `${num(tokensPerSecond, 1)} tok/s` : null,
  ].filter(Boolean) as string[];

  return (
    <Message from={from} data-role={from}>
      <MessageContent className={cn(system && "text-muted-foreground")}>
        {photos.length ? (
          <div className="flex flex-wrap gap-2">
            {photos.map((photo, i) => (
              <Photo key={photo.url ?? i} url={photo.url} />
            ))}
          </div>
        ) : null}
        {files.length ? (
          <div className="flex flex-col items-start gap-2" aria-label="Arquivos enviados">
            {files.map((file, i) => (
              <SentFile key={file.id ?? i} file={file} canSave={canSaveFiles} />
            ))}
          </div>
        ) : null}
        {audio ? <span className="text-xs text-subtle-foreground">[áudio]</span> : null}
        {from === "assistant" ? <MessageResponse>{text}</MessageResponse> : text ? <Linkified text={text} /> : null}
      </MessageContent>
      {tools.length ? (
        <div className="flex flex-wrap gap-1.5" aria-label="Ferramentas usadas">
          {tools.map((tool, i) => (
            <span
              key={`${tool.name}-${i}`}
              className={cn(
                "inline-flex h-[22px] items-center rounded-md px-2 font-mono text-xs",
                tool.ok ? "bg-success/12 text-[#86efac]" : "bg-destructive/12 text-destructive-foreground",
              )}
            >
              {tool.ok ? "ok" : "erro"} · {tool.name}
            </span>
          ))}
        </div>
      ) : null}
      <div className={cn("flex flex-wrap items-center gap-1.5 text-xs text-subtle-foreground", from === "user" && "justify-end")}>
        {from === "assistant" && message.workspace && !system ? <AnsweredBy id={message.workspace} onRedoIn={onRedoIn} /> : null}
        {meta.map((part, i) => (
          <span key={i} className={i === 0 && message.channel ? "font-mono" : undefined}>
            {i > 0 || (from === "assistant" && message.workspace && !system) ? "· " : ""}
            {part}
          </span>
        ))}
        {from === "assistant" && text.trim() && onCopy ? (
          <MessageActions className="ml-1">
            <MessageAction
              label="Ouvir"
              tooltip={voiceOn ? "Ouça esta resposta em voz alta" : VOICE_OFF_TITLE}
              disabled={!voiceOn}
              onClick={() => onListen?.(text)}
              className={ACTION}
            >
              <Volume2Icon className="size-3.5" aria-hidden="true" />
              <span aria-hidden="true">Ouvir</span>
            </MessageAction>
            <MessageAction
              label="Copiar"
              tooltip="Copiar a resposta"
              onClick={() => onCopy?.(text)}
              className={ACTION}
            >
              <CopyIcon className="size-3.5" aria-hidden="true" />
              <span aria-hidden="true">Copiar</span>
            </MessageAction>
            {onRetry ? (
              <MessageAction label="Repetir" tooltip="Gerar outra resposta" onClick={onRetry} className={ACTION}>
                <RefreshCwIcon className="size-3.5" aria-hidden="true" />
                <span aria-hidden="true">Repetir</span>
              </MessageAction>
            ) : null}
          </MessageActions>
        ) : null}
        {from === "user" && onEdit ? (
          <MessageActions className="ml-1">
            <MessageAction label="Editar" tooltip="Editar e perguntar de novo" onClick={onEdit} className={ACTION}>
              <PencilIcon className="size-3.5" aria-hidden="true" />
              <span aria-hidden="true">Editar</span>
            </MessageAction>
          </MessageActions>
        ) : null}
      </div>
    </Message>
  );
}
