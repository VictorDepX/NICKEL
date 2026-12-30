// Desenho da memória viva num <canvas>. O estado da animação mora aqui; os dados vêm de lib/brain.
import type { Brain, Lit, TrailStep } from "@/lib/brain";
import type { Point3 } from "@/lib/orb-shape";

const ICE = "156,214,255";
const AMBER = "255,196,107";
const VIOLET = "185,167,245";
const TILT = 0.16;
const HOP_MS = 950;
const WAVE_MS = 1300; // a comparação acende as notas em onda, da mais próxima para a mais distante
const LABELS = 9;

type Spot = [x: number, y: number, depth: number];

export interface Scene {
  brain: Brain;
  steps: TrailStep[];
  step: number;
  lit: Lit;
  /** Memórias pessoais que foram com a pergunta: pontos no centro. */
  memories: number;
  picked: number | null;
}

let glows: Record<string, HTMLCanvasElement> | null = null;

/** Halo pronto por cor: desenhar uma imagem é bem mais barato que um gradiente por ponto. */
function halos(): Record<string, HTMLCanvasElement> {
  if (glows) return glows;
  glows = {};
  for (const rgb of [ICE, AMBER, VIOLET]) {
    const el = document.createElement("canvas");
    el.width = el.height = 64;
    const c = el.getContext("2d");
    if (c) {
      const fill = c.createRadialGradient(32, 32, 0, 32, 32, 32);
      fill.addColorStop(0, `rgba(${rgb},.85)`);
      fill.addColorStop(0.25, `rgba(${rgb},.32)`);
      fill.addColorStop(1, `rgba(${rgb},0)`);
      c.fillStyle = fill;
      c.fillRect(0, 0, 64, 64);
    }
    glows[rgb] = el;
  }
  return glows;
}

const bend = (a: Spot, m: Spot, b: Spot, u: number): [number, number] => {
  const v = 1 - u;
  return [v * v * a[0] + 2 * v * u * m[0] + u * u * b[0], v * v * a[1] + 2 * v * u * m[1] + u * u * b[1]];
};

export class BrainPainter {
  /** Giro atual, em radianos. */
  turn = 0.1;
  private level: Float32Array;
  private spots: Spot[] = [];

  constructor(private readonly nodes: number) {
    this.level = new Float32Array(nodes);
  }

  private goal(scene: Scene, i: number, age: number): number {
    const value = scene.lit.glow.get(scene.brain.nodes[i].ref) ?? 0;
    if (scene.steps[scene.step]?.kind !== "compare") return value;
    return (1 - value) * WAVE_MS <= age ? value : 0;
  }

  /** Anda um quadro. Devolve `true` enquanto há algo se mexendo por conta própria. */
  advance(scene: Scene, age: number, running: boolean, dragging: boolean): boolean {
    let moving = age < Math.max(WAVE_MS, HOP_MS) + 400;
    for (let i = 0; i < this.nodes; i++) {
      const gap = this.goal(scene, i, age) - this.level[i];
      if (Math.abs(gap) > 0.01) moving = true;
      this.level[i] += gap * (gap > 0 ? 0.22 : 0.09);
    }
    const target = dragging ? null : this.facing(scene);
    if (target !== null) {
      let gap = (target - this.turn) % (2 * Math.PI);
      if (gap > Math.PI) gap -= 2 * Math.PI;
      if (gap < -Math.PI) gap += 2 * Math.PI;
      this.turn += gap * 0.05;
      if (Math.abs(gap) > 0.01) moving = true;
    } else if (running && !dragging) {
      this.turn += 0.0025;
    }
    return moving || running;
  }

  /** Estado final da etapa, sem animação (movimento reduzido). */
  settle(scene: Scene): void {
    for (let i = 0; i < this.nodes; i++) this.level[i] = this.goal(scene, i, Infinity);
    this.turn = this.facing(scene) ?? this.turn;
  }

