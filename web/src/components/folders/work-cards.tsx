import { useEffect, useState, type FormEvent } from "react";
import { CheckIcon, FolderSearchIcon, Undo2Icon } from "lucide-react";
import { FILE_STATE, GROUP_COLOR, LOAD_COLOR, Lines, PRIMARY, PULSE } from "@/components/folders/shared";
import { CARD, CARD_TITLE, HINT, SECONDARY_BUTTON } from "@/components/monitor/shared";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { FolderDetail, FolderFile, FolderJob } from "@/lib/api";
import { AWAY } from "@/lib/device";
import { cn } from "@/lib/utils";

const thousands = (n: number) => (n / 1000).toLocaleString("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

/** Quanto do contexto do modelo cada parte ocupa. */
export function ContextMeter({ folder }: { folder: FolderDetail }) {
  const parts = Object.entries(folder.job?.loads ?? {}).filter(([, tokens]) => tokens > 0);
  const total = folder.context_window ?? 16384;
  const used = parts.reduce((sum, [, tokens]) => sum + tokens, 0);
  const working = folder.job?.status === "working";
  return (
    <section aria-label="O que o modelo está vendo" className={cn(CARD, "gap-2.5")}>
      <h2 className={CARD_TITLE}>{working || !parts.length ? "O que o modelo está vendo" : "Última leitura do modelo"}</h2>
      {parts.length ? (
        <>
          <p>
            <span className="text-2xl font-semibold tracking-tight">{thousands(used)} mil</span>{" "}
            <span className="text-[13px] text-subtle-foreground">de {thousands(total)} mil tokens</span>
          </p>
          <div aria-hidden="true" className="flex h-2.5 gap-0.5 overflow-hidden rounded-md bg-secondary">
            {parts.map(([name, tokens]) => (
              <span key={name} className="transition-[width] duration-500" style={{ width: `${(tokens / total) * 100}%`, background: LOAD_COLOR[name] }} />
            ))}
          </div>
          <ul className="flex flex-col gap-1.5 text-[12.5px] text-muted-foreground">
            {parts.map(([name, tokens]) => (
              <li key={name} className="flex items-center gap-2">
                <span aria-hidden="true" className="size-2 rounded-[3px]" style={{ background: LOAD_COLOR[name] }} />
                {name}
                <span className="ml-auto font-mono">{thousands(tokens)} mil</span>
              </li>
            ))}
          </ul>
        </>
      ) : (
        <p className={HINT}>Nada desta pasta. Os arquivos entram quando o trabalho começa.</p>
      )}
    </section>
  );
}

function Stages({ job }: { job: FolderJob }) {
  const done = job.status === "done";
  return (
    <ol aria-label="Etapas" className="mx-1.5 mb-1 flex gap-1">
      {job.stages.map((label, i) => {
        const current = !done && i === job.stage;
        return (
          <li
            key={label}
            aria-current={current ? "step" : undefined}
            className={cn("min-w-0 flex-auto truncate border-t-[3px] pt-2 text-[12.5px]", current ? "text-foreground" : "text-muted-foreground")}
            style={{ borderColor: current ? "var(--ice)" : done || i < job.stage ? "#4b6478" : "#2c2f37" }}
          >
            {label}
          </li>
        );
      })}
    </ol>
  );
}

function FileRow({ file, onUndo }: { file: FolderFile; onUndo?: () => void }) {
  const look = FILE_STATE[file.state];
  const active = file.state === "reading" || file.state === "writing";
  const folder = file.path.slice(0, -file.name.length);
  return (
    <li className={cn("flex min-h-[38px] items-center gap-2.5 rounded-[10px] pr-2 pl-6 transition-colors", look.row)}>
      <span className={cn("min-w-0 flex-1 truncate font-mono text-[13px]", file.state === "unread" || file.state === "missing" ? "text-subtle-foreground" : "text-foreground")} title={file.path}>
        {file.name}
        {folder ? <span className="text-subtle-foreground"> {folder.replace(/\/$/, "")}</span> : null}
      </span>
      {file.added ? <span className="font-mono text-xs text-[#86efac]">+{file.added}</span> : null}
      {file.removed ? <span className="font-mono text-xs text-destructive-foreground">−{file.removed}</span> : null}
      {onUndo ? (
        <button
          type="button"
          onClick={onUndo}
          aria-label={`Desfazer ${file.path}`}
          title="Desfazer só este arquivo"
          className="inline-flex size-9 items-center justify-center rounded-md text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring"
        >
          <Undo2Icon aria-hidden="true" className="size-4" />
        </button>
      ) : null}
      <span className={cn("flex min-w-24 items-center justify-end gap-2 text-[12.5px]", look.ink)}>
        {look.label}
        <span aria-hidden="true" className="size-2 rounded-full" style={{ background: look.dot, ...(active ? PULSE : {}) }} />
      </span>
    </li>
  );
}

/** Arquivos por papel (contexto, trilha, código), o estado de cada um e as últimas ações. */
export function FilesCard({ folder, onUndo }: { folder: FolderDetail; onUndo: (path: string) => void }) {
  const { job } = folder;
  const files = folder.groups.flatMap((group) => group.files);
  const count = (...states: string[]) => files.filter((file) => states.includes(file.state)).length;
  const summary = [
    [count("seen", "reading"), "no contexto"],
    [count("new"), "novo", "novos"],
    [count("changed", "writing"), "alterado", "alterados"],
  ]
    .filter(([n]) => n)
    .map(([n, one, many]) => `${n} ${n === 1 ? one : (many ?? one)}`)
    .join(" · ");
  return (
    <section aria-label="Arquivos" className={cn(CARD, "flex-[2_1_390px] gap-1 px-2.5")}>
      {job?.kind === "work" ? <Stages job={job} /> : null}
      {folder.groups.map((group) => (
        <div key={group.id}>
          <h2 className="flex items-baseline gap-2 px-2 pt-3 pb-1 text-[13.5px] font-semibold">
            <span aria-hidden="true" className="size-2 rounded-[3px]" style={{ background: GROUP_COLOR[group.id] }} />
            {group.label}
          </h2>
          {group.files.length ? (
            <ul aria-label={group.label}>
              {group.files.map((file) => (
                <FileRow key={file.path} file={file} onUndo={job?.can_undo && (file.state === "new" || file.state === "changed") ? () => onUndo(file.path) : undefined} />
              ))}
            </ul>
          ) : (
            <p className={cn(HINT, "pl-6")}>Nenhum arquivo aberto ainda.</p>
          )}
        </div>
      ))}
      <div className="mx-2 mt-auto pt-3 text-[12.5px] text-muted-foreground">
        {job?.acts.length ? (
          <ol aria-label="Últimas ações" className="mb-2.5 border-y border-border-soft py-2.5">
            {job.acts.slice(0, 4).map((act, i) => (
              <li key={`${act.at}-${i}`} className="flex min-h-7 items-center gap-3">
                <span className="font-mono text-subtle-foreground">{act.at}</span>
                <span className="shrink-0">{act.verb}</span>
                <span className="min-w-0 truncate font-mono text-foreground">{act.path}</span>
              </li>
            ))}
          </ol>
        ) : null}
        {summary}
      </div>
    </section>
  );
}

const NOW_TITLE = { read: "Lendo agora", write: "Escrevendo agora", draft: "Escrevendo agora", test: "Testando agora" } as const;
const NOW_HINT = {
  read: "Leitura, nada muda no arquivo.",
  write: "Cópia do que havia antes guardada.",
  draft: "Rascunho, ainda sem arquivo.",
  test: "Rodando dentro da pasta.",
} as const;

/** O arquivo aberto neste momento, com o texto entrando conforme o modelo escreve. */
export function NowCard({ job, onReveal }: { job: FolderJob; onReveal: (path: string) => void }) {
  const { now } = job;
  if (!now) {
    return (
      <section aria-label="Agora" className={cn(CARD, "flex-1")}>
        <h2 className={CARD_TITLE}>{job.pausing ? "Pausando" : "Pensando no próximo passo"}</h2>
        <p className={HINT}>{job.pausing ? "Terminando o que não pode parar no meio." : "O texto aparece aqui quando ele abrir ou escrever um arquivo."}</p>
      </section>
    );
  }
  return (
    <section aria-label="Agora" className={cn(CARD, "flex-1")}>
      <div>
        <h2 className={CARD_TITLE}>{job.pausing ? "Pausando" : NOW_TITLE[now.kind]}</h2>
        <p className="mt-1 truncate font-mono text-sm" title={now.path}>
          {now.path}
        </p>
      </div>
      <Lines lines={now.lines} label={`Trecho de ${now.path}`} className="max-h-[560px] min-h-[220px] flex-1" />
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn(HINT, "flex-1")}>{now.kind === "write" && now.busy ? "Chegando do modelo, ainda não gravado." : NOW_HINT[now.kind]}</span>
        {!AWAY && (now.kind === "read" || (now.kind === "write" && !now.busy)) ? (
          <button type="button" className={SECONDARY_BUTTON} onClick={() => onReveal(now.path)}>
            <FolderSearchIcon aria-hidden="true" className="size-4" />
            Mostrar na pasta
          </button>
        ) : null}
      </div>
    </section>
  );
}

