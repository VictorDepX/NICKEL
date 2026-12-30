export const CARD = "flex min-h-[164px] flex-col gap-2.5 rounded-xl border border-border-soft bg-card p-4";
export const CARD_TITLE = "text-xs font-medium text-muted-foreground";
export const CARD_LINK =
  "inline-flex min-h-11 items-center rounded-md text-[12.5px] text-ring underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-ring md:min-h-6";

export const hhmm = (value: Date | string) => new Date(value).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
export const errorText = (error: unknown) => (error instanceof Error ? error.message : String(error));
