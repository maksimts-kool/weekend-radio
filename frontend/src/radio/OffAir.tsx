import { Loader } from "@mantine/core";
import type { NextShow, NowPayload } from "../api";
import { RequestButton } from "./controls";
import { countdownRu, DAY_IN_RU, dayMonthRu, minutesRu, timeRu } from "./ru";
import { useServerNow } from "./useNowPlaying";
import type { RequestUi } from "./useRequestUi";

function Countdown({ startsAt, clockOffset }: { startsAt: string; clockOffset: number }) {
  const left = new Date(startsAt).getTime() / 1000 - useServerNow(clockOffset, 500);
  return <p className="r-artist">{left > 0 ? <>До начала <b className="r-left">{countdownRu(left)}</b></> : "Вот-вот начнём"}</p>;
}

const isToday = (iso: string) => new Date(iso).toDateString() === new Date().toDateString();

function describe(n: NextShow): string {
  const extras = n.extra_playlists?.length ? ` и ${n.extra_playlists.map((ep) => `«${ep.name}»`).join(", ")}` : "";
  const music = n.playlist_name ? `, плейлист «${n.playlist_name}»${extras}` : "";
  return `${dayMonthRu(n.starts_at)}, ${minutesRu(n.duration_min * 60)}${music}`;
}

/** Nothing on air: when to come back, and a way to order a song meanwhile. */
export function OffAir({ data, clockOffset, reqUi }: { data: NowPayload; clockOffset: number; reqUi: RequestUi }) {
  const n = data.next_show;
  return (
    <section className="r-off">
      {n ? (
        <>
          <h1 className="r-title">Следующий эфир {isToday(n.starts_at) ? "сегодня" : DAY_IN_RU[n.day]} в&nbsp;{timeRu(n.starts_at)}</h1>
          <Countdown startsAt={n.starts_at} clockOffset={clockOffset} />
          <p className="r-note">{describe(n)}</p>
        </>
      ) : (
        <>
          <h1 className="r-title">Эфиры пока не запланированы</h1>
          <p className="r-artist">Загляните позже: расписание появится здесь.</p>
        </>
      )}
      <div className="r-actions"><RequestButton data={data} ui={reqUi} primary /></div>
    </section>
  );
}

/** A show that was live is coming back after a server restart. */
export function BackSoon({ message }: { message: string }) {
  return (
    <section className="r-off">
      <h1 className="r-title">Небольшая техническая пауза</h1>
      <p className="r-artist">Эфир скоро вернётся, страница обновится сама.</p>
      <p className="r-wait" role="status"><Loader size={16} color="var(--mint)" />{message || "Подключаемся к эфиру…"}</p>
    </section>
  );
}
