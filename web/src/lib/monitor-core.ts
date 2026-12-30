// Núcleo puro do monitor: sem DOM e sem fetch. A UI consome estas funções.

export const TIMELINE_LIMIT = 500;

export type Detail = Record<string, any>;

export interface AuditEvent {
  id: number;
  at: string;
  kind: string;
  name: string;
  status: string;
  detail: Detail;
  run_id: string | null;
  duration_ms: number | null;
}

export interface Catalog {
  kinds?: Record<string, { description: string; statuses: string[]; fields: string[]; source: string }>;
  phases?: Record<string, string>;
  labels?: Record<string, string>;
}

export interface Reasoning {
  tail: string;
  headline: string;
  chars: number;
  tokens: number;
  active?: boolean;
  final?: string;
}

export type ReasoningSteps = Record<string, Reasoning>;
export type ReasoningStep = Reasoning & { step: number };

export interface RunInfo {
  startedAt: string;
  lastAt?: string;
  events: number;
  errors: number;
}

export interface MonitorState {
  phase: string;
  since: string | null;
  runId: string | null;
  lastId: number;
  reasoning: Reasoning;
  reasoningSteps: ReasoningSteps;
  llmDone: boolean;
  lastLlm: { tokensPerSecond: number | null; completionTokens: number | null; promptTokens: number | null } | null;
  think: boolean | null;
  timeline: AuditEvent[];
  runs: Record<string, RunInfo>;
  /** Turnos esperando a vez: run_id → canal. */
  queued: Record<string, string>;
}

export interface TimelineFilter {
  kinds?: Set<string> | null;
  onlyErrors?: boolean;
}

export interface RunGroup {
  runId: string | null;
  startedAt: string;
  events: AuditEvent[];
  errors: number;
  durationMs: number;
}

export interface ToolCallSummary {
  name: string;
  ok: boolean;
  summary: string | null;
  durationMs: number | null;
}

export interface RunSummary {
  status: "empty" | "running" | "done" | "error";
  channel: string | null;
  workspace: string | null;
  command: string | null;
  inputChars: number | null;
  model: string | null;
  backend: string | null;
  requestedBackend: string | null;
  llmCalls: number;
  messages: number | null;
  history: number | null;
  tools: number | null;
  systemChars: number | null;
  estTokens: number | null;
  promptTokens: number | null;
  completionTokens: number | null;
  tokensPerSecond: number | null;
  toolCalls: ToolCallSummary[];
  errors: number;
  steps: number | null;
  durationMs: number | null;
  replyChars: number | null;
  error: string | null;
  fakeAction: string | null;
  /** Memórias e arquivos que foram com a mensagem. */
  memories: string[] | null;
  memoriesTotal: number | null;
  files: string[] | null;
}

export interface RunPhase {
  phase: string;
  at: string;
  ms: number | null;
}

export type ReasoningViewName = "empty" | "reasoning" | "skipped" | "off" | "none" | "waiting";

export interface ChatStatus {
  active: boolean;
  phase: string;
  text: string;
  detail: string;
  elapsedMs: number | null;
}

const emptyReasoning = (): Reasoning => ({ tail: "", headline: "", chars: 0, tokens: 0, active: false });

export function initialState(): MonitorState {
  return {
    phase: "idle",
    since: null,
    runId: null,
    lastId: 0,
    reasoning: emptyReasoning(),
    reasoningSteps: {},
    llmDone: false,
    lastLlm: null,
    think: null,
    timeline: [],
    runs: {},
    queued: {},
  };
}

const blank = (text: unknown) => !text || !String(text).trim();

// Raciocínio por passo: um passo só com espaços (ex.: "<think>\n" de template) nunca
// substitui nem apaga o raciocínio útil de outro passo.
function updateStep(steps: ReasoningSteps, key: string, detail: Detail): ReasoningSteps {
  const step = String(detail.step ?? 0);
  const prev = steps[step];
  if (key === "reasoning/progress") {
    if (blank(detail.tail)) return steps;
    return {
      ...steps,
      [step]: {
        tail: detail.tail,
        headline: detail.headline || "",
        chars: detail.chars || 0,
        tokens: detail.tokens_est || 0,
        active: true,
      },
    };
  }
  if (blank(detail.text)) return prev ? { ...steps, [step]: { ...prev, active: false } } : steps;
  const base: Reasoning = prev || { tail: "", headline: "", chars: 0, tokens: 0 };
  return {
    ...steps,
    [step]: {
      ...base,
      headline: detail.headline || base.headline,
      chars: detail.chars || base.chars,
      tokens: detail.tokens_est || base.tokens,
      active: false,
      final: detail.text,
    },
  };
}

