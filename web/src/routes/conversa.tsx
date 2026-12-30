import { useEffect, useMemo, useRef, useState } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BrainIcon, GhostIcon, MicIcon, PaperclipIcon, SearchIcon, SquareIcon, SquarePenIcon, Volume2Icon } from "lucide-react";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { toast } from "sonner";
import {
  Conversation,
  ConversationContent,
  ConversationEmptyState,
  ConversationScrollButton,
} from "@/components/ai-elements/conversation";
import {
  PromptInput,
  PromptInputBody,
  PromptInputButton,
  PromptInputFooter,
  PromptInputSubmit,
  PromptInputTextarea,
  PromptInputTools,
  type PromptInputMessage,
} from "@/components/ai-elements/prompt-input";
import { openChatSearch } from "@/components/chat-search";
import { ChatMessage, NO_FILE_TEXT, NO_IMAGE_TEXT, VOICE_OFF_TITLE } from "@/components/chat/chat-message";
import { FileDraft } from "@/components/chat/file-chips";
import { ImageDraft } from "@/components/chat/image-draft";
import { ConfirmationCard } from "@/components/chat/confirmation-card";
import { PromptMenu, usePromptMenu } from "@/components/chat/prompt-menu";
import { StatusLine, useNow } from "@/components/chat/status-line";
import { TurnActivity } from "@/components/chat/turn-activity";
import { VoiceBar } from "@/components/chat/voice-bar";
import { useRefreshConversations } from "@/components/conversation-menu";
import { Orb } from "@/components/orb";
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { Toggle } from "@/components/ui/toggle";
import { WorkspacePicker } from "@/components/workspace-tag";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { APP_STATE_KEY, useAppState } from "@/hooks/use-app-state";
import { useEvents } from "@/hooks/use-events";
import { useFileDraft, type DraftFile } from "@/hooks/use-file-draft";
import { useImageDraft } from "@/hooks/use-image-draft";
import { useOpenContinuous } from "@/hooks/use-open-continuous";
import { useResolvePending } from "@/hooks/use-resolve-pending";
import { CONVERSATIONS_KEY, PENDING_KEY, useConversations, usePending, useWorkspaces } from "@/hooks/use-shell-data";
import {
  ApiError,
  createConversation,
  discardConversation,
  getMessages,
  getPreferences,
  moveConversation,
  sendChat,
  setPreferences,
  stopChat,
  toggleVoice,
  ttsSpeak,
  ttsStop,
  type SavedPrompt,
  type StoredMessage,
} from "@/lib/api";
import { activityPlacement, lastServerId, pendingLocals, turnAnchor, turnView, type LocalMessage } from "@/lib/chat-turn";
import { AWAY, canReadHere, readHere } from "@/lib/device";
import { chatStatus, type AuditEvent } from "@/lib/monitor-core";
import { MESSAGES_KEY, NEW_CHAT, chatPath, handoff, isTemporary, readThink, writeThink } from "@/lib/conversa-prefs";
import { FILE_EXTENSIONS, documentFiles } from "@/lib/files";
import { imageFiles, type DraftImage } from "@/lib/images";
import { cn } from "@/lib/utils";

export const PREFERENCES_KEY = ["preferences"] as const;

const TOGGLE_PILL =
  "h-auto min-h-11 gap-1.5 rounded-full border border-input px-3.5 text-[12.5px] text-muted-foreground hover:bg-muted hover:text-foreground md:min-h-9 data-[state=on]:border-[#2e3a47] data-[state=on]:bg-accent data-[state=on]:text-accent-foreground";

/** Ferramentas que só leem: repetir a pergunta não faz nada duas vezes. */
const READ_ONLY = /_(?:search|read|list)$/;

/** Ações que a última resposta executou e que "Repetir" poderia executar de novo. */
function actionsOf(message: StoredMessage | undefined): string[] {
  return (message?.attachments ?? []).flatMap((item) =>
    item.type === "tools" ? item.items.filter((tool) => tool.ok && !READ_ONLY.test(tool.name)).map((tool) => tool.name) : [],
  );
}

