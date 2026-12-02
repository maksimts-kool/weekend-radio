export function clock(seconds: number): string {
  const s = Math.max(0, Math.floor(seconds || 0));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  const mm = h ? String(m).padStart(2, "0") : String(m);
  return `${h ? `${h}:` : ""}${mm}:${String(sec).padStart(2, "0")}`;
}

export function minutes(seconds: number): string {
  const m = Math.round((seconds || 0) / 60);
  if (m < 60) return `${m}m`;
  const rest = m % 60;
  return `${Math.floor(m / 60)}h${rest ? ` ${rest}m` : ""}`;
}

// The site is in English, so dates are too (24-hour clock, "Fri 4 Dec").
const LOCALE = "en-GB";

export const timeOf = (iso: string | number) =>
  new Date(typeof iso === "number" ? iso * 1000 : iso).toLocaleTimeString(LOCALE, { hour: "2-digit", minute: "2-digit" });

export const dateOf = (iso: string) =>
  new Date(iso).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });

/** "4 Dec" (when the weekday is already shown next to it). */
export const dayMonthOf = (iso: string) => new Date(iso).toLocaleDateString(LOCALE, { day: "numeric", month: "short" });

export const dateTimeOf = (iso: string) => `${dateOf(iso)} ${timeOf(iso)}`;