function latestReasoning(steps: ReasoningSteps): Reasoning {
  const list = stepList(steps);
  if (!list.length) return emptyReasoning();
  const { step: _step, ...reasoning } = list[list.length - 1];
  return reasoning;
}

function stepList(steps: ReasoningSteps | undefined): ReasoningStep[] {
  return Object.entries(steps || {})
    .map(([step, r]) => ({ step: Number(step), ...r }))
    .filter(hasReasoning)
    .sort((a, b) => a.step - b.step);
}

// Passos do turno atual que têm raciocínio, em ordem.
export function reasoningSteps(state: MonitorState): ReasoningStep[] {
  return stepList(state.reasoningSteps);
}

// O que o painel de raciocínio deve dizer quando não há texto para mostrar.
export function reasoningView(state: MonitorState): ReasoningViewName {
  if (!state.runId) return "empty";
  if (hasReasoning(state.reasoning)) return "reasoning";
  // think ligado e nenhum raciocínio: o modelo pulou (ex.: foi direto à tool). Desconhecido conta como desligado.
  if (state.llmDone) return state.think === true ? "skipped" : "off";
  if (state.phase === "idle" || state.phase === "error") return "none";
  return "waiting";
}

// Chave da linha do tempo filtrada: muda só se aparece um evento visível ou um grupo novo.
export function timelineKey(timeline: AuditEvent[], filter: TimelineFilter | undefined, version: number): string {
  const visible = filterTimeline(timeline, filter || {});
  const last = visible.length ? visible[visible.length - 1].id : 0;
  const runs = new Set(visible.map((e) => e.run_id ?? null)).size;
  return `${version}:${last}:${runs}`;
}

// Mantém só as execuções que ainda aparecem na linha do tempo (aba aberta por dias).
function pruneRuns(runs: Record<string, RunInfo>, timeline: AuditEvent[]): Record<string, RunInfo> {
  const alive = new Set(timeline.map((e) => e.run_id).filter(Boolean));
  const out: Record<string, RunInfo> = {};
  for (const [id, info] of Object.entries(runs)) if (alive.has(id)) out[id] = info;
  return out;
}

function trackRun(runs: Record<string, RunInfo>, event: AuditEvent, replaced: boolean): Record<string, RunInfo> {
  if (!event.run_id) return runs;
  const prev: RunInfo = runs[event.run_id] || { startedAt: event.at, events: 0, errors: 0 };
  return {
    ...runs,
    [event.run_id]: {
      ...prev,
      lastAt: event.at,
      events: prev.events + (replaced ? 0 : 1),
      errors: prev.errors + (event.status === "error" ? 1 : 0),
    },
  };
}

const isProgress = (e: AuditEvent) => e.kind === "reasoning" && e.status === "progress";
const stepOf = (e: AuditEvent) => String((e.detail || {}).step ?? 0);

// Um `reasoning/progress` novo substitui o anterior do mesmo run e passo: o parcial chega
// até 2,5 vezes por segundo e, sem isto, empurraria `turn/start` para fora da linha do tempo.
function withoutOlderProgress(timeline: AuditEvent[], event: AuditEvent): AuditEvent[] {
  if (!isProgress(event)) return timeline;
  const run = event.run_id ?? null;
  const step = stepOf(event);
  return timeline.filter((e) => !(isProgress(e) && (e.run_id ?? null) === run && stepOf(e) === step));
}

// Sinal de fala para a GUI: "start" mostra "Parar"; "end" (tts/done ou tts/error) esconde.
// Independe da fase: um tts/error sem tts/start (voz desligada) não muda a fase, mas encerra a fala.
// tts/skipped (nota de voz do WhatsApp pulada porque já havia fala) não é fim de fala: devolve null.
export function speechSignal(event: AuditEvent | null | undefined): "start" | "end" | null {
  if (!event || event.kind !== "tts") return null;
  if (event.status === "start") return "start";
  if (event.status === "done" || event.status === "error") return "end";
  return null;
}

