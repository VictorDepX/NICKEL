import { expect, test } from "vitest";
import { fitSize, imageFiles } from "./images";

test("reduz pelo lado maior e nunca aumenta", () => {
  expect(fitSize(4000, 3000)).toEqual({ width: 1280, height: 960 });
  expect(fitSize(1080, 2400)).toEqual({ width: 576, height: 1280 });
  expect(fitSize(300, 200)).toEqual({ width: 300, height: 200 });
  expect(fitSize(20000, 3)).toEqual({ width: 1280, height: 1 });
});

test("só imagens passam", () => {
  const files = [new File(["a"], "a.pdf", { type: "application/pdf" }), new File(["b"], "b.jpg", { type: "image/jpeg" })];
  expect(imageFiles(files).map((f) => f.name)).toEqual(["b.jpg"]);
  expect(imageFiles(null)).toEqual([]);
});