/** Dependências mudaram depois que o contexto foi escrito. */
export function StaleCard({ stale, busy, onUpdate }: { stale: NonNullable<FolderDetail["stale"]>; busy: boolean; onUpdate: () => void }) {
  return (
    <section aria-label="Contexto fora de sincronia" className={CARD}>
      <div>
        <h2 className={CARD_TITLE}>Contexto fora de sincronia</h2>
        <p className="mt-1 font-mono text-sm">
          {stale.path} · {stale.written}
        </p>
      </div>
      <Lines lines={stale.lines} label="O que mudou no projeto" className="max-h-72" />
      <div className="flex flex-wrap items-center gap-2">
        <span className={cn(HINT, "flex-1")}>O projeto mudou depois do arquivo de contexto.</span>
        <button type="button" disabled={busy} className={SECONDARY_BUTTON} onClick={onUpdate}>
          Atualizar contexto
        </button>
      </div>
    </section>
  );
}

export function PlanCard({ job }: { job: FolderJob }) {
  if (!job.tasks.length) return null;
  const done = job.tasks.filter((task) => task.done).length;
  const current = job.status === "working" ? job.tasks.findIndex((task) => !task.done) : -1;
  return (
    <section aria-label="Plano" className={cn(CARD, "gap-1.5")}>
      <div className="flex items-start gap-3">
        <h2 className={cn(CARD_TITLE, "flex-1")}>{job.title || "Plano"}</h2>
        <span className="font-mono text-[12.5px] text-muted-foreground">
          {done} de {job.tasks.length}
        </span>
      </div>
      <ol>
        {job.tasks.map((task, i) => (
          <li key={i} className={cn("flex min-h-[34px] items-start gap-2.5 py-1.5 text-[13.5px]", task.done ? "text-muted-foreground" : i === current ? "text-foreground" : "text-subtle-foreground")}>
            <span
              aria-hidden="true"
              className="mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-full border-[1.6px]"
              style={task.done ? { background: "var(--success)", borderColor: "var(--success)" } : { borderColor: i === current ? "var(--phase-tool)" : "#5b5e69" }}
            >
              {task.done ? <CheckIcon className="size-3 text-background" strokeWidth={3.5} /> : null}
            </span>
            <span className="min-w-0 flex-1 break-words">
              {task.text}
              <span className="sr-only">{task.done ? " (feita)" : ""}</span>
            </span>
            {i === current ? <span className={HINT}>em andamento</span> : null}
          </li>
        ))}
      </ol>
    </section>
  );
}

/** Pedido novo para a pasta. */
export function RequestCard({ busy, onSend }: { busy: boolean; onSend: (request: string) => void }) {
  const [text, setText] = useState("");
  const [sent, setSent] = useState(false);
  useEffect(() => {
    if (!busy) setSent(false);
  }, [busy]);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!text.trim()) return;
    setSent(true);
    onSend(text.trim());
  };
  return (
    <form onSubmit={submit} className={cn(CARD, "flex-row flex-wrap items-end")}>
      <label className="flex min-w-60 flex-1 flex-col gap-2">
        <span className={CARD_TITLE}>O que fazer nesta pasta?</span>
        <Textarea
          value={text}
          onChange={(e) => setText(e.currentTarget.value)}
          rows={2}
          maxLength={2000}
          placeholder="Ex.: na tela de playlists, mostrar quantas faixas cada uma tem"
          className="min-h-16 resize-y rounded-xl md:text-sm"
        />
      </label>
      <Button type="submit" disabled={!text.trim() || busy || sent} className={PRIMARY}>
        Planejar
      </Button>
    </form>
  );
}
