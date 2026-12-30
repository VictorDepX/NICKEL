// Cliente tipado das rotas do NICKEL (nickel/app.py). Só `fetch`: sem estado e sem DOM.
import type { Catalog, AuditEvent } from "./monitor-core";

// ------------------------------------------------------------------ tipos

export type Level = "ok" | "warn" | "bad";

export interface ConnectorItem {
  id: string;
  name: string;
  level: Level;
  detail: string;
  /** Presente quando falta autorizar (ex.: `/auth/google/start`). */
  action?: string;
}

export interface TtsState {
  provider: string | null;
  ok: boolean;
  detail: string;
}

export interface VoiceState {
  available: boolean;
  state: string;
  stt: boolean;
  tts: TtsState;
  microphone: boolean;
  /** Atalho global ativo (ex.: "ctrl+alt+n"); só no Windows. */
  hotkey?: string | null;
  hotkey_error?: string | null;
}

export interface OAuthStatus {
  status: string;
  message?: string;
  missing?: string[];
  connect_url?: string;
}

/** Modelo local controlado pelo NICKEL (ausente quando ele não controla). */
export interface ModelRuntime {
  state: "off" | "starting" | "sleeping" | "ready";
  /** `null`: ainda não se sabe (nenhum servidor respondeu). */
  vision: boolean | null;
  idle_minutes: number;
}

/** Índice de busca das notas (ausente sem vault). */
export interface NotesIndex {
  /** `words`: sem o modelo de busca, só palavras. */
  state: "words" | "downloading" | "indexing" | "ready";
  notes: number;
  chunks: number;
  pending: number;
  /** Ligações entre as notas (0 sem o grafo). */
  links?: number;
  error: string;
}

export interface AppState {
  llm: { ok: boolean; model?: string; model_present?: boolean; detail?: string; runtime?: ModelRuntime; [key: string]: unknown };
  whatsapp: { ready: boolean; detail?: string; [key: string]: unknown };
  google: OAuthStatus;
  spotify: OAuthStatus;
  obsidian: { available: boolean; notes_dir: string; vault: string; index?: NotesIndex | null };
  voice: VoiceState;
  connectors: ConnectorItem[];
  pipelines: ConnectorItem[];
  music: boolean;
  tools: string[];
  workspace: string;
  think_default: boolean;
}

export type MessageAttachment =
  | { type: "tools"; items: { name: string; ok: boolean; [key: string]: unknown }[] }
  | { type: "image"; url?: string; mime?: string | null; [key: string]: unknown }
  | { type: "file"; id?: string; name?: string; size?: number; pages?: number | null; [key: string]: unknown }
  | { type: "audio"; [key: string]: unknown };

export interface StoredMessage {
  id: number;
  channel: string;
  role: "user" | "assistant" | "system" | string;
  content: string;
  attachments: MessageAttachment[];
  created_at: string;
  /** Quem respondeu (ou, na pergunta, quem ficou com ela). */
  workspace?: string;
}

export interface Workspace {
  id: string;
  name: string;
  description: string;
  aliases: string[];
  backend: string | null;
  tools: string[] | null;
  notes_dir: string | null;
  instructions: string;
  /** Conversas avulsas arquivadas nele. */
  conversations: number;
}

export interface WorkspacesResponse {
  active: string;
  /** O NICKEL escolhe o workspace de cada pedido. */
  auto: boolean;
  items: Workspace[];
}

export interface ChatRequest {
  text: string;
  /** `null`: o servidor decide (workspace ativo ou LLM_THINK). */
  think?: boolean | null;
  /** `undefined`: vale a preferência guardada no servidor. */
  speak?: boolean;
  /** Data URLs (até 4). */
  images?: string[];
  /** Ids de `uploadFile` (até 3). */
  files?: string[];
  /** Conversa avulsa; ausente = a contínua da área ativa. */
  conversation?: string;
  /** Mensagem do usuário a refazer: ela e as seguintes saem do histórico. Sem texto, repete o original. */
  replaceId?: number;
  /** Workspace escolhido para este pedido; ausente = o NICKEL escolhe. */
  workspace?: string;
}

/** A resposta chegando: `onStart` traz o id para `stopChat`; `onText`, o texto acumulado. */
export interface ChatHandlers {
  onStart?: (runId: string) => void;
  onText?: (text: string) => void;
}

