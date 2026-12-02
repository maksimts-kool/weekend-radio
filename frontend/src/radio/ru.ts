// Russian wording and formatting for the public radio page.
import type { DayName } from "../api";

export const DAY_RU: Record<DayName, string> = { friday: "Пятница", saturday: "Суббота", sunday: "Воскресенье" };

/** Russian plural: plural(5, ["слушатель", "слушателя", "слушателей"]) -> "слушателей". */
export function plural(n: number, forms: [string, string, string]): string {
  const a = Math.abs(Math.trunc(n));
  if (a % 10 === 1 && a % 100 !== 11) return forms[0];
  if (a % 10 >= 2 && a % 10 <= 4 && !(a % 100 >= 12 && a % 100 <= 14)) return forms[1];
  return forms[2];
}

export const timeRu = (when: string | number) =>
  new Date(typeof when === "number" ? when * 1000 : when).toLocaleTimeString("ru-RU", { hour: "2-digit", minute: "2-digit" });

/** "4 декабря" */
export const dayMonthRu = (iso: string) => new Date(iso).toLocaleDateString("ru-RU", { day: "numeric", month: "long" });

/** "33 мин", "1 ч 41 мин" */
export function minutesRu(seconds: number): string {
  const m = Math.round((seconds || 0) / 60);
  if (m < 60) return `${m} мин`;
  const rest = m % 60;
  return `${Math.floor(m / 60)} ч${rest ? ` ${rest} мин` : ""}`;
}

/** Countdown without seconds: "1:59 ч", "45 мин". Rounds up so it never shows "0 мин" while time remains. */
export function hoursRu(seconds: number): string {
  const m = Math.ceil(Math.max(0, seconds || 0) / 60);
  /**if (m < 60) return `${m}м`; */
  return `${Math.floor(m / 60)}:${String(m % 60).padStart(2, "0")}ч`;
}

/** Time until something starts: "2 мин", "1 ч 5 мин", "2 ч". Rounds up so it never says "0 мин" early. */
export function untilRu(seconds: number): string {
  const m = Math.max(1, Math.ceil((seconds || 0) / 60));
  if (m < 60) return `${m} мин`;
  const rest = m % 60;
  return `${Math.floor(m / 60)} ч${rest ? ` ${rest} мин` : ""}`;
}