  /** A esfera gira para trazer a nota em foco para a frente. */
  private facing(scene: Scene): number | null {
    const at = scene.lit.focus === null ? undefined : scene.brain.index.get(scene.lit.focus);
    if (at === undefined || scene.steps[scene.step]?.kind === "compare") return null;
    const node = scene.brain.nodes[at];
    return Math.atan2(-node.x, node.z) + 0.12;
  }

  /** Nota sob o ponteiro, entre as da frente. */
  hit(x: number, y: number): number | null {
    let best: number | null = null;
    let gap = 18;
    this.spots.forEach((spot, i) => {
      const far = spot[2] > -0.1 ? Math.hypot(spot[0] - x, spot[1] - y) : Infinity;
      if (far < gap) {
        gap = far;
        best = i;
      }
    });
    return best;
  }

  draw(el: HTMLCanvasElement, scene: Scene, now: number, age: number, still: boolean): void {
    const c = el.getContext("2d");
    const [width, height] = [el.clientWidth, el.clientHeight];
    if (!c || !width || !height) return;
    const scale = Math.min(2, window.devicePixelRatio || 1);
    if (el.width !== Math.round(width * scale) || el.height !== Math.round(height * scale)) {
      el.width = Math.round(width * scale);
      el.height = Math.round(height * scale);
    }
    c.setTransform(scale, 0, 0, scale, 0, 0);
    c.clearRect(0, 0, width, height);
    const { brain, lit } = scene;
    const radius = Math.min(width * 0.4, height * 0.41);
    const [cx, cy] = [width / 2, height * 0.48];
    const [ca, sa, ct, st] = [Math.cos(this.turn), Math.sin(this.turn), Math.cos(TILT), Math.sin(TILT)];
    const put = (p: Point3): Spot => {
      const x = p.x * ca + p.z * sa;
      const z = -p.x * sa + p.z * ca;
      const d = p.y * st + z * ct;
      const f = radius * (1 + d * 0.14);
      return [cx + x * f, cy + (p.y * ct - z * st) * f, d];
    };
    const near = (d: number) => 0.3 + (0.7 * (d + 1)) / 2;
    const glow = halos();
    const spots = (this.spots = brain.nodes.map(put));
    const dot = (x: number, y: number, r: number, color: string) => {
      c.fillStyle = color;
      c.beginPath();
      c.arc(x, y, r, 0, 7);
      c.fill();
    };

    for (const speck of brain.dust) {
      const [x, y, d] = put(speck);
      const k = near(d);
      const hot = this.level[speck.node];
      c.fillStyle = hot > 0.15 ? `rgba(${ICE},${Math.min(1, k * speck.light * (0.25 + hot * 0.6)).toFixed(2)})` : `rgba(228,228,231,${(k * k * speck.light * 0.42).toFixed(2)})`;
      c.fillRect(x - speck.size / 2, y - speck.size / 2, speck.size, speck.size);
    }

    const current = scene.steps[scene.step];
    const reading = current?.kind === "read" && age > HOP_MS ? (brain.index.get(current.refs?.[0] ?? "") ?? -1) : -1;
    const comparing = current?.kind === "compare";
    const sparks: { at: [number, number]; rgb: string; size: number }[] = [];
    for (const edge of brain.edges) {
      const [a, b] = [spots[edge.a], spots[edge.b]];
      const mid = put(edge.mid);
      const k = near((a[2] + b[2]) / 2);
      const from = edge.a === reading || edge.b === reading;
      const hot = from ? 0.7 : Math.min(1, Math.sqrt(this.level[edge.a] * this.level[edge.b]));
      c.strokeStyle = hot > 0.12 ? `rgba(${from ? AMBER : ICE},${(k * (0.1 + hot * 0.5)).toFixed(3)})` : `rgba(161,161,170,${(k * k * 0.16).toFixed(3)})`;
      c.lineWidth = 0.7 + hot * 0.7;
      c.beginPath();
      c.moveTo(a[0], a[1]);
      c.quadraticCurveTo(mid[0], mid[1], b[0], b[1]);
      c.stroke();
      // Impulso: ao comparar, corre entre as notas próximas; ao ler, sai da nota pelos links dela.
      if (!still && (from || (comparing && hot > 0.25))) {
        const u = (now / (from ? 1100 : 750) + edge.phase) % 1;
        const outward = from ? edge.a === reading : this.level[edge.a] >= this.level[edge.b];
        sparks.push({ at: bend(a, mid, b, outward ? u : 1 - u), rgb: from ? AMBER : ICE, size: from ? 9 : 5 + hot * 5 });
      }
    }
    for (const { at, rgb, size } of sparks) {
      c.drawImage(glow[rgb], at[0] - size, at[1] - size, size * 2, size * 2);
      c.fillStyle = "rgba(255,255,255,.9)";
      c.fillRect(at[0] - 0.9, at[1] - 0.9, 1.8, 1.8);
    }

    for (let i = 0; i < Math.min(scene.memories, 24); i++) {
      const angle = i * 2.399963;
      const [x, y, d] = put({ x: Math.cos(angle) * 0.16, y: ((i % 5) - 2) * 0.05, z: Math.sin(angle) * 0.16 });
      const size = current?.kind === "memories" ? 18 : 9;
      c.globalAlpha = near(d);
      c.drawImage(glow[VIOLET], x - size, y - size, size * 2, size * 2);
      c.globalAlpha = 1;
      dot(x, y, 2, `rgba(${VIOLET},${near(d).toFixed(2)})`);
    }

    const order = spots.map((_, i) => i).sort((a, b) => spots[a][2] - spots[b][2]);
    for (const i of order) {
      const node = brain.nodes[i];
      const [x, y, d] = spots[i];
      const level = this.level[i];
      const named = lit.named.includes(node.ref);
      const whole = lit.whole.has(node.ref) && level > 0.4;
      const rgb = whole ? AMBER : ICE;
      const k = near(d);
      const r = node.size * (0.75 + 0.35 * k);
      if (level > 0.2) {
        const beat = still || !named ? 1 : 1 + 0.1 * Math.sin(now / 260 + node.x * 9);
        const size = (r * 3 + (named ? 26 : 12) * level + (whole ? 8 : 0)) * beat;
        c.globalAlpha = Math.min(1, level * k);
        c.drawImage(glow[rgb], x - size, y - size, size * 2, size * 2);
        c.globalAlpha = 1;
      }
      const bright = Math.min(1, k * (0.4 + level * 0.8)).toFixed(3);
      dot(x, y, r + (named ? 1.8 : 0.6) * level + (whole ? 1.4 : 0), level > 0.1 ? `rgba(${rgb},${bright})` : `rgba(228,228,231,${(k * 0.72).toFixed(3)})`);
      if (named && level > 0.5) dot(x, y, r * 0.55, "#ffffff");
    }

    // Caminho entre as notas abertas: contínuo quando há link entre elas, tracejado quando não há.
    for (const hop of lit.hops) {
      const to = brain.index.get(hop.to);
      if (to === undefined) continue;
      const from = hop.from === null ? undefined : brain.index.get(hop.from);
      const a: Point3 = from === undefined ? { x: 0, y: 0, z: 0 } : brain.nodes[from];
      const b = brain.nodes[to];
      const lift = hop.linked ? 1.08 : from === undefined ? 1.08 : 1.32;
      const mid = { x: ((a.x + b.x) / 2) * lift, y: ((a.y + b.y) / 2) * lift, z: ((a.z + b.z) / 2) * lift };
      const done = hop.step < scene.step || still ? 1 : Math.min(1, age / HOP_MS);
      const path = Array.from({ length: Math.floor(26 * done) + 1 }, (_, i) => bend(put(a), put(mid), put(b), i / 26));
      c.strokeStyle = `rgba(${AMBER},.9)`;
      c.lineWidth = 2;
      c.lineCap = "round";
      c.setLineDash(hop.linked || from === undefined ? [] : [2, 7]);
      c.beginPath();
      path.forEach(([x, y], i) => (i ? c.lineTo(x, y) : c.moveTo(x, y)));
      c.stroke();
      c.setLineDash([]);
      if (done < 1) {
        const [x, y] = path[path.length - 1];
        dot(x, y, 12, `rgba(${AMBER},.22)`);
        dot(x, y, 4.5, "#fff3dc");
      }
    }

    this.labels(c, scene, put, { width, height, cx, cy, radius });
  }