const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** Eventos que mudam o histórico (turno terminou) ou as confirmações pendentes. */
function useChatInvalidation() {
  const queryClient = useQueryClient();
  const { state } = useEvents();
  const seen = useRef<number | null>(null);
  useEffect(() => {
    const previous = seen.current;
    seen.current = state.lastId;
    if (previous === null) return;
    const fresh = state.timeline.filter((e: AuditEvent) => e.id > previous);
    if (fresh.some((e) => e.kind === "confirmation")) {
      void queryClient.invalidateQueries({ queryKey: PENDING_KEY });
    }
    if (fresh.some((e) => e.kind === "prompt")) {
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY }); // a primeira mensagem já deu o título
    }
    if (fresh.some((e) => e.kind === "confirmation" || (e.kind === "turn" && (e.status === "done" || e.status === "error")))) {
      void queryClient.invalidateQueries({ queryKey: MESSAGES_KEY });
      void queryClient.invalidateQueries({ queryKey: CONVERSATIONS_KEY });
    }
  }, [state.lastId, state.timeline, queryClient]);
}

function ErrorCard({ title, message }: { title: string; message: string }) {
  return (
    <div role="alert" className="w-full max-w-[92%] rounded-[18px] border border-destructive/35 bg-destructive/10 px-4 py-3 text-sm">
      <p className="font-medium text-destructive-foreground">{title}</p>
      <p className="mt-1 break-words text-muted-foreground">{message}</p>
    </div>
  );
}

/** Cada conversa é uma tela nova: rascunho, erro e resposta em curso não passam de uma para a outra. */
export default function Conversa() {
  const { chat } = useParams();
  // Sair da conversa temporária, ou fechar a aba, apaga o que ela tinha.
  useEffect(() => {
    if (!chat || !isTemporary(chat)) return;
    const discard = () => void discardConversation(chat);
    window.addEventListener("pagehide", discard);
    return () => {
      window.removeEventListener("pagehide", discard);
      // Remontagem na mesma tela não é saída: o endereço ainda é o dela.
      setTimeout(() => window.location.hash.endsWith(chat) || discard());
    };
  }, [chat]);
  return <Chat key={chat ?? ""} chat={chat ?? null} />;
}

