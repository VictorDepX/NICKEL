import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "@/test-utils";
import Configuracoes from "./configuracoes";

vi.mock("@/lib/api", async () => ({
  ...(await vi.importActual<typeof import("@/lib/api")>("@/lib/api")),
  getSettings: vi.fn(),
  changeSettings: vi.fn(),
  getPrompts: vi.fn(),
  createPrompt: vi.fn(),
  updatePrompt: vi.fn(),
  deletePrompt: vi.fn(),
}));

import * as api from "@/lib/api";

const item = (over: Partial<api.SettingItem>): api.SettingItem => ({
  name: "x", group: "Respostas", label: "X", help: "", kind: "bool", low: 0, high: 0, step: 1, unit: "", options: [], when: "now", value: false, default: false, changed: false, ...over,
});
const items = [
  item({ name: "llm_think", label: "Pensar por padrão" }),
  item({ name: "llama_idle_minutes", group: "Modelo", label: "Desligar depois de parado", kind: "int", high: 240, unit: "min", value: 15, default: 30, changed: true, when: "model" }),
];

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.getSettings).mockResolvedValue({ items });
  vi.mocked(api.changeSettings).mockResolvedValue({ items });
  vi.mocked(api.getPrompts).mockResolvedValue([{ id: 7, title: "Resumo", text: "Resuma" }]);
});

test("a chave salva na hora e o número só com valor aceito", async () => {
  renderWithProviders(<Configuracoes />);
  fireEvent.click(await screen.findByRole("switch", { name: "Pensar por padrão" }));
  await waitFor(() => expect(api.changeSettings).toHaveBeenCalledWith({ llm_think: true }));

  const field = screen.getByLabelText("Desligar depois de parado");
  fireEvent.change(field, { target: { value: "999" } });
  fireEvent.blur(field);
  expect(screen.getByRole("alert")).toHaveTextContent("Use um número inteiro de 0 a 240.");
  expect(api.changeSettings).toHaveBeenCalledTimes(1);
  fireEvent.change(field, { target: { value: "20" } });
  fireEvent.keyDown(field, { key: "Enter" });
  await waitFor(() => expect(api.changeSettings).toHaveBeenLastCalledWith({ llama_idle_minutes: 20 }));
});

test("voltar devolve o valor do .env", async () => {
  renderWithProviders(<Configuracoes />);
  expect(await screen.findByText(/próxima vez que o modelo ligar/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Voltar Desligar depois de parado para 30 min" }));
  await waitFor(() => expect(api.changeSettings).toHaveBeenCalledWith({ llama_idle_minutes: null }));
});

test("prompts: cria, mostra a recusa do servidor e apaga", async () => {
  vi.mocked(api.createPrompt).mockRejectedValueOnce(new api.ApiError(422, "Já existe um prompt chamado “Resumo”."));
  vi.mocked(api.deletePrompt).mockResolvedValue({ deleted: true });
  renderWithProviders(<Configuracoes />);
  fireEvent.click(await screen.findByRole("button", { name: "Novo prompt" }));
  const form = screen.getByRole("form", { name: "Novo prompt" });
  fireEvent.change(within(form).getByLabelText("Nome"), { target: { value: "Resumo" } });
  fireEvent.change(within(form).getByLabelText("Texto"), { target: { value: "abc" } });
  fireEvent.click(within(form).getByRole("button", { name: "Criar prompt" }));
  expect(await within(form).findByRole("alert")).toHaveTextContent("Já existe");
  fireEvent.click(screen.getByRole("button", { name: "Apagar Resumo" }));
  await waitFor(() => expect(api.deletePrompt).toHaveBeenCalledWith(7));
});
