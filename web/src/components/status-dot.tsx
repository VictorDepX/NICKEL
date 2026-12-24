import { cn } from "@/lib/utils";
import type { Level } from "@/lib/api";

/** `rest`: desligado de propósito (modelo em repouso), sem ser defeito. */
type DotLevel = Level | "rest";

const COLORS: Record<DotLevel, string> = {
  rest: "bg-subtle-foreground",
  ok: "bg-success",
  warn: "bg-warning",
  bad: "bg-destructive",
};

const LABELS: Record<DotLevel, string> = { rest: "em repouso", ok: "ok", warn: "atenção", bad: "fora" };

/** Ponto de status. O nível também vai em texto oculto, para não depender só da cor. */
export function StatusDot({ level, className }: { level: DotLevel; className?: string }) {
  return (
    <span className={cn("inline-block size-2 shrink-0 rounded-full", COLORS[level], className)}>
      <span className="sr-only">{LABELS[level]}</span>
    </span>
  );
}
