import type { DiffLine, FolderFileState } from "@/lib/api";
import { cn } from "@/lib/utils";

export const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));

/** Ação principal e secundária, com alvo de 44 px. */
export const PRIMARY = "min-h-11 rounded-[10px] px-4 md:min-h-10";
export const PULSE = { animation: "nk-pulse 1.2s ease-in-out infinite" };

export const GROUP_COLOR: Record<string, string> = { context: "var(--ice)", track: "var(--phase-thinking)", code: "var(--phase-tool)" };
export const LOAD_COLOR: Record<string, string> = {
  "Instruções": "#71717a",
  Contexto: "var(--ice)",
  Trilha: "var(--phase-thinking)",
  "Código": "var(--phase-tool)",
};

export const FILE_STATE: Record<FolderFileState, { label: string; ink: string; dot: string; row?: string }> = {
  unread: { label: "não lido", ink: "text-subtle-foreground", dot: "#3f424c" },
  seen: { label: "no contexto", ink: "text-muted-foreground", dot: "var(--ice)" },
  changed: { label: "alterado", ink: "text-[#86efac]", dot: "var(--success)" },
  new: { label: "novo", ink: "text-[#86efac]", dot: "var(--success)" },
  undone: { label: "desfeito", ink: "text-subtle-foreground", dot: "#3f424c" },
  stale: { label: "desatualizado", ink: "text-warning-foreground", dot: "var(--warning)" },
  missing: { label: "não existe", ink: "text-subtle-foreground", dot: "#3f424c" },
  reading: { label: "lendo", ink: "text-accent-foreground", dot: "var(--ice)", row: "bg-accent" },
  writing: { label: "escrevendo", ink: "text-[#f1d3a6]", dot: "var(--phase-tool)", row: "bg-[#211b12]" },
};

const LINE: Record<string, string> = {
  "+": "bg-[rgba(74,222,128,.1)] text-[#bbf7d0]",
  "−": "bg-[rgba(248,113,113,.12)] text-destructive-foreground",
  "": "text-[#d4d4d8]",
};

/** Trecho de arquivo, com as linhas que entraram e saíram. */
export function Lines({ lines, label, className }: { lines: DiffLine[]; label: string; className?: string }) {
  return (
    <div
      role="group"
      aria-label={label}
      tabIndex={0}
      className={cn("overflow-auto rounded-xl bg-black py-3 font-mono text-[12.5px] leading-5 focus-visible:outline-2 focus-visible:outline-ring", className)}
    >
      <div className="w-max min-w-full">
        {lines.map((line, i) => (
          <div key={i} className={cn("flex gap-2.5 px-3", LINE[line.sign])}>
            <span aria-hidden="true" className="w-2 shrink-0">
              {line.sign}
            </span>
            {line.sign ? <span className="sr-only">{line.sign === "+" ? "entrou: " : "saiu: "}</span> : null}
            <span className="whitespace-pre">{line.text || " "}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
