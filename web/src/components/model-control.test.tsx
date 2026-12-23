import { fireEvent, screen, waitFor } from "@testing-library/react";
import { beforeEach, expect, test, vi } from "vitest";
import { ModelControl } from "@/components/model-control";
import { appState, renderWithProviders } from "@/test-utils";
import type { ModelRuntime } from "@/lib/api";

vi.mock("@/hooks/use-events", () => ({ useEvents: () => ({ state: { lastId: 0, timeline: [] }, catalog: {}, connected: true }) }));
vi.mock("sonner", () => ({ toast: { success: vi.fn(), error: vi.fn() } }));
vi.mock("@/lib/api", () => ({ getState: vi.fn(), startModel: vi.fn(), stopModel: vi.fn() }));
import * as api from "@/lib/api";
import { toast } from "sonner";

const withModel = (state: ModelRuntime["state"]) =>
  vi.mocked(api.getState).mockResolvedValue(appState([], { llm: { ok: state === "ready", runtime: { state, vision: true, idle_minutes: 20 } } }));

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.startModel).mockResolvedValue({ accepted: true });
  vi.mocked(api.stopModel).mockResolvedValue({ stopped: true });
});

test("liga quando está desligado ou em repouso; desliga quando está carregado", async () => {
  withModel("sleeping");
  const { unmount } = renderWithProviders(<ModelControl />);
  expect(await screen.findByText("em repouso")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Ligar modelo" }));
  await waitFor(() => expect(api.startModel).toHaveBeenCalledTimes(1));
  unmount();

  withModel("ready");
  renderWithProviders(<ModelControl />);
  fireEvent.click(await screen.findByRole("button", { name: "Desligar modelo" }));
  await waitFor(() => expect(api.stopModel).toHaveBeenCalledTimes(1));
});

test("recusa do servidor (modelo respondendo) aparece no aviso", async () => {
  withModel("ready");
  vi.mocked(api.stopModel).mockRejectedValue(new Error("O modelo está respondendo."));
  renderWithProviders(<ModelControl />);
  fireEvent.click(await screen.findByRole("button", { name: "Desligar modelo" }));
  await waitFor(() => expect(toast.error).toHaveBeenCalledWith("O modelo está respondendo."));
});

test("carregando: sem clique duplo; sem gerenciador: não aparece", async () => {
  withModel("starting");
  const { unmount } = renderWithProviders(<ModelControl />);
  expect(await screen.findByRole("button", { name: "Ligar modelo" })).toBeDisabled();
  unmount();
  vi.mocked(api.getState).mockResolvedValue(appState([]));
  renderWithProviders(<ModelControl />);
  await waitFor(() => expect(api.getState).toHaveBeenCalled());
  expect(screen.queryByRole("button")).toBeNull();
});
