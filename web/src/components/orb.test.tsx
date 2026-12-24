import { render, screen } from "@testing-library/react";
import { expect, test } from "vitest";
import { Orb } from "@/components/orb";

test("o rótulo acompanha a fase", () => {
  const { rerender } = render(<Orb phase="idle" />);
  expect(screen.getByRole("img", { name: "NICKEL: Ocioso" })).toBeInTheDocument();
  expect(screen.queryByTestId("orb-ring")).toBeNull();
  rerender(<Orb phase="thinking" />);
  expect(screen.getByRole("img", { name: "NICKEL: Pensando" })).toBeInTheDocument();
  expect(screen.getByTestId("orb-ring").getAttribute("style")).toContain("var(--phase-thinking)");
});

test("com movimento reduzido a esfera vira um disco estático (sem GIF)", () => {
  const original = window.matchMedia;
  window.matchMedia = ((query: string) => ({
    matches: query.includes("prefers-reduced-motion"),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  })) as unknown as typeof window.matchMedia;
  try {
    const { container } = render(<Orb phase="thinking" />);
    expect(screen.getByTestId("orb-static")).toBeInTheDocument();
    expect(container.querySelector("img")).toBeNull();
  } finally {
    window.matchMedia = original;
  }
});

test("sem preferência de movimento reduzido, mostra o GIF", () => {
  const { container } = render(<Orb />);
  expect(container.querySelector("img")).not.toBeNull();
  expect(screen.queryByTestId("orb-static")).toBeNull();
});

test("cada fase tem um movimento: ouvindo e falando movem a esfera; as outras giram o anel", () => {
  const { rerender } = render(<Orb phase="listening" />);
  expect(screen.getByTestId("orb-glow").getAttribute("style")).toContain("nk-breathe");
  expect(screen.queryByTestId("orb-ring")).toBeNull();
  rerender(<Orb phase="speaking" />);
  expect(screen.getByTestId("orb-glow").getAttribute("style")).toContain("nk-speak");
  rerender(<Orb phase="loading" />);
  expect(screen.queryByTestId("orb-glow")).toBeNull();
  expect(screen.getByTestId("orb-ring").getAttribute("style")).toContain("3.6s");
  expect(screen.getByRole("img", { name: "NICKEL: Ligando o modelo" })).toBeInTheDocument();
});
