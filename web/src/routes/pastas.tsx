import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FolderIcon, PlusIcon, Settings2Icon, Undo2Icon } from "lucide-react";
import { toast } from "sonner";
import { ConnectDialog } from "@/components/folders/connect-dialog";
import { FolderOptions } from "@/components/folders/folder-options";
import { ProposalCard } from "@/components/folders/proposal-card";
import { PRIMARY, PULSE, errorText } from "@/components/folders/shared";
import { ContextMeter, FilesCard, NowCard, PlanCard, RequestCard, StaleCard } from "@/components/folders/work-cards";
import { CARD, HINT, SECONDARY_BUTTON } from "@/components/monitor/shared";
import { Button } from "@/components/ui/button";
import { FOLDERS_KEY, useFolders } from "@/hooks/use-shell-data";
import { folderAction, getFolder, revealFile, type FolderAction, type FolderDetail, type FolderJob, type FolderSummary } from "@/lib/api";
import { AWAY } from "@/lib/device";
import { cn } from "@/lib/utils";

const WORKING_MS = 1000;
const RESTING_MS = 15_000;

const CONTEXT_FILES = [
  ["product.md", "o que é e para quem"],
  ["tech-stack.md", "linguagens, bibliotecas e versões"],
  ["workflow.md", "como testar e entregar"],
  ["tracks.md", "trabalhos em andamento"],
];

const STATUS: Record<FolderSummary["status"], { label: string; dot: string }> = {
  working: { label: "trabalhando agora", dot: "var(--ice)" },
  proposal: { label: "esperando você", dot: "var(--warning)" },
  paused: { label: "pausada", dot: "var(--phase-tool)" },
  idle: { label: "", dot: "#5b5e69" },
};

function FolderButton({ folder, selected, stale, onPick }: { folder: FolderSummary; selected: boolean; stale: boolean; onPick: () => void }) {
  const look = STATUS[folder.status];
  const info = !folder.reachable
    ? "não encontrada"
    : [folder.mode === "write" ? "Lê e escreve" : "Só leitura", look.label || (!folder.has_context ? "sem contexto" : stale ? "contexto desatualizado" : "")].filter(Boolean).join(" · ");
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onPick}
      className="flex flex-col gap-1 rounded-[14px] border border-border-soft bg-card px-3.5 py-3 text-left hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring aria-pressed:border-[#4b6478] aria-pressed:bg-secondary"
    >
      <span className="flex w-full items-center gap-2.5">
        <FolderIcon aria-hidden="true" className="size-[18px] shrink-0" strokeWidth={1.7} />
        <span className="min-w-0 truncate font-medium">{folder.name}</span>
        <span
          aria-hidden="true"
          className="ml-auto size-2 shrink-0 rounded-full"
          style={{ background: folder.reachable ? (stale && folder.status === "idle" ? "var(--warning)" : look.dot) : "var(--destructive)", ...(folder.status === "working" ? PULSE : {}) }}
        />
      </span>
      <span className="truncate font-mono text-[11.5px] text-subtle-foreground" title={folder.path}>
        {folder.path}
      </span>
      <span className="text-[12.5px] text-muted-foreground">{info}</span>
    </button>
  );
}

const VERB = { read: "Lendo", write: "Escrevendo", draft: "Escrevendo", test: "Testando" } as const;

function statusText(job: FolderJob | null): string {
  if (!job) return "Parada";
  if (job.status === "working") {
    if (job.pausing) return "Pausando";
    return job.now ? `${VERB[job.now.kind]} ${job.now.kind === "test" ? "" : job.now.path.slice(job.now.path.lastIndexOf("/") + 1)}`.trim() : "Pensando";
  }
  return job.status === "proposal" ? "Esperando sua aprovação" : job.status === "paused" ? "Pausado" : "Parada";
}

/** Como terminou o último trabalho, e o que dá para fazer com ele. */
function OutcomeCard({ job, busy, act }: { job: FolderJob; busy: boolean; act: (action: FolderAction) => void }) {
  const paused = job.status === "paused";
  const bad = job.status === "failed" || (paused && job.note !== "Pausado por você.");
  return (
    <section aria-label="Último trabalho" className={cn(CARD, "flex-row flex-wrap items-center", bad && "border-warning/30")}>
      <div className="min-w-60 flex-1">
        <p className="text-sm font-semibold">{job.title || job.request}</p>
        <p className={cn("mt-0.5 text-[13px] whitespace-pre-wrap", bad ? "text-warning-foreground" : "text-muted-foreground")}>{job.note}</p>
      </div>
      {job.can_undo ? (
        <button type="button" disabled={busy} className={SECONDARY_BUTTON} onClick={() => act("undo")}>
          <Undo2Icon aria-hidden="true" className="size-4" />
          Desfazer tudo
        </button>
      ) : null}
      {paused ? (
        <Button type="button" disabled={busy} onClick={() => act("resume")} className={PRIMARY}>
          Continuar
        </Button>
      ) : null}
    </section>
  );
}

