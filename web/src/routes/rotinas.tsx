import { useState, type FormEvent } from "react";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarClockIcon, PencilIcon, PlayIcon, Trash2Icon } from "lucide-react";
import { Link } from "react-router";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { ROUTINES_KEY, useRoutines } from "@/hooks/use-shell-data";
import {
  ApiError,
  createRoutine,
  deleteRoutine,
  runRoutine,
  updateRoutine,
  type Routine,
  type RoutineDraft,
} from "@/lib/api";
import { chatPath } from "@/lib/conversa-prefs";
import { whenLabel } from "@/lib/format-when";
import { cn } from "@/lib/utils";

const DAYS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];
const EMPTY: RoutineDraft = { title: "", prompt: "", time: "08:00", days: "0123456", speak: false };

/** Modelos prontos: só preenchem o formulário. */
const TEMPLATES: RoutineDraft[] = [
  {
    title: "Briefing diário",
    prompt:
      "Liste meus lembretes de hoje e de amanhã em ordem de horário. Se a agenda estiver conectada, inclua os compromissos de hoje. Termine com o que é mais urgente.",
    time: "08:00",
    days: "0123456",
    speak: true,
  },
  {
    title: "Notícias de tecnologia",
    prompt: "Pesquise na internet as notícias de tecnologia das últimas 24 horas. Escolha as 5 mais importantes, com uma linha e o link de cada uma.",
    time: "18:30",
    days: "01234",
    speak: false,
  },
  {
    title: "Revisão da semana",
    prompt: "Procure nas minhas notas o que está em andamento nos meus projetos e resuma, por projeto, o próximo passo.",
    time: "19:00",
    days: "6",
    speak: false,
  },
];

const FIELD = "flex min-w-0 flex-col gap-1.5";
const LABEL = "text-[13px] text-muted-foreground";
const CONTROL = "min-h-11 md:min-h-10";
const message = (error: unknown) => (error instanceof Error ? error.message : String(error));

export function daysLabel(days: string): string {
  if (days === "0123456") return "todo dia";
  if (days === "01234") return "dias úteis";
  if (days === "56") return "fim de semana";
  return [...days].map((day) => DAYS[Number(day)].toLowerCase()).join(", ");
}

function RoutineForm({ start, id, onDone }: { start: RoutineDraft; id: number | null; onDone: () => void }) {
  const queryClient = useQueryClient();
  const [draft, setDraft] = useState(start);
  const [error, setError] = useState<string | null>(null);
  const set = (change: Partial<RoutineDraft>) => setDraft((current) => ({ ...current, ...change }));

  const save = useMutation({
    mutationFn: () => (id === null ? createRoutine(draft) : updateRoutine(id, draft)),
    onSuccess: () => {
      toast.success(id === null ? "Rotina criada." : "Rotina salva.");
      void queryClient.invalidateQueries({ queryKey: ROUTINES_KEY });
      onDone();
    },
    onError: (err) => {
      if (err instanceof ApiError && err.status === 422) setError(err.message);
      else toast.error(`Falha ao salvar a rotina: ${message(err)}`);
    },
  });

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    save.mutate();
  };

  const toggleDay = (day: string) =>
    set({ days: draft.days.includes(day) ? draft.days.replace(day, "") : [...draft.days, day].sort().join("") });

  return (
    <Card className="gap-3 rounded-xl border-border-soft p-4 shadow-none">
      <form onSubmit={submit} noValidate className="flex flex-col gap-3" aria-label={id === null ? "Nova rotina" : "Editar rotina"}>
        <div className="grid gap-3 md:grid-cols-[1fr_9rem]">
          <div className={FIELD}>
            <label htmlFor="rot-title" className={LABEL}>
              Nome
            </label>
            <Input id="rot-title" value={draft.title} maxLength={80} onChange={(e) => set({ title: e.target.value })} className={CONTROL} />
          </div>
          <div className={FIELD}>
            <label htmlFor="rot-time" className={LABEL}>
              Hora
            </label>
            <Input id="rot-time" type="time" value={draft.time} onChange={(e) => set({ time: e.target.value })} className={cn(CONTROL, "font-mono")} />
          </div>
        </div>
        <div className={FIELD}>
          <label htmlFor="rot-prompt" className={LABEL}>
            O que o NICKEL deve fazer
          </label>
          <Textarea
            id="rot-prompt"
            value={draft.prompt}
            maxLength={2000}
            rows={3}
            onChange={(e) => set({ prompt: e.target.value })}
            placeholder="Escreva como se estivesse pedindo na conversa"
          />
        </div>
        <fieldset className="flex flex-wrap items-center gap-1.5">
          <legend className={cn(LABEL, "mb-1.5")}>Dias</legend>
          {DAYS.map((label, index) => {
            const on = draft.days.includes(String(index));
            return (
              <button
                key={label}
                type="button"
                aria-pressed={on}
                onClick={() => toggleDay(String(index))}
                className={cn(
                  "min-h-11 rounded-full border px-3.5 text-[12.5px] outline-none focus-visible:ring-[3px] focus-visible:ring-ring/30 md:min-h-9",
                  on ? "border-[#2e3a47] bg-accent text-accent-foreground" : "border-input text-muted-foreground hover:bg-muted",
                )}
              >
                {label}
              </button>
            );
          })}
        </fieldset>
        <label className="flex min-h-11 items-center gap-2.5 text-[13px] text-muted-foreground md:min-h-8">
          <input type="checkbox" checked={draft.speak} onChange={(e) => set({ speak: e.target.checked })} className="size-4 accent-[var(--ice)]" />
          Falar o resultado em voz alta
        </label>
        {error ? (
          <p role="alert" className="text-xs text-destructive-foreground">
            {error}
          </p>
        ) : null}
        <div className="flex gap-2">
          <Button type="submit" disabled={save.isPending} className="min-h-11 rounded-[10px] px-5 md:min-h-10">
            {id === null ? "Criar rotina" : "Salvar"}
          </Button>
          <Button type="button" variant="ghost" onClick={onDone} className="min-h-11 md:min-h-10">
            Cancelar
          </Button>
        </div>
      </form>
    </Card>
  );
}

