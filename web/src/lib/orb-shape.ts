// Forma e fases da esfera do NICKEL, sem DOM: pontos distribuídos na superfície e uma malha que os liga.

export interface Point3 {
  x: number;
  y: number;
  z: number;
}

interface Dust extends Point3 {
  /** Sorteios fixos: `k` decide quem se solta da superfície; `s`, tamanho e brilho. */
  k: number;
  s: number;
}

export interface OrbShape {
  dust: Dust[];
  knots: Point3[];
  links: [number, number][];
}

/** Gerador com semente: o desenho é igual a cada abertura. */
export function seeded(seed: number): () => number {
  let value = seed;
  return () => {
    value = (value * 16807) % 2147483647;
    return value / 2147483647;
  };
}

const distance = (a: Point3, b: Point3) => (a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2;

function sphere(count: number, pole: number, random: () => number): Dust[] {
  return Array.from({ length: count }, (_, i) => {
    const u = 1 - (2 * (i + 0.5)) / count;
    const y = Math.sign(u) * Math.abs(u) ** pole;
    const r = Math.sqrt(1 - y * y);
    const angle = i * 2.399963 + (random() - 0.5) * 0.5;
    return { x: Math.cos(angle) * r, y, z: Math.sin(angle) * r, k: random(), s: random() };
  });
}

const shapes = new Map<number, OrbShape>();

/** Pontos conforme o tamanho na tela: a esfera de 44 px não precisa dos mesmos milhares da de 250 px. */
export function orbShape(size: number): OrbShape {
  const count = Math.round(Math.min(4200, Math.max(420, (size * size) / 16)));
  const ready = shapes.get(count);
  if (ready) return ready;
  const random = seeded(7);
  const dust = sphere(count, 0.62, random);
  const knots = sphere(size < 100 ? 34 : 84, 1, random);
  const links = new Map<string, [number, number]>();
  knots.forEach((knot, i) => {
    knots
      .map((other, j) => [j, distance(knot, other)] as const)
      .sort((a, b) => a[1] - b[1])
      .slice(1, 6)
      .forEach(([j]) => links.set(`${Math.min(i, j)}-${Math.max(i, j)}`, [i, j]));
  });
  const shape = { dust, knots, links: [...links.values()] };
  shapes.set(count, shape);
  return shape;
}

export interface OrbLook {
  /** Cor das linhas e dos pontos soltos, em "r,g,b". */
  rgb: string;
  /** 1: a malha aparece e pulsa (trabalhando). */
  lines: number;
  /** 1: os pontos se soltam da superfície (o texto ou a voz saindo). */
  loose: number;
  /** Radianos por quadro. 0 = parada. */
  spin: number;
}

const VIOLET = "185,167,245";
const AMBER = "231,177,107";
const ICE = "156,214,255";
const SPIN = 0.009;

const working = (rgb: string): OrbLook => ({ rgb, lines: 1, loose: 0, spin: SPIN });
const flowing = (rgb: string): OrbLook => ({ rgb, lines: 0, loose: 1, spin: SPIN });
const REST: OrbLook = { rgb: ICE, lines: 0, loose: 0, spin: 0 };

const LOOKS: Record<string, OrbLook> = {
  idle: REST,
  routing: working(VIOLET),
  prompting: working(VIOLET),
  thinking: working(VIOLET),
  loading: working(AMBER),
  tool: working(AMBER),
  confirming: working(AMBER),
  answering: flowing(ICE),
  speaking: flowing("251,146,60"),
  listening: { ...REST, spin: SPIN },
  transcribing: working(ICE),
  error: { rgb: "248,113,113", lines: 1, loose: 0, spin: 0 },
};

export const orbLook = (phase: string): OrbLook => LOOKS[phase] ?? REST;
