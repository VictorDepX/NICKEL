import { useState } from "react";
import { PRIMARY } from "@/components/folders/shared";
import { CARD, CARD_TITLE, HINT } from "@/components/monitor/shared";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import type { FolderJob } from "@/lib/api";
import { cn } from "@/lib/utils";

const fileName = (path: string) => path.slice(path.lastIndexOf("/") + 1);

/** O que o NICKEL quer gravar, para ler, corrigir e aprovar. */
export function ProposalCard({
  job,
  busy,
  readOnly,
  onApprove,
  onReject,
}: {
  job: FolderJob;
  busy: boolean;
  /** Um plano não pode ser aprovado numa pasta só de leitura. */
  readOnly: boolean;
  onApprove: (files: Record<string, string>) => void;
  onReject: () => void;
}) {
  const paths = Object.keys(job.proposal);
  const [current, setCurrent] = useState(paths[0]);
  const [texts, setTexts] = useState(job.proposal);
  const work = job.kind === "work";
  return (
    <section aria-label="Proposta" className={cn(CARD, "flex-[4_1_480px] gap-4 border-warning/30")}>
      <div>
        <h2 className={cn(CARD_TITLE, "text-base")}>{work ? job.title : "Contexto proposto"}</h2>
        <p className={cn(HINT, "mt-1")}>
          {work
            ? "Leia a especificação e o plano. Ao aprovar, o NICKEL faz as tarefas do plano, uma de cada vez, e muda os arquivos."
            : "Confira se está certo: o NICKEL lê estes arquivos antes de cada trabalho. Nada foi gravado ainda."}
        </p>
      </div>
      <div role="group" aria-label="Arquivos da proposta" className="flex flex-wrap gap-1.5">
        {paths.map((path) => (
          <button
            key={path}
            type="button"
            aria-pressed={path === current}
            title={path}
            onClick={() => setCurrent(path)}
            className="min-h-11 rounded-lg border border-border-soft px-3 font-mono text-[12.5px] text-muted-foreground hover:text-foreground focus-visible:outline-2 focus-visible:outline-ring aria-pressed:border-[#4b6478] aria-pressed:bg-secondary aria-pressed:text-foreground md:min-h-9"
          >
            {fileName(path)}
          </button>
        ))}
      </div>
      <Textarea
        aria-label={`Texto de ${fileName(current)}`}
        value={texts[current] ?? ""}
        onChange={(e) => {
          const { value } = e.currentTarget;
          setTexts((prev) => ({ ...prev, [current]: value }));
        }}
        spellCheck={false}
        className="min-h-[340px] flex-1 resize-y rounded-xl border-border-soft bg-black font-mono text-[13px] leading-relaxed md:text-[13px]"
      />
      <div className="flex flex-wrap items-center gap-2">
        {work && readOnly ? <p className="flex-1 text-[13px] text-warning-foreground">Libere a escrita nas opções da pasta para aprovar.</p> : <span className="flex-1" />}
        <Button type="button" variant="outline" disabled={busy} onClick={onReject} className={PRIMARY}>
          Recusar
        </Button>
        <Button type="button" disabled={busy || (work && readOnly)} onClick={() => onApprove(texts)} className={PRIMARY}>
          {work ? "Aprovar e começar" : "Aprovar e gravar"}
        </Button>
      </div>
    </section>
  );
}
