import type { DraftFile } from "@/hooks/use-file-draft";
import type { DraftImage } from "@/lib/images";

// Compartilhado entre Início e Conversa (fora da rota, para a Conversa carregar sob demanda).

export const MESSAGES_KEY = ["messages"] as const;

/** Endereço da conversa ainda sem mensagens: ela só é criada no primeiro envio. */
export const NEW_CHAT = "nova";
export const chatPath = (id: string | null) => (id ? `/conversa/${id}` : "/conversa");
/** Conversa nova já com o workspace escolhido. */
export const newChatIn = (workspace: string) => `${chatPath(NEW_CHAT)}?ws=${encodeURIComponent(workspace)}`;
export const workspacePath = (id: string) => `/workspaces/${encodeURIComponent(id)}`;

/** Conversas temporárias vivem só na memória do NICKEL; o id diz qual é. */
export const isTemporary = (id: string | null) => Boolean(id?.startsWith("t-"));

export interface Draft {
  text: string;
  images: DraftImage[];
  files: DraftFile[];
}

/** Primeira mensagem de uma conversa nova, levada da tela "nova" para a tela da conversa criada. */
export const handoff: { draft: Draft | null } = { draft: null };

// "Pensar" tem três estados, como na interface antiga: true/false depois que o usuário mexe;
// null enquanto não mexe, e aí o servidor decide (workspace ativo ou LLM_THINK).
const THINK_KEY = "nickel.think";

export function readThink(): boolean | null {
  try {
    const stored = localStorage.getItem(THINK_KEY);
    return stored === "1" ? true : stored === "0" ? false : null;
  } catch {
    return null;
  }
}

export function writeThink(value: boolean) {
  try {
    localStorage.setItem(THINK_KEY, value ? "1" : "0");
  } catch {
    /* sem armazenamento: vale só nesta sessão */
  }
}
