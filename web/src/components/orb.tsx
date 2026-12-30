import { useEffect, useRef, useState } from "react";
import { orbLook, orbShape, type OrbShape, type Point3 } from "@/lib/orb-shape";
import { cn } from "@/lib/utils";

const REDUCED = "(prefers-reduced-motion: reduce)";

/** Segue `prefers-reduced-motion: reduce`. */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState(() => window.matchMedia(REDUCED).matches);
  useEffect(() => {
    const mql = window.matchMedia(REDUCED);
    const onChange = () => setReduced(mql.matches);
    onChange();
    mql.addEventListener("change", onChange);
    return () => mql.removeEventListener("change", onChange);
  }, []);
  return reduced;
}

export const PHASE_COLORS: Record<string, string> = {
  idle: "var(--phase-idle)",
  listening: "var(--phase-listening)",
  transcribing: "var(--phase-listening)",
  thinking: "var(--phase-thinking)",
  routing: "var(--phase-thinking)",
  prompting: "var(--phase-thinking)",
  loading: "var(--phase-tool)",
  tool: "var(--phase-tool)",
  confirming: "var(--phase-tool)",
  answering: "var(--phase-answering)",
  speaking: "var(--phase-speaking)",
  error: "var(--phase-error)",
};

export const PHASE_LABELS_PT: Record<string, string> = {
  idle: "Ocioso",
  routing: "Roteando",
  prompting: "Montando prompt",
  loading: "Ligando o modelo",
  thinking: "Pensando",
  answering: "Respondendo",
  tool: "Executando ferramenta",
  confirming: "Aguardando confirmação",
  listening: "Ouvindo",
  transcribing: "Transcrevendo",
  speaking: "Falando",
  error: "Erro",
};

/** Ouvindo, a esfera respira devagar; falando, pulsa no ritmo da fala. */
const BODY_MOTION: Record<string, string> = {
  listening: "nk-breathe 2.4s ease-in-out infinite",
  speaking: "nk-speak 0.9s ease-in-out infinite",
};

/** O quadro é maior que a esfera para caberem os pontos que se soltam dela. */
const OVERFLOW = 1.4;
const FRAME_MS = 33;
const TILT = 0.32;

interface Mix {
  lines: number;
  loose: number;
}

function drawOrb(el: HTMLCanvasElement, shape: OrbShape, size: number, angle: number, mix: Mix, rgb: string, t: number): void {
  const c = el.getContext("2d");
  if (!c) return;
  const box = size * OVERFLOW;
  const scale = Math.min(2, window.devicePixelRatio || 1);
  const side = Math.round(box * scale);
  if (el.width !== side) el.width = el.height = side;
  c.setTransform(scale, 0, 0, scale, 0, 0);
  c.clearRect(0, 0, box, box);
  const mid = box / 2;
  const radius = size * 0.47;
  const [ca, sa, ct, st] = [Math.cos(angle), Math.sin(angle), Math.cos(TILT), Math.sin(TILT)];
  const put = (p: Point3, k: number): [number, number, number] => {
    const x = p.x * ca + p.z * sa;
    const z = -p.x * sa + p.z * ca;
    return [mid + x * radius * k, mid + (p.y * ct - z * st) * radius * k, p.y * st + z * ct];
  };

  if (mix.lines > 0.01) {
    const at = shape.knots.map((p) => put(p, 1));
    c.lineWidth = 1;
    shape.links.forEach(([i, j], n) => {
      const depth = Math.max(0, (at[i][2] + at[j][2]) / 2);
      const wave = 0.55 + 0.45 * Math.sin(t / 420 + n * 0.7);
      c.strokeStyle = `rgba(${rgb},${(mix.lines * (0.14 + 0.5 * depth) * wave).toFixed(3)})`;
      c.beginPath();
      c.moveTo(at[i][0], at[i][1]);
      c.lineTo(at[j][0], at[j][1]);
      c.stroke();
    });
    const dot = size < 100 ? 0.6 : 1;
    for (const [x, y, d] of at) {
      c.fillStyle = `rgba(255,255,255,${(mix.lines * (d > 0 ? 0.95 : 0.3)).toFixed(2)})`;
      c.beginPath();
      c.arc(x, y, (d > 0 ? 1.9 : 1.2) * dot, 0, 7);
      c.fill();
    }
  }

  const unit = Math.max(0.85, size / 300);
  for (const p of shape.dust) {
    let k = 1;
    let fade = 1;
    const drifts = p.k < 0.16 && mix.loose > 0.01;
    if (drifts) {
      const life = (t / 2600 + p.s) % 1;
      k = 1 + life * 0.42 * mix.loose;
      fade = 1 - life * mix.loose;
    }
    const [x, y, d] = put(p, k);
    const light = (0.24 + 0.56 * (1 - Math.abs(d)) + (d > 0 ? 0.2 * d : 0)) * (0.4 + 0.6 * p.s) * fade * (1 - 0.35 * mix.lines);
    const s = (0.7 + p.s * p.s * 1.3) * unit;
    c.fillStyle = `rgba(${drifts ? rgb : "244,244,245"},${Math.min(1, light * 1.25).toFixed(3)})`;
    c.fillRect(x - s / 2, y - s / 2, s, s);
  }
}

interface OrbProps {
  size?: number;
  phase?: string;
  className?: string;
}

/**
 * Esfera do NICKEL: pontos que ganham uma malha enquanto ele trabalha e se soltam enquanto a resposta sai.
 * Em repouso ela para de vez, sem desenhar quadros, para não gastar placa de vídeo com o modelo carregado.
 */
export function Orb({ size = 120, phase = "idle", className }: OrbProps) {
  const reduced = usePrefersReducedMotion();
  const canvas = useRef<HTMLCanvasElement>(null);
  const angle = useRef(0.6);
  const mix = useRef<Mix | null>(null);
  const motion = BODY_MOTION[phase];
  const color = PHASE_COLORS[phase] ?? PHASE_COLORS.idle;

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    const shape = orbShape(size);
    const look = orbLook(phase);
    if (reduced) {
      mix.current = { lines: look.lines, loose: look.loose };
      drawOrb(el, shape, size, angle.current, mix.current, look.rgb, 900);
      return;
    }
    const now = (mix.current ??= { lines: look.lines, loose: look.loose });
    let frame = 0;
    let last = -FRAME_MS;
    const tick = (t: number) => {
      if (t - last >= FRAME_MS) {
        last = t;
        now.lines += (look.lines - now.lines) * 0.12;
        now.loose += (look.loose - now.loose) * 0.12;
        angle.current += look.spin;
        drawOrb(el, shape, size, angle.current, now, look.rgb, t);
        if (!look.spin && !look.lines && now.lines < 0.01 && now.loose < 0.01) return; // parada de vez
      }
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [size, phase, reduced]);

  return (
    <div
      role="img"
      aria-label={`NICKEL: ${PHASE_LABELS_PT[phase] ?? phase}`}
      className={cn("relative block shrink-0 rounded-full", className)}
      style={{ width: size, height: size }}
    >
      {motion ? (
        <span
          data-testid="orb-glow"
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 rounded-full"
          style={{ boxShadow: `0 0 ${size * 0.28}px ${size * 0.04}px color-mix(in srgb, ${color} 55%, transparent)`, animation: motion }}
        />
      ) : null}
      <canvas
        ref={canvas}
        aria-hidden="true"
        className="pointer-events-none absolute"
        style={{ inset: "-20%", width: "140%", height: "140%", animation: motion }}
      />
    </div>
  );
}
