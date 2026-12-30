// Memória viva, sem DOM: posição de cada nota na esfera e o rastro de uma leitura, a partir dos eventos reais.
import type { NotesMap } from "./api";
import type { AuditEvent } from "./monitor-core";
import { seeded, type Point3 } from "./orb-shape";

// ------------------------------------------------------------------ desenho

export interface BrainNode extends Point3 {
  ref: string;
  title: string;
  region: number;
  size: number;
}

export interface BrainEdge {
  a: number;
  b: number;
  /** Ponto que curva a ligação para dentro da esfera. */
  mid: Point3;
  /** Desencontra os impulsos que correm pelas ligações. */
  phase: number;
}

export interface Region {
  label: string;
  center: Point3;
}

export interface Brain {
  nodes: BrainNode[];
  edges: BrainEdge[];
  regions: Region[];
  /** Os trechos do índice em volta das notas: a busca compara trechos, não notas inteiras. */
  dust: (Point3 & { node: number; size: number; light: number })[];
  /** Nota → posição em `nodes`. */
  index: Map<string, number>;
}

const MAX_REGIONS = 9;
const BIG_SHARE = 0.34; // uma pasta com mais que isto das notas se divide nas subpastas
const MAX_DUST = 2200;
const RELAX_STEPS = 36;

export const noteTitle = (ref: string) => ref.slice(ref.lastIndexOf("/") + 1).replace(/\.md$/i, "");
const depth = (key: string) => (key ? key.split("/").length : 0);
const folderAt = (ref: string, level: number) => ref.split("/").slice(0, -1).slice(0, level).join("/");

/** "03 Referências" → "Referências". */
const regionLabel = (key: string) => (key ? key.slice(key.lastIndexOf("/") + 1).replace(/^\d+[\s._-]+/, "") : "Raiz");

/** Pastas do vault como regiões; as grandes demais se dividem, para a campanha não ocupar a esfera inteira. */
export function regionsOf(refs: string[]): Map<string, string[]> {
  const groups = new Map<string, string[]>();
  const add = (key: string, ref: string) => groups.set(key, [...(groups.get(key) ?? []), ref]);
  for (const ref of refs) add(folderAt(ref, 1), ref);
  for (;;) {
    const big = [...groups].filter(([key, list]) => key && list.length > refs.length * BIG_SHARE).sort((a, b) => b[1].length - a[1].length)[0];
    if (!big || groups.size >= MAX_REGIONS) return groups;
    const [key, list] = big;
    const level = depth(key) + 1;
    const parts = new Set(list.map((ref) => folderAt(ref, level)));
    if (parts.size < 2) {
      // Uma subpasta só (ou nenhuma): desce um nível se houver para onde.
      const [only] = parts;
      if (only === key) return groups;
      groups.delete(key);
      groups.set(only, list);
      continue;
    }
    groups.delete(key);
    for (const ref of list) add(folderAt(ref, level), ref);
  }
}

function hash(text: string): number {
  let value = 2166136261;
  for (let i = 0; i < text.length; i++) value = Math.imul(value ^ text.charCodeAt(i), 16777619);
  return (value >>> 0) % 2147483646 || 1;
}

const length = (p: Point3) => Math.hypot(p.x, p.y, p.z) || 1;
const scaled = (p: Point3, k: number): Point3 => ({ x: p.x * k, y: p.y * k, z: p.z * k });
const unit = (p: Point3) => scaled(p, 1 / length(p));

/** Pontos bem distribuídos na esfera, um por região. */
function centers(count: number): Point3[] {
  return Array.from({ length: count }, (_, i) => {
    const y = 0.82 * (1 - (2 * (i + 0.5)) / count);
    const r = Math.sqrt(1 - y * y);
    return { x: Math.cos(i * 2.399963 + 1.2) * r, y, z: Math.sin(i * 2.399963 + 1.2) * r };
  });
}

/** Aproxima as notas ligadas e afasta as que se sobrepõem, sem sair da região. */
function relax(points: Point3[], links: [number, number][], home: Point3[]): void {
  const gap = Math.min(0.3, 2.8 / Math.sqrt(points.length || 1));
  for (let step = 0; step < RELAX_STEPS; step++) {
    const move = points.map(() => ({ x: 0, y: 0, z: 0 }));
    const push = (i: number, from: Point3, to: Point3, k: number) => {
      move[i].x += (to.x - from.x) * k;
      move[i].y += (to.y - from.y) * k;
      move[i].z += (to.z - from.z) * k;
    };
    for (const [a, b] of links) {
      push(a, points[a], points[b], 0.012);
      push(b, points[b], points[a], 0.012);
    }
    for (let a = 0; a < points.length; a++) {
      push(a, points[a], home[a], 0.05);
      for (let b = a + 1; b < points.length; b++) {
        const far = Math.hypot(points[a].x - points[b].x, points[a].y - points[b].y, points[a].z - points[b].z);
        if (far >= gap) continue;
        const k = -0.3 * (1 - far / gap);
        push(a, points[a], points[b], k);
        push(b, points[b], points[a], k);
      }
    }
    points.forEach((p, i) => Object.assign(p, unit({ x: p.x + move[i].x, y: p.y + move[i].y, z: p.z + move[i].z })));
  }
}