/** Conversa avulsa (a contínua de cada área não aparece na lista). */
export interface ConversationRow {
  id: string;
  /** Onde ela está arquivada. */
  workspace: string;
  /** 1 = workspace escolhido pelo usuário: todos os pedidos dela usam esse. */
  fixed: number;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface SearchHit {
  id: number;
  /** `null`: conversa contínua. */
  conversation: string | null;
  workspace: string;
  title: string;
  role: string;
  content: string;
  created_at: string;
}

export interface Routine {
  id: number;
  title: string;
  prompt: string;
  /** "HH:MM" */
  time: string;
  /** Dias da semana, segunda = 0 (ex.: "01234"). */
  days: string;
  speak: boolean;
  enabled: boolean;
  workspace: string;
  chat: string | null;
  next_run: string | null;
  last_run: string;
  last_status: "done" | "retry" | "error" | null;
  last_detail: string | null;
}

export type RoutineDraft = Pick<Routine, "title" | "prompt" | "time" | "days" | "speak">;

export interface ChatFile {
  id: string;
  name: string;
  size: number;
  tokens: number;
  /** Só em PDF. */
  pages: number | null;
  /** `false`: longo demais para ir inteiro; o NICKEL lê por partes. */
  inline: boolean;
  saved: boolean;
}

export interface ChatResponse {
  /** Quem respondeu. */
  workspace: string;
  text: string;
  pending_action_id: string | null;
  links: string[];
  stopped?: boolean;
}

export interface Preferences {
  speak: boolean;
}

export interface PendingAction {
  id: string;
  tool: string;
  arguments: Record<string, unknown>;
  summary: string;
  channel: string;
  status: string;
  created_at: string;
  result: Record<string, unknown> | null;
  /** Conversa que pediu; "main" = a contínua. */
  conversation?: string;
}

export interface Reminder {
  id: number;
  text: string;
  due_at: string;
  due_local: string;
  repeat: "none" | "daily" | "weekly" | "monthly" | string;
  status: string;
  calendar_event_id: string | null;
  created_at: string;
  delivered_at: string | null;
}

export interface NewReminder {
  text: string;
  /** ISO local ("2026-11-27T15:02") ou "HH:MM" (hoje se ainda for futuro, senão amanhã). */
  when: string;
}

export interface RunInfoRow {
  run_id: string;
  started_at: string;
  events: number;
  errors: number;
  duration_ms: number | null;
}

export interface MemoryEntry {
  key: string;
  value: string;
  created_at: string;
  /** Acompanha toda mensagem, mesmo com muitas memórias. */
  pinned?: boolean;
  last_used_at?: string | null;
}

export interface SystemMemorySample {
  t: number;
  total: number;
  used: number;
  available: number;
  llama: number;
  nickel: number;
}

export interface SystemMemory {
  available: boolean;
  samples: SystemMemorySample[];
  interval_s: number;
}

// ------------------------------------------------------------------ transporte

export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

async function failure(response: Response): Promise<ApiError> {
  let message = response.statusText || `HTTP ${response.status}`;
  try {
    const text = await response.text();
    if (text) {
      try {
        const body = JSON.parse(text) as { detail?: unknown };
        message = typeof body.detail === "string" ? body.detail : text;
      } catch {
        message = text;
      }
    }
  } catch {
    /* corpo ilegível: fica a mensagem padrão */
  }
  return new ApiError(response.status, message);
}

async function request<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const init: RequestInit = { method };
  if (body !== undefined) {
    init.headers = { "content-type": "application/json" };
    init.body = JSON.stringify(body);
  }
  const response = await fetch(path, init);
  if (!response.ok) throw await failure(response);
  return (await response.json()) as T;
}

const enc = encodeURIComponent;

// ------------------------------------------------------------------ rotas

export const getState = () => request<AppState>("/api/state");

export const getMessages = (limit = 120, workspace?: string, conversation?: string) =>
  request<StoredMessage[]>(
    `/api/messages?limit=${limit}${conversation ? `&conversation=${enc(conversation)}` : workspace ? `&workspace=${enc(workspace)}` : ""}`,
  );

export const getConversations = (workspace?: string) =>
  request<ConversationRow[]>(`/api/conversations${workspace ? `?workspace=${enc(workspace)}` : ""}`);