// A fala roda em segundo plano e pode cruzar o turno seguinte: tts/start só assume a fase
// quando nada mais está em curso (idle, error ou outra fala), e tts/done/error só a devolvem
// quando ela ainda é "speaking". Fora disso o evento vai só para a linha do tempo.
const TTS_START_FROM = new Set(["idle", "error", "speaking"]);

function ttsMayChangePhase(event: AuditEvent, current: string): boolean {
  if (event.kind !== "tts") return true;
  if (event.status === "start") return TTS_START_FROM.has(current);
  if (event.status === "done" || event.status === "error") return current === "speaking";
  return true;
}

// O modelo pode ligar enquanto o usuário fala (a voz adianta a carga): isso não troca "Ouvindo" por
// "Ligando o modelo", e o fim da carga só encerra a fase que ela mesma abriu.
const MODEL_START_BLOCKED = new Set(["listening", "transcribing", "speaking"]);

function modelPhase(event: AuditEvent, current: string): string | null {
  if (event.status === "starting" || event.status === "waking") return MODEL_START_BLOCKED.has(current) ? null : "loading";
  if (current !== "loading") return null;
  return event.status === "error" ? "error" : "idle";
}

function updateQueue(queued: Record<string, string>, event: AuditEvent): Record<string, string> {
  if (event.kind === "system" && event.status === "startup") return {}; // o servidor reiniciou: ninguém espera
  if (event.kind !== "turn" || !event.run_id) return queued;
  if (event.status === "queued") return { ...queued, [event.run_id]: event.name };
  if (!(event.run_id in queued)) return queued;
  const { [event.run_id]: _done, ...rest } = queued;
  return rest;
}

export function applyEvent(state: MonitorState, event: AuditEvent, catalog?: Catalog | null): MonitorState {
  if (!event || typeof event.id !== "number" || event.id <= state.lastId) return state;

  const detail = event.detail || {};
  const base = withoutOlderProgress(state.timeline, event);
  const timeline = [...base, event].slice(-TIMELINE_LIMIT);
  let runs = trackRun(state.runs, event, base.length < state.timeline.length);
  if (state.timeline.length >= TIMELINE_LIMIT) runs = pruneRuns(runs, timeline);
  const next: MonitorState = { ...state, lastId: event.id, timeline, runs, queued: updateQueue(state.queued, event) };

  const mapped = ((catalog && catalog.phases) || {})[`${event.kind}/${event.status}`];
  const phase = event.kind === "model" ? modelPhase(event, state.phase) : mapped;
  if (phase && phase !== state.phase && ttsMayChangePhase(event, state.phase)) {
    next.phase = phase;
    next.since = event.at;
  }

  const key = `${event.kind}/${event.status}`;
  if (key === "turn/start") {
    next.runId = event.run_id || null;
    next.reasoning = emptyReasoning();
    next.reasoningSteps = {};
    next.llmDone = false;
    next.lastLlm = null;
    next.think = null;
  } else if (key === "llm/start") {
    next.think = typeof detail.think === "boolean" ? detail.think : null;
  } else if (key === "reasoning/progress" || key === "reasoning/final") {
    next.reasoningSteps = updateStep(state.reasoningSteps || {}, key, detail);
    next.reasoning = latestReasoning(next.reasoningSteps);
  } else if (key === "llm/done") {
    next.llmDone = true;
    next.lastLlm = {
      tokensPerSecond: detail.tokens_per_second ?? null,
      completionTokens: detail.completion_tokens ?? null,
      promptTokens: detail.prompt_tokens ?? null,
    };
  }
  return next;
}

export function groupByRun(events: AuditEvent[]): RunGroup[] {
  const groups = new Map<string | null, { runId: string | null; startedAt: string; events: AuditEvent[]; firstId: number }>();
  for (const e of events) {
    const id = e.run_id ?? null;
    if (!groups.has(id)) groups.set(id, { runId: id, startedAt: e.at, events: [], firstId: e.id });
    const g = groups.get(id)!;
    g.events.push(e);
    if (e.id < g.firstId) { g.firstId = e.id; g.startedAt = e.at; }
  }
  const out: (RunGroup & { firstId: number })[] = [];
  for (const g of groups.values()) {
    const closing = g.events.find(
      (e) => e.kind === "turn" && (e.status === "done" || e.status === "error") && e.duration_ms != null,
    );
    const durationMs = closing
      ? (closing.duration_ms as number) // o filtro acima garante que não é nulo
      : g.events.reduce((sum, e) => sum + (e.duration_ms || 0), 0);
    out.push({
      runId: g.runId,
      startedAt: g.startedAt,
      events: g.events,
      errors: g.events.filter((e) => e.status === "error").length,
      durationMs,
      firstId: g.firstId,
    });
  }
  out.sort((a, b) => b.firstId - a.firstId);
  return out.map(({ firstId: _firstId, ...rest }) => rest);
}

