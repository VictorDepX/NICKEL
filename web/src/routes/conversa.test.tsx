import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { Route, Routes } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import { StatusLine } from "@/components/chat/status-line";
import { applyEvent, initialState, type AuditEvent, type MonitorState } from "@/lib/monitor-core";
import { appState, renderWithProviders, workspaceInfo } from "@/test-utils";
import Conversa from "./conversa";

const mocks = vi.hoisted(() => ({
  events: { state: null as unknown as MonitorState, catalog: {}, connected: true },
}));

vi.mock("@/hooks/use-events", () => ({ useEvents: () => mocks.events }));

vi.mock("@/lib/images", async () => ({
  ...(await vi.importActual<typeof import("@/lib/images")>("@/lib/images")),
  shrinkImage: vi.fn(async (file: File) => `data:image/jpeg;base64,${file.name}`), // o jsdom não tem canvas
}));

vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ApiError: actual.ApiError,
    getState: vi.fn(),
    getMessages: vi.fn(),
    getConversations: vi.fn(),
    createConversation: vi.fn(),
    discardConversation: vi.fn(),
    moveConversation: vi.fn(),
    activateWorkspace: vi.fn(),
    renameConversation: vi.fn(),
    deleteConversation: vi.fn(),
    conversationExportUrl: actual.conversationExportUrl,
    getPrompts: vi.fn(),
    stopChat: vi.fn(),
    getWorkspaces: vi.fn(),
    getPending: vi.fn(),
    getPreferences: vi.fn(),
    setPreferences: vi.fn(),
    sendChat: vi.fn(),
    confirmPending: vi.fn(),
    cancelPending: vi.fn(),
    ttsSpeak: vi.fn(),
    ttsStop: vi.fn(),
    toggleVoice: vi.fn(),
    uploadFile: vi.fn(),
    deleteFile: vi.fn(),
    saveFile: vi.fn(),
    fileUrl: actual.fileUrl,
  };
});

import * as api from "@/lib/api";

const pendingAction: api.PendingAction = {
  id: "p1",
  tool: "reminder_create",
  arguments: { text: "água" },
  summary: "criar lembrete 'água' às 15:00",
  channel: "ui",
  status: "pending",
  created_at: "2026-11-27T15:00:00+00:00",
  result: null,
};

const withVoice = (over: Partial<api.VoiceState> = {}) =>
  appState([], {
    voice: { available: true, state: "idle", stt: true, tts: { provider: "edge", ok: true, detail: "" }, microphone: true, ...over },
  });

beforeEach(() => {
  localStorage.clear();
  mocks.events.state = initialState();
  mocks.events.connected = true;
  vi.mocked(api.getState).mockResolvedValue(withVoice());
  vi.mocked(api.getMessages).mockResolvedValue([]);
  vi.mocked(api.getConversations).mockResolvedValue([]);
  vi.mocked(api.getPrompts).mockResolvedValue([]);
  vi.mocked(api.discardConversation).mockReset();
  vi.mocked(api.sendChat).mockReset();
  vi.mocked(api.getWorkspaces).mockResolvedValue({
    active: "geral",
    auto: true,
    items: [workspaceInfo("geral", "Geral"), workspaceInfo("codigo", "Código")],
  });
  vi.mocked(api.getPending).mockResolvedValue([]);
  vi.mocked(api.getPreferences).mockResolvedValue({ speak: false });
  vi.mocked(api.sendChat).mockResolvedValue({ text: "Feito.", pending_action_id: null, links: [], workspace: "geral" });
  vi.mocked(api.confirmPending).mockResolvedValue({ text: "Lembrete criado para 15:00." });
  vi.mocked(api.cancelPending).mockResolvedValue({ text: "Cancelado: criar lembrete." });
});

const typeAndSend = (text: string) => {
  fireEvent.change(screen.getByLabelText("Mensagem para o NICKEL"), { target: { value: text } });
  fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
};

test("um prompt vindo do Início entra no campo sem enviar", async () => {
  renderWithProviders(<Conversa />, { pathname: "/conversa", state: { prompt: "Monte um plano para " } });
  expect(await screen.findByDisplayValue("Monte um plano para")).toBeInTheDocument();
  expect(api.sendChat).not.toHaveBeenCalled();
});

