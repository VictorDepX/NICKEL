import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { MemoryMap } from "@/components/memory-map/memory-map";
import type { AuditEvent, Catalog, MonitorState } from "@/lib/monitor-core";
import { applyEvent, initialState } from "@/lib/monitor-core";
import { renderWithProviders } from "@/test-utils";

const mocks = vi.hoisted(() => ({ events: { state: null as unknown as MonitorState, catalog: {} as Catalog, connected: true } }));
vi.mock("@/hooks/use-events", () => ({ useEvents: () => mocks.events }));
vi.mock("@/lib/api", async () => ({
  ...(await vi.importActual<typeof import("@/lib/api")>("@/lib/api")),
  getNotesMap: vi.fn(),
  getReadings: vi.fn(),
  getRun: vi.fn(),
}));

import * as api from "@/lib/api";

const CATALOG: Catalog = { phases: { "turn/start": "routing", "turn/done": "idle" } };
let id = 0;
const ev = (run: string, kind: string, status: string, detail: Record<string, unknown> = {}): AuditEvent => {
  id++;
  return { id, at: new Date(Date.UTC(2026, 11, 29, 20, 0, id)).toISOString(), kind, name: "x", status, detail, run_id: run, duration_ms: null };
};
const reading = (run: string, question: string, title: string) => [
  ev(run, "turn", "start", { text: question }),
  ev(run, "notes", "compared", { query: "q", notes: 2, chunks: 4, near: [] }),
  ev(run, "notes", "found", { hits: [{ ref: `RPG/${title}.md`, whole: true }], linked: [] }),
  ev(run, "turn", "done"),
];
const stateWith = (events: AuditEvent[]) => events.reduce((s, e) => applyEvent(s, e, CATALOG), initialState());

beforeEach(() => {
  id = 0;
  mocks.events.state = initialState();
  vi.mocked(api.getNotesMap).mockResolvedValue({ notes: [{ ref: "RPG/Salga.md", chunks: 1 }, { ref: "RPG/Teja.md", chunks: 1 }], links: [[0, 1]] });
  vi.mocked(api.getReadings).mockResolvedValue([]);
  vi.mocked(api.getRun).mockResolvedValue([]);
});
afterEach(() => vi.useRealTimers());

test("mostra a última leitura gravada, com a pergunta e o caminho", async () => {
  vi.mocked(api.getReadings).mockResolvedValue([{ run_id: "velho", at: "2026-12-29T20:00:00Z", text: "Onde a Teja trabalha?" }]);
  vi.mocked(api.getRun).mockResolvedValue(reading("velho", "Onde a Teja trabalha?", "Teja"));
  renderWithProviders(<MemoryMap />);
  expect(await screen.findByText("Onde a Teja trabalha?")).toBeInTheDocument();
  const trail = await screen.findAllByRole("button", { name: /nota|Resposta/ });
  expect(trail.map((b) => b.textContent)).toEqual([
    expect.stringContaining("2 notas comparadas"),
    expect.stringContaining("1 nota escolhida"),
    expect.stringContaining("apoiada em 1 nota"),
  ]);
  expect(trail[2]).toHaveAttribute("aria-current", "step");
  expect(screen.getByRole("img", { name: /2 notas e 1 ligações/ })).toBeInTheDocument();
});

test("durante um turno acompanha ao vivo, sem buscar no servidor", async () => {
  mocks.events.state = stateWith(reading("agora", "Pergunta de agora", "Salga").slice(0, 2));
  renderWithProviders(<MemoryMap />);
  expect(await screen.findByText("Pergunta de agora")).toBeInTheDocument();
  expect(screen.getByRole("button", { name: /2 notas comparadas/ })).toHaveAttribute("aria-current", "step");
  expect(screen.queryByRole("button", { name: "Rever" })).toBeNull();
  expect(api.getRun).not.toHaveBeenCalled();
});

test("um turno que não leu notas devolve o mapa à leitura anterior", async () => {
  mocks.events.state = stateWith([ev("oi", "turn", "start", { text: "oi" }), ev("oi", "turn", "done")]);
  vi.mocked(api.getReadings).mockResolvedValue([{ run_id: "velho", at: "2026-12-29T20:00:00Z", text: "Antes" }]);
  vi.mocked(api.getRun).mockResolvedValue(reading("velho", "Antes", "Teja"));
  renderWithProviders(<MemoryMap />);
  expect(await screen.findByText("Antes")).toBeInTheDocument();
  expect(api.getRun).toHaveBeenCalledWith("velho");
});

test("Rever percorre as etapas desde o começo e para no fim", async () => {
  mocks.events.state = stateWith(reading("agora", "P", "Teja"));
  renderWithProviders(<MemoryMap />);
  const again = await screen.findByRole("button", { name: "Rever" });
  vi.useFakeTimers();
  fireEvent.click(again);
  const current = () => within(screen.getByRole("list", { name: "" })).getAllByRole("button").findIndex((b) => b.getAttribute("aria-current") === "step");
  expect(current()).toBe(0);
  act(() => vi.advanceTimersByTime(2000));
  expect(current()).toBe(1);
  act(() => vi.advanceTimersByTime(2000));
  act(() => vi.advanceTimersByTime(2000));
  expect(screen.getByRole("button", { name: "Rever" })).toBeInTheDocument();
});

test("clicar numa etapa volta a ela", async () => {
  mocks.events.state = stateWith(reading("agora", "P", "Teja"));
  renderWithProviders(<MemoryMap />);
  const first = await screen.findByRole("button", { name: /comparadas/ });
  fireEvent.click(first);
  expect(first).toHaveAttribute("aria-current", "step");
});

test("sem vault, explica e leva aos conectores", async () => {
  vi.mocked(api.getNotesMap).mockResolvedValue({ notes: [], links: [] });
  renderWithProviders(<MemoryMap />);
  await waitFor(() => expect(screen.getByText("Nenhuma nota para mostrar.")).toBeInTheDocument());
  expect(screen.getByRole("link", { name: "Ver conectores" })).toHaveAttribute("href", "/conectores");
});
