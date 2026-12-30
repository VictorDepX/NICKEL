import { render, screen } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import { Orb } from "@/components/orb";
import { orbLook, orbShape } from "@/lib/orb-shape";

afterEach(() => vi.restoreAllMocks());

/** Conta os quadros desenhados: `clearRect` abre cada um. */
function fakeCanvas() {
  const clearRect = vi.fn();
  const context = new Proxy({ clearRect } as Record<string, unknown>, {
    get: (target, key) => target[key as string] ?? (() => undefined),
    set: () => true,
  });
  vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(context as never);
  return clearRect;
}

/** Roda até `limit` quadros, ou até a esfera parar de pedir outro. */
function runFrames(limit: number, render: () => void): number {
  const queue: FrameRequestCallback[] = [];
  vi.spyOn(window, "requestAnimationFrame").mockImplementation((cb) => queue.push(cb));
  render();
  let ran = 0;
  while (queue.length && ran < limit) queue.shift()!(ran++ * 40);
  return ran;
}

test("o rótulo acompanha a fase", () => {
  const { rerender } = render(<Orb phase="idle" />);
  expect(screen.getByRole("img", { name: "NICKEL: Ocioso" })).toBeInTheDocument();
  rerender(<Orb phase="loading" />);
  expect(screen.getByRole("img", { name: "NICKEL: Ligando o modelo" })).toBeInTheDocument();
});

test("em repouso a esfera desenha uma vez e para; trabalhando, continua", () => {
  const drawn = fakeCanvas();
  expect(runFrames(50, () => render(<Orb phase="idle" />))).toBe(1);
  expect(drawn).toHaveBeenCalledTimes(1);
  expect(runFrames(50, () => render(<Orb phase="thinking" />))).toBe(50);
});

test("com movimento reduzido desenha um quadro parado, sem animação", () => {
  const drawn = fakeCanvas();
  vi.spyOn(window, "matchMedia").mockImplementation(
    (query) => ({ matches: query.includes("reduced-motion"), media: query, addEventListener: () => {}, removeEventListener: () => {} }) as never,
  );
  expect(runFrames(50, () => render(<Orb phase="thinking" />))).toBe(0);
  expect(drawn).toHaveBeenCalledTimes(1);
});

test("a malha aparece enquanto ele trabalha e os pontos se soltam enquanto a resposta sai", () => {
  expect(orbLook("thinking")).toMatchObject({ lines: 1, loose: 0 });
  expect(orbLook("tool")).toMatchObject({ lines: 1, loose: 0 });
  expect(orbLook("answering")).toMatchObject({ lines: 0, loose: 1 });
  expect(orbLook("idle")).toMatchObject({ lines: 0, loose: 0, spin: 0 });
  expect(orbLook("fase-nova")).toEqual(orbLook("idle"));
});

test("ouvindo respira e falando pulsa; pensando só gira", () => {
  const { rerender } = render(<Orb phase="listening" />);
  expect(screen.getByTestId("orb-glow").getAttribute("style")).toContain("nk-breathe");
  rerender(<Orb phase="speaking" />);
  expect(screen.getByTestId("orb-glow").getAttribute("style")).toContain("nk-speak");
  rerender(<Orb phase="thinking" />);
  expect(screen.queryByTestId("orb-glow")).toBeNull();
});

test("a esfera pequena tem menos pontos que a grande, e o desenho não muda entre aberturas", () => {
  expect(orbShape(44).dust.length).toBeLessThan(orbShape(250).dust.length / 5);
  expect(orbShape(250)).toBe(orbShape(250));
});
