import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { renderWithProviders } from "@/test-utils";
import Rotinas, { daysLabel } from "./rotinas";

vi.mock("@/hooks/use-events", () => ({ useEvents: () => ({ state: { lastId: 0, timeline: [] }, catalog: {}, connected: true }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/api", async () => {
  const actual = await vi.importActual<typeof import("@/lib/api")>("@/lib/api");
  return {
    ApiError: actual.ApiError,
    getRoutines: vi.fn(),
    createRoutine: vi.fn(),
    updateRoutine: vi.fn(),
    deleteRoutine: vi.fn(),
    runRoutine: vi.fn(),
  };
});
import * as api from "@/lib/api";

const routine: api.Routine = {
  id: 3, title: "Notícias", prompt: "Pesquise notícias", time: "18:30", days: "01234", speak: false, enabled: true,
  workspace: "geral", chat: "c-1", next_run: new Date(Date.now() + 3_600_000).toISOString(), last_run: new Date().toISOString(),
  last_status: "error", last_detail: "faltou RAM",
};

beforeEach(() => {
  vi.mocked(api.getRoutines).mockResolvedValue([routine]);
  vi.mocked(api.createRoutine).mockReset().mockResolvedValue(routine);
  vi.mocked(api.updateRoutine).mockReset().mockResolvedValue(routine);
  vi.mocked(api.runRoutine).mockResolvedValue({ accepted: true });
});

test("um modelo preenche o formulário e cria a rotina", async () => {
  vi.mocked(api.getRoutines).mockResolvedValue([]);
  renderWithProviders(<Rotinas />);
  fireEvent.click(await screen.findByRole("button", { name: /Briefing diário/ }));
  const form = screen.getByRole("form", { name: "Nova rotina" });
  expect(within(form).getByLabelText("Nome")).toHaveValue("Briefing diário");
  fireEvent.click(within(form).getByRole("button", { name: "Dom" }));
  fireEvent.change(within(form).getByLabelText("Hora"), { target: { value: "07:15" } });
  fireEvent.click(within(form).getByRole("button", { name: "Criar rotina" }));
  await waitFor(() =>
    expect(api.createRoutine).toHaveBeenCalledWith(expect.objectContaining({ time: "07:15", days: "012345", speak: true })),
  );
  await waitFor(() => expect(screen.queryByRole("form")).toBeNull());
});

test("erro de validação do servidor aparece no formulário", async () => {
  vi.mocked(api.createRoutine).mockRejectedValue(new api.ApiError(422, "Escreva um nome."));
  renderWithProviders(<Rotinas />);
  fireEvent.click(screen.getByRole("button", { name: "Nova rotina" }));
  fireEvent.click(screen.getByRole("button", { name: "Criar rotina" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Escreva um nome.");
});

test("a lista mostra o motivo da falha, pausa e roda agora", async () => {
  renderWithProviders(<Rotinas />);
  expect(await screen.findByText("faltou RAM")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "ver resultados" })).toHaveAttribute("href", "/conversa/c-1");
  fireEvent.click(screen.getByRole("button", { name: "Pausar" }));
  await waitFor(() => expect(api.updateRoutine).toHaveBeenCalledWith(3, { enabled: false }));
  fireEvent.click(screen.getByRole("button", { name: "Rodar agora Notícias" }));
  await waitFor(() => expect(api.runRoutine).toHaveBeenCalledWith(3));
});

test("rótulo dos dias", () => {
  expect([daysLabel("0123456"), daysLabel("01234"), daysLabel("56"), daysLabel("02")]).toEqual(["todo dia", "dias úteis", "fim de semana", "seg, qua"]);
});
