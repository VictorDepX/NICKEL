import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { ChatSearch } from "@/components/chat-search";
import { ConversationList } from "@/components/conversation-list";
import { renderWithProviders } from "@/test-utils";

vi.mock("@/lib/api", () => ({
  getWorkspaces: vi.fn(),
  getConversations: vi.fn(),
  renameConversation: vi.fn(),
  deleteConversation: vi.fn(),
  searchConversations: vi.fn(),
  activateWorkspace: vi.fn(),
  conversationExportUrl: (id: string) => `/api/conversations/${id}/export.md`,
}));
import * as api from "@/lib/api";

const row = (n: number): api.ConversationRow => ({ id: `c-${n}`, workspace: "geral", title: `Conversa ${n}`, created_at: "", updated_at: "" });
const openMenu = (title: string) =>
  fireEvent.pointerDown(screen.getByRole("button", { name: `Opções de ${title}` }), { button: 0, ctrlKey: false });

beforeEach(() => {
  vi.mocked(api.getWorkspaces).mockResolvedValue({ active: "geral", items: [] });
  vi.mocked(api.getConversations).mockResolvedValue([1, 2].map(row));
  vi.mocked(api.renameConversation).mockResolvedValue(row(1));
  vi.mocked(api.deleteConversation).mockResolvedValue({ deleted: true });
});

test("lista, renomeia e apaga com confirmação", async () => {
  renderWithProviders(<ConversationList workspace="geral" />, "/conversa/c-1");
  expect(await screen.findByRole("link", { name: "Conversa 1" })).toHaveAttribute("aria-current", "page");
  openMenu("Conversa 1");
  expect(await screen.findByRole("menuitem", { name: /Baixar/ })).toHaveAttribute("href", "/api/conversations/c-1/export.md");
  fireEvent.click(screen.getByRole("menuitem", { name: /Renomear/ }));
  fireEvent.change(await screen.findByLabelText("Título"), { target: { value: " Moto " } });
  fireEvent.click(screen.getByRole("button", { name: "Salvar" }));
  await waitFor(() => expect(api.renameConversation).toHaveBeenCalledWith("c-1", "Moto"));

  await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  openMenu("Conversa 2");
  fireEvent.click(await screen.findByRole("menuitem", { name: /Apagar/ }));
  expect(api.deleteConversation).not.toHaveBeenCalled();
  fireEvent.click(await screen.findByRole("button", { name: "Apagar" }));
  await waitFor(() => expect(api.deleteConversation).toHaveBeenCalledWith("c-2"));
});

test("mostra as 8 mais recentes e o resto sob demanda", async () => {
  vi.mocked(api.getConversations).mockResolvedValue(Array.from({ length: 10 }, (_, i) => row(i)));
  renderWithProviders(<ConversationList workspace="geral" />, "/");
  await screen.findByRole("link", { name: "Conversa 7" });
  expect(screen.queryByRole("link", { name: "Conversa 8" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Ver todas (10)" }));
  expect(screen.getByRole("link", { name: "Conversa 9" })).toBeInTheDocument();
});

test("Ctrl+K busca e abre o resultado na área certa", async () => {
  vi.mocked(api.searchConversations).mockResolvedValue([
    { id: 5, conversation: "c-9", workspace: "codigo", title: "Moto", role: "user", content: "…consórcio da moto…", created_at: "" },
  ]);
  vi.mocked(api.activateWorkspace).mockResolvedValue({ active: "codigo", name: "Código" });
  renderWithProviders(<ChatSearch />, "/");
  await waitFor(() => expect(api.getWorkspaces).toHaveBeenCalled());
  fireEvent.keyDown(window, { key: "k", ctrlKey: true });
  fireEvent.change(await screen.findByPlaceholderText("Buscar nas conversas"), { target: { value: "consorcio" } });
  fireEvent.click(await screen.findByText("…consórcio da moto…"));
  expect(api.searchConversations).toHaveBeenCalledWith("consorcio");
  await waitFor(() => expect(api.activateWorkspace).toHaveBeenCalledWith("codigo"));
});