export function buildBrain(map: NotesMap): Brain {
  const refs = map.notes.map((note) => note.ref);
  const index = new Map(refs.map((ref, i) => [ref, i]));
  const degree = refs.map(() => 0);
  for (const [a, b] of map.links) {
    degree[a]++;
    degree[b]++;
  }
  const groups = [...regionsOf(refs)].sort((a, b) => a[0].localeCompare(b[0], "pt"));
  const spots = centers(groups.length);
  const points: Point3[] = refs.map(() => ({ x: 0, y: 0, z: 1 }));
  const home: Point3[] = refs.map(() => ({ x: 0, y: 0, z: 1 }));
  const region = refs.map(() => 0);
  groups.forEach(([, list], r) => {
    const spread = Math.min(1.3, Math.max(0.4, 2.4 * Math.sqrt(list.length / (refs.length || 1))));
    for (const ref of list) {
      const i = index.get(ref)!;
      const random = seeded(hash(ref)); // a posição depende só da nota: criar outra não embaralha o desenho
      const bell = () => (random() + random() + random() - 1.5) * spread;
      region[i] = r;
      home[i] = unit({ x: spots[r].x + bell(), y: spots[r].y + bell(), z: spots[r].z + bell() });
      points[i] = { ...home[i] };
    }
  });
  relax(points, map.links, home);
  const nodes = refs.map((ref, i): BrainNode => {
    const random = seeded(hash(`${ref}#`));
    return { ...scaled(points[i], 0.8 + 0.2 * Math.sqrt(random())), ref, title: noteTitle(ref), region: region[i], size: 1.4 + Math.min(2.4, Math.sqrt(degree[i]) * 0.5) };
  });
  const edges = map.links.map(([a, b]): BrainEdge => {
    const random = seeded(hash(`${refs[a]}>${refs[b]}`));
    const p = nodes[a];
    const q = nodes[b];
    const bend = Math.hypot(p.x - q.x, p.y - q.y, p.z - q.z) * 0.3;
    const off = () => (random() - 0.5) * bend;
    return { a, b, mid: { x: (p.x + q.x) * 0.47 + off(), y: (p.y + q.y) * 0.47 + off(), z: (p.z + q.z) * 0.47 + off() }, phase: random() };
  });
  const chunks = map.notes.reduce((sum, note) => sum + note.chunks, 0);
  const ratio = chunks > MAX_DUST ? MAX_DUST / chunks : 1;
  const dust = map.notes.flatMap((note, i) => {
    const random = seeded(hash(`${note.ref}*`));
    const bell = () => (random() + random() + random() - 1.5) * 0.2;
    return Array.from({ length: Math.max(1, Math.round(note.chunks * ratio)) }, () => {
      const at = unit({ x: nodes[i].x + bell(), y: nodes[i].y + bell(), z: nodes[i].z + bell() });
      return { ...scaled(at, 0.93 + 0.1 * random()), node: i, size: 0.7 + random() * 0.8, light: 0.4 + 0.6 * random() };
    });
  });
  return { nodes, edges, regions: groups.map(([key], r) => ({ label: regionLabel(key), center: spots[r] })), dust, index };
}

// ------------------------------------------------------------------ rastro

export type StepKind = "question" | "memories" | "compare" | "choose" | "links" | "read" | "answer";

export interface TrailStep {
  kind: StepKind;
  title: string;
  sub: string;
  /** ms desde o começo da pergunta. */
  at: number;
  /** compare: proximidade de cada nota, 0 a 1. */
  near?: Map<string, number>;
  /** choose, links, read: notas desta etapa, na ordem. */
  refs?: string[];
  /** choose: as que foram inteiras para o modelo. */
  whole?: string[];
  /** read: nota de onde se chegou a esta por um link. */
  via?: string;
}

const count = (n: number, one: string, many: string) => `${n.toLocaleString("pt-BR")} ${n === 1 ? one : many}`;

export const readsNotes = (events: AuditEvent[]) => events.some((event) => event.kind === "notes");

