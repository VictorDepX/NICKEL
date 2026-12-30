import { fireEvent, screen, waitFor } from "@testing-library/react";
import { Route, Routes } from "react-router";
import { beforeEach, expect, test, vi } from "vitest";
import { renderWithProviders, workspaceInfo } from "@/test-utils";
import Workspace from "./workspace";

vi.mock("@/lib/api", () => ({
  getWorkspaces: vi.fn(),
  getConversations: vi.fn(),
  activateWorkspace: vi.fn(),
  renameConversation: vi.fn(),
  deleteConversation: vi.fn(),
  moveConversation: vi.fn(),
  conversationExportUrl: (id: string) => id,
}));
import * as api from "@/lib/api";

const show = (path: string) =>
  renderWithProviders(
    <Routes>
      <Route path="/workspaces/:id" element={<Workspace />} />
      <Route path="/conversa" element={<p>contínua</p>} />
    </Routes>,
    path,
  );

beforeEach(() => {
  vi.mocked(api.getWorkspaces).mockResolvedValue({
    active: "geral",
    auto: true,
    items: [workspaceInfo("geral", "Geral"), workspaceInfo("codigo", "Código", { tools: ["notes_*", "web_*"], notes_dir: "Notas/Código", instructions: "Seja direto." })],
  });
  vi.mocked(api.getConversations).mockResolvedValue([
    { id: "c-1", workspace: "codigo", fixed: 0, title: "Bug do deploy", created_at: "", updated_at: "" },
  ]);
  vi.mocked(api.activateWorkspace).mockResolvedValue({ active: "codigo", name: "Código" });
});

test("mostra o que o workspace é e só as conversas dele", async () => {
  show("/workspaces/codigo");
  expect(await screen.findByRole("heading", { name: "Código" })).toBeInTheDocument();
  expect(screen.getByText(/notas, internet/)).toBeInTheDocument();
  expect(screen.getByText(/Notas\/Código/)).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: /Bug do deploy/ })).toHaveAttribute("href", "/conversa/c-1");
  expect(api.getConversations).toHaveBeenCalledWith("codigo");
  expect(screen.getByRole("link", { name: /Nova conversa aqui/ })).toHaveAttribute("href", "/conversa/nova?ws=codigo");
  fireEvent.click(screen.getByRole("button", { name: "Instruções" }));
  expect(await screen.findByText("Seja direto.")).toBeInTheDocument();
});

test("abre a conversa contínua dele", async () => {
  show("/workspaces/codigo");
  fireEvent.click(await screen.findByRole("button", { name: /Conversa contínua/ }));
  expect(await screen.findByText("contínua")).toBeInTheDocument();
  await waitFor(() => expect(vi.mocked(api.activateWorkspace).mock.calls[0][0]).toBe("codigo"));
});

test("workspace apagado avisa", async () => {
  show("/workspaces/nada");
  expect(await screen.findByText("Este workspace não existe mais.")).toBeInTheDocument();
});