test("envio chama sendChat com o 'Pensar' do toggle e mostra a mensagem na hora", async () => {
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  const pensar = screen.getByRole("button", { name: /Pensar/ });
  expect(pensar).toHaveAttribute("aria-pressed", "false");
  fireEvent.click(pensar);
  expect(pensar).toHaveAttribute("aria-pressed", "true");
  await waitFor(() => expect(screen.getByRole("button", { name: /Falar respostas/ })).not.toBeDisabled());

  typeAndSend("lembra de beber água");
  expect(screen.getByText("lembra de beber água")).toBeInTheDocument();
  await waitFor(() =>
    expect(api.sendChat).toHaveBeenCalledWith({ text: "lembra de beber água", think: true, speak: false }, expect.anything()),
  );
  expect(await screen.findByText("Feito.")).toBeInTheDocument();
  expect(localStorage.getItem("nickel.think")).toBe("1");
});

test("erro da API no envio aparece na conversa e o texto volta para a caixa", async () => {
  vi.mocked(api.sendChat).mockRejectedValue(new api.ApiError(502, "llama-server fora do ar"));
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  typeAndSend("oi");
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("llama-server fora do ar")).toBeInTheDocument();
  expect(screen.getByLabelText("Mensagem para o NICKEL")).toHaveValue("oi");
});

test("histórico fora do ar mostra o erro em vez de tela vazia", async () => {
  vi.mocked(api.getMessages).mockRejectedValue(new TypeError("Failed to fetch"));
  renderWithProviders(<Conversa />, "/conversa");
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText("Failed to fetch")).toBeInTheDocument();
});

test("resposta do assistente em markdown vira lista, sem ** cru", async () => {
  vi.mocked(api.getMessages).mockResolvedValue([
    { id: 1, channel: "ui", role: "assistant", content: "**Hoje:**\n\n- academia\n- mercado", attachments: [], created_at: "2026-11-27T15:00:00+00:00" },
  ]);
  renderWithProviders(<Conversa />, "/conversa");
  expect(await screen.findByText("academia")).toBeInTheDocument();
  expect(screen.getAllByRole("listitem")).toHaveLength(2);
  expect(screen.getByText("Hoje:")).toHaveAttribute("data-streamdown", "strong");
  expect(screen.queryByText(/\*\*/)).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Ouvir" })).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Copiar" })).toBeInTheDocument();
});

test("confirmação pendente: Sim chama confirmPending e a resposta entra na conversa", async () => {
  vi.mocked(api.getPending).mockResolvedValue([pendingAction]);
  renderWithProviders(<Conversa />, "/conversa");
  expect(await screen.findByText("Ação sensível · aguardando você")).toBeInTheDocument();
  vi.mocked(api.getPending).mockResolvedValue([]);
  fireEvent.click(screen.getByRole("button", { name: "Sim" }));
  await waitFor(() => expect(api.confirmPending).toHaveBeenCalledWith("p1"));
  expect(await screen.findByText("Lembrete criado para 15:00.")).toBeInTheDocument();
  await waitFor(() => expect(screen.queryByText("Ação sensível · aguardando você")).not.toBeInTheDocument());
});

test("confirmação: clique duplo chama confirmPending uma vez e o cartão sai antes do refetch", async () => {
  vi.mocked(api.getPending).mockResolvedValue([pendingAction]);
  let release: (value: { text: string }) => void = () => {};
  vi.mocked(api.confirmPending).mockReturnValue(new Promise((resolve) => (release = resolve)));
  renderWithProviders(<Conversa />, "/conversa");
  const sim = await screen.findByRole("button", { name: "Sim" });
  // O servidor ainda devolveria a ação (refetch lento): o cartão não pode voltar a aceitar clique.
  vi.mocked(api.getPending).mockReturnValue(new Promise(() => {}));
  fireEvent.click(sim);
  fireEvent.click(sim);
  release({ text: "Guardado." });
  expect(await screen.findByText("Guardado.")).toBeInTheDocument();
  expect(screen.queryByText("Ação sensível · aguardando você")).not.toBeInTheDocument();
  expect(api.confirmPending).toHaveBeenCalledTimes(1);
});