function lastRun(routine: Routine): string | null {
  if (routine.last_status === "done") return `última vez ${whenLabel(routine.last_run)}`;
  if (routine.last_status === "retry") return "tentando de novo a cada 10 min";
  return routine.last_status === "error" ? "a última vez falhou" : null;
}

function RoutineRow({ routine, onEdit }: { routine: Routine; onEdit: () => void }) {
  const queryClient = useQueryClient();
  const refresh = () => void queryClient.invalidateQueries({ queryKey: ROUTINES_KEY });
  const toggle = useMutation({
    mutationFn: () => updateRoutine(routine.id, { enabled: !routine.enabled }),
    onError: (err) => toast.error(`Falha ao mudar a rotina: ${message(err)}`),
    onSettled: refresh,
  });
  const remove = useMutation({
    mutationFn: () => deleteRoutine(routine.id),
    onSuccess: () =>
      toast.success("Rotina apagada.", {
        action: {
          label: "Desfazer",
          onClick: () => void createRoutine(routine).then(refresh, (err) => toast.error(`Falha ao recriar: ${message(err)}`)),
        },
      }),
    onError: (err) => toast.error(`Falha ao apagar: ${message(err)}`),
    onSettled: refresh,
  });
  const run = useMutation({
    mutationFn: () => runRoutine(routine.id),
    onSuccess: () => toast.success(`“${routine.title}” começou. O aviso aparece quando terminar.`),
    onError: (err) => toast.error(`Falha ao rodar: ${message(err)}`),
  });
  const last = lastRun(routine);

  return (
    <li className="flex flex-wrap items-start gap-x-3 gap-y-2 border-b border-border-soft px-4 py-3 last:border-b-0">
      <span className={cn("w-14 shrink-0 pt-0.5 font-mono text-sm", routine.enabled ? "text-ring" : "text-subtle-foreground")}>{routine.time}</span>
      <div className="min-w-0 flex-1 basis-56">
        <p className="text-sm text-foreground">
          {routine.title} <span className="text-xs text-subtle-foreground">· {daysLabel(routine.days)}</span>
        </p>
        <p className="line-clamp-2 text-xs text-muted-foreground">{routine.prompt}</p>
        <p className="mt-1 text-xs text-subtle-foreground">
          {routine.next_run ? `próxima ${whenLabel(routine.next_run)}` : "pausada"}
          {last ? ` · ${last}` : ""}
          {routine.chat ? (
            <>
              {" · "}
              <Link to={chatPath(routine.chat)} className="text-ice underline-offset-2 hover:underline">
                ver resultados
              </Link>
            </>
          ) : null}
        </p>
        {routine.last_status === "error" || routine.last_status === "retry" ? (
          <p className="mt-1 text-xs text-warning-foreground">{routine.last_detail}</p>
        ) : null}
      </div>
      <div className="flex shrink-0 items-center gap-0.5 text-muted-foreground">
        <Button variant="ghost" size="sm" disabled={toggle.isPending} onClick={() => toggle.mutate()} className="min-h-11 md:min-h-9">
          {routine.enabled ? "Pausar" : "Ativar"}
        </Button>
        {(
          [
            ["Rodar agora", PlayIcon, () => run.mutate(), run.isPending],
            ["Editar", PencilIcon, onEdit, false],
            ["Apagar", Trash2Icon, () => remove.mutate(), remove.isPending],
          ] as const
        ).map(([label, Icon, onClick, busy]) => (
          <Button
            key={label}
            variant="ghost"
            size="icon"
            aria-label={`${label} ${routine.title}`}
            title={label}
            disabled={busy}
            onClick={onClick}
            className="size-11 md:size-9"
          >
            <Icon aria-hidden="true" />
          </Button>
        ))}
      </div>
    </li>
  );
}

