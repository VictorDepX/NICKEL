import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import type { FolderDetail, FolderJob, FolderSummary } from "@/lib/api";
import { renderWithProviders } from "@/test-utils";
import Pastas from "./pastas";

vi.mock("@/lib/api", async () => ({
  ...(await vi.importActual<typeof import("@/lib/api")>("@/lib/api")),
  getFolders: vi.fn(),
  getFolder: vi.fn(),
  browseFolders: vi.fn(),
  connectFolder: vi.fn(),
  updateFolder: vi.fn(),
  disconnectFolder: vi.fn(),
  folderAction: vi.fn(),
  revealFile: vi.fn(),
}));

import * as api from "@/lib/api";

const summary: FolderSummary = { id: "f1", name: "sulco", path: "D:\\Projetos\\sulco", mode: "write", reachable: true, status: "idle", has_context: true };
const job: FolderJob = {
  id: "j1", kind: "work", request: "mostrar faixas", title: "Contagem de faixas", status: "working", note: "", pausing: false, stage: 3,
  stages: ["Contexto", "Especificação", "Plano", "Código", "Revisão"],
  now: { kind: "write", path: "src/lib/faixas.ts", lines: [{ sign: "+", text: "export const a = 1;" }], busy: true },
  acts: [{ at: "20:41:04", verb: "leu", path: "conductor/product.md" }],
  loads: { "Instruções": 1700, Contexto: 3000 },
  tasks: [{ text: "Criar faixas.ts", done: true }, { text: "Usar na tela", done: false }],
  proposal: {}, can_undo: false,
};
const detail = (over: Partial<FolderDetail> = {}): FolderDetail => ({
  ...summary, test_command: "", test_suggestion: "npm test", stale: null, job: null, context_window: 16384,
  groups: [
    { id: "context", label: "Contexto", files: [{ path: "conductor/product.md", name: "product.md", added: 0, removed: 0, state: "seen" }] },
    { id: "code", label: "Código", files: [{ path: "src/lib/faixas.ts", name: "faixas.ts", added: 9, removed: 2, state: "writing" }] },
  ],
  ...over,
});
const show = (folder: FolderDetail) => {
  vi.mocked(api.getFolders).mockResolvedValue([{ ...summary, status: folder.status, has_context: folder.has_context, mode: folder.mode }]);
  vi.mocked(api.getFolder).mockResolvedValue(folder);
  vi.mocked(api.folderAction).mockResolvedValue(folder);
  return renderWithProviders(<Pastas />, "/pastas");
};

beforeEach(() => vi.clearAllMocks());