test("confirmação pendente: Não chama cancelPending", async () => {
  vi.mocked(api.getPending).mockResolvedValue([pendingAction]);
  renderWithProviders(<Conversa />, "/conversa");
  fireEvent.click(await screen.findByRole("button", { name: "Não" }));
  await waitFor(() => expect(api.cancelPending).toHaveBeenCalledWith("p1"));
  expect(api.confirmPending).not.toHaveBeenCalled();
});

test("microfone desabilitado sem voz configurada", async () => {
  vi.mocked(api.getState).mockResolvedValue(
    appState([], { voice: { available: false, state: "off", stt: false, tts: { provider: null, ok: false, detail: "" }, microphone: false } }),
  );
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  await waitFor(() => expect(screen.getByRole("button", { name: "Microfone" })).toBeDisabled());
  expect(screen.getByRole("button", { name: /Falar respostas/ })).toBeDisabled();
});

test("fase speaking mostra a barra de voz e Parar chama ttsStop", async () => {
  vi.mocked(api.ttsStop).mockResolvedValue({ stopped: true });
  mocks.events.state = { ...initialState(), phase: "speaking", since: new Date().toISOString() };
  renderWithProviders(<Conversa />, "/conversa");
  fireEvent.click(await screen.findByRole("button", { name: "Parar" }));
  expect(api.ttsStop).toHaveBeenCalled();
});

// ------------------------------------------------------------------ linha de status

const T0 = Date.now() - 3000;
let eid = 0;
const ev = (kind: string, status: string, detail: Record<string, unknown> = {}): AuditEvent => ({
  id: ++eid, kind, name: kind === "llm" ? "gemma" : "ui", status, at: new Date(T0 + eid * 100).toISOString(), run_id: "r1", detail, duration_ms: null,
});
const catalog = { phases: { "turn/start": "routing", "llm/start": "thinking", "reasoning/progress": "thinking" } };

test("linha de status: 'Pensando… · N caracteres de raciocínio' com raciocínio em curso", () => {
  const state = [ev("turn", "start"), ev("llm", "start", { step: 0, think: true }), ev("reasoning", "progress", { step: 0, chars: 1234, tail: "hmm" })].reduce(
    (s, e) => applyEvent(s, e, catalog),
    initialState(),
  );
  renderWithProviders(<StatusLine state={state} connected />);
  expect(screen.getByRole("status")).toHaveTextContent("Pensando… · 1.234 caracteres de raciocínio");
  expect(screen.getByLabelText("Tempo decorrido")).toHaveTextContent(/^00:0\d$/);
});

test("linha de status avisa quando o SSE está reconectando", () => {
  renderWithProviders(<StatusLine state={initialState()} connected={false} />);
  expect(screen.getByRole("status")).toHaveTextContent("Pronto · reconectando…");
});

// ------------------------------------------------------------------ blocos do turno

const runState = (channel: string, done = false) => {
  let n = 0;
  const e = (kind: string, name: string, status: string, detail: Record<string, unknown> = {}): AuditEvent => ({
    id: ++n, kind, name, status, at: new Date(Date.now() - 5000 + n * 100).toISOString(), run_id: "r9", detail, duration_ms: null,
  });
  const events = [
    e("turn", channel, "start"),
    e("llm", "gemma", "start", { step: 0 }),
    e("reasoning", "model", "progress", { step: 0, chars: 40, tail: "pensando" }),
    e("tool", "notes_search", "start", { arguments: { q: "x" } }),
    ...(done ? [e("turn", channel, "error", { detail: "falhou" })] : []),
  ];
  return events.reduce((s, ev) => applyEvent(s, ev, { phases: {} }), initialState());
};

test("turno da interface em curso mostra raciocínio e ferramentas no fim", async () => {
  mocks.events.state = runState("ui");
  renderWithProviders(<Conversa />, "/conversa");
  expect(await screen.findByTestId("turn-activity")).toBeInTheDocument();
  expect(screen.getByText("notes_search")).toBeInTheDocument();
});

test.each([
  ["whatsapp", false],
  ["ui", true],
])("turno %s (encerrado: %s) sem resposta aqui não deixa blocos na conversa", async (channel, done) => {
  mocks.events.state = runState(channel, done);
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  expect(screen.queryByTestId("turn-activity")).not.toBeInTheDocument();
  expect(screen.queryByText("notes_search")).not.toBeInTheDocument();
});