/** Sem `workspace`, o primeiro pedido decide onde ela fica arquivada. */
export const createConversation = (temporary = false, workspace: string | null = null) => {
  const query = [temporary && "temporary=true", workspace && `workspace=${enc(workspace)}`].filter(Boolean).join("&");
  return request<ConversationRow>(`/api/conversations${query ? `?${query}` : ""}`, "POST");
};
/** Arquiva em outro workspace; `null` devolve a escolha ao NICKEL, sem mover. */
export const moveConversation = (id: string, workspace: string | null) =>
  request<ConversationRow>(`/api/conversations/${enc(id)}`, "PATCH", workspace ? { workspace } : { auto: true });
/** Apaga ao fechar a aba: `keepalive` deixa o pedido terminar depois que a página some. */
export const discardConversation = (id: string) =>
  fetch(`/api/conversations/${enc(id)}`, { method: "DELETE", keepalive: true }).catch(() => undefined);
export const renameConversation = (id: string, title: string) =>
  request<ConversationRow>(`/api/conversations/${enc(id)}`, "PATCH", { title });
export const deleteConversation = (id: string) => request<{ deleted: boolean }>(`/api/conversations/${enc(id)}`, "DELETE");
export const searchConversations = (q: string) => request<SearchHit[]>(`/api/conversations/search?q=${enc(q)}`);
/** Link de download da conversa em Markdown. */
export const conversationExportUrl = (id: string) => `/api/conversations/${enc(id)}/export.md`;

export interface SavedPrompt {
  id: number;
  title: string;
  text: string;
}
export type PromptDraft = Pick<SavedPrompt, "title" | "text">;
export const getPrompts = () => request<SavedPrompt[]>("/api/prompts");
export const createPrompt = ({ title, text }: PromptDraft) => request<SavedPrompt>("/api/prompts", "POST", { title, text });
export const updatePrompt = (id: number, body: PromptDraft) => request<SavedPrompt>(`/api/prompts/${id}`, "PUT", body);
export const deletePrompt = (id: number) => request<{ deleted: boolean }>(`/api/prompts/${id}`, "DELETE");

export type SettingValue = boolean | number | string;
export interface SettingItem {
  name: string;
  group: string;
  label: string;
  help: string;
  kind: "bool" | "int" | "float" | "choice";
  low: number;
  high: number;
  step: number;
  unit: string;
  options: { value: string; label: string }[];
  /** "model": só na próxima vez que o modelo ligar. */
  when: "now" | "model";
  value: SettingValue;
  /** Valor do `.env`, para o qual "Voltar" retorna. */
  default: SettingValue;
  changed: boolean;
}
export const getSettings = () => request<{ items: SettingItem[] }>("/api/settings");
export const changeSettings = (changes: Record<string, SettingValue | null>) =>
  request<{ items: SettingItem[] }>("/api/settings", "PATCH", changes);

export const getRoutines = () => request<Routine[]>("/api/routines");
export const createRoutine = (body: RoutineDraft) => request<Routine>("/api/routines", "POST", body);
export const updateRoutine = (id: number, body: Partial<RoutineDraft & { enabled: boolean }>) =>
  request<Routine>(`/api/routines/${id}`, "PATCH", body);
export const deleteRoutine = (id: number) => request<{ deleted: boolean }>(`/api/routines/${id}`, "DELETE");
export const runRoutine = (id: number) => request<{ accepted: boolean }>(`/api/routines/${id}/run`, "POST");

/** Notas da busca e as ligações entre elas (pares de posições em `notes`). */
export interface NotesMap {
  notes: { ref: string; chunks: number }[];
  links: [number, number][];
}
export interface NotesReading {
  run_id: string;
  at: string;
  /** Pergunta que levou à leitura; vazia quando veio de fora do chat (MCP). */
  text: string;
}
export const getNotesMap = () => request<NotesMap>("/api/notes/map");
export const getReadings = (limit = 8) => request<NotesReading[]>(`/api/notes/readings?limit=${limit}`);

