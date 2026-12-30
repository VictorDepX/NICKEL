import { useEffect, useMemo, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { RotateCcwIcon } from "lucide-react";
import { Link } from "react-router";
import { BrainCanvas } from "@/components/memory-map/brain-canvas";
import { CARD, CARD_TITLE, HINT, SECONDARY_BUTTON, clip } from "@/components/monitor/shared";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { useEvents } from "@/hooks/use-events";
import { getNotesMap, getReadings, getRun } from "@/lib/api";
import { buildBrain, litAt, readingTrail, readsNotes, type StepKind, type TrailStep } from "@/lib/brain";
import { chatStatus } from "@/lib/monitor-core";
import { cn } from "@/lib/utils";

export const NOTES_MAP_KEY = ["notes-map"] as const;
export const READINGS_KEY = ["notes-readings"] as const;
const REPLAY_MS = 1900;
const LIVE = "ao-vivo";

const STEP_COLOR: Record<StepKind, string> = {
  question: "#d4d4d8",
  memories: "#b9a7f5",
  compare: "#d4d4d8",
  choose: "#9cd6ff",
  links: "#9cd6ff",
  read: "#ffc46b",
  answer: "#f4f4f5",
};

const LEGEND = [
  { color: "#5b5e69", size: 6, text: "em repouso" },
  { color: "#b9a7f5", size: 9, text: "memória pessoal" },
  { color: "#9cd6ff", size: 9, text: "trecho escolhido" },
  { color: "#ffc46b", size: 12, text: "lida inteira" },
];

const seconds = (ms: number) => `${(ms / 1000).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} s`;
const clock = (at: string) => new Date(at).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });

function Trail({ steps, step, onPick }: { steps: TrailStep[]; step: number; onPick: (step: number) => void }) {
  return (
    <ol className="flex flex-col">
      {steps.map((item, i) => (
        <li key={`${item.kind}-${item.at}-${i}`}>
          <button
            type="button"
            aria-current={i === step ? "step" : undefined}
            onClick={() => onPick(i)}
            className={cn(
              "flex min-h-[54px] w-full items-start gap-3 rounded-[10px] px-2 py-2 text-left hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring",
              i === step && "bg-secondary",
              i > step && "opacity-45",
            )}
          >
            <span aria-hidden="true" className="mt-1.5 size-2 shrink-0 rounded-full" style={{ background: STEP_COLOR[item.kind] }} />
            <span className="min-w-0 flex-1">
              <span className="block truncate text-sm text-foreground">{item.title}</span>
              <span className="line-clamp-2 text-[12.5px] text-muted-foreground">{item.sub}</span>
            </span>
            <span className="mt-0.5 font-mono text-[11.5px] text-subtle-foreground">{seconds(item.at)}</span>
          </button>
        </li>
      ))}
    </ol>
  );
}