  private labels(
    c: CanvasRenderingContext2D,
    scene: Scene,
    put: (p: Point3) => Spot,
    { width, height, cx, cy, radius }: { width: number; height: number; cx: number; cy: number; radius: number },
  ): void {
    const font = getComputedStyle(c.canvas).fontFamily;
    c.textBaseline = "middle";
    c.textAlign = "left";
    c.font = `500 12.5px ${font}`;
    const taken: [number, number, number][] = [];
    for (const region of scene.brain.regions) {
      const p = put(region.center);
      const far = Math.hypot(p[0] - cx, p[1] - cy) || 1;
      if (p[2] < -0.35 || far < radius * 0.45) continue;
      const push = Math.max(far, radius * 1.12) / far;
      const w = c.measureText(region.label).width;
      const x = cx + (p[0] - cx) * push;
      const left = Math.max(12, Math.min(width - w - 12, x < cx ? x - w : x));
      const top = Math.max(16, Math.min(height - 60, cy + (p[1] - cy) * push));
      if (taken.some(([l, t, r]) => Math.abs(t - top) < 16 && left < r && left + w > l)) continue;
      taken.push([left, top, left + w]);
      c.fillStyle = `rgba(161,161,170,${Math.min(1, 0.75 + p[2]).toFixed(2)})`;
      c.fillText(region.label, left, top);
    }

    c.font = `500 13px ${font}`;
    const { brain, lit, picked } = scene;
    const wanted = [...lit.named].reverse().slice(0, LABELS).flatMap((ref) => brain.index.get(ref) ?? []).filter((i) => this.level[i] > 0.5 && this.spots[i][2] > -0.3);
    if (picked !== null && !wanted.includes(picked)) wanted.push(picked);
    const tags = wanted.map((i) => {
      const title = brain.nodes[i].title;
      const text = title.length > 34 ? `${title.slice(0, 33)}…` : title;
      return { x: this.spots[i][0], y: this.spots[i][1], top: this.spots[i][1], left: this.spots[i][0] < cx, text, whole: lit.whole.has(brain.nodes[i].ref) };
    });
    for (const side of [true, false]) {
      let floor = -Infinity;
      for (const tag of tags.filter((t) => t.left === side).sort((a, b) => a.y - b.y)) {
        tag.top = Math.max(tag.y, floor + 30);
        floor = tag.top;
      }
    }
    for (const tag of tags) {
      const w = c.measureText(tag.text).width + 18;
      const x = Math.max(6, Math.min(width - w - 6, tag.left ? tag.x - w - 16 : tag.x + 16));
      c.strokeStyle = "rgba(161,161,170,.5)";
      c.lineWidth = 1;
      c.beginPath();
      c.moveTo(tag.x, tag.y);
      c.lineTo(tag.left ? x + w : x, tag.top);
      c.stroke();
      c.fillStyle = "rgba(12,13,16,.92)";
      c.strokeStyle = tag.whole ? `rgba(${AMBER},.75)` : `rgba(${ICE},.45)`;
      c.beginPath();
      c.roundRect(x, tag.top - 13, w, 26, 8);
      c.fill();
      c.stroke();
      c.fillStyle = "#f4f4f5";
      c.fillText(tag.text, x + 9, tag.top + 0.5);
    }
  }
}