export function formatDuration(ms: unknown): string {
  if (typeof ms !== "number" || !Number.isFinite(ms)) return "—";
  if (Math.round(ms) < 1000) return `${Math.round(ms)} ms`;
  const tenths = Math.round(ms / 100);
  if (tenths < 600) return `${(tenths / 10).toFixed(1).replace(".", ",")} s`;
  const total = Math.round(ms / 1000);
  const min = Math.floor(total / 60);
  const sec = String(total % 60).padStart(2, "0");
  return `${min} min ${sec} s`;
}

// `final === ""` (ou ausente após um passo sem raciocínio) conta como "sem raciocínio".
export function hasReasoning(reasoning: Reasoning | null | undefined): boolean {
  if (!reasoning) return false;
  if (reasoning.final !== undefined) return reasoning.final !== "";
  return Boolean(reasoning.active || reasoning.tail);
}

export function filterTimeline(events: AuditEvent[], { kinds = null, onlyErrors = false }: TimelineFilter = {}): AuditEvent[] {
  return events.filter((e) => (!kinds || kinds.has(e.kind)) && (!onlyErrors || e.status === "error"));
}

const byId = (events: AuditEvent[]) => events.slice().sort((a, b) => a.id - b.id);

export function runSummary(events: AuditEvent[]): RunSummary {
  const s: RunSummary = {
    status: events.length ? "running" : "empty",
    channel: null, workspace: null, command: null, inputChars: null,
    model: null, backend: null, requestedBackend: null, llmCalls: 0,
    messages: null, history: null, tools: null, systemChars: null, estTokens: null,
    promptTokens: null, completionTokens: null, tokensPerSecond: null,
    toolCalls: [], errors: 0, steps: null, durationMs: null, replyChars: null, error: null,
    fakeAction: null, memories: null, memoriesTotal: null, files: null,
  };
  for (const e of byId(events)) {
    const d = e.detail || {};
    // A nova tentativa pedida ao modelo não é erro do turno; o <fake> que persiste é.
    if (e.status === "error" && !isFakeRetry(e)) s.errors += 1;
    switch (`${e.kind}/${e.status}`) {
      case "turn/start":
        s.channel = d.channel ?? null;
        s.workspace = d.workspace ?? null;
        s.inputChars = d.chars ?? null;
        break;
      case "route/resolved":
        s.command = d.command ?? null;
        if (d.workspace) s.workspace = d.workspace;
        break;
      case "prompt/built":
        s.messages = d.messages ?? null;
        s.history = d.history ?? null;
        s.tools = d.tools ?? null;
        s.systemChars = d.system_chars ?? null;
        s.estTokens = d.est_tokens ?? null;
        s.memories = d.memories ?? null;
        s.memoriesTotal = d.memories_total ?? null;
        s.files = d.files ?? null;
        break;
      case "llm/start":
        s.llmCalls += 1;
        s.model = d.model ?? s.model;
        s.backend = d.backend ?? s.backend;
        s.requestedBackend = d.requested_backend ?? s.requestedBackend;
        break;
      case "llm/done":
        if (d.prompt_tokens != null) s.promptTokens = d.prompt_tokens;
        if (d.completion_tokens != null) s.completionTokens = (s.completionTokens || 0) + d.completion_tokens;
        if (d.tokens_per_second != null) s.tokensPerSecond = d.tokens_per_second;
        break;
      case "tool/ok":
      case "tool/error":
        if (e.name === FAKE_TOOL) {
          // Não é ferramenta: o modelo afirmou uma ação sem chamá-la.
          s.fakeAction = d.detail || d.summary || "ação inventada pelo modelo";
          break;
        }
        s.toolCalls.push({ name: e.name, ok: e.status === "ok", summary: d.summary ?? null, durationMs: e.duration_ms ?? null });
        break;
      case "turn/done":
        s.status = "done";
        s.steps = d.steps ?? null;
        s.durationMs = e.duration_ms ?? d.duration_ms ?? null;
        s.replyChars = d.reply_chars ?? null;
        break;
      case "turn/error":
        s.status = "error";
        s.durationMs = e.duration_ms ?? d.duration_ms ?? null;
        s.error = d.detail ?? null;
        break;
    }
  }
  return s;
}

