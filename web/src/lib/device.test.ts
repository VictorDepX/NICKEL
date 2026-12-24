import { afterEach, expect, test, vi } from "vitest";
import { isAway, plainText, readHere } from "./device";

afterEach(() => vi.unstubAllGlobals());

test("só o endereço do próprio PC conta como perto", () => {
  expect(["localhost", "127.0.0.1", "[::1]"].map(isAway)).toEqual([false, false, false]);
  expect(isAway("pc.exemplo.ts.net")).toBe(true);
});

test("a leitura em voz alta não soletra marcação nem endereço", () => {
  expect(plainText("## Plano\n- **Pague** o [boleto](https://x.y/z) em https://a.b/c\n```js\n1\n```")).toBe("Plano\nPague o boleto em");
});

test("o segundo toque para a leitura em vez de começar outra", () => {
  const synth = { speaking: false, speak: vi.fn(), cancel: vi.fn() };
  vi.stubGlobal("speechSynthesis", synth);
  vi.stubGlobal("SpeechSynthesisUtterance", class { lang = ""; constructor(public text: string) {} });
  readHere("Oi");
  expect(synth.speak).toHaveBeenCalledTimes(1);
  synth.speaking = true;
  readHere("Oi");
  expect(synth.cancel).toHaveBeenCalledTimes(1);
  expect(synth.speak).toHaveBeenCalledTimes(1);
});
