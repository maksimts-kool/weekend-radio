import { CopyButton } from "@mantine/core";
import type { NowPayload, ScheduleDay } from "../api";
import { timeRange } from "./kinds";
import { DAY_RU, dayMonthRu, minutesRu } from "./ru";
import { STREAM_PATH } from "./usePlayer";

function hours(d: ScheduleDay): string {
  if (!d.next_start) return minutesRu(d.duration_min * 60);
  const from = new Date(d.next_start).getTime() / 1000;
  return timeRange(from, from + d.duration_min * 60);
}

export function Schedule({ data }: { data: NowPayload }) {
  const liveDay = data.on_air ? data.show?.day : undefined;
  const nextDay = data.on_air ? undefined : data.next_show?.day;
  return (
    <section className="r-section" aria-labelledby="r-schedule">
      <div className="r-head">
        <h2 id="r-schedule">Расписание</h2>
        <p>Время по вашему часовому поясу</p>
      </div>
      <ul className="r-sched">
        {data.schedule.map((d) => {
          const tag = d.day === liveDay ? "сейчас в эфире" : d.day === nextDay ? "следующий" : "";
          const extras = d.extra_playlists?.map((ep) => `${ep.name} (${ep.share_pct}%)`).join(", ");
          return (
            <li key={d.day} data-off={!d.enabled || undefined} data-hl={!!tag || undefined}>
              <b>{DAY_RU[d.day]}{tag && <em>{tag}</em>}</b>
              <span className="r-sched-date">{d.enabled && d.next_start ? dayMonthRu(d.next_start) : ""}</span>
              <span className="r-sched-list">
                {d.enabled ? (d.playlist_name ? `Плейлист «${d.playlist_name}»` : "Плейлист скоро появится") : "Эфира нет"}
                {d.enabled && extras && ` и ${extras}`}
              </span>
              <span className="r-sched-time">{d.enabled ? hours(d) : ""}</span>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function Footer({ data }: { data: NowPayload }) {
  const url = `${location.origin}${STREAM_PATH}`;
  return (
    <footer className="r-foot">
      {data.station.tagline && <p className="r-tagline">{data.station.tagline}</p>}
      <div className="r-foot-row">
        <p>
          Слушать в своём плеере: <code>{url}</code>
          <CopyButton value={url}>
            {({ copied, copy }) => <button className="r-link" type="button" onClick={copy}>{copied ? "Скопировано" : "Копировать"}</button>}
          </CopyButton>
        </p>
        <a href="/admin">Панель управления</a>
      </div>
    </footer>
  );
}
