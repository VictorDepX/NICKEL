import { render } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { beforeEach, expect, test, vi } from "vitest";
import { applyEvent, initialState, type AuditEvent, type MonitorState } from "@/lib/monitor-core";
import { useEventToasts } from "./use-event-toasts";

const mocks = vi.hoisted(() => ({ state: null as unknown as MonitorState, toast: Object.assign(vi.fn(), { warning: vi.fn(), error: vi.fn() }) }));
vi.mock("./use-events", () => ({ useEvents: () => ({ state: mocks.state, catalog: {}, connected: true }) }));
vi.mock("sonner", () => ({ toast: mocks.toast }));

const event = (id: number, kind: string, status: string, ageMs: number, detail = {}): AuditEvent => ({
  id, kind, status, name: "x", at: new Date(Date.now() - ageMs).toISOString(), detail, run_id: null, duration_ms: null,
});

function Probe() {
  useEventToasts();
  return null;
}
const client = new QueryClient();
const tree = () => (
  <QueryClientProvider client={client}>
    <Probe />
  </QueryClientProvider>
);

beforeEach(() => {
  mocks.state = initialState();
  vi.clearAllMocks();
});

test("avisa o que acabou de acontecer, uma vez só", () => {
  const view = render(tree());
  mocks.state = applyEvent(mocks.state, event(1, "reminder", "delivered", 1000, { text: "beber água" }));
  view.rerender(tree());
  view.rerender(tree());
  expect(mocks.toast).toHaveBeenCalledTimes(1);
  expect(mocks.toast.mock.calls[0][0]).toBe("beber água");
  mocks.state = applyEvent(mocks.state, event(2, "reminder", "missed", 1000, { text: "pagar a luz" }));
  mocks.state = applyEvent(mocks.state, event(3, "model", "error", 1000, { detail: "sem memória" }));
  view.rerender(tree());
  expect(mocks.toast.warning).toHaveBeenCalledTimes(1);
  expect(mocks.toast.error).toHaveBeenCalledWith("O modelo não ligou: sem memória");
});

test("histórico reenviado ao abrir a página não vira aviso", () => {
  const view = render(tree());
  mocks.state = applyEvent(mocks.state, event(1, "reminder", "delivered", 3 * 60 * 60_000, { text: "antigo" }));
  view.rerender(tree());
  mocks.state = applyEvent(mocks.state, event(2, "reminder", "delivered", 2 * 60 * 60_000, { text: "antigo 2" }));
  view.rerender(tree());
  expect(mocks.toast).not.toHaveBeenCalled();
});

test("o trabalho numa pasta avisa quando precisa do usuário, menos com a tela de Pastas aberta", () => {
  const view = render(tree());
  mocks.state = applyEvent(mocks.state, event(1, "folder", "started", 1000, { title: "Contagem" }));
  mocks.state = applyEvent(mocks.state, event(2, "folder", "proposed", 1000, { title: "Contagem" }));
  view.rerender(tree());
  expect(mocks.toast.mock.calls.map((c) => c[0])).toEqual(["Contagem"]);
  window.location.hash = "#/pastas";
  mocks.state = applyEvent(mocks.state, event(3, "folder", "done", 1000, { title: "Contagem" }));
  view.rerender(tree());
  window.location.hash = "";
  expect(mocks.toast).toHaveBeenCalledTimes(1);
});
