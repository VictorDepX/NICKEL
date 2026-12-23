/** A GUI aberta em outro aparelho (celular pelo Tailscale): microfone e caixas de som são os do PC, não os daqui. */
export const isAway = (host: string) => !["localhost", "127.0.0.1", "[::1]"].includes(host);
export const AWAY = isAway(window.location.hostname);

export const canReadHere = () => "speechSynthesis" in window;

/** Lê a resposta com a voz do próprio aparelho. Um segundo toque para a leitura. */
export function readHere(markdown: string): void {
  const synth = window.speechSynthesis;
  if (synth.speaking) return synth.cancel();
  const utterance = new SpeechSynthesisUtterance(plainText(markdown));
  utterance.lang = "pt-BR";
  synth.speak(utterance);
}

/** Tira o que soa mal em voz alta: blocos de código, endereços e marcação. */
export function plainText(markdown: string): string {
  return markdown
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, " ")
    .replace(/^\s*(?:#{1,6}|[-*+]|>)\s+/gm, "")
    .replace(/[*_`~|]/g, "")
    .replace(/[ \t]+/g, " ")
    .trim();
}