function Chat({ chat }: { chat: string | null }) {
  const isNew = chat === NEW_CHAT;
  const [wantTemporary, setWantTemporary] = useState(false);
  const temporary = isNew ? wantTemporary : isTemporary(chat);
  const queryClient = useQueryClient();
  const location = useLocation();
  const navigate = useNavigate();
  const { state, connected } = useEvents();
  const { data: appState } = useAppState();
  const { data: workspaces } = useWorkspaces();
  const { data: pending } = usePending();
  useChatInvalidation();

  const workspaceId = appState?.workspace ?? workspaces?.active ?? "";
  const messages = useQuery({
    queryKey: chat ? [...MESSAGES_KEY, "chat", chat] : [...MESSAGES_KEY, workspaceId],
    queryFn: () => (chat ? getMessages(120, undefined, chat) : getMessages(120, workspaceId || undefined)),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
    enabled: !isNew,
  });
  const preferences = useQuery({ queryKey: PREFERENCES_KEY, queryFn: getPreferences });

  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState<{ title: string; message: string } | null>(null);
  const [live, setLive] = useState<string | null>(null); // texto da resposta que está sendo escrita
  const [runId, setRunId] = useState<string | null>(null);
  const [stopping, setStopping] = useState(false);
  /** Refazendo: as mensagens a partir desta já saíram da tela. */
  const [hiddenFrom, setHiddenFrom] = useState<number | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const [confirmRetry, setConfirmRetry] = useState<{ id: number; actions: string[]; workspace?: string } | null>(null);
  const textarea = useRef<HTMLTextAreaElement>(null);
  const [locals, setLocals] = useState<LocalMessage[]>([]);
  const photos = useImageDraft();
  const documents = useFileDraft();
  const fileInput = useRef<HTMLInputElement>(null);
  const [thinkChoice, setThinkChoice] = useState<boolean | null>(readThink);

  const think = thinkChoice ?? appState?.think_default ?? false;
  const speak = preferences.data?.speak ?? false;
  // Longe do PC (celular), a fala sai neste aparelho e o microfone do PC fica fora de alcance.
  const voiceOn = AWAY ? canReadHere() : Boolean(appState?.voice?.tts?.provider);
  const micAvailable = !AWAY && appState?.voice?.available === true;
  const noVision = appState?.llm.runtime?.vision === false;
  const attachFull = documents.full && (noVision || photos.full);
  const canSaveFiles = appState?.obsidian.available === true;

  const status = chatStatus(state, 0);
  const now = useNow(status.active);
  const turn = useMemo(() => {
    const view = turnView(state, now);
    return view && view.chat === chat ? view : null; // um turno de outra conversa não aparece nesta
  }, [state, now, chat]);

  const { data: conversations } = useConversations();
  const row = chat ? conversations?.find((item) => item.id === chat) : undefined;
  const title = temporary ? "Conversa temporária" : isNew ? "Nova conversa" : row?.title;

  // Workspace: numa conversa nova vai no endereço (`?ws=`); numa aberta, muda onde ela está guardada; na contínua, abre a de outro.
  const [params, setParams] = useSearchParams();
  const wanted = isNew ? params.get("ws") : null;
  const auto = workspaces?.auto ?? true;
  const refreshConversations = useRefreshConversations();
  const openContinuous = useOpenContinuous();
  const move = useMutation({
    mutationFn: (workspace: string | null) => moveConversation(chat!, workspace),
    onError: (err) => void toast.error(`Falha ao mudar o workspace: ${errorText(err)}`),
    onSettled: refreshConversations,
  });
  const pickWorkspace = (workspace: string | null) => {
    if (isNew) setParams(workspace ? { ws: workspace } : {}, { replace: true });
    else if (chat) move.mutate(workspace);
    else if (workspace) openContinuous.mutate(workspace);
  };

  const server = useMemo(
    () => (messages.data ?? []).filter((m) => hiddenFrom === null || m.id < hiddenFrom),
    [messages.data, hiddenFrom],
  );
  const lastUser = [...server].reverse().find((m) => m.role === "user" && m.channel !== "rotina");
  const lastReply = server.at(-1)?.role === "assistant" ? server.at(-1) : undefined;
  const unsynced = useMemo(() => pendingLocals(server, locals), [server, locals]);
  const anchor = turnAnchor(server, turn);

  const speakPref = useMutation({
    mutationFn: (value: boolean) => setPreferences({ speak: value }),
    onMutate: async (value) => {
      const previous = queryClient.getQueryData(PREFERENCES_KEY);
      queryClient.setQueryData(PREFERENCES_KEY, { speak: value });
      return { previous };
    },
    onError: (err, _value, context) => {
      queryClient.setQueryData(PREFERENCES_KEY, context?.previous);
      toast.error(`Falha ao salvar a preferência: ${errorText(err)}`);
    },
  });

  const addLocal = (role: LocalMessage["role"], content: string, images: DraftImage[] = [], files: DraftFile[] = [], workspace?: string): LocalMessage => {
    const local: LocalMessage = {
      key: `${role}-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
      role,
      content,
      created_at: new Date().toISOString(),
      attachments: [
        ...images.map((image) => ({ type: "image" as const, url: image.url })),
        ...files.map(({ file, name, size }) => ({ type: "file" as const, id: file?.id, name, size, pages: file?.pages })),
      ],
      workspace,
      afterId: lastServerId(messages.data),
    };
    setLocals((prev) => [...prev, local]);
    return local;
  };

  /** Busca o histórico de novo; `true` se veio. */
  const syncMessages = async () => {
    try {
      await queryClient.invalidateQueries({ queryKey: MESSAGES_KEY }, { throwOnError: true });
      return true;
    } catch {
      return false;
    }
  };

  /** Fotos e documentos do seletor, do soltar ou do colar. */
  const attach = (list: File[]) => {
    const pictures = imageFiles(list);
    if (pictures.length && noVision) toast.warning("O modelo está sem visão (ligue “Aceitar fotos” nas Configurações).");
    else if (pictures.length) void photos.add(pictures);
    void documents.add(list);
  };

  /** Envia a mensagem e mostra a resposta conforme o modelo escreve. `replaceId` refaz uma mensagem antiga; `workspace` escolhe quem responde. */
  const send = async (value: string, images: DraftImage[], files: DraftFile[], replaceId?: number, workspace?: string) => {
    setError(null);
    setSending(true);
    const original = replaceId === undefined ? undefined : messages.data?.find((m) => m.id === replaceId);
    if (replaceId !== undefined) {
      setHiddenFrom(replaceId);
      setLocals([]); // as cópias locais do que está sendo refeito não têm mais par no servidor e voltariam à tela
    }
    const mine = addLocal("user", value || original?.content || (images.length ? NO_IMAGE_TEXT : NO_FILE_TEXT), images, files);
    if (original) setLocals((prev) => prev.map((m) => (m.key === mine.key ? { ...m, attachments: original.attachments } : m)));
    try {
      const reply = await sendChat(
        {
          text: value,
          think: thinkChoice,
          speak: AWAY ? false : preferences.data?.speak,
          ...(images.length ? { images: images.map((image) => image.url) } : {}),
          ...(files.length ? { files: files.flatMap((item) => item.file?.id ?? []) } : {}),
          ...(chat ? { conversation: chat } : {}),
          ...(replaceId === undefined ? {} : { replaceId }),
          ...(workspace ? { workspace } : {}),
        },
        { onStart: setRunId, onText: setLive },
      );
      if (reply.text.trim()) addLocal("assistant", reply.text, [], [], reply.workspace);
      setLive(null);
      refreshConversations();
      // Na contínua, a tela passa para a conversa do workspace que respondeu: é lá que a pergunta ficou guardada.
      await queryClient.invalidateQueries({ queryKey: APP_STATE_KEY });
      // O servidor grava a mensagem (às vezes sem o comando de área): com o histórico novo, a otimista sai.
      if (await syncMessages()) setLocals((prev) => prev.filter((m) => m.key !== mine.key));
    } catch (err) {
      setLocals((prev) => prev.filter((m) => m.key !== mine.key));
      setText((current) => (current.trim() ? current : value)); // não apaga o que foi digitado durante o envio
      photos.set((current) => (current.length ? current : images));
      if (files.length) documents.set(files);
      setError({ title: "Falha ao enviar", message: errorText(err) });
      void syncMessages();
    } finally {
      setSending(false);
      setLive(null);
      setRunId(null);
      setStopping(false);
      setHiddenFrom(null);
    }
  };

  const handleSubmit = async ({ text: raw }: PromptInputMessage) => {
    const value = (raw ?? text).trim();
    const images = photos.images;
    const files = documents.files;
    if ((!value && !images.length && !files.length) || sending || documents.busy) return;
    if (isNew) {
      setSending(true);
      try {
        const created = await createConversation(temporary, wanted);
        handoff.draft = { text: value, images, files };
        navigate(chatPath(created.id), { replace: true });
      } catch (err) {
        setSending(false);
        setError({ title: "Falha ao criar a conversa", message: errorText(err) });
      }
      return;
    }
    const replaceId = editing ?? undefined;
    setText("");
    photos.set([]);
    documents.set([]);
    setEditing(null);
    await send(value, images, files, replaceId);
  };

  const stop = () => {
    if (!runId) return;
    setStopping(true);
    stopChat(runId).catch((err) => {
      setStopping(false);
      toast.error(`Falha ao parar: ${errorText(err)}`);
    });
  };

  const retry = (id: number, workspace?: string) => {
    const actions = actionsOf(lastReply);
    if (actions.length) setConfirmRetry({ id, actions, workspace });
    else void send("", [], [], id, workspace);
  };

  const edit = (message: StoredMessage) => {
    setEditing(message.id);
    setText(message.content === NO_IMAGE_TEXT || message.content === NO_FILE_TEXT ? "" : message.content);
    textarea.current?.focus();
  };

  const usePrompt = (saved: SavedPrompt) => {
    setText(saved.text);
    const blank = /\[[^\]\n]+\]/.exec(saved.text);
    requestAnimationFrame(() => {
      textarea.current?.focus();
      if (blank) textarea.current?.setSelectionRange(blank.index, blank.index + blank[0].length);
    });
  };
  // Prompt escolhido no Início: entra no campo para ser completado, sem enviar. O estado sai da rota para não voltar num reload.
  const picked = (location.state as { prompt?: unknown } | null)?.prompt;
  useEffect(() => {
    if (typeof picked !== "string" || !picked) return;
    navigate(location.pathname, { replace: true, state: null });
    usePrompt({ id: 0, title: "", text: picked });
    // usePrompt muda a cada render; só o texto escolhido interessa.
  }, [picked]);
  const areas = (workspaces?.items ?? []).flatMap((w) => [w.id, w.name, ...w.aliases]);
  const prompts = usePromptMenu(text, chat ? [] : areas, usePrompt); // comandos de área só valem na conversa contínua

  // Recarregar a página apaga a temporária: o endereço dela leva a uma conversa nova.
  const gone = isTemporary(chat) && messages.error instanceof ApiError && messages.error.status === 404 && !sending;
  useEffect(() => {
    if (gone) navigate(chatPath(NEW_CHAT), { replace: true });
  }, [gone, navigate]);

  // Primeira mensagem de uma conversa recém-criada (vem da tela "Nova conversa").
  useEffect(() => {
    if (!handoff.draft || !chat || isNew || preferences.isPending) return;
    const first = handoff.draft;
    handoff.draft = null;
    void send(first.text, first.images, first.files);
    // `send` muda a cada render; zerar o handoff garante o envio único.
  }, [chat, preferences.isPending]);

  // Rascunho vindo do Início: envia uma vez e limpa o estado da rota, para um reload não reenviar.
  const draftSent = useRef(false);
  const draft = (location.state as { draft?: unknown } | null)?.draft;
  useEffect(() => {
    if (typeof draft !== "string" || !draft.trim() || draftSent.current || preferences.isPending) return;
    draftSent.current = true;
    navigate(location.pathname, { replace: true, state: null });
    void handleSubmit({ text: draft, files: [] });
    // handleSubmit muda a cada render; o ref garante o envio único.
  }, [draft, preferences.isPending]);

  const { resolve, busyId: busyPending } = useResolvePending();
  const resolvePending = async (id: string, decision: "confirm" | "cancel") => {
    setError(null);
    await resolve(id, decision, (result) => {
      if (result.ok) {
        if (result.text.trim()) addLocal("assistant", result.text);
      } else {
        setError({ title: decision === "confirm" ? "Falha ao confirmar" : "Falha ao cancelar", message: errorText(result.error) });
      }
    });
  };

  const listen = (value: string) => {
    if (AWAY) return readHere(value);
    ttsSpeak(value).catch((err) => toast.error(`Falha ao falar: ${errorText(err)}`));
  };
  const copy = (value: string) => {
    navigator.clipboard
      ?.writeText(value)
      .then(() => toast.success("Resposta copiada"))
      .catch(() => toast.error("Não foi possível copiar"));
  };
  const stopSpeech = () => {
    ttsStop().catch((err) => toast.error(`Falha ao parar: ${errorText(err)}`));
  };
  const mic = () => {
    toggleVoice().catch((err) => toast.error(`Falha no microfone: ${errorText(err)}`));
  };

  const placement = activityPlacement(turn, anchor);
  const activity = turn && placement !== "none" ? <TurnActivity key={turn.runId} reasoning={turn.reasoning} tools={turn.tools} /> : null;
  const empty = !server.length && !unsynced.length && (isNew || (!messages.isPending && !messages.isError));
  const speaking = state.phase === "speaking";

  return (
    <section className="flex h-[calc(100svh-53px)] min-h-0 flex-col md:h-svh md:pr-32" aria-label="Conversa">
      <header className="flex flex-wrap items-center gap-3 border-b border-border-soft px-4 py-3 md:px-6">
        <Orb size={44} phase={state.phase} />
        <div className="flex min-w-0 flex-1 flex-col items-start sm:flex-row sm:items-center sm:gap-1">
          <h1 className="max-w-full min-w-0 truncate text-[15px] font-semibold tracking-tight">{title ? title : "NICKEL"}</h1>
          {isNew ? (
            <WorkspacePicker label="Workspace da conversa" current={wanted ?? (auto ? "" : workspaceId)} chosen={wanted ?? (auto ? null : workspaceId)} auto={auto} onPick={pickWorkspace} />
          ) : row ? (
            <WorkspacePicker label="Guardada em" current={row.workspace} chosen={row.fixed ? row.workspace : null} auto={auto} disabled={move.isPending} onPick={pickWorkspace} />
          ) : chat === null && workspaceId ? (
            <WorkspacePicker label="Conversa contínua de" current={workspaceId} chosen={workspaceId} disabled={openContinuous.isPending || sending} onPick={pickWorkspace} />
          ) : null}
        </div>
        <div className="flex items-center gap-2">
          <Button
            variant="ghost"
            size="icon"
            className="hidden size-11 text-muted-foreground sm:inline-flex md:size-9" // no celular, a busca fica no menu
            aria-label="Buscar nas conversas"
            title="Buscar nas conversas (Ctrl+K)"
            onClick={openChatSearch}
          >
            <SearchIcon aria-hidden="true" />
          </Button>
          {isNew ? null : (
            <Button
              variant="ghost"
              size="icon"
              className="size-11 text-muted-foreground md:size-9"
              aria-label="Nova conversa"
              title="Nova conversa"
              onClick={() => navigate(chatPath(NEW_CHAT))}
            >
              <SquarePenIcon aria-hidden="true" />
            </Button>
          )}
          {isNew ? (
            <Toggle
              pressed={wantTemporary}
              onPressedChange={setWantTemporary}
              className={TOGGLE_PILL}
              aria-label="Conversa temporária"
              title="Não fica no histórico, na busca nem na memória"
            >
              <GhostIcon aria-hidden="true" />
              <span className="hidden sm:inline">Temporária</span>
            </Toggle>
          ) : null}
          <Toggle
            pressed={think}
            onPressedChange={(value) => {
              setThinkChoice(value);
              writeThink(value);
            }}
            className={TOGGLE_PILL}
            aria-label="Pensar"
            title="Pensar antes de responder"
          >
            <BrainIcon aria-hidden="true" />
            <span className="hidden sm:inline">Pensar</span>
          </Toggle>
          {AWAY ? null : <Toggle
            pressed={speak}
            disabled={!voiceOn || preferences.isPending}
            onPressedChange={(value) => speakPref.mutate(value)}
            className={TOGGLE_PILL}
            aria-label="Falar respostas"
            title={voiceOn ? "Falar as respostas em voz alta" : VOICE_OFF_TITLE}
          >
            <Volume2Icon aria-hidden="true" />
            <span className="hidden sm:inline">Falar respostas</span>
          </Toggle>}
        </div>
      </header>

      {temporary ? (
        <p role="status" className="flex items-center justify-center gap-2 border-b border-border-soft bg-muted/50 px-4 py-2 text-center text-xs text-muted-foreground">
          Não entra no histórico, na busca nem na memória. Sair desta tela apaga a conversa.
        </p>
      ) : null}

      <Conversation className="min-h-0">
        <ConversationContent className="mx-auto w-full max-w-3xl gap-6 px-4 py-6 md:px-6">
          {messages.isError ? (
            <ErrorCard title="Não foi possível carregar a conversa" message={errorText(messages.error)} />
          ) : null}
          {empty ? <ConversationEmptyState className="min-h-48" /> : null}
          {server.map((message, i) => (
            <div key={message.id} className="contents">
              {placement === "anchor" && i === anchor ? activity : null}
              <ChatMessage
                message={message}
                durationMs={i === anchor ? turn?.durationMs : null}
                tokensPerSecond={i === anchor ? turn?.tokensPerSecond : null}
                canSaveFiles={canSaveFiles}
                hideTools={i === anchor && Boolean(turn?.tools.length)}
                voiceOn={voiceOn}
                onListen={listen}
                onCopy={copy}
                onRetry={!sending && lastUser && message === lastReply ? () => retry(lastUser.id) : undefined}
                onRedoIn={!sending && lastUser && message === lastReply ? (workspace) => retry(lastUser.id, workspace) : undefined}
                onEdit={!sending && message === lastUser ? () => edit(message) : undefined}
              />
            </div>
          ))}
          {unsynced
            .filter((m) => m.role === "user")
            .map((m) => (
              <ChatMessage key={m.key} message={{ ...m, channel: "ui" }} />
            ))}
          {placement === "bottom" ? activity : null}
          {live?.trim() ? <ChatMessage message={{ role: "assistant", content: live, created_at: "", workspace: turn?.workspace }} /> : null}
          {unsynced
            .filter((m) => m.role === "assistant")
            .map((m) => (
              <ChatMessage key={m.key} message={{ ...m, channel: "ui" }} voiceOn={voiceOn} onListen={listen} onCopy={copy} />
            ))}
          {(pending ?? []).filter((action) => (action.conversation ?? "main") === (chat ?? "main")).map((action) => (
            <ConfirmationCard
              key={action.id}
              action={action}
              busy={busyPending === action.id}
              onConfirm={(id) => void resolvePending(id, "confirm")}
              onCancel={(id) => void resolvePending(id, "cancel")}
            />
          ))}
          {error ? <ErrorCard title={error.title} message={error.message} /> : null}
        </ConversationContent>
        <ConversationScrollButton />
      </Conversation>

      <div className="mx-auto flex w-full max-w-3xl flex-col gap-2 px-4 pb-4 md:px-6">
        {speaking && !AWAY ? <VoiceBar onStop={stopSpeech} /> : null}
        <StatusLine state={state} connected={connected} sending={sending} />
        {editing !== null ? (
          <div className="flex items-center gap-2 rounded-lg bg-muted px-3 py-1.5 text-[12.5px] text-muted-foreground">
            <span className="min-w-0 flex-1">Editando a última pergunta. A resposta anterior sai da conversa.</span>
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setEditing(null);
                setText("");
              }}
            >
              Cancelar
            </Button>
          </div>
        ) : null}
        {prompts.open ? <PromptMenu {...prompts} /> : null}
        <PromptInput
          onSubmit={handleSubmit}
          onDragOver={(e) => {
            if (e.dataTransfer?.types?.includes("Files")) e.preventDefault();
          }}
          onDrop={(e) => {
            if (!e.dataTransfer?.types?.includes("Files")) return; // texto solto segue nativo
            e.preventDefault();
            attach(Array.from(e.dataTransfer.files));
          }}
        >
          <ImageDraft images={photos.images} onRemove={photos.remove} />
          <FileDraft files={documents.files} onRemove={documents.remove} />
          <PromptInputBody>
            <PromptInputTextarea
              ref={textarea}
              aria-label="Mensagem para o NICKEL"
              value={text}
              onChange={(e) => setText(e.currentTarget.value)}
              onKeyDown={prompts.onKeyDown}
              {...prompts.field}
              onPaste={(e) => {
                const files = Array.from(e.clipboardData?.files ?? []);
                // Copiar células do Excel traz texto e uma imagem: nesse caso, o que se quer é o texto.
                if (!files.length || (!documentFiles(files).length && e.clipboardData.getData("text/plain"))) return;
                e.preventDefault();
                attach(files);
              }}
              className="min-h-12 px-4 text-[15px]"
            />
          </PromptInputBody>
          <PromptInputFooter>
            <PromptInputTools>
              {AWAY ? null : <Tooltip>
                <TooltipTrigger asChild>
                  {/* Botão desabilitado não recebe foco nem hover: o span segura a dica. */}
                  <span tabIndex={micAvailable ? -1 : 0} className="inline-flex rounded-full">
                    <PromptInputButton
                      aria-label="Microfone"
                      aria-pressed={state.phase === "listening"}
                      disabled={!micAvailable}
                      onClick={mic}
                      className={cn("size-11 rounded-full", state.phase === "listening" && "bg-accent text-accent-foreground")}
                    >
                      <MicIcon className="size-5" aria-hidden="true" />
                    </PromptInputButton>
                  </span>
                </TooltipTrigger>
                <TooltipContent>{micAvailable ? "Falar com o NICKEL" : "Microfone não configurado"}</TooltipContent>
              </Tooltip>}
              <input
                ref={fileInput}
                type="file"
                accept={[...(noVision ? [] : ["image/*"]), ...FILE_EXTENSIONS].join(",")}
                multiple
                className="hidden"
                aria-label="Escolher arquivos"
                tabIndex={-1}
                onChange={(e) => {
                  attach(Array.from(e.currentTarget.files ?? []));
                  e.currentTarget.value = ""; // permite escolher o mesmo arquivo de novo
                }}
              />
              <Tooltip>
                <TooltipTrigger asChild>
                  <span tabIndex={attachFull ? 0 : -1} className="inline-flex rounded-full">
                    <PromptInputButton
                      aria-label="Anexar"
                      disabled={attachFull}
                      onClick={() => fileInput.current?.click()}
                      className="size-11 rounded-full"
                    >
                      <PaperclipIcon className="size-5" aria-hidden="true" />
                    </PromptInputButton>
                  </span>
                </TooltipTrigger>
                <TooltipContent>
                  {attachFull ? "Limite de anexos desta mensagem" : noVision ? "Anexe um arquivo (para fotos, ligue “Aceitar fotos” nas Configurações)" : "Anexe, cole ou solte fotos e arquivos"}
                </TooltipContent>
              </Tooltip>
            </PromptInputTools>
            {sending ? (
              <PromptInputButton
                aria-label="Parar"
                title="Parar a resposta"
                disabled={!runId || stopping}
                onClick={stop}
                variant="default"
                className="size-11 rounded-full"
              >
                <SquareIcon className="size-4" aria-hidden="true" />
              </PromptInputButton>
            ) : (
              <PromptInputSubmit
                disabled={documents.busy || (!text.trim() && !photos.images.length && !documents.files.length)}
                className="size-11 rounded-full"
              />
            )}
          </PromptInputFooter>
        </PromptInput>
      </div>

      <AlertDialog open={confirmRetry !== null} onOpenChange={(open) => !open && setConfirmRetry(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Repetir esta resposta?</AlertDialogTitle>
            <AlertDialogDescription>
              Ela executou {confirmRetry?.actions.join(", ")}. Repetir não desfaz isso e pode executar de novo.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancelar</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                const again = confirmRetry;
                setConfirmRetry(null);
                if (again) void send("", [], [], again.id, again.workspace);
              }}
            >
              Repetir
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </section>
  );
}