/** Memória viva: as notas do vault como uma esfera, acendendo na ordem em que o NICKEL as lê. */
export function MemoryMap() {
  const { state } = useEvents();
  const queryClient = useQueryClient();
  const map = useQuery({ queryKey: NOTES_MAP_KEY, queryFn: getNotesMap, staleTime: 60_000 });
  const readings = useQuery({ queryKey: READINGS_KEY, queryFn: () => getReadings() });
  const [selected, setSelected] = useState<string | null>(null); // null = acompanha a leitura mais recente
  const [step, setStep] = useState<number | null>(null); // null = a última etapa
  const [replaying, setReplaying] = useState(false);

  const active = chatStatus(state, 0).active;
  const current = useMemo(() => (state.runId ? state.timeline.filter((e) => e.run_id === state.runId) : []), [state.timeline, state.runId]);
  const liveNow = current.length > 0 && (active || readsNotes(current));
  const runId = selected ?? (liveNow ? state.runId : (readings.data?.[0]?.run_id ?? null));
  const live = runId !== null && runId === state.runId;
  const past = useQuery({ queryKey: ["run", runId], queryFn: () => getRun(runId as string), enabled: runId !== null && !live });
  const events = live ? current : (past.data ?? []);

  // Uma leitura terminou: a lista ganha uma linha, e o vault pode ter notas novas.
  const finished = !active && live;
  useEffect(() => {
    if (finished) void queryClient.invalidateQueries({ queryKey: READINGS_KEY });
  }, [finished, state.runId, queryClient]);
  const indexed = useMemo(() => state.timeline.filter((e) => e.kind === "index" && e.status === "updated").at(-1)?.id, [state.timeline]);
  useEffect(() => {
    if (indexed) void queryClient.invalidateQueries({ queryKey: NOTES_MAP_KEY });
  }, [indexed, queryClient]);

  const brain = useMemo(() => buildBrain(map.data ?? { notes: [], links: [] }), [map.data]);
  const pairs = useMemo(() => {
    const set = new Set<string>();
    for (const { a, b } of brain.edges) set.add(`${brain.nodes[a].ref}|${brain.nodes[b].ref}`).add(`${brain.nodes[b].ref}|${brain.nodes[a].ref}`);
    return set;
  }, [brain]);
  const steps = useMemo(() => readingTrail(events, (a, b) => pairs.has(`${a}|${b}`)), [events, pairs]);
  const shown = Math.min(step ?? steps.length - 1, steps.length - 1);
  const lit = useMemo(() => litAt(steps, shown), [steps, shown]);

  useEffect(() => {
    setStep(null);
    setReplaying(false);
  }, [runId]);
  useEffect(() => {
    if (!replaying) return;
    if (shown >= steps.length - 1) {
      setReplaying(false);
      setStep(null);
      return;
    }
    const timer = setTimeout(() => setStep(shown + 1), REPLAY_MS);
    return () => clearTimeout(timer);
  }, [replaying, shown, steps.length]);

  const memories = shown < 0 ? 0 : (events.find((e) => e.kind === "prompt")?.detail.memories?.length ?? 0);
  const running = replaying || (live && active);
  const question = String(events.find((e) => e.kind === "turn" && e.status === "start")?.detail.text ?? readings.data?.find((r) => r.run_id === runId)?.text ?? "");
  const status = replaying ? "Revendo a leitura" : live && active ? chatStatus(state, 0).text : steps.length ? `Leitura de ${clock(events[0].at)}` : "";
  const list = readings.data ?? [];

  if (map.isSuccess && !brain.nodes.length) {
    return (
      <div className={cn(CARD, "items-center justify-center py-20 text-center")}>
        <p className="text-base text-foreground">Nenhuma nota para mostrar.</p>
        <p className={HINT}>O mapa aparece quando o NICKEL tem acesso ao vault do Obsidian.</p>
        <Link to="/conectores" className={SECONDARY_BUTTON}>
          Ver conectores
        </Link>
      </div>
    );
  }

  return (
    <div className="flex flex-1 flex-col gap-4 xl:flex-row">
      <section aria-label="Mapa das notas" className="relative min-h-[420px] min-w-0 flex-[3] md:min-h-[640px]">
        <BrainCanvas
          scene={{ brain, steps, step: shown, lit, memories }}
          running={running}
          label={`${brain.nodes.length} notas e ${brain.edges.length} ligações em forma de esfera. As que o NICKEL leu acendem na ordem da leitura; a lista ao lado diz quais foram.`}
        />
        <ul aria-label="Legenda" className="pointer-events-none absolute inset-x-0 bottom-2 flex flex-wrap gap-x-5 gap-y-2 text-[12.5px] text-muted-foreground">
          {LEGEND.map((item) => (
            <li key={item.text} className="flex items-center gap-2">
              <span aria-hidden="true" className="rounded-full" style={{ background: item.color, width: item.size, height: item.size }} />
              {item.text}
            </li>
          ))}
        </ul>
      </section>

      <aside aria-label="Leitura" className="flex min-w-0 flex-col gap-3.5 xl:w-[340px]">
        <section className={CARD}>
          <h2 className={CARD_TITLE}>Pergunta</h2>
          <p className="line-clamp-4 text-base leading-snug text-pretty">{question || (steps.length ? "Leitura pedida fora do chat." : "Nenhuma leitura ainda.")}</p>
          {list.length > 1 ? (
            <Select value={selected ?? LIVE} onValueChange={(value) => setSelected(value === LIVE ? null : value)}>
              <SelectTrigger aria-label="Escolher a leitura" className="min-h-11 w-full md:min-h-9">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value={LIVE}>A mais recente</SelectItem>
                {list.map((item) => (
                  <SelectItem key={item.run_id} value={item.run_id}>
                    {clock(item.at)} · {clip(item.text || "fora do chat", 34)}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          ) : null}
        </section>
        <section className={cn(CARD, "flex-1 gap-1 px-2")}>
          <h2 className={cn(CARD_TITLE, "px-2 pb-1")}>Caminho da leitura</h2>
          {steps.length ? (
            <Trail
              steps={steps}
              step={shown}
              onPick={(i) => {
                setReplaying(false);
                setStep(i);
              }}
            />
          ) : (
            <p className={cn(HINT, "px-2")}>Pergunte algo que esteja nas suas notas, e o caminho aparece aqui enquanto ele lê.</p>
          )}
          <div className="mt-auto flex items-center justify-between gap-2 px-2 pt-3">
            <p role="status" className="text-[13px] text-muted-foreground">
              {status}
            </p>
            {steps.length > 1 && !(live && active) ? (
              <button
                type="button"
                className={SECONDARY_BUTTON}
                onClick={() => {
                  setReplaying(!replaying);
                  setStep(replaying ? null : 0);
                }}
              >
                <RotateCcwIcon aria-hidden="true" className="size-4" />
                {replaying ? "Parar" : "Rever"}
              </button>
            ) : null}
          </div>
        </section>
      </aside>
    </div>
  );
}