test("sem pastas, convida a conectar; o diálogo navega e envia caminho e permissão", async () => {
  vi.mocked(api.getFolders).mockResolvedValue([]);
  vi.mocked(api.browseFolders).mockImplementation(async (path) =>
    path ? { path, parent: "", dirs: [{ name: "sulco", path: "D:\\sulco" }] } : { path: "", parent: null, dirs: [{ name: "D:\\", path: "D:\\" }] },
  );
  vi.mocked(api.connectFolder).mockResolvedValue(detail());
  renderWithProviders(<Pastas />, "/pastas");
  expect(await screen.findByText("Nenhuma pasta conectada")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Conectar pasta" }));
  const dialog = await screen.findByRole("dialog");
  fireEvent.click(await within(dialog).findByRole("button", { name: "D:\\" }));
  fireEvent.click(await within(dialog).findByRole("button", { name: "sulco" }));
  expect(within(dialog).getByLabelText("Caminho")).toHaveValue("D:\\sulco");
  expect(within(dialog).getByRole("radio", { name: /Só leitura/ })).toBeChecked(); // o padrão é o mais restrito
  fireEvent.click(within(dialog).getByRole("button", { name: "Conectar" }));
  await waitFor(() => expect(api.connectFolder).toHaveBeenCalledWith("D:\\sulco", "read"));
});

test("uma pasta recusada mostra o motivo no diálogo", async () => {
  vi.mocked(api.getFolders).mockResolvedValue([]);
  vi.mocked(api.browseFolders).mockResolvedValue({ path: "", parent: null, dirs: [] });
  vi.mocked(api.connectFolder).mockRejectedValue(new Error("Esta é uma pasta do sistema."));
  renderWithProviders(<Pastas />, "/pastas");
  fireEvent.click(await screen.findByRole("button", { name: "Conectar pasta" }));
  fireEvent.change(await screen.findByLabelText("Caminho"), { target: { value: "C:\\Windows" } });
  fireEvent.click(screen.getByRole("button", { name: "Conectar" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Esta é uma pasta do sistema.");
});

test("sem contexto, oferece propor", async () => {
  show(detail({ has_context: false }));
  fireEvent.click(await screen.findByRole("button", { name: "Propor contexto" }));
  await waitFor(() => expect(api.folderAction).toHaveBeenCalledWith("f1", "context", undefined));
});

test("trabalhando: etapa, arquivo em escrita, plano, contexto do modelo e pausar", async () => {
  show(detail({ status: "working", job }));
  expect(await screen.findByText("Escrevendo faixas.ts")).toBeInTheDocument();
  expect(within(screen.getByRole("list", { name: "Etapas" })).getByText("Código")).toHaveAttribute("aria-current", "step");
  expect(screen.getByText("export const a = 1;")).toBeInTheDocument();
  expect(screen.getByText("Chegando do modelo, ainda não gravado.")).toBeInTheDocument();
  const code = screen.getByRole("list", { name: "Código" });
  expect(code).toHaveTextContent("+9");
  expect(code).toHaveTextContent("escrevendo");
  expect(screen.getByRole("region", { name: "Plano" })).toHaveTextContent("1 de 2");
  expect(screen.getByRole("region", { name: "O que o modelo está vendo" })).toHaveTextContent("4,7 mil de 16,4 mil tokens");
  expect(screen.queryByLabelText("O que fazer nesta pasta?")).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Pausar trabalho" }));
  await waitFor(() => expect(api.folderAction).toHaveBeenCalledWith("f1", "pause", undefined));
});

test("a proposta pode ser corrigida antes de aprovar", async () => {
  const proposal = { "conductor/tracks/x/spec.md": "# X", "conductor/tracks/x/plan.md": "- [ ] a" };
  show(detail({ status: "proposal", job: { ...job, status: "proposal", now: null, proposal } }));
  fireEvent.click(await screen.findByRole("button", { name: "plan.md" }));
  fireEvent.change(screen.getByLabelText("Texto de plan.md"), { target: { value: "- [ ] a\n- [ ] b" } });
  fireEvent.click(screen.getByRole("button", { name: "Aprovar e começar" }));
  await waitFor(() =>
    expect(api.folderAction).toHaveBeenCalledWith("f1", "approve", { files: { ...proposal, "conductor/tracks/x/plan.md": "- [ ] a\n- [ ] b" } }),
  );
});

test("numa pasta só de leitura, o plano não pode ser aprovado nem um trabalho pedido", async () => {
  const { unmount } = show(detail({ mode: "read", status: "proposal", job: { ...job, status: "proposal", proposal: { "a/plan.md": "x" } } }));
  expect(await screen.findByRole("button", { name: "Aprovar e começar" })).toBeDisabled();
  unmount();
  show(detail({ mode: "read" }));
  expect(await screen.findByText(/está só para leitura/)).toBeInTheDocument();
  expect(screen.queryByLabelText("O que fazer nesta pasta?")).toBeNull();
});

test("pausado: mostra o motivo, continua e desfaz", async () => {
  const groups = [{ id: "code" as const, label: "Código", files: [{ path: "src/a.ts", name: "a.ts", added: 1, removed: 0, state: "new" as const }] }];
  show(detail({ status: "paused", groups, job: { ...job, status: "paused", now: null, note: "Os testes continuam falhando.", can_undo: true } }));
  expect(await screen.findByText("Os testes continuam falhando.")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Continuar" }));
  await waitFor(() => expect(api.folderAction).toHaveBeenCalledWith("f1", "resume", undefined));
  fireEvent.click(await screen.findByRole("button", { name: "Desfazer src/a.ts" }));
  await waitFor(() => expect(api.folderAction).toHaveBeenCalledWith("f1", "undo", { path: "src/a.ts" }));
});

test("contexto desatualizado mostra o que mudou e oferece atualizar", async () => {
  const stale = { path: "conductor/tech-stack.md", written: "22/12", lines: [{ sign: "−" as const, text: "expo ~54" }, { sign: "+" as const, text: "expo ~55" }] };
  show(detail({ stale }));
  const card = await screen.findByRole("region", { name: "Contexto fora de sincronia" });
  expect(card).toHaveTextContent("expo ~54");
  expect(screen.getByRole("button", { name: /sulco/ })).toHaveTextContent("contexto desatualizado");
  fireEvent.click(within(card).getByRole("button", { name: "Atualizar contexto" }));
  await waitFor(() => expect(api.folderAction).toHaveBeenCalledWith("f1", "context", undefined));
});

test("pedir um trabalho envia o texto", async () => {
  show(detail());
  fireEvent.change(await screen.findByLabelText("O que fazer nesta pasta?"), { target: { value: " contar faixas " } });
  fireEvent.click(screen.getByRole("button", { name: "Planejar" }));
  await waitFor(() => expect(api.folderAction).toHaveBeenCalledWith("f1", "work", { request: "contar faixas" }));
});

test("opções: permissão, comando de teste sugerido e desconectar com confirmação", async () => {
  show(detail());
  vi.mocked(api.updateFolder).mockResolvedValue(detail());
  vi.mocked(api.disconnectFolder).mockResolvedValue({ disconnected: true });
  fireEvent.click(await screen.findByRole("button", { name: "Opções" }));
  fireEvent.click(await screen.findByRole("switch"));
  await waitFor(() => expect(api.updateFolder).toHaveBeenCalledWith("f1", { mode: "read" }));
  fireEvent.click(screen.getByRole("button", { name: "Usar npm test" }));
  fireEvent.click(screen.getByRole("button", { name: "Guardar" }));
  await waitFor(() => expect(api.updateFolder).toHaveBeenCalledWith("f1", { test_command: "npm test" }));
  fireEvent.click(screen.getByRole("button", { name: "Desconectar pasta" }));
  expect(api.disconnectFolder).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "Desconectar" }));
  await waitFor(() => expect(api.disconnectFolder).toHaveBeenCalledWith("f1"));
});

test("pasta fora do ar avisa em vez de mostrar arquivos", async () => {
  show(detail({ reachable: false, groups: [] }));
  expect(await screen.findByText("Esta pasta não foi encontrada")).toBeInTheDocument();
});