export default function Rotinas() {
  const { data: routines, isError } = useRoutines();
  const [form, setForm] = useState<{ key: string; id: number | null; start: RoutineDraft } | null>(null);
  const open = (start: RoutineDraft, id: number | null = null) => setForm({ key: `${id}-${start.title}`, id, start });
  const free = TEMPLATES.filter((template) => !routines?.some((routine) => routine.title === template.title));

  return (
    <section className="mx-auto flex w-full max-w-4xl flex-col gap-4 p-4 md:p-6">
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <h1 className="text-xl font-semibold tracking-tight">Rotinas</h1>
        <p className="min-w-0 flex-1 text-xs text-subtle-foreground">pedidos que o NICKEL faz sozinho; ele liga o modelo e desliga ao terminar</p>
        <Button onClick={() => open(EMPTY)} className="min-h-11 rounded-[10px] md:min-h-9">
          Nova rotina
        </Button>
      </header>

      {form ? <RoutineForm key={form.key} start={form.start} id={form.id} onDone={() => setForm(null)} /> : null}

      <Card className="gap-0 overflow-hidden rounded-xl border-border-soft p-0 shadow-none">
        {isError ? (
          <p className="p-4 text-sm text-destructive-foreground">Não foi possível carregar as rotinas.</p>
        ) : routines && !routines.length ? (
          <div className="flex flex-col items-center gap-2 p-8 text-center text-sm text-muted-foreground">
            <CalendarClockIcon className="size-5 text-subtle-foreground" aria-hidden="true" />
            Nenhuma rotina ainda. Comece por um modelo abaixo.
          </div>
        ) : (
          <ul aria-label="Rotinas">
            {routines?.map((routine) => (
              <RoutineRow key={routine.id} routine={routine} onEdit={() => open(routine, routine.id)} />
            ))}
          </ul>
        )}
      </Card>

      {routines && free.length ? (
        <div className="flex flex-col gap-2">
          <h2 className="text-[13px] text-muted-foreground">Modelos</h2>
          <div className="grid gap-2 md:grid-cols-3">
            {free.map((template) => (
              <button
                key={template.title}
                type="button"
                onClick={() => open(template)}
                className="flex flex-col gap-1 rounded-xl border border-border-soft bg-card p-3.5 text-left outline-none hover:bg-muted focus-visible:ring-[3px] focus-visible:ring-ring/30"
              >
                <span className="text-sm text-foreground">{template.title}</span>
                <span className="font-mono text-[11.5px] text-subtle-foreground">
                  {template.time} · {daysLabel(template.days)}
                </span>
                <span className="line-clamp-3 text-xs text-muted-foreground">{template.prompt}</span>
              </button>
            ))}
          </div>
        </div>
      ) : null}
    </section>
  );
}