export type FolderMode = "read" | "write";
export type FolderStatus = "idle" | "working" | "proposal" | "paused";
export interface FolderSummary {
  id: string;
  name: string;
  path: string;
  mode: FolderMode;
  /** `false`: a pasta foi movida, apagada ou o disco está fora. */
  reachable: boolean;
  status: FolderStatus;
  has_context: boolean;
}
export interface DiffLine {
  sign: "" | "+" | "−";
  text: string;
}
export type FolderFileState = "unread" | "seen" | "changed" | "new" | "undone" | "stale" | "missing" | "reading" | "writing";
export interface FolderFile {
  path: string;
  name: string;
  added: number;
  removed: number;
  state: FolderFileState;
}
export interface FolderNow {
  /** `draft`: texto que ainda não tem arquivo (a especificação). */
  kind: "read" | "write" | "draft" | "test";
  path: string;
  lines: DiffLine[];
  busy: boolean;
}
export interface FolderJob {
  id: string;
  kind: "context" | "work";
  request: string;
  title: string;
  status: "working" | "proposal" | "paused" | "done" | "failed" | "cancelled";
  note: string;
  pausing: boolean;
  stage: number;
  stages: string[];
  now: FolderNow | null;
  acts: { at: string; verb: string; path: string }[];
  /** Tokens (estimados) por parte do que o modelo está vendo. */
  loads: Record<string, number>;
  tasks: { text: string; done: boolean }[];
  /** Arquivos esperando aprovação: caminho → texto. */
  proposal: Record<string, string>;
  can_undo: boolean;
}
export interface FolderDetail extends FolderSummary {
  test_command: string;
  test_suggestion: string;
  groups: { id: "context" | "track" | "code"; label: string; files: FolderFile[] }[];
  stale: { path: string; written: string; lines: DiffLine[] } | null;
  job: FolderJob | null;
  context_window?: number;
}
export interface FolderBrowse {
  path: string;
  parent: string | null;
  dirs: { name: string; path: string }[];
}
export const getFolders = () => request<FolderSummary[]>("/api/folders");
export const getFolder = (id: string) => request<FolderDetail>(`/api/folders/${enc(id)}`);
export const browseFolders = (path: string) => request<FolderBrowse>(`/api/folders/browse?path=${enc(path)}`);
export const connectFolder = (path: string, mode: FolderMode) => request<FolderDetail>("/api/folders", "POST", { path, mode });
export const updateFolder = (id: string, body: { mode?: FolderMode; test_command?: string }) => request<FolderDetail>(`/api/folders/${enc(id)}`, "PATCH", body);
export const disconnectFolder = (id: string) => request<{ disconnected: boolean }>(`/api/folders/${enc(id)}`, "DELETE");
export type FolderAction = "context" | "work" | "approve" | "reject" | "pause" | "resume" | "undo";
export const folderAction = (id: string, action: FolderAction, body: Record<string, unknown> = {}) =>
  request<FolderDetail>(`/api/folders/${enc(id)}/${action}`, "POST", body);
export const revealFile = (id: string, path: string) => request<{ shown: boolean }>(`/api/folders/${enc(id)}/reveal`, "POST", { path });

export interface SpotifyTrack {
  name: string;
  artists: string;
  image: string | null;
  is_playing: boolean;
  progress_ms: number;
  duration_ms: number;
  device: string;
}
export interface SpotifyPlayer {
  /** "ready", "needs_connection", "needs_configuration" ou "disabled". */
  status: string;
  connect_url?: string;
  track: SpotifyTrack | null;
  error?: string;
}
export type SpotifyAction = "play" | "pause" | "next" | "previous";
export const getSpotify = () => request<SpotifyPlayer>("/api/spotify");
export const controlSpotify = (action: SpotifyAction) => request<{ ok: boolean }>(`/api/spotify/${action}`, "POST");

export const getWorkspaces = () => request<WorkspacesResponse>("/api/workspaces");

export const activateWorkspace = (id: string) =>
  request<{ active: string; name: string }>(`/api/workspaces/${enc(id)}/activate`, "POST");

type ChatEvent =
  | { type: "start"; run_id: string }
  | { type: "reset" | "delta"; text: string }
  | { type: "error"; detail: string }
  | ({ type: "done" } & ChatResponse);

/** Lê um JSON por linha, mesmo que a rede parta a linha no meio. */
async function* jsonLines(body: ReadableStream<Uint8Array>): AsyncGenerator<ChatEvent> {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let rest = "";
  for (;;) {
    const { done, value } = await reader.read();
    rest += decoder.decode(value, { stream: !done });
    const lines = rest.split("\n");
    rest = lines.pop() ?? "";
    for (const line of lines) if (line.trim()) yield JSON.parse(line) as ChatEvent;
    if (done) return;
  }
}