// Fases percorridas (sem repetições seguidas), com a duração de cada uma; a última fica em aberto.
export function runPhases(events: AuditEvent[], catalog?: Catalog | null): RunPhase[] {
  const phases = (catalog && catalog.phases) || {};
  const out: RunPhase[] = [];
  for (const e of byId(events)) {
    const phase = phases[`${e.kind}/${e.status}`];
    if (!phase || (out.length && out[out.length - 1].phase === phase)) continue;
    out.push({ phase, at: e.at, ms: null });
  }
  for (let i = 0; i < out.length - 1; i++) {
    const ms = Date.parse(out[i + 1].at) - Date.parse(out[i].at);
    out[i].ms = Number.isFinite(ms) ? Math.max(0, ms) : null;
  }
  return out;
}

export const FAKE_TOOL = "<fake>";
const FAKE_RETRY_MARK = "pedindo nova tentativa";

function isFakeRetry(e: AuditEvent): boolean {
  const detail = (e.detail || {}).detail;
  return e.name === FAKE_TOOL && typeof detail === "string" && detail.includes(FAKE_RETRY_MARK);
}

// Texto do aviso no resumo: distingue a nova tentativa pedida da afirmação que persistiu.
export function fakeActionLabel(summary: RunSummary | null | undefined): string | null {
  const detail = summary && summary.fakeAction;
  if (!detail) return null;
  if (String(detail).includes(FAKE_RETRY_MARK)) {
    return "o modelo afirmou uma ação sem chamar a ferramenta; nova tentativa pedida";
  }
  return `ação inventada pelo modelo: ${detail}`;
}

export function num(value: unknown, digits = 0): string {
  if (value == null || !Number.isFinite(Number(value))) return "—";
  return Number(value).toLocaleString("pt-BR", { maximumFractionDigits: digits });
}

/** Por que o pedido foi para aquele workspace. */
const ROUTE_REASONS: Record<string, string> = {
  request: "pelo assunto",
  kept: "continuação",
  default: "sem assunto claro",
  command: "pedido com /",
  chosen: "escolhido por você",
};

// Resumo de uma linha de um evento, para a linha do tempo.
export function eventHint(e: AuditEvent): string {
  const d = e.detail || {};
  switch (`${e.kind}/${e.status}`) {
    case "turn/start": return [d.channel && `canal ${d.channel}`, d.workspace, d.chars != null && `${d.chars} caracteres`].filter(Boolean).join(" · ");
    case "route/resolved": return [d.workspace, ROUTE_REASONS[d.reason], d.switched && "trocou de workspace"].filter(Boolean).join(" · ");
    case "prompt/built": return [
      `${num(d.messages)} mensagens`,
      `~${num(d.est_tokens)} tokens`,
      d.files?.length && `arquivo: ${d.files.join(", ")}`,
      d.memories?.length && `memória: ${d.memories.length < d.memories_total ? d.memories.join(", ") : "todas"}`,
    ].filter(Boolean).join(" · ");
    case "index/updated": return `${num(d.notes)} notas · ${num(d.changed)} alteradas · ${num(d.removed)} removidas`;
    case "index/downloading": return "baixando o modelo de busca";
    case "index/ready": return `${num(d.embedded)} trechos indexados`;
    case "index/error": return d.detail || "";
    case "llm/start": return [d.step != null && `passo ${d.step}`, d.model, d.backend].filter(Boolean).join(" · ");
    case "llm/done": return [
      d.completion_tokens != null && `${num(d.completion_tokens)} tokens`,
      d.tokens_per_second != null && `${num(d.tokens_per_second, 1)} tok/s`,
      Array.isArray(d.tool_calls) && d.tool_calls.length ? `${d.tool_calls.length} chamada(s): ${d.tool_calls.join(", ")}` : null,
    ].filter(Boolean).join(" · ");
    case "reasoning/progress": return `${num(d.chars)} caracteres`;
    case "reasoning/answering": return d.step != null ? `passo ${d.step}` : "";
    case "reasoning/final": return d.headline || "";
    case "tool/ok":
    case "tool/error": return d.summary || d.detail || "";
    case "turn/done": return [d.steps != null && `${d.steps} passos`, d.reply_chars != null && `${num(d.reply_chars)} caracteres`].filter(Boolean).join(" · ");
    case "tts/start": return [d.provider, d.voice, d.chars != null && `${num(d.chars)} caracteres`].filter(Boolean).join(" · ");
    case "tts/done": return [d.chars != null && `${num(d.chars)} caracteres`, d.interrupted && "interrompida"].filter(Boolean).join(" · ");
    case "turn/queued": return d.channel ? `canal ${d.channel}, esperando a vez` : "esperando a vez";
    case "reminder/delivered":
    case "reminder/missed": return d.text || "";
    case "model/starting": return "ligando o llama-server";
    case "model/waking": return "voltando do repouso";
    case "model/ready": return formatDuration(e.duration_ms);
    case "tts/error":
    case "tts/skipped": return d.detail || "";
    default: return d.detail || "";
  }
}