function NoContext({ folder, busy, onPropose }: { folder: FolderDetail; busy: boolean; onPropose: () => void }) {
  const failed = folder.job?.status === "failed" ? folder.job.note : null;
  return (
    <section aria-label="Sem contexto" className={cn(CARD, "flex-[4_1_480px] items-center justify-center gap-6 px-8 py-12 text-center")}>
      <div className="max-w-[460px]">
        <h2 className="text-2xl font-semibold tracking-tight text-balance">Esta pasta ainda não tem contexto</h2>
        <p className="mt-2.5 text-pretty text-muted-foreground">O NICKEL lê o projeto e propõe quatro arquivos. Nada é gravado antes de você aprovar.</p>
      </div>
      <ul className="w-full max-w-[460px] text-left">
        {CONTEXT_FILES.map(([name, what]) => (
          <li key={name} className="flex min-h-11 items-center gap-3.5 border-b border-border-soft last:border-0">
            <span className="w-[130px] font-mono text-[13px]">{name}</span>
            <span className="text-muted-foreground">{what}</span>
          </li>
        ))}
      </ul>
      {failed ? (
        <p role="alert" className="text-[13px] text-warning-foreground">
          {failed}
        </p>
      ) : null}
      <Button type="button" size="lg" disabled={busy} onClick={onPropose} className={PRIMARY}>
        Propor contexto
      </Button>
    </section>
  );
}

function Working({ folder, busy, act }: { folder: FolderDetail; busy: boolean; act: (action: FolderAction, body?: Record<string, unknown>) => void }) {
  const { job, stale } = folder;
  const working = job?.status === "working";
  const reveal = (path: string) => revealFile(folder.id, path).catch((error) => toast.error(errorText(error)));
  return (
    <>
      <FilesCard folder={folder} onUndo={(path) => act("undo", { path })} />
      <div className="flex min-w-0 flex-[2_1_390px] flex-col gap-3.5">
        {working ? (
          <NowCard job={job} onReveal={reveal} />
        ) : (
          <>
            {folder.mode === "write" && job?.status !== "paused" ? (
              <RequestCard busy={busy} onSend={(request) => act("work", { request })} />
            ) : job?.status !== "paused" ? (
              <section className={CARD}>
                <p className={HINT}>Esta pasta está só para leitura. Libere a escrita nas opções para pedir um trabalho.</p>
              </section>
            ) : null}
            {job && job.note && job.kind === "work" ? <OutcomeCard job={job} busy={busy} act={act} /> : null}
            {stale ? <StaleCard stale={stale} busy={busy} onUpdate={() => act("context")} /> : null}
          </>
        )}
        {job ? <PlanCard job={job} /> : null}
      </div>
    </>
  );
}

