import { Link } from "react-router";
import { CARD, CARD_LINK, CARD_TITLE, hhmm } from "@/components/inicio/shared";
import { nextReminder, useMissedReminders, useReminders, useRoutines } from "@/hooks/use-shell-data";
import { DAY_START, dayPosition, todayItems, todaySummary, untilText, type TodayItem } from "@/lib/today";
import { cn } from "@/lib/utils";

const SHOWN = 3;
const TICKS = [8, 12, 16, 20];

/** A linha do dia: o trecho já passado em claro, a hora atual e um ponto por compromisso. */
function DayLine({ items, now }: { items: TodayItem[]; now: Date }) {
  const here = dayPosition(now);
  const spoken = items.map((item) => `${item.kind === "routine" ? "rotina" : "lembrete"} às ${hhmm(item.at)}`).join(", ");
  return (
    <div role="img" aria-label={`Linha do dia: ${spoken}. Agora são ${hhmm(now)}.`} className="relative mx-1.5 h-[46px]">
      <span className="absolute inset-x-0 top-3.5 h-0.5 bg-secondary" />
      <span className="absolute top-3.5 left-0 h-0.5 bg-[#5b5e69]" style={{ width: `${here}%` }} />
      <span className="absolute top-0.5 h-[26px] w-0.5 -translate-x-1/2 bg-foreground" style={{ left: `${here}%` }} />
      {items.map((item) => (
        <span
          key={item.key}
          className={cn(
            "absolute top-2.5 size-2.5 -translate-x-1/2 shadow-[0_0_0_3px_var(--card)]",
            item.kind === "routine" ? "rounded-[3px] bg-phase-thinking" : "rounded-full bg-ice",
          )}
          style={{ left: `${dayPosition(item.at)}%` }}
        />
      ))}
      {TICKS.map((hour) => (
        <span
          key={hour}
          className="absolute top-7 -translate-x-1/2 font-mono text-[11px] text-subtle-foreground"
          style={{ left: `${((hour - DAY_START) / (24 - DAY_START)) * 100}%` }}
        >
          {String(hour).padStart(2, "0")}h
        </span>
      ))}
    </div>
  );
}

/** Lembretes e rotinas de hoje; sem nada para hoje, o próximo lembrete. */
export function TodayCard({ now }: { now: Date }) {
  const { data: reminders } = useReminders();
  const { data: routines } = useRoutines();
  const { data: missed } = useMissedReminders();
  const items = todayItems(reminders, routines, now);
  const ahead = items.filter((item) => item.at.getTime() >= now.getTime());
  const next = items.length ? null : nextReminder(reminders);

  return (
    <section className={CARD} aria-label="Hoje">
      <div className="flex items-center justify-between gap-2">
        <h2 className={CARD_TITLE}>Hoje</h2>
        <span className="text-xs text-subtle-foreground">{todaySummary(items)}</span>
      </div>
      {items.length ? (
        <>
          <DayLine items={items} now={now} />
          {ahead.length ? (
            <ul className="mt-auto flex flex-col gap-2 text-[13.5px]">
              {ahead.slice(0, SHOWN).map((item, i) => (
                <li key={item.key} className="flex items-center gap-3">
                  <span className={cn("font-mono", item.kind === "routine" ? "text-[#cabdf8]" : "text-ice")}>{hhmm(item.at)}</span>
                  <span className="min-w-0 flex-1 truncate">{item.text}</span>
                  <span className="shrink-0 text-xs text-subtle-foreground">
                    {[item.kind === "routine" && "rotina", i === 0 && untilText(item.at, now)].filter(Boolean).join(" · ")}
                  </span>
                </li>
              ))}
              {ahead.length > SHOWN ? <li className="text-xs text-subtle-foreground">e mais {ahead.length - SHOWN}</li> : null}
            </ul>
          ) : (
            <p className="mt-auto text-sm text-muted-foreground">Tudo o que estava marcado já passou.</p>
          )}
        </>
      ) : (
        <>
          <p className="text-sm text-muted-foreground">Nada marcado para hoje.</p>
          {next ? (
            <p className="line-clamp-2 text-sm">
              {next.text}
              <span className="text-subtle-foreground">
                {" "}
                · {new Date(next.due_at).toLocaleDateString("pt-BR", { day: "numeric", month: "long" })}, {hhmm(next.due_at)}
              </span>
            </p>
          ) : null}
          <Link to="/lembretes" className={cn(CARD_LINK, "mt-auto")}>
            Criar lembrete
          </Link>
        </>
      )}
      {missed?.length ? (
        <Link to="/lembretes" className={cn(CARD_LINK, "text-warning-foreground")}>
          {missed.length === 1 ? "1 lembrete perdido" : `${missed.length} lembretes perdidos`}
        </Link>
      ) : null}
    </section>
  );
}
