import { useEffect, useRef, useState, type PointerEvent } from "react";
import { BrainPainter, type Scene } from "@/components/memory-map/draw";
import { usePrefersReducedMotion } from "@/components/orb";

const FRAME_MS = 32;
const DRAG_START = 4; // px: menos que isto é um clique

/**
 * A esfera das notas. Só pede quadros enquanto o NICKEL trabalha ou uma etapa ainda está acendendo;
 * depois para, para não disputar a placa de vídeo com o modelo.
 */
export function BrainCanvas({ scene, running, label }: { scene: Omit<Scene, "picked">; running: boolean; label: string }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const painter = useRef<BrainPainter | null>(null);
  const since = useRef(0);
  const drag = useRef<{ x: number; turn: number; moved: boolean } | null>(null);
  const wake = useRef<() => void>(() => undefined);
  const [picked, setPicked] = useState<number | null>(null);
  const still = usePrefersReducedMotion();
  const { brain, step, steps } = scene;
  const live = useRef({ ...scene, picked, running });
  live.current = { ...scene, picked, running };

  useEffect(() => {
    painter.current = new BrainPainter(brain.nodes.length);
    setPicked(null);
  }, [brain]);

  const stamp = `${step}/${steps[step]?.kind}/${steps[step]?.at}`;
  useEffect(() => {
    since.current = performance.now();
  }, [brain, stamp]);

  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    let frame = 0;
    let last = 0;
    const paint = (t: number): boolean => {
      const tool = painter.current;
      if (!tool) return false;
      const now = live.current;
      const age = still ? Infinity : t - since.current;
      if (still) tool.settle(now);
      const moving = still ? false : tool.advance(now, age, now.running, drag.current?.moved ?? false);
      tool.draw(el, now, t, age, still);
      return moving || Boolean(drag.current);
    };
    const tick = (t: number) => {
      frame = 0;
      if (t - last < FRAME_MS) return ask();
      last = t;
      if (paint(t)) ask();
    };
    const ask = () => {
      if (!frame) frame = requestAnimationFrame(tick);
    };
    wake.current = ask;
    ask();
    const watcher = new ResizeObserver(ask);
    watcher.observe(el);
    return () => {
      cancelAnimationFrame(frame);
      watcher.disconnect();
      wake.current = () => undefined;
    };
  }, [brain, stamp, running, still, picked, steps.length]);

  const down = (event: PointerEvent<HTMLCanvasElement>) => {
    event.currentTarget.setPointerCapture?.(event.pointerId);
    drag.current = { x: event.clientX, turn: painter.current?.turn ?? 0, moved: false };
  };
  const move = (event: PointerEvent<HTMLCanvasElement>) => {
    const held = drag.current;
    if (!held || !painter.current) return;
    if (Math.abs(event.clientX - held.x) > DRAG_START) held.moved = true;
    if (held.moved) painter.current.turn = held.turn + (event.clientX - held.x) / 220;
    wake.current();
  };
  const up = (event: PointerEvent<HTMLCanvasElement>) => {
    const held = drag.current;
    drag.current = null;
    if (held && !held.moved && painter.current) {
      const box = event.currentTarget.getBoundingClientRect();
      setPicked(painter.current.hit(event.clientX - box.left, event.clientY - box.top));
    }
  };

  return (
    <canvas
      ref={canvas}
      role="img"
      aria-label={label}
      onPointerDown={down}
      onPointerMove={move}
      onPointerUp={up}
      onPointerCancel={() => (drag.current = null)}
      className="absolute inset-0 size-full cursor-grab touch-pan-y active:cursor-grabbing"
    />
  );
}