test("rascunho vindo do Início é enviado uma vez, com o 'Pensar' atual, e o estado da rota é limpo", async () => {
  localStorage.setItem("nickel.think", "1");
  renderWithProviders(<Conversa />, { pathname: "/conversa", state: { draft: "que horas são?" } });
  await waitFor(() => expect(api.sendChat).toHaveBeenCalledTimes(1));
  expect(api.sendChat).toHaveBeenCalledWith(expect.objectContaining({ text: "que horas são?", think: true }), expect.anything());
  await screen.findByText("Feito.");
  expect(api.sendChat).toHaveBeenCalledTimes(1);
});

const photo = (name = "gato.png") => new File(["x"], name, { type: "image/png" });

test("foto anexada vira miniatura, vai com a mensagem e pode ir sem texto", async () => {
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  fireEvent.change(screen.getByLabelText("Escolher arquivos"), { target: { files: [photo()] } });
  expect(await screen.findByRole("img", { name: "gato.png" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  await waitFor(() => expect(api.sendChat).toHaveBeenCalledTimes(1));
  expect(vi.mocked(api.sendChat).mock.calls[0][0]).toMatchObject({ text: "", images: ["data:image/jpeg;base64,gato.png"] });
  expect(screen.queryByRole("list", { name: "Fotos anexadas" })).toBeNull();
});

test("colar uma captura anexa; colar do Excel (texto + imagem) cola o texto", async () => {
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  const field = screen.getByLabelText("Mensagem para o NICKEL");
  fireEvent.paste(field, { clipboardData: { files: [photo("planilha.png")], getData: () => "1\t2" } });
  expect(screen.queryByRole("list", { name: "Fotos anexadas" })).toBeNull();
  fireEvent.paste(field, { clipboardData: { files: [photo("captura.png")], getData: () => "" } });
  expect(await screen.findByRole("img", { name: "captura.png" })).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Remover captura.png" }));
  expect(screen.queryByRole("img", { name: "captura.png" })).toBeNull();
});

test("foto volta para o campo se o envio falhar", async () => {
  vi.mocked(api.sendChat).mockRejectedValue(new api.ApiError(422, "Imagem grande demais: o limite é 8 MB."));
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  fireEvent.change(screen.getByLabelText("Escolher arquivos"), { target: { files: [photo()] } });
  await screen.findByRole("img", { name: "gato.png" });
  fireEvent.click(screen.getByRole("button", { name: "Enviar" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Imagem grande demais");
  expect(screen.getByRole("img", { name: "gato.png" })).toBeInTheDocument();
});

test("modelo sem visão recusa a foto, mas aceita documentos", async () => {
  vi.mocked(api.uploadFile).mockResolvedValue(uploaded);
  vi.mocked(api.getState).mockResolvedValue({
    ...withVoice(),
    llm: { ok: true, model: "gemma", runtime: { state: "ready", vision: false, idle_minutes: 20 } },
  });
  renderWithProviders(<Conversa />, "/conversa");
  const input = await screen.findByLabelText("Escolher arquivos");
  await waitFor(() => expect(input).not.toHaveAttribute("accept", expect.stringContaining("image/*")));
  fireEvent.change(input, { target: { files: [photo(), contract()] } });
  expect(await screen.findByText("4 páginas · 120 KB")).toBeInTheDocument();
  expect(screen.queryByRole("img", { name: "gato.png" })).toBeNull();
});

const contract = () => new File(["%PDF"], "contrato.pdf", { type: "application/pdf" });
const uploaded: api.ChatFile = { id: "ab12cd34", name: "contrato.pdf", size: 122_880, tokens: 2000, pages: 4, inline: true, saved: false };

test("arquivo sobe ao anexar, trava o envio enquanto é lido e vai com a mensagem", async () => {
  let finish: (file: api.ChatFile) => void = () => undefined;
  vi.mocked(api.uploadFile).mockReturnValue(new Promise((resolve) => (finish = resolve)));
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  fireEvent.change(screen.getByLabelText("Escolher arquivos"), { target: { files: [contract()] } });
  expect(await screen.findByText(/lendo…/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Enviar" })).toBeDisabled();
  finish({ ...uploaded, inline: false });
  expect(await screen.findByText("4 páginas · 120 KB · lido por partes")).toBeInTheDocument();
  typeAndSend("qual a multa?");
  await waitFor(() => expect(api.sendChat).toHaveBeenCalledTimes(1));
  expect(vi.mocked(api.sendChat).mock.calls[0][0]).toMatchObject({ text: "qual a multa?", files: ["ab12cd34"] });
  expect(screen.queryByRole("list", { name: "Arquivos anexados" })).toBeNull();
});

test("arquivo recusado avisa e sai; removido é apagado do servidor", async () => {
  vi.mocked(api.deleteFile).mockResolvedValue({ deleted: true });
  vi.mocked(api.uploadFile).mockRejectedValueOnce(new Error("Não consegui ler: o PDF tem senha."));
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  const input = screen.getByLabelText("Escolher arquivos");
  fireEvent.change(input, { target: { files: [contract()] } });
  await waitFor(() => expect(screen.queryByRole("list", { name: "Arquivos anexados" })).toBeNull());
  vi.mocked(api.uploadFile).mockResolvedValue(uploaded);
  fireEvent.change(input, { target: { files: [contract()] } });
  await screen.findByText("4 páginas · 120 KB");
  fireEvent.click(screen.getByRole("button", { name: "Remover contrato.pdf" }));
  expect(api.deleteFile).toHaveBeenCalledWith("ab12cd34");
});

test("arquivo do histórico baixa e vai para o vault", async () => {
  vi.mocked(api.saveFile).mockResolvedValue({ path: "Pessoal/Arquivos/contrato.md" });
  vi.mocked(api.getMessages).mockResolvedValue([
    { id: 1, channel: "ui", role: "user", content: "(arquivo sem pergunta)", created_at: "2026-12-22T20:00:00+00:00", attachments: [{ type: "file", id: "ab12cd34", name: "contrato.pdf", size: 122_880, pages: 4 }] },
  ]);
  renderWithProviders(<Conversa />, "/conversa");
  expect(await screen.findByRole("link", { name: "contrato.pdf" })).toHaveAttribute("href", "/api/files/ab12cd34");
  expect(screen.queryByText("(arquivo sem pergunta)")).toBeNull();
  fireEvent.click(await screen.findByRole("button", { name: "Salvar contrato.pdf no vault" }));
  await waitFor(() => expect(api.saveFile).toHaveBeenCalledWith("ab12cd34"));
  expect(await screen.findByText("Salvo")).toBeInTheDocument();
});

test("foto do histórico aparece; a que expirou vira um aviso", async () => {
  vi.mocked(api.getMessages).mockResolvedValue([
    { id: 1, channel: "ui", role: "user", content: "(imagem sem legenda)", created_at: "2026-12-22T20:00:00+00:00", attachments: [{ type: "image", url: "/api/media/ui-1.jpg" }] },
  ]);
  renderWithProviders(<Conversa />, "/conversa");
  const image = await screen.findByRole("img", { name: "Foto enviada" });
  expect(image).toHaveAttribute("src", "/api/media/ui-1.jpg");
  expect(screen.queryByText("(imagem sem legenda)")).toBeNull();
  fireEvent.error(image);
  expect(screen.getByText("[imagem não está mais disponível]")).toBeInTheDocument();
});

test("linha de status avisa quando o pedido está na fila", () => {
  mocks.events.state = { ...initialState(), phase: "thinking", queued: { r2: "ui" } };
  renderWithProviders(<StatusLine state={mocks.events.state} connected sending />);
  expect(screen.getByRole("status")).toHaveTextContent("Na fila: terminando outro pedido");
});

const message = (id: number, role: string, content: string, over: Partial<api.StoredMessage> = {}): api.StoredMessage => ({
  id, role, content, channel: "ui", created_at: "2026-12-23T18:00:00+00:00", attachments: [], ...over,
});
const chatRoute = (path: string) =>
  renderWithProviders(
    <Routes>
      <Route path="/conversa" element={<Conversa />} />
      <Route path="/conversa/:chat" element={<Conversa />} />
    </Routes>,
    path,
  );

test("a resposta aparece enquanto é escrita e Parar interrompe", async () => {
  let finish!: (value: api.ChatResponse) => void;
  vi.mocked(api.sendChat).mockImplementation((_request, handlers) => {
    handlers?.onStart?.("r9");
    handlers?.onText?.("Era uma vez");
    return new Promise((resolve) => (finish = resolve));
  });
  vi.mocked(api.stopChat).mockResolvedValue({ stopped: true });
  chatRoute("/conversa");
  await screen.findByText(/Geral/);
  typeAndSend("conte uma história");
  expect(await screen.findByText("Era uma vez")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Parar" }));
  expect(api.stopChat).toHaveBeenCalledWith("r9");
  expect(screen.getByRole("button", { name: "Parar" })).toBeDisabled();
  finish({ text: "Era uma vez (interrompido)", pending_action_id: null, links: [], workspace: "geral", stopped: true });
  expect(await screen.findByText("Era uma vez (interrompido)")).toBeInTheDocument();
  expect(screen.queryByText("Era uma vez")).toBeNull();
  expect(screen.getByRole("button", { name: "Enviar" })).toBeInTheDocument();
});

test("conversa nova só é criada no primeiro envio, que segue para ela", async () => {
  const row = { id: "c-1", workspace: "geral", fixed: 0, title: "", created_at: "", updated_at: "" };
  vi.mocked(api.createConversation).mockResolvedValue(row);
  chatRoute("/conversa/nova");
  expect(await screen.findByText(/Nova conversa/)).toBeInTheDocument();
  expect(api.getMessages).not.toHaveBeenCalled();
  expect(api.createConversation).not.toHaveBeenCalled();
  typeAndSend("planejar viagem");
  await waitFor(() =>
    expect(api.sendChat).toHaveBeenCalledWith(expect.objectContaining({ text: "planejar viagem", conversation: "c-1" }), expect.anything()),
  );
  expect(api.sendChat).toHaveBeenCalledTimes(1);
  expect(api.getMessages).toHaveBeenCalledWith(120, undefined, "c-1");
});

test("Repetir refaz a última pergunta e tira a resposta antiga da tela", async () => {
  vi.mocked(api.getMessages).mockResolvedValue([message(1, "user", "oi"), message(2, "assistant", "resposta velha")]);
  vi.mocked(api.sendChat).mockImplementation((_request, handlers) => {
    handlers?.onText?.("resposta nova");
    return new Promise(() => undefined);
  });
  chatRoute("/conversa");
  fireEvent.click(await screen.findByRole("button", { name: "Repetir" }));
  expect(await screen.findByText("resposta nova")).toBeInTheDocument();
  expect(screen.queryByText("resposta velha")).toBeNull();
  expect(screen.getAllByText("oi")).toHaveLength(1);
  expect(api.sendChat).toHaveBeenCalledWith(expect.objectContaining({ text: "", replaceId: 1 }), expect.anything());
});

test("Repetir avisa quando a resposta executou uma ação, mas não por leituras", async () => {
  const items = [{ name: "notes_search", ok: true }, { name: "reminder_create", ok: true }];
  vi.mocked(api.getMessages).mockResolvedValue([
    message(1, "user", "me lembra"),
    message(2, "assistant", "Criado.", { attachments: [{ type: "tools", items }] }),
  ]);
  chatRoute("/conversa");
  fireEvent.click(await screen.findByRole("button", { name: "Repetir" }));
  const dialog = await screen.findByRole("alertdialog");
  expect(dialog).toHaveTextContent("reminder_create");
  expect(dialog).not.toHaveTextContent("notes_search");
  expect(api.sendChat).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: "Repetir" }));
  await waitFor(() => expect(api.sendChat).toHaveBeenCalled());
});

test("Editar devolve a última pergunta à caixa e envia no lugar dela", async () => {
  vi.mocked(api.getMessages).mockResolvedValue([
    message(1, "user", "primeira"), message(2, "assistant", "a"), message(3, "user", "segunda"), message(4, "assistant", "b"),
  ]);
  vi.mocked(api.sendChat).mockResolvedValue({ text: "c", pending_action_id: null, links: [], workspace: "geral" });
  chatRoute("/conversa");
  fireEvent.click(await screen.findByRole("button", { name: "Editar" }));
  expect(screen.getByLabelText("Mensagem para o NICKEL")).toHaveValue("segunda");
  typeAndSend("segunda, corrigida");
  await waitFor(() =>
    expect(api.sendChat).toHaveBeenCalledWith(expect.objectContaining({ text: "segunda, corrigida", replaceId: 3 }), expect.anything()),
  );
});

test("turno e confirmação de outra conversa não aparecem nesta", async () => {
  const start: AuditEvent = {
    id: 1, at: new Date().toISOString(), kind: "turn", name: "ui", status: "start", run_id: "r1", duration_ms: null, detail: { chat: "c-2" },
  };
  const tool: AuditEvent = { ...start, id: 2, kind: "tool", name: "web_search", detail: { arguments: {} } };
  mocks.events.state = applyEvent(applyEvent(initialState(), start), tool);
  vi.mocked(api.getPending).mockResolvedValue([{ ...pendingAction, conversation: "c-2" }]);
  const { unmount } = chatRoute("/conversa/c-1");
  await waitFor(() => expect(api.getPending).toHaveBeenCalled());
  expect(screen.queryByText(/web_search/)).toBeNull();
  expect(screen.queryByText(/criar lembrete/)).toBeNull();
  unmount();
  chatRoute("/conversa/c-2");
  expect(await screen.findByText(/criar lembrete/)).toBeInTheDocument();
  expect(screen.getAllByText(/web_search/).length).toBeGreaterThan(0);
});

test("depois de refazer uma resposta recém-recebida, a antiga não volta", async () => {
  const old = [message(1, "user", "oi"), message(2, "assistant", "resposta velha")];
  const fresh = [message(3, "user", "oi"), message(4, "assistant", "resposta nova")];
  chatRoute("/conversa");
  await screen.findByText(/Geral/);
  const answer = (text: string, history: api.StoredMessage[]) =>
    vi.mocked(api.sendChat).mockImplementationOnce(async () => {
      vi.mocked(api.getMessages).mockResolvedValue(history);
      return { text, pending_action_id: null, links: [], workspace: "geral" };
    });
  answer("resposta velha", old);
  typeAndSend("oi");
  const again = await screen.findByRole("button", { name: "Repetir" });
  answer("resposta nova", fresh);
  fireEvent.click(again);
  expect(await screen.findByText("resposta nova")).toBeInTheDocument();
  await screen.findByRole("button", { name: "Repetir" });
  expect(screen.queryByText("resposta velha")).toBeNull();
  expect(screen.getAllByText("oi")).toHaveLength(1);
});

const PROMPTS = [
  { id: 1, title: "Revisar texto", text: "Revise: [texto]" },
  { id: 2, title: "Resumo", text: "Resuma em três linhas" },
];
const box = () => screen.getByLabelText("Mensagem para o NICKEL") as HTMLTextAreaElement;

test("/ abre os prompts salvos, filtra sem acento e Enter põe o texto no campo sem enviar", async () => {
  vi.mocked(api.getPrompts).mockResolvedValue(PROMPTS);
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  fireEvent.change(box(), { target: { value: "/" } });
  expect(await screen.findAllByRole("option")).toHaveLength(2);
  fireEvent.keyDown(box(), { key: "ArrowDown" });
  expect(screen.getByRole("option", { name: /Resumo/ })).toHaveAttribute("aria-selected", "true");
  fireEvent.change(box(), { target: { value: "/REVIS" } });
  expect(screen.getAllByRole("option")).toHaveLength(1);
  fireEvent.keyDown(box(), { key: "Enter" });
  expect(box()).toHaveValue("Revise: [texto]");
  await waitFor(() => expect(box().value.slice(box().selectionStart, box().selectionEnd)).toBe("[texto]"));
  expect(api.sendChat).not.toHaveBeenCalled();
});

test("comando de área passa na frente do prompt, e Esc fecha o menu", async () => {
  vi.mocked(api.getPrompts).mockResolvedValue([{ id: 3, title: "Geral da semana", text: "x" }]);
  renderWithProviders(<Conversa />, "/conversa");
  await screen.findByText(/Geral/);
  fireEvent.change(box(), { target: { value: "/ger" } });
  expect(await screen.findByRole("option")).toBeInTheDocument();
  fireEvent.keyDown(box(), { key: "Escape" });
  expect(screen.queryByRole("option")).toBeNull();
  fireEvent.change(box(), { target: { value: "/geral" } });
  expect(screen.queryByRole("option")).toBeNull();
});

test("conversa temporária: é criada como temporária e apagada ao sair", async () => {
  vi.mocked(api.createConversation).mockResolvedValue({ id: "t-1", workspace: "geral", title: "", created_at: "", updated_at: "" } as api.ConversationRow);
  const { unmount } = renderWithProviders(
    <Routes>
      <Route path="/conversa/:chat" element={<Conversa />} />
    </Routes>,
    "/conversa/nova",
  );
  fireEvent.click(await screen.findByRole("button", { name: "Conversa temporária" }));
  expect(screen.getByText(/Sair desta tela apaga a conversa/)).toBeInTheDocument();
  await waitFor(() => expect(api.getPreferences).toHaveBeenCalled());
  typeAndSend("só aqui");
  await waitFor(() => expect(api.createConversation).toHaveBeenCalledWith(true, null));
  await waitFor(() => expect(api.sendChat).toHaveBeenCalledWith(expect.objectContaining({ conversation: "t-1", text: "só aqui" }), expect.anything()));
  expect(screen.getByText(/Sair desta tela apaga a conversa/)).toBeInTheDocument();
  expect(api.discardConversation).not.toHaveBeenCalled();
  unmount();
  await waitFor(() => expect(api.discardConversation).toHaveBeenCalledWith("t-1"));
});

const pick = (trigger: HTMLElement) => fireEvent.pointerDown(trigger, { button: 0, ctrlKey: false });

test("cada resposta diz quem respondeu, e a última pode ser refeita em outro workspace", async () => {
  vi.mocked(api.getMessages).mockResolvedValue([
    message(1, "user", "a"), message(2, "assistant", "um", { workspace: "geral" }),
    message(3, "user", "b"), message(4, "assistant", "dois", { workspace: "geral" }),
  ]);
  chatRoute("/conversa");
  const last = await screen.findByRole("button", { name: /Respondido por Geral/ }); // só a última tem o menu
  pick(last);
  fireEvent.click(await screen.findByRole("menuitem", { name: "Código" }));
  await waitFor(() =>
    expect(api.sendChat).toHaveBeenCalledWith(expect.objectContaining({ text: "", replaceId: 3, workspace: "codigo" }), expect.anything()),
  );
});

test("conversa nova nasce no workspace escolhido ou fica no automático", async () => {
  vi.mocked(api.createConversation).mockResolvedValue({ id: "c-1", workspace: "codigo", fixed: 1, title: "", created_at: "", updated_at: "" });
  chatRoute("/conversa/nova");
  pick(await screen.findByRole("button", { name: "Workspace da conversa: automático" }));
  fireEvent.click(await screen.findByRole("menuitemradio", { name: "Código" }));
  expect(await screen.findByRole("button", { name: "Workspace da conversa: Código" })).toBeInTheDocument();
  typeAndSend("oi");
  await waitFor(() => expect(api.createConversation).toHaveBeenCalledWith(false, "codigo"));
});

test("o cabeçalho mostra onde a conversa está guardada e muda de lugar", async () => {
  const row = { id: "c-1", workspace: "codigo", fixed: 0, title: "Bug", created_at: "", updated_at: "" };
  vi.mocked(api.getConversations).mockResolvedValue([row]);
  vi.mocked(api.moveConversation).mockResolvedValue({ ...row, workspace: "geral", fixed: 1 });
  chatRoute("/conversa/c-1");
  pick(await screen.findByRole("button", { name: "Guardada em: Código" }));
  expect(await screen.findByRole("menuitemradio", { name: /Automático/ })).toHaveAttribute("aria-checked", "true");
  fireEvent.click(screen.getByRole("menuitemradio", { name: "Geral" }));
  await waitFor(() => expect(api.moveConversation).toHaveBeenCalledWith("c-1", "geral"));
});
