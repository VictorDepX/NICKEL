import { expect, test } from "vitest";
import type { AuditEvent } from "@/lib/monitor-core";
import { buildBrain, litAt, readingTrail, regionsOf } from "@/lib/brain";

const START = Date.parse("2026-12-29T20:00:00Z");
let id = 0;
const event = (kind: string, status: string, detail: Record<string, unknown>, seconds: number): AuditEvent => ({
  id: ++id, at: new Date(START + seconds * 1000).toISOString(), kind, name: "x", status, detail, run_id: "r", duration_ms: null,
});

const links = new Set(["RPG/Teja.md|RPG/Salga.md"]);
const linked = (a: string, b: string) => links.has(`${a}|${b}`) || links.has(`${b}|${a}`);

const RUN = () => [
  event("turn", "start", { text: "Onde a Teja trabalha?" }, 0),
  event("prompt", "built", { memories: ["cidade", "curso"] }, 0.1),
  event("notes", "compared", { query: "Teja", notes: 294, chunks: 1790, near: [["RPG/Teja.md", 100], ["Estudos/SQL.md", 0]] }, 5),
  event("notes", "found", { hits: [{ ref: "RPG/Teja.md", whole: true }, { ref: "RPG/Remanso.md", whole: false }], linked: [] }, 5.1),
  event("notes", "read", { ref: "RPG/Salga.md", part: 1, parts: 1 }, 9),
  event("notes", "read", { ref: "Estudos/SQL.md", part: 2, parts: 3 }, 12),
  event("turn", "done", {}, 20),
];

test("o rastro conta só o que os eventos dizem", () => {
  const steps = readingTrail(RUN(), linked);
  expect(steps.map((s) => [s.kind, s.title, s.sub, s.at])).toEqual([
    ["memories", "2 memórias pessoais", "entram junto com a pergunta", 100],
    ["compare", "294 notas comparadas", "1.790 trechos · “Teja”", 5000],
    ["choose", "2 notas escolhidas", "1 inteira, 1 em trecho", 5100],
    ["read", "Salga", "aberta inteira · pelo link de Teja", 9000],
    ["read", "SQL", "parte 2 de 3 · sem link com as anteriores", 12000],
    ["answer", "Resposta", "apoiada em 4 notas", 20000],
  ]);
  expect(readingTrail([], linked)).toEqual([]);
});

test("a ordem dos eventos recebidos não importa, e erro fecha o rastro com o motivo", () => {
  const events = [event("turn", "start", {}, 0), event("turn", "error", { detail: "cancelado" }, 3)];
  expect(readingTrail([...events].reverse(), linked).map((s) => [s.title, s.sub])).toEqual([["Interrompida", "cancelado"]]);
});

test("cada etapa acende o que já foi lido até ali", () => {
  const steps = readingTrail(RUN(), linked);
  const compared = litAt(steps, 1);
  expect(compared.glow.get("RPG/Teja.md")).toBeCloseTo(1);
  expect(compared.glow.get("Estudos/SQL.md")).toBeCloseTo(0.08);
  expect(compared.named).toEqual([]);

  const chosen = litAt(steps, 2);
  expect(chosen.named).toEqual(["RPG/Teja.md", "RPG/Remanso.md"]);
  expect([...chosen.whole]).toEqual(["RPG/Teja.md"]);
  expect(chosen.focus).toBe("RPG/Teja.md");

  const end = litAt(steps, 5);
  expect(end.hops).toEqual([
    { from: "RPG/Teja.md", to: "RPG/Salga.md", linked: true, step: 3 },
    { from: "RPG/Salga.md", to: "Estudos/SQL.md", linked: false, step: 4 },
  ]);
});

test("pastas grandes se dividem e as pequenas ficam inteiras", () => {
  const refs = [
    ...Array.from({ length: 20 }, (_, i) => `RPG/Mundo/n${i}.md`),
    ...Array.from({ length: 15 }, (_, i) => `RPG/CoC/n${i}.md`),
    ...Array.from({ length: 12 }, (_, i) => `Estudos/n${i}.md`),
    "Home.md",
  ];
  const regions = regionsOf(refs);
  expect([...regions.keys()].sort()).toEqual(["", "Estudos", "RPG/CoC", "RPG/Mundo"]);
  expect([...regions.values()].flat().sort()).toEqual([...refs].sort());
});

test("uma pasta só, sem subpastas, não trava a divisão", () => {
  expect([...regionsOf(["Notas/a.md", "Notas/b.md"]).keys()]).toEqual(["Notas"]);
  expect([...regionsOf(["Notas/Sub/a.md", "Notas/Sub/b.md"]).keys()]).toEqual(["Notas/Sub"]);
  expect(buildBrain({ notes: [], links: [] }).nodes).toEqual([]);
});

test("as notas ficam dentro da esfera e o desenho se repete", () => {
  const notes = Array.from({ length: 80 }, (_, i) => ({ ref: `${"ABCD"[i % 4]}/n${i}.md`, chunks: 3 }));
  const map = { notes, links: [[0, 4], [1, 2]] as [number, number][] };
  const brain = buildBrain(map);
  expect(brain.nodes.every((n) => Math.hypot(n.x, n.y, n.z) <= 1.001)).toBe(true);
  expect(brain.nodes.some((n) => Number.isNaN(n.x))).toBe(false);
  expect(brain.dust).toHaveLength(240);
  expect(brain.index.get("A/n0.md")).toBe(0);
  expect(buildBrain(map).nodes).toEqual(brain.nodes);
});
