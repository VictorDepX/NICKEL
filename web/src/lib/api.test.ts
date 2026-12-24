import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { ApiError, cancelReminder, createReminder, getState, sendChat } from "./api";

const fetchMock = vi.fn();

function reply(body: unknown, status = 200) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

/** Resposta do chat em pedaços de `size` bytes, para partir linhas e acentos no meio. */
function streamed(events: unknown[], size = 7) {
  const bytes = new TextEncoder().encode(events.map((event) => `${JSON.stringify(event)}\n`).join(""));
  return new Response(
    new ReadableStream({
      start(controller) {
        for (let i = 0; i < bytes.length; i += size) controller.enqueue(bytes.slice(i, i + size));
        controller.close();
      },
    }),
  );
}
const done = { type: "done", text: "Olá, João.", pending_action_id: null, links: [], stopped: false };

beforeEach(() => vi.stubGlobal("fetch", fetchMock));
afterEach(() => {
  fetchMock.mockReset();
  vi.unstubAllGlobals();
});

test("sendChat faz POST /api/chat com JSON e think nulo por padrão", async () => {
  fetchMock.mockResolvedValue(streamed([done]));
  const out = await sendChat({ text: "olá" });
  expect(out.text).toBe("Olá, João.");
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe("/api/chat");
  expect(init.method).toBe("POST");
  expect(init.headers).toEqual({ "content-type": "application/json" });
  expect(JSON.parse(init.body)).toEqual({ text: "olá", think: null, stream: true });
});

test("sendChat envia think e speak quando informados", async () => {
  fetchMock.mockResolvedValue(streamed([done]));
  await sendChat({ text: "x", think: true, speak: false });
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ text: "x", think: true, speak: false, stream: true });
});

test("sendChat entrega o texto conforme chega e recomeça no reset", async () => {
  const onStart = vi.fn();
  const texts: string[] = [];
  fetchMock.mockResolvedValue(
    streamed([
      { type: "start", run_id: "r1" },
      { type: "reset", text: "" },
      { type: "delta", text: "Vou procurar" },
      { type: "reset", text: "" },
      { type: "delta", text: "Olá, " },
      { type: "delta", text: "João." },
      done,
    ]),
  );
  await sendChat({ text: "", conversation: "c-1", replaceId: 4 }, { onStart, onText: (text) => texts.push(text) });
  expect(onStart).toHaveBeenCalledWith("r1");
  expect(texts).toEqual(["", "Vou procurar", "", "Olá, ", "Olá, João."]);
  expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toMatchObject({ conversation: "c-1", replace_id: 4 });
});

test("sendChat falha com o motivo do servidor ou quando a conexão cai no meio", async () => {
  fetchMock.mockResolvedValue(streamed([{ type: "error", detail: "quebrou" }]));
  await expect(sendChat({ text: "x" })).rejects.toThrow("quebrou");
  fetchMock.mockResolvedValue(streamed([{ type: "delta", text: "Era uma" }]));
  await expect(sendChat({ text: "x" })).rejects.toThrow("caiu no meio");
});

test("createReminder faz POST /api/reminders com texto e quando", async () => {
  fetchMock.mockResolvedValue(reply({ id: 1 }));
  await createReminder({ text: "beber água", when: "amanhã 9h" });
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe("/api/reminders");
  expect(init.method).toBe("POST");
  expect(JSON.parse(init.body)).toEqual({ text: "beber água", when: "amanhã 9h" });
});

test("cancelReminder usa DELETE sem corpo", async () => {
  fetchMock.mockResolvedValue(reply({ cancelled: 4 }));
  await cancelReminder(4);
  const [url, init] = fetchMock.mock.calls[0];
  expect(url).toBe("/api/reminders/4");
  expect(init.method).toBe("DELETE");
  expect(init.body).toBeUndefined();
});

test("resposta de erro vira ApiError com o detail do servidor", async () => {
  fetchMock.mockResolvedValue(reply({ detail: "Mensagem vazia." }, 400));
  const error = await getState().catch((e: unknown) => e);
  expect(error).toBeInstanceOf(ApiError);
  expect((error as ApiError).status).toBe(400);
  expect((error as ApiError).message).toBe("Mensagem vazia.");
});
