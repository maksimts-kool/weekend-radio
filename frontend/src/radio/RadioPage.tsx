import { useCallback, useEffect, useRef, useState } from "react";
import { Loader } from "@mantine/core";
import { Backdrop } from "./Art";
import { NowPlaying } from "./NowPlaying";
import { BackSoon, OffAir } from "./OffAir";
import { PlayerBar } from "./PlayerBar";
import { RequestToasts, SongRequestModal } from "./Requests";
import { Footer, Schedule } from "./Schedule";
import { ShowTimeline } from "./ShowTimeline";
import { TelegramLoginModal } from "./TelegramLogin";
import { TopBar } from "./TopBar";
import { TrackList } from "./TrackList";
import { useLikes } from "./useLikes";
import { useNowPlaying } from "./useNowPlaying";
import { useMediaSession, usePlayer } from "./usePlayer";
import { useRequestUi } from "./useRequestUi";
import { useTelegramAuth } from "./useTelegramAuth";
import "./radio.css";

export function RadioPage() {
  const auth = useTelegramAuth();
  const remoteLike = useRef<(videoId: string, liked: boolean) => void>(() => {});
  const reqUi = useRequestUi(auth);
  const { data, clockOffset } = useNowPlaying({
    reconnectKey: auth.user?.id ?? null,
    onMyLike: (videoId, liked) => remoteLike.current(videoId, liked),
    onRequestUpdate: reqUi.onUpdate,
  });

  const player = usePlayer(!!data?.on_air, !!data?.resuming);
  useMediaSession(data, player);
  const likes = useLikes(data?.likes, auth);
  remoteLike.current = likes.applyRemote;
  const [heroVisible, heroRef] = useInView();

  useEffect(() => {
    document.documentElement.lang = "ru";
    if (!data) return;
    document.title =
      data.on_air && data.now?.type === "track" ? `${data.now.title} · ${data.station.name}` : data.station.name;
  }, [data]);

  if (!data) return <Connecting />;

  const live = data.on_air && data.show && data.now ? data : null;

  return (
    <div className="radio" data-live={live ? "" : undefined}>
      <div className="r-stage">
        {live && <Backdrop src={live.now!.type === "track" ? live.now!.thumbnail : undefined} />}
        <div className="r-wrap">
          <TopBar data={data} auth={auth} />
          {live ? (
            <div ref={heroRef}><NowPlaying data={live} clockOffset={clockOffset} player={player} likes={likes} reqUi={reqUi} /></div>
          ) : data.resuming ? (
            <BackSoon message={player.message} />
          ) : (
            <OffAir data={data} clockOffset={clockOffset} reqUi={reqUi} />
          )}
        </div>
      </div>
      <main className="r-wrap">
        {live && (
          <>
            <ShowTimeline data={live} clockOffset={clockOffset} />
            <div className="r-cols">
              <TrackList id="r-next" title="Далее в эфире" items={live.up_next ?? []} empty="Это последний трек эфира." likes={likes} />
              <TrackList id="r-recent" title="Недавно звучали" items={live.recent ?? []} empty="Эфир только начался." likes={likes} played />
            </div>
          </>
        )}
        <Schedule data={data} />
        <Footer data={data} />
      </main>
      {live && (
        <PlayerBar data={live} clockOffset={clockOffset} player={player} likes={likes} reqUi={reqUi} shown={!heroVisible} />
      )}
      {data.requests_enabled !== false && <SongRequestModal data={data} auth={auth} ui={reqUi} />}
      <RequestToasts ui={reqUi} />
      <TelegramLoginModal auth={auth} />
    </div>
  );
}

/** Before the first update arrives; says so when the server is not answering. */
function Connecting() {
  const [slow, setSlow] = useState(false);
  useEffect(() => {
    const t = window.setTimeout(() => setSlow(true), 8000);
    return () => window.clearTimeout(t);
  }, []);
  return (
    <div className="radio r-connecting">
      <img src="/logo.png" alt="SBA Weekend Radio" width={97} height={120} />
      <p className="r-wait" role="status">
        <Loader size={16} color="var(--mint)" />
        {slow ? "Радио пока не отвечает. Пробуем снова…" : "Настраиваемся на волну…"}
      </p>
    </div>
  );
}

/** Whether the element is on screen; starts as true so nothing flashes in on load. */
function useInView(): [boolean, (el: HTMLElement | null) => void] {
  const [visible, setVisible] = useState(true);
  const observer = useRef<IntersectionObserver | null>(null);
  const ref = useCallback((el: HTMLElement | null) => {
    observer.current?.disconnect();
    if (!el) return;
    observer.current = new IntersectionObserver(([e]) => setVisible(e.isIntersecting), { rootMargin: "-72px 0px 0px 0px" });
    observer.current.observe(el);
  }, []);
  useEffect(() => () => observer.current?.disconnect(), []);
  return [visible, ref];
}
