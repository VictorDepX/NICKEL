import { useEffect, useRef } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";
import type { AuditEvent } from "@/lib/monitor-core";
import { APP_STATE_KEY } from "./use-app-state";
import { useEvents } from "./use-events";
import { FOLDERS_KEY, MISSED_KEY, REMINDERS_KEY, ROUTINES_KEY } from "./use-shell-data";

const REMINDER_TOAST_MS = 60_000;
/** Ao abrir a página, o servidor reenvia o histórico: só o que acabou de acontecer vira aviso. */
const FRESH_MS = 2 * 60_000;

/** O que vale um aviso quando a tela de Pastas não está aberta. */
const FOLDER_NEWS: Record<string, string> = {
  proposed: "esperando sua aprovação",
  done: "trabalho concluído",
  paused: "trabalho pausado",
  error: "o trabalho parou",
};

/** Avisos na tela: lembrete que disparou ou se perdeu, e modelo que não ligou. Monte uma vez só (AppShell). */
export function useEventToasts() {
  const queryClient = useQueryClient();
  const { state } = useEvents();
  const seen = useRef<number | null>(null);

  useEffect(() => {
    const previous = seen.current;
    seen.current = state.lastId;
    const fresh = state.timeline.filter(
      (e: AuditEvent) => e.id > (previous ?? 0) && Date.now() - Date.parse(e.at) < FRESH_MS,
    );
    for (const event of fresh) {
      const text = String(event.detail?.text ?? "");
      if (event.kind === "reminder" && event.status === "delivered") {
        toast(text, { id: `reminder-${event.id}`, description: "Lembrete", duration: REMINDER_TOAST_MS, closeButton: true });
      } else if (event.kind === "reminder" && event.status === "missed") {
        toast.warning(text, {
          id: `reminder-${event.id}`,
          description: "Lembrete perdido: venceu com o NICKEL desligado",
          duration: REMINDER_TOAST_MS,
          closeButton: true,
        });
      } else if (event.kind === "routine" && event.status === "done") {
        toast(event.name, {
          description: "Rotina concluída",
          duration: REMINDER_TOAST_MS,
          closeButton: true,
          action: { label: "Abrir", onClick: () => window.location.assign(`#/conversa/${event.detail?.chat}`) },
        });
      } else if (event.kind === "routine" && event.status === "error") {
        toast.error(`${event.name} não rodou: ${event.detail?.detail ?? "erro desconhecido"}`, { closeButton: true });
      } else if (event.kind === "folder" && FOLDER_NEWS[event.status] && !window.location.hash.startsWith("#/pastas")) {
        const show = event.status === "error" || event.status === "paused" ? toast.warning : toast;
        show(String(event.detail?.title ?? event.name), {
          description: `${event.name}: ${FOLDER_NEWS[event.status]}`,
          closeButton: true,
          action: { label: "Abrir", onClick: () => window.location.assign("#/pastas") },
        });
      } else if (event.kind === "model" && event.status === "error") {
        toast.error(`O modelo não ligou: ${event.detail?.detail ?? "erro desconhecido"}`);
      } else if (event.kind === "model" && event.status === "yielded") {
        toast(`O modelo saiu da memória para o vídeo renderizar (${event.detail?.detail ?? "ffmpeg"}).`);
      }
    }
    if (fresh.some((e) => e.kind === "reminder")) {
      void queryClient.invalidateQueries({ queryKey: REMINDERS_KEY });
      void queryClient.invalidateQueries({ queryKey: MISSED_KEY });
    }
    if (fresh.some((e) => e.kind === "routine")) void queryClient.invalidateQueries({ queryKey: ROUTINES_KEY });
    if (fresh.some((e) => e.kind === "folder")) void queryClient.invalidateQueries({ queryKey: FOLDERS_KEY });
    if (fresh.some((e) => e.kind === "model")) void queryClient.invalidateQueries({ queryKey: APP_STATE_KEY });
  }, [state.lastId, state.timeline, queryClient]);
}