/** Etapas da leitura de uma execução. Nada é inventado: cada linha vem de um evento gravado. */
export function readingTrail(events: AuditEvent[], linked: (a: string, b: string) => boolean): TrailStep[] {
  const list = [...events].sort((a, b) => a.id - b.id);
  if (!list.length) return [];
  const start = Date.parse((list.find((e) => e.kind === "turn" && e.status === "start") ?? list[0]).at);
  const steps: TrailStep[] = [];
  const seen: string[] = []; // notas que o modelo já recebeu, da mais antiga para a mais recente
  const note = (ref: string) => {
    if (!seen.includes(ref)) seen.push(ref);
  };
  for (const event of list) {
    const d = event.detail ?? {};
    const at = Math.max(0, Date.parse(event.at) - start);
    switch (`${event.kind}/${event.status}`) {
      case "prompt/built": {
        const memories: string[] = d.memories ?? [];
        if (memories.length) steps.push({ kind: "memories", title: count(memories.length, "memória pessoal", "memórias pessoais"), sub: "entram junto com a pergunta", at });
        break;
      }
      case "notes/compared": {
        const near = new Map((d.near ?? []).map(([ref, score]: [string, number]) => [ref, score / 100]));
        const again = steps.some((step) => step.kind === "compare");
        steps.push({
          kind: "compare",
          title: `${count(d.notes ?? 0, "nota comparada", "notas comparadas")}${again ? " de novo" : ""}`,
          sub: `${count(d.chunks ?? 0, "trecho", "trechos")} · “${d.query ?? ""}”`,
          at,
          near: near as Map<string, number>,
        });
        break;
      }
      case "notes/found": {
        const hits: { ref: string; whole: boolean }[] = d.hits ?? [];
        const whole = hits.filter((hit) => hit.whole).map((hit) => hit.ref);
        const partial = hits.length - whole.length;
        const parts = [whole.length && count(whole.length, "inteira", "inteiras"), partial && `${partial} em trecho`].filter(Boolean);
        steps.push({ kind: "choose", title: count(hits.length, "nota escolhida", "notas escolhidas"), sub: parts.join(", "), at, refs: hits.map((hit) => hit.ref), whole });
        hits.forEach((hit) => note(hit.ref));
        break;
      }
      case "notes/linked": {
        const refs: string[] = d.refs ?? [];
        steps.push({ kind: "links", title: `Ligações de ${noteTitle(d.ref ?? "")}`, sub: count(refs.length, "nota ligada", "notas ligadas"), at, refs: [d.ref, ...refs.filter((ref) => ref !== d.ref)] });
        break;
      }
      case "notes/read": {
        const ref: string = d.ref ?? "";
        const via = [...seen].reverse().find((other) => other !== ref && linked(other, ref));
        const known = seen.includes(ref);
        const part = d.parts > 1 ? `parte ${d.part} de ${d.parts}` : "aberta inteira";
        const how = known ? "já escolhida pela busca" : via ? `pelo link de ${noteTitle(via)}` : "sem link com as anteriores";
        steps.push({ kind: "read", title: noteTitle(ref), sub: `${part} · ${how}`, at, refs: [ref], via: known ? undefined : via });
        note(ref);
        break;
      }
      case "turn/done":
        steps.push({ kind: "answer", title: "Resposta", sub: seen.length ? `apoiada em ${count(seen.length, "nota", "notas")}` : "sem notas", at });
        break;
      case "turn/error":
        steps.push({ kind: "answer", title: "Interrompida", sub: String(d.detail ?? "a resposta falhou"), at });
        break;
    }
  }
  return steps;
}

/** O que está aceso até a etapa `step`: brilho de cada nota, as já entregues inteiras e o caminho entre leituras. */
export interface Lit {
  glow: Map<string, number>;
  whole: Set<string>;
  named: string[];
  /** Saltos entre notas abertas: `linked` diz se existe um link entre elas. */
  hops: { from: string | null; to: string; linked: boolean; step: number }[];
  focus: string | null;
}

const FAINT = 0.16; // depois de escolher, as outras comparadas ficam só como rastro

export function litAt(steps: TrailStep[], step: number): Lit {
  const lit: Lit = { glow: new Map(), whole: new Set(), named: [], hops: [], focus: null };
  let last: string | null = null;
  steps.slice(0, step + 1).forEach((item, i) => {
    if (item.kind === "compare") {
      const fade = i === step ? 1 : FAINT;
      for (const ref of lit.glow.keys()) if (!lit.named.includes(ref)) lit.glow.delete(ref);
      for (const [ref, value] of item.near ?? []) if (!lit.named.includes(ref)) lit.glow.set(ref, fade * (0.08 + 0.92 * value ** 1.5));
    } else if (item.kind === "choose" || item.kind === "links" || item.kind === "read") {
      for (const ref of item.refs ?? []) {
        lit.glow.set(ref, 1);
        if (!lit.named.includes(ref)) lit.named.push(ref);
      }
      for (const ref of item.kind === "read" ? (item.refs ?? []) : (item.whole ?? [])) lit.whole.add(ref);
      lit.focus = item.refs?.[0] ?? lit.focus;
      if (item.kind === "read" && item.refs?.[0]) {
        const from = item.via ?? last;
        lit.hops.push({ from, to: item.refs[0], linked: Boolean(item.via), step: i });
        last = item.refs[0];
      }
    }
  });
  return lit;
}
