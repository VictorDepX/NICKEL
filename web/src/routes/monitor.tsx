import { useSearchParams } from "react-router";
import { useNow } from "@/components/chat/status-line";
import { MemoryMap } from "@/components/memory-map/memory-map";
import { MonitorDetails } from "@/components/monitor/details";
import { PHASE_COLORS, PHASE_LABELS_PT } from "@/components/orb";
import { useEvents } from "@/hooks/use-events";
import { clock } from "@/lib/chat-turn";
import { chatStatus } from "@/lib/monitor-core";
import { cn } from "@/lib/utils";

const VIEWS = [
  { id: "memoria", label: "Memória viva" },
  { id: "detalhes", label: "Detalhes" },
] as const;

/** Monitor: o que o NICKEL está fazendo, no mapa das notas ou nos números do turno. */
export default function Monitor() {
  const { state, catalog, connected } = useEvents();
  const [params, setParams] = useSearchParams();
  const view = params.get("ver") === "detalhes" ? "detalhes" : "memoria";

  const now = useNow(chatStatus(state, 0).active);
  const status = chatStatus(state, now);
  const phaseLabel = state.phase === "idle" ? "Pronto" : (catalog.labels?.[state.phase] ?? PHASE_LABELS_PT[state.phase] ?? state.phase);
  const phaseColor = PHASE_COLORS[state.phase] ?? PHASE_COLORS.idle;

  return (
    <section
      aria-label="Monitor"
      className={cn("mx-auto flex w-full max-w-[1280px] flex-col gap-4 px-4 py-6 md:px-8", view === "memoria" && "min-h-[calc(100svh-53px)] max-w-[1520px] md:min-h-svh")}
    >
      <header className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">Monitor</h1>
        <span
          role="status"
          aria-live="polite"
          data-phase={state.phase}
          className="inline-flex items-center gap-2 rounded-full border border-border bg-card px-3 py-1 text-[12.5px] text-foreground"
        >
          <span
            aria-hidden="true"
            className="size-2 rounded-full"
            style={{ background: phaseColor, animation: status.active ? "nk-pulse 1.2s ease-in-out infinite" : undefined }}
          />
          {phaseLabel}
          {status.active && status.elapsedMs != null ? <span className="font-mono text-subtle-foreground">· {clock(status.elapsedMs)}</span> : null}
          {!connected ? <span className="text-subtle-foreground">· reconectando…</span> : null}
        </span>
        <div role="group" aria-label="O que mostrar" className="ml-auto flex gap-1 rounded-xl border border-border-soft bg-card p-1">
          {VIEWS.map(({ id, label }) => (
            <button
              key={id}
              type="button"
              aria-pressed={view === id}
              onClick={() => setParams(id === "memoria" ? {} : { ver: id }, { replace: true })}
              className="min-h-11 rounded-lg px-3.5 text-[13px] text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring aria-pressed:bg-secondary aria-pressed:text-foreground md:min-h-9"
            >
              {label}
            </button>
          ))}
        </div>
      </header>
      {view === "memoria" ? <MemoryMap /> : <MonitorDetails />}
    </section>
  );
}