/** Pastas conectadas: contexto, plano e o trabalho do NICKEL, arquivo por arquivo, em tempo real. */
export default function Pastas() {
  const queryClient = useQueryClient();
  const { data: folders, isError } = useFolders();
  const [picked, setPicked] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [options, setOptions] = useState(false);
  const current = folders?.find((f) => f.id === picked) ?? folders?.find((f) => f.status !== "idle") ?? folders?.[0];
  const key = [...FOLDERS_KEY, current?.id];
  const detail = useQuery({
    queryKey: key,
    queryFn: () => getFolder(current!.id),
    enabled: Boolean(current),
    refetchInterval: (query) => (query.state.data?.job?.status === "working" ? WORKING_MS : RESTING_MS),
  });
  const run = useMutation({
    mutationFn: ({ action, body }: { action: FolderAction; body?: Record<string, unknown> }) => folderAction(current!.id, action, body),
    onSuccess: (state) => queryClient.setQueryData(key, state),
    onError: (error) => toast.error(errorText(error)),
    onSettled: () => queryClient.invalidateQueries({ queryKey: FOLDERS_KEY }),
  });
  const act = (action: FolderAction, body?: Record<string, unknown>) => run.mutate({ action, body });

  const folder = detail.data;
  const job = folder?.job ?? null;
  const working = job?.status === "working";
  const other = folders?.find((f) => f.status === "working" && f.id !== current?.id);
  const busy = run.isPending || Boolean(other);
  const newContext = working && job.kind === "context" && !folder?.has_context;

  return (
    <section aria-label="Pastas" className="flex min-h-[calc(100svh-53px)] w-full flex-col gap-4 px-4 py-6 md:min-h-svh md:px-8">
      <header className="flex flex-wrap items-center gap-3">
        <h1 className="text-2xl font-semibold tracking-tight">Pastas</h1>
        {folder ? (
          <span role="status" className="inline-flex max-w-full items-center gap-2 rounded-full border border-border bg-card px-3 py-1 text-[12.5px]">
            <span aria-hidden="true" className="size-2 shrink-0 rounded-full" style={{ background: STATUS[folder.status].dot, ...(working ? PULSE : {}) }} />
            <span className="truncate">{statusText(job)}</span>
          </span>
        ) : null}
        <div className="ml-auto flex flex-wrap gap-2">
          {working ? (
            <Button type="button" variant="outline" disabled={busy || job.pausing} onClick={() => act("pause")} className={PRIMARY}>
              {job.kind === "work" && job.stage >= 3 ? "Pausar trabalho" : "Interromper"}
            </Button>
          ) : null}
          {folder && !AWAY && !working ? (
            <Button type="button" variant="outline" onClick={() => setOptions(true)} className={PRIMARY}>
              <Settings2Icon aria-hidden="true" />
              Opções
            </Button>
          ) : null}
          {!AWAY ? (
            <Button type="button" variant={folders?.length ? "outline" : "default"} onClick={() => setConnecting(true)} className={PRIMARY}>
              <PlusIcon aria-hidden="true" />
              Conectar pasta
            </Button>
          ) : null}
        </div>
      </header>

      {isError ? (
        <p className="text-sm text-destructive-foreground">Não foi possível carregar as pastas.</p>
      ) : folders && !folders.length ? (
        <div className={cn(CARD, "flex-1 items-center justify-center px-8 py-16 text-center")}>
          <FolderIcon aria-hidden="true" className="size-7 text-subtle-foreground" strokeWidth={1.5} />
          <h2 className="text-xl font-semibold tracking-tight">Nenhuma pasta conectada</h2>
          <p className="max-w-md text-pretty text-muted-foreground">
            {AWAY
              ? "Conecte uma pasta no PC onde o NICKEL roda. Daqui você acompanha e pede trabalhos."
              : "Conecte a pasta de um projeto. O NICKEL escreve o contexto, planeja o que você pedir e mostra cada arquivo que abre ou muda."}
          </p>
        </div>
      ) : (
        <div className="flex flex-1 flex-wrap items-stretch gap-3.5">
          <div className="flex max-w-full flex-[1_1_250px] flex-col gap-3.5">
            <div role="group" aria-label="Pastas conectadas" className="flex flex-col gap-2">
              {folders?.map((item) => (
                <FolderButton
                  key={item.id}
                  folder={item.id === folder?.id ? { ...item, ...folder } : item}
                  selected={item.id === current?.id}
                  stale={item.id === folder?.id && Boolean(folder.stale)}
                  onPick={() => setPicked(item.id)}
                />
              ))}
            </div>
            {other ? <p className={HINT}>O NICKEL está trabalhando em {other.name}. Espere terminar para pedir algo aqui.</p> : null}
            {folder ? (
              <div className="mt-auto">
                <ContextMeter folder={folder} />
              </div>
            ) : null}
          </div>
          {!folder ? null : !folder.reachable ? (
            <section className={cn(CARD, "flex-[4_1_480px] items-center justify-center text-center")}>
              <h2 className="text-lg font-semibold">Esta pasta não foi encontrada</h2>
              <p className={HINT}>Ela foi movida ou apagada, ou o disco está desconectado.</p>
            </section>
          ) : job?.status === "proposal" ? (
            <ProposalCard key={job.id} job={job} busy={busy} readOnly={folder.mode === "read"} onApprove={(files) => act("approve", { files })} onReject={() => act("reject")} />
          ) : folder.has_context || newContext ? (
            <Working folder={folder} busy={busy} act={act} />
          ) : (
            <NoContext folder={folder} busy={busy} onPropose={() => act("context")} />
          )}
        </div>
      )}

      <ConnectDialog
        open={connecting}
        onClose={() => setConnecting(false)}
        onConnected={(id) => {
          setConnecting(false);
          setPicked(id);
        }}
      />
      {folder && options ? (
        <FolderOptions
          key={folder.id}
          folder={folder}
          open
          onClose={() => setOptions(false)}
          onGone={() => {
            setOptions(false);
            setPicked(null);
          }}
        />
      ) : null}
    </section>
  );
}
