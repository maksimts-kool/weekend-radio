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

/** "в пятницу", for "Следующий эфир в пятницу". */
export const DAY_IN_RU: Record<DayName, string> = { friday: "в пятницу", saturday: "в субботу", sunday: "в воскресенье" };

const daysRu = (n: number) => `${n}\u00a0${plural(n, ["день", "дня", "дней"])}`;
const fullHoursRu = (n: number) => `${n}\u00a0${plural(n, ["час", "часа", "часов"])}`;
const fullMinutesRu = (n: number) => `${n}\u00a0${plural(n, ["минута", "минуты", "минут"])}`;

/** Time left in words: "2 дня 23 часа", "5 часов 12 минут", then "12:34" for the last hour. */
export function countdownRu(seconds: number): string {
  const s = Math.max(0, Math.ceil(seconds || 0));
  if (s < 3600) return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  const m = Math.floor(s / 60);
  const h = Math.floor(m / 60);
  const d = Math.floor(h / 24);
  const parts = d ? [daysRu(d), h % 24 && fullHoursRu(h % 24)] : [fullHoursRu(h), m % 60 && fullMinutesRu(m % 60)];
  return parts.filter(Boolean).join(" ");
}

/** Time until something starts: "2 мин", "1 ч 5 мин", "2 ч". Rounds up so it never says "0 мин" early. */
export function untilRu(seconds: number): string {
  const m = Math.max(1, Math.ceil((seconds || 0) / 60));
  if (m < 60) return `${m} мин`;
  const rest = m % 60;
  return `${Math.floor(m / 60)} ч${rest ? ` ${rest} мин` : ""}`;
}
