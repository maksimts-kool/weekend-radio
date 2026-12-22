import { Tooltip, VisuallyHidden } from "@mantine/core";
import { useElementSize } from "@mantine/hooks";
import type { NowPayload, Section } from "../api";
import { KIND_COLOR } from "../theme";
import { KIND_SHORT, sectionName, timeRange } from "./kinds";
import { plural, timeRu, untilRu } from "./ru";
import { useServerNow } from "./useNowPlaying";

const colored = (kind: Section["kind"]) => ({ "--c": KIND_COLOR[kind] }) as React.CSSProperties;
const tracksRu = (n: number) => `${n} ${plural(n, ["трек", "трека", "треков"])}`;

const GAP = 4; // px between sections, as in radio.css
const SPACE = 10; // px kept free between two labels
const TIME_WIDTH = 46; // px of "20:00" at 16px
const nameWidth = (name: string) => name.length * 8.8; // px at 15px, on the safe side

interface Slot { kind: Section["kind"]; name: string; length: number; active: boolean }
interface Label { time: boolean; name: string }

/**
 * Which start times and names fit under a line ``width`` px wide. The section on air goes first, then the
 * longest ones; a label that would touch one already placed is left out.
 */
function placeLabels(slots: Slot[], width: number): Label[] {
  const labels: Label[] = slots.map(() => ({ time: false, name: "" }));
  const sum = slots.reduce((n, s) => n + s.length, 0);
  if (!width || !sum) return labels;
  const room = width - GAP * (slots.length - 1);
  let x = 0;
  const boxes = slots.map((s, i) => {
    const w = (s.length / sum) * room;
    const box = { i, x, w };
    x += w + GAP;
    return box;
  });
  const taken: [number, number][] = [];
  for (const { i, x: left, w } of boxes.sort((a, b) => Number(slots[b.i].active) - Number(slots[a.i].active) || b.w - a.w)) {
    const { kind, name } = slots[i];
    // "Доп." alone would not say which playlist it is.
    const fitting = [name, kind === "extra" ? "" : KIND_SHORT[kind]].find((n) => n && nameWidth(n) <= w) ?? "";
    const right = left + Math.max(TIME_WIDTH, nameWidth(fitting));
    if (right > width || taken.some(([a, b]) => left < b + SPACE && a < right + SPACE)) continue;
    taken.push([left, right]);
    labels[i] = { time: true, name: fitting };
  }
  return labels;
}

/** The evening as one line: what has played, what is on and what comes later. */
export function ShowTimeline({ data, clockOffset }: { data: NowPayload; clockOffset: number }) {
  const now = useServerNow(clockOffset, 1000);
  const show = data.show!;
  const pl = show.playlist;
  const pos = Math.min(show.total, Math.max(0, now - show.started_at));
  const parts = show.sections.map((s, i) => {
    // Each section runs until the next one starts (announcements between them included).
    const end = show.sections[i + 1]?.start ?? show.total;
    const state: "done" | "active" | "next" = pos >= end ? "done" : pos >= s.start ? "active" : "next";
    return {
      ...s, end, state, name: sectionName(s),
      fill: Math.min(1, Math.max(0, (pos - s.start) / Math.max(1, end - s.start))),
      from: show.started_at + s.start, to: show.started_at + end,
    };
  });
  const active = parts.find((p) => p.state === "active");
  const next = parts.find((p) => p.state === "next");
  const { ref, width } = useElementSize<HTMLOListElement>();
  const labels = placeLabels(
    parts.map((p) => ({ kind: p.kind, name: p.name, length: p.end - p.start, active: p.state === "active" })), width);
  // Names that found no room anywhere on the line are listed below it, with their times.
  const shown = new Set(parts.filter((_, i) => labels[i].name).map((p) => p.name));
  const unnamed = [...new Set(parts.map((p) => p.name))].filter((name) => width && !shown.has(name))
    .map((name) => ({ name, parts: parts.filter((p) => p.name === name) }));
  const extras = show.extra_playlists?.map((ep) => `«${ep.name}»`).join(", ");

  return (
    <section className="r-section" aria-labelledby="r-tonight">
      <div className="r-head">
        <h2 id="r-tonight">Сегодняшний эфир</h2>
        <p>Осталось {untilRu(show.total - pos)}</p>
      </div>

      <ol className="r-line" ref={ref}>
        {parts.map((p, i) => (
          <li key={p.index} data-state={p.state} style={{ ...colored(p.kind), flexGrow: p.end - p.start }}>
            <Tooltip withArrow multiline maw={300} color="#12303a" events={{ hover: true, focus: true, touch: true }}
              label={<div className="r-tip"><b>{p.name}</b><span>{timeRange(p.from, p.to)}, {tracksRu(p.tracks)}</span>
                {p.kind === "related" && p.subtitle && <span>{p.subtitle}</span>}</div>}>
              <div className="r-part" tabIndex={0}>
                <span className="r-part-bar"><i style={{ transform: `scaleX(${p.fill})` }} /></span>
                {labels[i].time && <b>{timeRu(p.from)}</b>}
                {labels[i].name
                  ? <span className="r-part-name">{labels[i].name}</span>
                  : <VisuallyHidden>{p.name}, {timeRange(p.from, p.to)}</VisuallyHidden>}
              </div>
            </Tooltip>
          </li>
        ))}
      </ol>

      {unnamed.length > 0 && (
        <ul className="r-line-key">
          {unnamed.map((u) => (
            <li key={u.name} style={colored(u.parts[0].kind)}><b>{u.name}</b> {u.parts.map((p) => timeRu(p.from)).join(", ")}</li>
          ))}
        </ul>
      )}

      {/* Phones: the names don't fit under the line, so say what is on and what is next. */}
      <div className="r-line-now">
        {active && <p style={colored(active.kind)}><b>{active.name}</b>сейчас, до {timeRu(active.to)}</p>}
        {next && <p style={colored(next.kind)}><b>{next.name}</b>потом, до {timeRu(next.to)}</p>}
      </div>
      <details className="r-line-all">
        <summary>Вся программа</summary>
        <ol>
          {parts.map((p) => (
            <li key={p.index} data-state={p.state} style={colored(p.kind)}>
              <b>{timeRu(p.from)}</b>
              <span>{p.name}{p.kind === "related" && p.subtitle && <small>{p.subtitle}</small>}</span>
            </li>
          ))}
        </ol>
      </details>

      <p className="r-line-note">
        Плейлист «{pl.name}»{pl.rotating && `, сегодня ${pl.track_count} из ${tracksRu(pl.total_tracks)}`}
        {extras && `. Дополнительно: ${extras}`}
      </p>
    </section>
  );
}