export function elapsedMs(since: string | null | undefined, nowMs: number): number | null {
  if (!since) return null;
  const start = Date.parse(since);
  if (!Number.isFinite(start)) return null;
  return Math.max(0, nowMs - start);
}

// Linha de status do chat ("o que o modelo está fazendo"), a partir do mesmo estado do Monitor.
// `active` = há trabalho em curso; `elapsedMs` conta desde o início do turno (ou da fala).
const ACTIVE_TEXT: Record<string, string> = {
  routing: "Preparando o pedido",
  prompting: "Preparando o pedido",
  answering: "Escrevendo a resposta",
  loading: "Ligando o modelo",
  confirming: "Aguardando sua confirmação",
  listening: "Ouvindo",
  transcribing: "Transcrevendo o áudio",
  speaking: "Falando a resposta",
};

export function chatStatus(state: MonitorState, nowMs: number): ChatStatus {
  const events = state.runId ? byId(state.timeline.filter((e) => e.run_id === state.runId)) : [];
  const turnStart = events.find((e) => e.kind === "turn" && e.status === "start");
  const last = (kind: string, status?: string) => [...events].reverse().find((e) => e.kind === kind && (!status || e.status === status));
  const phase = state.phase || "idle";
  const since = phase === "speaking" || phase === "listening" || phase === "transcribing" || !turnStart ? state.since : turnStart.at;
  const elapsed = elapsedMs(since, nowMs);

  if (phase === "idle" || phase === "error") {
    const done = last("turn", "done") || last("turn", "error");
    const llm = last("llm", "done");
    const parts = [];
    if (done && done.duration_ms != null) parts.push(`última resposta em ${formatDuration(done.duration_ms)}`);
    if (llm && llm.detail && llm.detail.tokens_per_second != null) parts.push(`${num(llm.detail.tokens_per_second, 1)} tok/s`);
    if (phase === "error") {
      const failure = [...state.timeline].reverse().find((e) => e.status === "error");
      const detail = failure && failure.detail && (failure.detail.detail || failure.detail.error);
      return { active: false, phase, text: detail ? `Erro: ${detail}` : "Erro", detail: parts.join(" · "), elapsedMs: null };
    }
    return { active: false, phase, text: "Pronto", detail: parts.join(" · "), elapsedMs: null };
  }

  let text = ACTIVE_TEXT[phase];
  let detail = "";
  if (phase === "loading") {
    detail = "leva de 30 s a 2 min";
  } else if (phase === "tool") {
    const tool = last("tool", "start");
    text = tool ? `Executando ${tool.name}` : "Executando ferramenta";
  } else if (phase === "thinking") {
    const toolDone = [...events].reverse().find((e) => e.kind === "tool" && (e.status === "ok" || e.status === "error") && e.name !== FAKE_TOOL);
    const llmDone = last("llm", "done");
    const afterTool = toolDone && (!llmDone || toolDone.id > llmDone.id);
    if (state.reasoning && state.reasoning.active && state.reasoning.chars > 0) {
      text = "Pensando";
      detail = `${num(state.reasoning.chars)} caracteres de raciocínio`;
    } else if (afterTool) {
      text = `Analisando o resultado de ${toolDone.name}`;
    } else {
      // Com "pensar" ligado o modelo pode pular o raciocínio; "Pensando" só quando ele chega.
      text = "Lendo o pedido";
    }
  }
  return { active: true, phase, text: text || "Trabalhando", detail, elapsedMs: elapsed };
}