export async function sendChat(
  { text, think, speak, images, files, conversation, replaceId, workspace }: ChatRequest,
  handlers: ChatHandlers = {},
): Promise<ChatResponse> {
  const body: Record<string, unknown> = { text, think: think ?? null, stream: true };
  if (speak !== undefined) body.speak = speak;
  if (images?.length) body.images = images;
  if (files?.length) body.files = files;
  if (conversation) body.conversation = conversation;
  if (replaceId !== undefined) body.replace_id = replaceId;
  if (workspace) body.workspace = workspace;
  const response = await fetch("/api/chat", {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw await failure(response);
  if (!response.body) throw new ApiError(0, "O navegador não recebeu a resposta.");
  let written = "";
  for await (const event of jsonLines(response.body)) {
    if (event.type === "start") handlers.onStart?.(event.run_id);
    else if (event.type === "error") throw new ApiError(500, event.detail);
    else if (event.type === "done") return event;
    else {
      written = event.type === "reset" ? "" : written + event.text;
      handlers.onText?.(written);
    }
  }
  throw new ApiError(0, "A conexão com o NICKEL caiu no meio da resposta.");
}

/** Interrompe a resposta; o que já foi escrito fica na conversa. */
export const stopChat = (runId: string) => request<{ stopped: boolean }>("/api/chat/stop", "POST", { run_id: runId });

/** O corpo é o próprio arquivo; o nome vai no cabeçalho, que só aceita ASCII. */
export async function uploadFile(file: File): Promise<ChatFile> {
  const response = await fetch("/api/files", {
    method: "POST",
    headers: { "content-type": "application/octet-stream", "x-file-name": enc(file.name) },
    body: file,
  });
  if (!response.ok) throw await failure(response);
  return (await response.json()) as ChatFile;
}
export const fileUrl = (id: string) => `/api/files/${enc(id)}`;
export const deleteFile = (id: string) => request<{ deleted: boolean }>(fileUrl(id), "DELETE");
export const saveFile = (id: string) => request<{ path: string }>(`${fileUrl(id)}/save`, "POST");

export const getPreferences = () => request<Preferences>("/api/preferences");
export const setPreferences = (prefs: Preferences) => request<Preferences>("/api/preferences", "POST", prefs);

export const ttsSpeak = (text: string) => request<{ accepted: boolean }>("/api/tts/speak", "POST", { text });
export const ttsStop = () => request<{ stopped: boolean }>("/api/tts/stop", "POST");

export const getPending = () => request<PendingAction[]>("/api/pending");
export const confirmPending = (id: string) => request<{ text: string }>(`/api/pending/${enc(id)}/confirm`, "POST");
export const cancelPending = (id: string) => request<{ text: string }>(`/api/pending/${enc(id)}/cancel`, "POST");

export const getReminders = () => request<Reminder[]>("/api/reminders");
export const getMissedReminders = () => request<Reminder[]>("/api/reminders/missed");
export const dismissReminder = (id: number) => request<{ dismissed: number }>(`/api/reminders/${id}/dismiss`, "POST");
export const createReminder = ({ text, when }: NewReminder) =>
  request<Reminder>("/api/reminders", "POST", { text, when });
export const cancelReminder = (id: number) => request<{ cancelled: number }>(`/api/reminders/${id}`, "DELETE");

export const getAudit = (limit = 40) => request<AuditEvent[]>(`/api/audit?limit=${limit}`);
export const getRuns = (limit = 20) => request<RunInfoRow[]>(`/api/runs?limit=${limit}`);
export const getRun = (id: string) => request<AuditEvent[]>(`/api/runs/${enc(id)}`);
/** Link de download do relatório em Markdown (não passa por `fetch`). */
export const runReportUrl = (id: string) => `/api/runs/${enc(id)}/report.md`;

export const getMemory = () => request<MemoryEntry[]>("/api/memory");
export const forgetMemory = (key: string) => request<{ deleted: boolean }>(`/api/memory/${enc(key)}`, "DELETE");
export const pinMemory = (key: string, pinned: boolean) =>
  request<{ key: string; pinned: boolean }>("/api/memory/pin", "POST", { key, pinned });
export const getSystemMemory = () => request<SystemMemory>("/api/system/memory");

export const getEventsCatalog = () => request<Required<Catalog>>("/api/events/catalog");

export const startModel = () => request<{ accepted: boolean }>("/api/model/start", "POST");
export const stopModel = () => request<{ stopped: boolean }>("/api/model/stop", "POST");

export const toggleVoice = () => request<{ state: string }>("/voice/toggle", "POST");
