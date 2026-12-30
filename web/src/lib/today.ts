// O dia no Início: lembretes e rotinas de hoje, na mesma linha.
import type { Reminder, Routine } from "./api";

export interface TodayItem {
  key: string;
  kind: "reminder" | "routine";
  text: string;
  at: Date;
}

/** A linha vai das 6h à meia-noite: antes disso quase nada acontece, e o espaço fica para o resto do dia. */
export const DAY_START = 6;
const DAY_HOURS = 24 - DAY_START;

/** Posição na linha do dia, em %. O que vem antes das 6h fica na ponta. */
export function dayPosition(at: Date): number {
  const hours = at.getHours() + at.getMinutes() / 60 - DAY_START;
  return (Math.min(DAY_HOURS, Math.max(0, hours)) / DAY_HOURS) * 100;
}

export function todayItems(reminders: Reminder[] | undefined, routines: Routine[] | undefined, now: Date): TodayItem[] {
  const items: TodayItem[] = [];
  for (const reminder of reminders ?? []) {
    const at = new Date(reminder.due_at);
    if (at.toDateString() === now.toDateString()) items.push({ key: `l${reminder.id}`, kind: "reminder", text: reminder.text, at });
  }
  const weekday = String((now.getDay() + 6) % 7); // no servidor, segunda = 0
  for (const routine of routines ?? []) {
    if (!routine.enabled || !routine.days.includes(weekday)) continue;
    const [hour, minute] = routine.time.split(":").map(Number);
    items.push({ key: `r${routine.id}`, kind: "routine", text: routine.title, at: new Date(now.getFullYear(), now.getMonth(), now.getDate(), hour, minute) });
  }
  return items.sort((a, b) => a.at.getTime() - b.at.getTime());
}

const plural = (n: number, one: string, many: string) => (n ? `${n} ${n === 1 ? one : many}` : "");

/** "2 lembretes · 1 rotina". */
export function todaySummary(items: TodayItem[]): string {
  const count = (kind: TodayItem["kind"]) => items.filter((item) => item.kind === kind).length;
  return [plural(count("reminder"), "lembrete", "lembretes"), plural(count("routine"), "rotina", "rotinas")].filter(Boolean).join(" · ");
}

export function untilText(at: Date, now: Date): string | null {
  const minutes = Math.round((at.getTime() - now.getTime()) / 60_000);
  if (Number.isNaN(minutes) || minutes < 0) return null;
  if (minutes < 60) return `em ${minutes} min`;
  return `em ${Math.floor(minutes / 60)} h${minutes % 60 ? ` ${minutes % 60} min` : ""}`;
}
