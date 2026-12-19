import { useCallback, useEffect, useRef, useState } from "react";
import { Button, CopyButton, Loader, Modal, Slider, Tooltip } from "@mantine/core";
import {
  IconBrandTelegram, IconBroadcast, IconCalendarEvent, IconCheck, IconCopy, IconExternalLink, IconHeadphones,
  IconHeart, IconHeartFilled, IconHistory, IconLogout, IconMicrophone2, IconMusic, IconMusicPlus,
  IconPlayerPauseFilled, IconPlayerPlayFilled, IconPlaylist, IconSearch, IconShieldLock, IconSparkles,
  IconTimeline, IconVolume, IconVolume2, IconVolume3, IconWorld, IconBan, IconCircleCheck, IconX,
  type Icon,
} from "@tabler/icons-react";
import type { AuthMe, Item, NowPayload, Section, SongRequest, TelegramUser } from "../api";
import { clock } from "../format";
import { Cover } from "../Cover";
import { DAY_RU, dayMonthRu, hoursRu, minutesRu, plural, timeRu, untilRu } from "./ru";
import { useNowPlaying, useTick, type RequestUpdateEvent } from "./useNowPlaying";
import "./radio.css";

const STREAM_PATH = "/stream";

const KIND_RU: Record<Section["kind"], string> = {
  playlist: "Из плейлиста", extra: "Доп. плейлист", related: "Похожие треки", favorites: "Любимое слушателей",
  requests: "Заявки слушателей",
};
const KIND_SHORT: Record<Section["kind"], string> = {
  playlist: "Плейлист", extra: "Доп.", related: "Похожие", favorites: "Любимое", requests: "Заявки",
};
// "related" is a lighter shade of the brand blue so it stays readable on the dark background.
const KIND_HEX: Record<Section["kind"] | "voice", string> = {
  playlist: "#01f5a9", extra: "#ffb84d", related: "#5aa2ff", favorites: "#ff7ab6", requests: "#ff922b", voice: "#b197fc",
};
const KIND_ICON: Record<Section["kind"], Icon> = {
  playlist: IconMusic, extra: IconPlaylist, related: IconSparkles, favorites: IconHeart, requests: IconMusicPlus,
};

const css = (vars: Record<string, string | number>) => vars as React.CSSProperties;

export function RadioPage() {
  const auth = useTelegramAuth();
  const remoteLike = useRef<(videoId: string, liked: boolean) => void>(() => {});
  const reqUi = useRequestUi(auth);
  const { data, clockOffset } = useNowPlaying({
    reconnectKey: auth.user?.id ?? null,
    onMyLike: (videoId, liked) => remoteLike.current(videoId, liked),
    onRequestUpdate: reqUi.onUpdate,
  });
  const now = Date.now() / 1000 + clockOffset;
  useTick(250);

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

  if (!data) {
    return (
      <div className="radio" style={{ display: "grid", placeItems: "center" }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, color: "var(--muted)" }}>
          <Loader size="sm" type="bars" color="#01d5eb" /> Настраиваемся на волну…
        </div>
      </div>
    );
  }

  const live = data.on_air && data.show && data.now ? data : null;

  return (
    <div className="radio" data-bar={live ? "" : undefined}>
      <div className="r-wrap">
        <TopBar data={data} auth={auth} />
        {live ? (
          <>
            <div ref={heroRef}><NowPlaying data={live} now={now} player={player} likes={likes} reqUi={reqUi} /></div>
            <ShowTimeline data={live} now={now} />
            <div className="r-cols">
              <section className="r-section">
                <Head icon={IconPlaylist} title="Далее в эфире" />
                <TrackList items={live.up_next ?? []} empty="Последний трек эфира." numbered likes={likes} />
              </section>
              <section className="r-section">
                <Head icon={IconHistory} title="Недавно звучали" />
                <TrackList items={live.recent ?? []} empty="Эфир только начался." likes={likes} canLike />
              </section>
            </div>
          </>
        ) : data.resuming ? (
          <BackSoon />
        ) : (
          <NextShow data={data} now={now} reqUi={reqUi} />
        )}
        <Schedule data={data} />
        <Footer data={data} />
      </div>
      {live && <PlayerBar data={live} now={now} player={player} likes={likes} reqUi={reqUi} shown={!heroVisible} />}
      {data.requests_enabled !== false && <SongRequestModal data={data} auth={auth} ui={reqUi} />}
      <RequestToasts ui={reqUi} />
      <TelegramLoginModal auth={auth} />
    </div>
  );
}

// ---------------------------------------------------------------- shared bits

/** Whether the element is on screen; starts as true so nothing flashes in on load. */
function useInView(): [boolean, (el: HTMLElement | null) => void] {
  const [visible, setVisible] = useState(true);
  const observer = useRef<IntersectionObserver | null>(null);
  const ref = (el: HTMLElement | null) => {
    observer.current?.disconnect();
    if (!el) return;
    observer.current = new IntersectionObserver(([e]) => setVisible(e.isIntersecting), { rootMargin: "-72px 0px 0px 0px" });
    observer.current.observe(el);
  };
  useEffect(() => () => observer.current?.disconnect(), []);
  return [visible, ref];
}

function Head({ icon: I, title, side }: { icon: Icon; title: string; side?: React.ReactNode }) {
  return (
    <div className="r-head">
      <h2><I size={22} stroke={1.8} />{title}</h2>
      {side && <div className="r-head-side">{side}</div>}
    </div>
  );
}

function PlayButton({ player, size = 72 }: { player: Player; size?: number }) {
  const icon = Math.round(size * 0.4);
  return (
    <button className="r-play" style={css({ "--s": `${size}px` })} onClick={player.toggle}
      aria-label={player.playing ? "Пауза" : "Слушать эфир"}>
      {player.playing
        ? <IconPlayerPauseFilled size={icon} />
        : <IconPlayerPlayFilled size={icon} style={{ marginLeft: size * 0.04 }} />}
    </button>
  );
}

/** Tiny equaliser shown while the listener is playing the stream. */
const EQ_MS = [620, 820, 540, 900];
const Eq = () => (
  <span className="r-eq" aria-hidden>
    {EQ_MS.map((t, i) => <i key={i} style={css({ "--t": `${t}ms`, "--d": `${-i * 170}ms` })} />)}
  </span>
);

function VolumeControl({ player }: { player: Player }) {
  const V = player.volume === 0 ? IconVolume3 : player.volume < 0.5 ? IconVolume2 : IconVolume;
  const lastLoud = useRef(1); // volume to come back to when unmuting
  useEffect(() => {
    if (player.volume > 0) lastLoud.current = player.volume;
  }, [player.volume]);
  const toggleMute = () => player.setVolume(player.volume === 0 ? lastLoud.current || 1 : 0);
  return (
    <div className="r-volume">
      <button className="r-vol-btn" onClick={toggleMute} type="button"
        aria-label={player.volume === 0 ? "Включить звук" : "Выключить звук"}
        title={player.volume === 0 ? "Включить звук" : "Выключить звук"}>
        <V size={20} />
      </button>
      <Slider className="r-vol-slider" size="sm" color="#01d5eb" min={0} max={1} step={0.01} value={player.volume}
        onChange={player.setVolume} label={null} aria-label="Громкость" />
      <span className="r-vol-pct r-mono">{Math.round(player.volume * 100)}%</span>
    </div>
  );
}

/** What is playing right now, as a label + colour + icon. */
function kindOf(item: Item, sec: Section | undefined) {
  if (item.type === "announcement") {
    return item.kind === "jingle"
      ? { label: "Позывной", color: KIND_HEX.voice, icon: IconBroadcast }
      : { label: "Голос эфира", color: KIND_HEX.voice, icon: IconMicrophone2 };
  }
  if (item.source === "request") return { label: "По заявке", color: KIND_HEX.requests, icon: KIND_ICON.requests };
  const k = sec?.kind ?? "playlist";
  return { label: KIND_RU[k], color: KIND_HEX[k], icon: KIND_ICON[k] };
}

// ---------------------------------------------------------------- top bar

function TopBar({ data, auth }: { data: NowPayload; auth: TelegramAuth }) {
  return (
    <header className="r-top">
      <a className="r-brand" href="/">
        <img src="/logo.png" alt="SBA" />
        <span className="r-wordmark">{data.station.name}</span>
      </a>
      <div className="r-top-right">
        {data.on_air && (
          <span className="r-listeners" title="Слушают сейчас">
            <IconHeadphones size={16} />
            {data.listeners}
          </span>
        )}
        <span className="r-live" data-on={data.on_air || undefined}>{data.on_air ? "В эфире" : "Не в эфире"}</span>
        {auth.user ? (
          <span className="r-user">
            <IconBrandTelegram size={15} />
            <span className="r-user-name">{auth.user.name}</span>
            <button className="r-user-out" onClick={auth.logout} title="Выйти из Telegram" aria-label="Выйти из Telegram">
              <IconLogout size={14} />
            </button>
          </span>
        ) : auth.loaded && auth.ready ? (
          <button className="r-tg-btn" onClick={() => auth.openLogin()} title="Войти через Telegram, чтобы ставить лайки">
            <IconBrandTelegram size={15} />
            <span>Войти</span>
          </button>
        ) : null}
        <a className="r-admin-btn" href="/admin" title="Панель управления">
          <IconShieldLock size={15} />
          <span>Админ</span>
        </a>
      </div>
    </header>
  );
}

// ---------------------------------------------------------------- player

const LISTENING_KEY = "wr-listening"; // when this tab last listened: carry on after a reload
const RESUME_AFTER_RELOAD_MS = 10 * 60 * 1000;

/** Keep the pitch unchanged when the playback rate is nudged to catch up with the live edge. */
function setPreservePitch(a: HTMLAudioElement) {
  const x = a as HTMLAudioElement & { webkitPreservesPitch?: boolean; mozPreservesPitch?: boolean };
  x.preservesPitch = true;
  x.webkitPreservesPitch = true;
  x.mozPreservesPitch = true;
}

const fades = new WeakMap<HTMLAudioElement, { raf: number; done: () => void }>();

/** Stop a running fade where it is (its promise resolves). */
function cancelFade(a: HTMLAudioElement) {
  const f = fades.get(a);
  if (!f) return;
  cancelAnimationFrame(f.raf);
  fades.delete(a);
  f.done();
}

/** Ramp the element volume from → to over ms, so a jump or reconnect never clicks. */
function fadeVolume(a: HTMLAudioElement, from: number, to: number, ms: number): Promise<void> {
  cancelFade(a);
  const clamp = (v: number) => Math.min(1, Math.max(0, v));
  const start = clamp(from);
  const end = clamp(to);
  return new Promise((resolve) => {
    const t0 = performance.now();
    const entry = { raf: 0, done: resolve };
    fades.set(a, entry);
    a.volume = start;
    const step = (t: number) => {
      const k = ms <= 0 ? 1 : Math.min(1, (t - t0) / ms);
      a.volume = clamp(start + (end - start) * k);
      if (k < 1) {
        entry.raf = requestAnimationFrame(step);
      } else {
        fades.delete(a);
        resolve();
      }
    };
    entry.raf = requestAnimationFrame(step);
  });
}

// Live-edge limits (seconds). Icecast's start-up burst is ~2.7 s, so a little buffer is normal.
// Catch-up uses hysteresis and one steady rate: changing playbackRate over and over makes the
// browser's time-stretcher restart, which is audible as glitches.
const LAG_CATCHUP_ON = 2.6; // start the gentle speed-up above this much buffered lag
const LAG_CATCHUP_OFF = 1.2; // back to normal speed once the buffer is down to this cushion
const CATCHUP_RATE = 1.03;
const LAG_RESYNC = 8;
const DRIFT_RESYNC = 9;
const DRIFT_SEEK_MAX = 10;
const WAKE_LIMIT = 4;

/**
 * The stream player. Once the listener presses play it keeps them connected: if the stream
 * drops (a redeploy, a server restart, a network blip) it reconnects by itself, and if the
 * show goes off air because the server restarted, it waits and rejoins when the show is back.
 * It also keeps the listener at the live edge: a little extra speed (pitch preserved) drains
 * the buffer, and a long lag (phone sleep, stalled network) is cut with a short fade.
 */
function usePlayer(onAir: boolean, resuming: boolean) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false); // listening, or reconnecting to listen
  const [message, setMessage] = useState("");
  const [volume, setVolume] = useState(() => {
    const v = Number(localStorage.getItem("wr-volume-v2") ?? 1);
    return Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 1;
  });
  const volumeRef = useRef(volume);
  volumeRef.current = volume;
  // Pressed play and not pause (or did so in this tab a few minutes ago, before a reload).
  const want = useRef(Date.now() - Number(sessionStorage.getItem(LISTENING_KEY) || 0) < RESUME_AFTER_RELOAD_MS);
  const retryTimer = useRef<number | undefined>(undefined);
  const attempts = useRef(0);
  const live = useRef({ onAir, resuming });
  live.current = { onAir, resuming };
  const resyncing = useRef(false);
  const internalPause = useRef(false); // a pause we caused ourselves (release)
  const sync = useRef({ drift: 0, lastWall: 0, lastAudio: 0 });

  if (!audio.current && typeof Audio !== "undefined") {
    audio.current = new Audio();
    audio.current.preload = "none";
    setPreservePitch(audio.current);
  }

  const setWant = (on: boolean) => {
    want.current = on;
    if (on) sessionStorage.setItem(LISTENING_KEY, String(Date.now()));
    else sessionStorage.removeItem(LISTENING_KEY);
  };

  const resetSync = () => {
    sync.current = { drift: 0, lastWall: 0, lastAudio: 0 };
  };

  const release = () => {
    window.clearTimeout(retryTimer.current);
    const a = audio.current;
    if (a && a.getAttribute("src")) {
      internalPause.current = true;
      window.setTimeout(() => { internalPause.current = false; }, 100);
      a.pause();
      a.removeAttribute("src");
      a.load();
    }
  };

  const stop = (msg = "") => {
    setWant(false);
    release();
    const a = audio.current;
    if (a) {
      cancelFade(a);
      a.volume = volumeRef.current;
      a.playbackRate = 1;
    }
    resetSync();
    setPlaying(false);
    setMessage(msg);
  };

  const connect = async () => {
    window.clearTimeout(retryTimer.current);
    const a = audio.current!;
    resetSync();
    a.src = `${STREAM_PATH}?t=${Date.now()}`;
    setPreservePitch(a);
    a.playbackRate = 1;
    try {
      await a.play();
      setPlaying(true);
    } catch (e) {
      const name = (e as DOMException)?.name;
      if (name === "AbortError" || !want.current) return; // replaced by a newer connect or a stop
      if (name === "NotAllowedError") {
        // The browser wants a tap before playing sound (e.g. after a page reload).
        stop("Нажмите «плей», чтобы продолжить слушать эфир.");
        return;
      }
      reconnect();
    }
  };

  /** The stream dropped: try again with a growing pause while the show is on air. */
  const reconnect = () => {
    if (!want.current) return;
    release();
    setPlaying(true);
    if (!live.current.onAir) {
      setMessage("Эфир прервался. Подключимся снова, как только он вернётся…");
      return; // the onAir effect below reconnects when the show is back
    }
    attempts.current += 1;
    setMessage("Связь прервалась. Переподключаемся…");
    retryTimer.current = window.setTimeout(connect, Math.min(1000 * 2 ** (attempts.current - 1), 10000));
  };

  /** Jump back to the live edge: seek inside the buffer, or reconnect, with a fade around it. */
  const resync = async (seekTo: number | null) => {
    const a = audio.current!;
    if (resyncing.current || !want.current) return;
    resyncing.current = true;
    try {
      await fadeVolume(a, a.volume, 0, 120);
      if (!want.current) return;
      if (seekTo !== null) {
        a.currentTime = seekTo;
        resetSync();
      } else {
        setMessage("Синхронизация с эфиром…");
        await connect();
      }
    } finally {
      resyncing.current = false;
      if (want.current && a.getAttribute("src")) void fadeVolume(a, 0, volumeRef.current, 180);
      else a.volume = volumeRef.current;
    }
  };

  /**
   * Measure how far behind the live edge we are and react:
   * buffer lag (data we hold but haven't played) and wall-clock drift (time lost to stalls).
   */
  const checkLive = (lagLimit: number, driftLimit: number, ignoreReady = false) => {
    const a = audio.current!;
    const s = sync.current;
    if (!want.current || !a.getAttribute("src") || a.paused || resyncing.current) {
      s.lastWall = 0;
      return;
    }
    if (a.readyState < 2 && !ignoreReady) return;

    const t = a.currentTime;
    const bufferedEnd = a.buffered.length ? a.buffered.end(a.buffered.length - 1) : t;
    const bufferLag = Math.max(0, bufferedEnd - t);

    if (t > 0.2) {
      const nowWall = performance.now() / 1000;
      if (s.lastWall) {
        const dt = nowWall - s.lastWall;
        const da = t - s.lastAudio;
        s.drift = Math.max(0, s.drift + (dt - da));
        if (bufferLag <= 1.1 && da > 0) s.drift *= 0.97; // timer jitter must not pile up
      }
      s.lastWall = nowWall;
      s.lastAudio = t;
    }

    if (bufferLag > lagLimit || s.drift > driftLimit) {
      if (bufferLag > lagLimit && s.drift <= DRIFT_SEEK_MAX && bufferedEnd - 1 > t + 2) {
        void resync(bufferedEnd - 1);
      } else {
        void resync(null);
      }
    } else if (bufferLag > LAG_CATCHUP_ON) {
      if (a.playbackRate !== CATCHUP_RATE) a.playbackRate = CATCHUP_RATE;
    } else if (bufferLag <= LAG_CATCHUP_OFF) {
      if (a.playbackRate !== 1) a.playbackRate = 1;
    } // in between: leave the rate alone
  };

  useEffect(() => {
    const a = audio.current!;
    cancelFade(a);
    a.volume = volume;
    localStorage.setItem("wr-volume-v2", String(volume));
  }, [volume]);

  useEffect(() => {
    const a = audio.current!;
    const lost = () => a.getAttribute("src") && reconnect();
    const onWaiting = () => setMessage("Буферизация…");
    const onPlaying = () => {
      attempts.current = 0;
      setMessage("");
    };
    // Paused from outside (lock screen, Bluetooth button, OS media controls): drop the stale
    // buffer, so pressing play later always joins the live edge.
    const onPause = () => {
      if (!want.current || internalPause.current || resyncing.current) return;
      if (!a.getAttribute("src") || a.ended || a.error) return;
      stop();
    };
    // A stream can also just stop moving without an error: reconnect if it stalls.
    let lastTime = -1;
    let stuckSince = 0;
    const stallTimer = window.setInterval(() => {
      if (!want.current || !a.getAttribute("src") || a.paused) {
        stuckSince = 0;
        return;
      }
      if (a.currentTime !== lastTime) {
        lastTime = a.currentTime;
        stuckSince = 0;
        sessionStorage.setItem(LISTENING_KEY, String(Date.now()));
      } else if (!stuckSince) {
        stuckSince = Date.now();
      } else if (Date.now() - stuckSince > 12000) {
        stuckSince = 0;
        reconnect();
      }
    }, 2000);
    const lagTimer = window.setInterval(() => checkLive(LAG_RESYNC, DRIFT_RESYNC), 1000);
    const wake = () => {
      if (document.visibilityState === "hidden") return;
      checkLive(WAKE_LIMIT, WAKE_LIMIT, true);
    };
    a.addEventListener("error", lost);
    a.addEventListener("ended", lost);
    a.addEventListener("waiting", onWaiting);
    a.addEventListener("playing", onPlaying);
    a.addEventListener("pause", onPause);
    document.addEventListener("visibilitychange", wake);
    window.addEventListener("online", wake);
    return () => {
      window.clearInterval(stallTimer);
      window.clearInterval(lagTimer);
      a.removeEventListener("error", lost);
      a.removeEventListener("ended", lost);
      a.removeEventListener("waiting", onWaiting);
      a.removeEventListener("playing", onPlaying);
      a.removeEventListener("pause", onPause);
      document.removeEventListener("visibilitychange", wake);
      window.removeEventListener("online", wake);
    };
  }, []);

  // The show went off air or came back.
  useEffect(() => {
    if (onAir) {
      if (want.current && !audio.current?.getAttribute("src")) {
        attempts.current = 0;
        setPlaying(true);
        setMessage("Подключаемся…");
        connect();
      }
    } else if (want.current && resuming) {
      release(); // a server restart: keep the listener's place and rejoin when it is back
      setMessage("Небольшая техническая пауза. Эфир сейчас вернётся…");
    } else if (want.current && playing) {
      stop("Эфир закончился. До встречи!");
    }
  }, [onAir, resuming]);

  const toggle = async () => {
    if (playing) return stop();
    if (!onAir) return;
    const a = audio.current!;
    cancelFade(a);
    a.volume = volumeRef.current;
    setWant(true);
    attempts.current = 0;
    setPlaying(true);
    setMessage("Подключаемся…");
    await connect();
  };

  return { playing, message, volume, setVolume, toggle, stop };
}

type Player = ReturnType<typeof usePlayer>;

/** Lock-screen / headset controls and "now playing" info. Pause there stops the stream. */
function useMediaSession(data: NowPayload | null, player: Player) {
  const ref = useRef(player);
  ref.current = player;
  const item = data?.on_air ? data.now : undefined;
  const stationName = data?.station.name ?? "";
  const isVoice = item?.type === "announcement";
  const title = !item ? "" : isVoice ? (item.kind === "jingle" ? stationName : "Голос эфира") : item.title;
  const artist = !item ? "" : isVoice ? stationName : item.artist;
  const cover = !isVoice && item?.thumbnail ? item.thumbnail : `${location.origin}/logo.png`;

  useEffect(() => {
    if (!("mediaSession" in navigator)) return;
    const ms = navigator.mediaSession;
    const set = (action: MediaSessionAction, fn: MediaSessionActionHandler | null) => {
      try { ms.setActionHandler(action, fn); } catch { /* unsupported action */ }
    };
    set("play", () => { if (!ref.current.playing) void ref.current.toggle(); });
    set("pause", () => ref.current.stop());
    set("stop", () => ref.current.stop());
    return () => {
      set("play", null);
      set("pause", null);
      set("stop", null);
    };
  }, []);

  useEffect(() => {
    if (!("mediaSession" in navigator) || typeof MediaMetadata === "undefined") return;
    navigator.mediaSession.metadata = title
      ? new MediaMetadata({ title, artist, album: stationName, artwork: [{ src: cover }] })
      : null;
  }, [title, artist, stationName, cover]);

  useEffect(() => {
    if ("mediaSession" in navigator) navigator.mediaSession.playbackState = player.playing ? "playing" : "paused";
  }, [player.playing]);
}

// ---------------------------------------------------------------- Telegram auth & likes

type LoginStatus = "idle" | "loading" | "waiting" | "expired" | "error";

/**
 * Listener sign-in via Telegram bot deep-link. Keeps the radio page (and audio stream) open
 * while the listener taps Start in Telegram, then applies any pending like automatically.
 */
function useTelegramAuth() {
  const [user, setUser] = useState<TelegramUser | null>(null);
  const [ready, setReady] = useState(false);
  const [botUsername, setBotUsername] = useState<string | null>(null);
  const [loaded, setLoaded] = useState(false);
  const [modalOpen, setModalOpen] = useState(false);
  const [loginUrl, setLoginUrl] = useState("");
  const [status, setStatus] = useState<LoginStatus>("idle");
  const [error, setError] = useState("");
  const [pendingLike, setPendingLike] = useState<string | null>(null);
  const pollTimer = useRef<number | undefined>(undefined);
  const attempt = useRef(0);

  const stopPoll = useCallback(() => {
    window.clearInterval(pollTimer.current);
    pollTimer.current = undefined;
  }, []);

  useEffect(() => {
    fetch("/api/auth/me", { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : null))
      .then((d: AuthMe | null) => {
        if (d) {
          setUser(d.user);
          setReady(d.telegram_ready);
          setBotUsername(d.bot_username || null);
        }
      })
      .catch(() => {})
      .finally(() => setLoaded(true));
    return stopPoll;
  }, [stopPoll]);

  const startChallenge = useCallback(async () => {
    stopPoll();
    const myAttempt = ++attempt.current;
    setStatus("loading");
    setError("");
    setLoginUrl("");
    try {
      const res = await fetch("/api/auth/telegram/start", { method: "POST", credentials: "same-origin" });
      const d = await res.json().catch(() => ({}));
      if (attempt.current !== myAttempt) return;
      if (!res.ok) throw new Error(d?.error || "Не удалось подготовить вход через Telegram.");
      setLoginUrl(d.url);
      setStatus("waiting");
      pollTimer.current = window.setInterval(async () => {
        if (attempt.current !== myAttempt) return;
        try {
          const r = await fetch("/api/auth/telegram/status", { cache: "no-store", credentials: "same-origin" });
          const s = await r.json().catch(() => ({}));
          if (attempt.current !== myAttempt) return;
          if (s.status === "ok" && s.user) {
            stopPoll();
            setUser(s.user);
            setModalOpen(false);
            setStatus("idle");
          } else if (s.status === "expired") {
            stopPoll();
            setStatus("expired");
          }
        } catch {
          /* transient network blip: keep polling */
        }
      }, 1500);
    } catch (e) {
      if (attempt.current !== myAttempt) return;
      setStatus("error");
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [stopPoll]);

  const openLogin = useCallback((videoId?: string) => {
    if (videoId) setPendingLike(videoId);
    setModalOpen(true);
    void startChallenge();
  }, [startChallenge]);

  const closeLogin = useCallback(() => {
    attempt.current += 1;
    stopPoll();
    setModalOpen(false);
    setPendingLike(null);
    if (status === "waiting" || status === "loading") {
      fetch("/api/auth/telegram/cancel", { method: "POST", credentials: "same-origin" }).catch(() => {});
    }
    setStatus("idle");
  }, [status, stopPoll]);

  const logout = useCallback(async () => {
    stopPoll();
    await fetch("/api/auth/logout", { method: "POST", credentials: "same-origin" }).catch(() => {});
    setUser(null);
    setPendingLike(null);
  }, [stopPoll]);

  const onUnauthenticated = useCallback((videoId: string) => {
    setUser(null);
    openLogin(videoId);
  }, [openLogin]);

  const clearPendingLike = useCallback(() => setPendingLike(null), []);

  return {
    user, ready, botUsername, loaded, modalOpen, loginUrl, status, error, pendingLike,
    openLogin, closeLogin, retry: startChallenge, logout, onUnauthenticated, clearPendingLike,
  };
}

type TelegramAuth = ReturnType<typeof useTelegramAuth>;

function TelegramLoginModal({ auth }: { auth: TelegramAuth }) {
  return (
    <Modal
      opened={auth.modalOpen}
      onClose={auth.closeLogin}
      zIndex={400}
      centered
      size="sm"
      radius="lg"
      title={<span className="r-modal-title"><IconBrandTelegram size={20} /> Вход через Telegram</span>}
      classNames={{ content: "r-modal", header: "r-modal-head", close: "r-modal-close" }}
    >
      <div className="r-modal-body">
        <p className="r-modal-text">
          Войдите через Telegram для лайков и заявок.
        </p>

        {auth.status === "loading" && (
          <div className="r-modal-wait">
            <Loader size="xs" color="#01d5eb" /> Готовим ссылку…
          </div>
        )}

        {auth.status === "waiting" && auth.loginUrl && (
          <>
            <a className="r-tg-cta" href={auth.loginUrl} target="_blank" rel="noopener noreferrer">
              <IconBrandTelegram size={18} />
              Открыть Telegram
              <IconExternalLink size={15} />
            </a>
            <div className="r-modal-wait">
              <Loader size="xs" color="#01d5eb" />
              <span>Нажмите «Запустить» в боте.</span>
            </div>
          </>
        )}

        {auth.status === "expired" && (
          <div className="r-modal-err">
            <p>Ссылка устарела.</p>
            <Button size="sm" variant="light" color="cyan" onClick={auth.retry}>Получить новую ссылку</Button>
          </div>
        )}

        {auth.status === "error" && (
          <div className="r-modal-err">
            <p>{auth.error}</p>
            <Button size="sm" variant="light" color="cyan" onClick={auth.retry}>Попробовать снова</Button>
          </div>
        )}
      </div>
    </Modal>
  );
}

/**
 * Likes: tied to the signed-in Telegram account (shared with the Telegram group like button).
 * Counts arrive with every "now playing" update; personal heart state stays synced over WebSocket.
 */
function useLikes(counts: Record<string, number> | undefined, auth: TelegramAuth) {
  const [mine, setMine] = useState<Set<string>>(new Set());
  const [own, setOwn] = useState<Record<string, number>>({}); // counts after our own presses
  const [error, setError] = useState("");
  const errorTimer = useRef<number | undefined>(undefined);
  const countsRef = useRef(counts);
  countsRef.current = counts;

  const showError = useCallback((msg: string) => {
    setError(msg);
    window.clearTimeout(errorTimer.current);
    errorTimer.current = window.setTimeout(() => setError(""), 5000);
  }, []);

  const sendToggle = useCallback(async (id: string, liked: boolean, prevCount: number) => {
    const flip = (on: boolean) => setMine((m) => {
      const next = new Set(m);
      if (on) next.add(id); else next.delete(id);
      return next;
    });
    flip(liked);
    setOwn((o) => ({ ...o, [id]: Math.max(0, prevCount + (liked ? 1 : -1)) }));
    try {
      const res = await fetch("/api/likes", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_id: id, liked }),
      });
      const d = await res.json().catch(() => ({}));
      if (res.status === 401) {
        flip(!liked);
        setOwn((o) => ({ ...o, [id]: prevCount }));
        auth.onUnauthenticated(id);
        return;
      }
      if (!res.ok) throw new Error(d?.error || "Не получилось. Попробуйте ещё раз.");
      setOwn((o) => ({ ...o, [id]: d.count }));
    } catch (e) {
      flip(!liked);
      setOwn((o) => ({ ...o, [id]: prevCount }));
      showError(e instanceof Error ? e.message : String(e));
    }
  }, [auth.onUnauthenticated, showError]);

  useEffect(() => {
    if (!auth.user) {
      setMine(new Set());
      return;
    }
    let cancelled = false;
    fetch("/api/likes/mine", { cache: "no-store", credentials: "same-origin" })
      .then((r) => (r.ok ? r.json() : { video_ids: [] }))
      .then((d: { video_ids: string[] }) => {
        if (cancelled) return;
        const set = new Set(d.video_ids);
        setMine(set);
        const pending = auth.pendingLike;
        if (pending) {
          auth.clearPendingLike();
          if (!set.has(pending)) {
            void sendToggle(pending, true, countsRef.current?.[pending] ?? 0);
          }
        }
      })
      .catch(() => {});
    return () => { cancelled = true; };
  }, [auth.user?.id]);

  useEffect(() => setOwn({}), [counts]); // fresh counts from the server win

  const count = (id: string) => own[id] ?? counts?.[id] ?? 0;

  const applyRemote = useCallback((videoId: string, liked: boolean) => {
    setMine((m) => {
      const next = new Set(m);
      if (liked) next.add(videoId); else next.delete(videoId);
      return next;
    });
  }, []);

  const toggle = async (id: string) => {
    if (!auth.user) {
      if (auth.ready) auth.openLogin(id);
      else showError("Вход через Telegram сейчас недоступен.");
      return;
    }
    await sendToggle(id, !mine.has(id), count(id));
  };

  return { mine, count, toggle, applyRemote, error, signedIn: !!auth.user };
}

type Likes = ReturnType<typeof useLikes>;

function LikeButton({ id, likes, size = "md" }: { id: string; likes: Likes; size?: "sm" | "md" | "lg" }) {
  const on = likes.mine.has(id);
  const n = likes.count(id);
  const I = on ? IconHeartFilled : IconHeart;
  const title = !likes.signedIn
    ? "Войти через Telegram, чтобы поставить лайк"
    : on
      ? "Вам нравится. Нажмите ещё раз, чтобы убрать"
      : "Нравится: самые любимые треки звучат в конце эфира";
  return (
    <button className="r-like" data-on={on || undefined} data-size={size} onClick={() => likes.toggle(id)}
      aria-pressed={on} aria-label={on ? "Убрать из любимых" : "Нравится"} title={title}>
      <I size={size === "lg" ? 26 : size === "md" ? 20 : 16} key={String(on)} />
      {n > 0 && <span className="r-mono">{n}</span>}
    </button>
  );
}

/** Likes of a song that hasn't played yet: shown, but it can be liked only once it is on air. */
function LikeCount({ n }: { n: number }) {
  if (!n) return null;
  return <span className="r-like-count r-mono" title="Отметки «нравится»"><IconHeartFilled size={12} />{n}</span>;
}

// ---------------------------------------------------------------- now playing

function NowPlaying({ data, now, player, likes, reqUi }: {
  data: NowPayload; now: number; player: Player; likes: Likes; reqUi: RequestUi;
}) {
  const item = data.now!;
  const sec = data.show!.sections.find((s) => s.index === item.section);
  const kind = kindOf(item, sec);
  const isVoice = item.type === "announcement";
  const isJingle = isVoice && item.kind === "jingle";
  const elapsed = Math.min(item.duration, Math.max(0, now - item.started_at));
  const K = kind.icon;

  return (
    <section className="r-hero">
      <div className={!isVoice && item.thumbnail ? "r-cover" : "r-cover r-cover-logo"} key={`c${item.index}`}>
        {!isVoice && item.thumbnail ? <Cover src={item.thumbnail} size="100%" /> : <img src="/logo.png" alt="" />}
      </div>

      <div>
        <div className="r-eyebrow">
          <span className="r-kind" style={css({ "--c": kind.color })}><K size={15} stroke={2} />{kind.label}</span>
        </div>
        <div key={`t${item.index}`}>
          <h1 className="r-title">{isJingle ? data.station.name : item.title}</h1>
          {!isVoice && <p className="r-artist">{item.artist}</p>}
          {!isVoice && item.source === "request" && (
            <p className="r-note">{item.requester ? `По заявке: ${item.requester}` : "По заявке слушателя"}</p>
          )}
          {!isVoice && item.source !== "request" && sec?.kind === "extra" && sec.subtitle && <p className="r-note">Плейлист «{sec.subtitle}»</p>}
          {!isVoice && item.source !== "request" && sec?.kind === "related" && <p className="r-note">{sec.subtitle}</p>}
          {!isVoice && item.source !== "request" && sec?.kind === "favorites" && (
            <p className="r-note">{item.rank ? `№${item.rank} среди любимых треков слушателей` : sec.subtitle}</p>
          )}
          {isVoice && !isJingle && item.text && <blockquote className="r-quote">{item.text}</blockquote>}
        </div>

        <div className="r-progress">
          <div className="r-track-bar"><i style={{ width: `${(elapsed / item.duration) * 100}%` }} /></div>
          <div className="r-times r-mono">
            <span>{clock(elapsed)}</span>
            <span>-{clock(item.duration - elapsed)}</span>
          </div>
        </div>

        <div className="r-actions">
          <PlayButton player={player} />
          <div style={{ minWidth: 0 }}>
            <strong style={{ display: "flex", alignItems: "center", gap: 10 }}>
              {player.playing ? "Вы слушаете эфир" : "Слушать эфир"}
              {player.playing && <Eq />}
            </strong>
            <small>{likes.error || player.message}</small>
          </div>
          {!isVoice && item.video_id && <LikeButton id={item.video_id} likes={likes} size="lg" />}
        </div>
        <div className="r-hero-bar">
          <VolumeControl player={player} />
          <RequestButton data={data} ui={reqUi} />
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- show timeline

const tracksRu = (n: number) => `${n} ${plural(n, ["трек", "трека", "треков"])}`;

function ShowTimeline({ data, now }: { data: NowPayload; now: number }) {
  const show = data.show!;
  const pos = Math.min(show.total, Math.max(0, now - show.started_at));
  const secs = show.sections;
  const pl = show.playlist;
  // Each section runs until the next one starts (announcements between them included).
  const segEnd = (i: number) => (i + 1 < secs.length ? secs[i + 1].start : show.total);
  const stateOf = (i: number) => (pos >= segEnd(i) ? "done" : pos >= secs[i].start ? "active" : "next");
  const status = (i: number) => {
    const st = stateOf(i);
    if (st === "active") return `сейчас · ещё ${minutesRu(segEnd(i) - pos)}`;
    if (st === "next") return `через ${untilRu(secs[i].start - pos)}`;
    return "прозвучало";
  };

  return (
    <section className="r-section">
      <Head icon={IconTimeline} title="Сегодняшний эфир"
        side={<>До конца <b className="r-grad">{hoursRu(show.total - pos)}</b></>} />
      <p className="r-show-meta">
        {[
          pl.name,
          show.extra_playlists?.length ? `+ ${show.extra_playlists.map((ep) => ep.name).join(", ")}` : null,
          minutesRu(show.total),
          pl.rotating && `${pl.track_count} из ${pl.total_tracks} треков плейлиста`,
        ].filter(Boolean).join(" · ")}
      </p>

      <div className="r-chapters">
        {secs.map((s, i) => {
          const end = segEnd(i);
          const share = (end - s.start) / show.total;
          const fill = Math.min(1, Math.max(0, (pos - s.start) / Math.max(1, end - s.start)));
          const state = stateOf(i);
          const K = KIND_ICON[s.kind];
          // Kept short: what it is (the artists for "related") and when.
          const details = (
            <div className="r-tip">
              <b>{s.kind === "related" ? s.subtitle : s.kind === "extra" ? (s.subtitle || KIND_RU.extra) : KIND_RU[s.kind]}</b>
              <span className="r-mono">{timeRu(show.started_at + s.start)}–{timeRu(show.started_at + end)}</span>
            </div>
          );
          return (
            <Tooltip key={s.index} label={details} multiline maw={300} withArrow color="#0f2329"
              events={{ hover: true, focus: true, touch: true }}>
              <div className="r-chap" data-state={state} data-wide={share > 0.14 || undefined} tabIndex={0}
                aria-label={`${KIND_RU[s.kind]}, ${tracksRu(s.tracks)}, ${status(i)}`}
                style={css({ flexGrow: end - s.start, "--c": KIND_HEX[s.kind] })}>
                <i className="r-chap-fill" style={{ width: `${fill * 100}%` }} />
                <span className="r-chap-label">
                  <span className="r-chap-name"><K size={16} stroke={2} /><em>{KIND_SHORT[s.kind]}</em></span>
                  <small className="r-mono">{status(i)}</small>
                </span>
              </div>
            </Tooltip>
          );
        })}
      </div>

      {/* Clock time each section starts, under its block. */}
      <div className="r-marks r-mono">
        {secs.map((s, i) => (
          <span key={s.index} style={{ left: `${(s.start / show.total) * 100}%` }}
            data-minor={(segEnd(i) - s.start) / show.total < 0.1 || undefined}>
            {timeRu(show.started_at + s.start)}
          </span>
        ))}
        <span data-end style={{ left: "100%" }}>{timeRu(show.started_at + show.total)}</span>
      </div>

      <div className="r-legend">
        {(["playlist", "extra", "related", "favorites", "requests"] as const).filter((k) => k === "playlist" || secs.some((s) => s.kind === k)).map((k) => {
          const K = KIND_ICON[k];
          return (
            <span key={k}>
              <K size={16} stroke={2} style={{ color: KIND_HEX[k] }} />
              {KIND_RU[k]}
            </span>
          );
        })}
      </div>
    </section>
  );
}

function TrackList({ items, empty, numbered, likes, canLike }: {
  items: Item[]; empty: string; numbered?: boolean; likes: Likes; canLike?: boolean;
}) {
  if (!items.length) return <p className="r-empty">{empty}</p>;
  return (
    <ol className="r-list">
      {items.map((t, i) => (
        <li key={`${t.video_id ?? t.title}-${i}`} className="r-row" data-plain={!numbered || undefined}>
          {numbered && <span className="r-idx r-mono">{String(i + 1).padStart(2, "0")}</span>}
          <Cover src={t.thumbnail} size={48} />
          <div style={{ minWidth: 0 }}>
            <b>{t.title}</b>
            <span className="r-sub">
              <em>{t.artist}</em>
              {t.source === "extra" && (
                <span className="r-tag" data-extra><IconPlaylist size={12} />{t.playlist_name || "доп. плейлист"}</span>
              )}
              {t.source === "related" && <span className="r-tag"><IconSparkles size={12} />похожий</span>}
              {t.source === "favorites" && <span className="r-tag" data-fav><IconHeart size={12} />любимое</span>}
              {t.source === "request" && (
                <span className="r-tag" data-req>
                  <IconMusicPlus size={12} />{t.requester ? `заявка · ${t.requester}` : "заявка"}
                </span>
              )}
            </span>
          </div>
          <span className="r-row-end">
            {t.video_id && (canLike ? <LikeButton id={t.video_id} likes={likes} size="sm" />
              : <LikeCount n={likes.count(t.video_id)} />)}
            <span className="r-dur r-mono">{clock(t.duration)}</span>
          </span>
        </li>
      ))}
    </ol>
  );
}

// ---------------------------------------------------------------- off air

function NextShow({ data, now, reqUi }: { data: NowPayload; now: number; reqUi: RequestUi }) {
  const n = data.next_show;
  let left = n ? Math.max(0, new Date(n.starts_at).getTime() / 1000 - now) : 0;
  const d = Math.floor(left / 86400); left -= d * 86400;
  const h = Math.floor(left / 3600); left -= h * 3600;
  const m = Math.floor(left / 60);
  const s = Math.floor(left - m * 60);
  const pad = (x: number) => String(x).padStart(2, "0");
  const units: [string, string][] = [
    [String(d), plural(d, ["день", "дня", "дней"])],
    [pad(h), plural(h, ["час", "часа", "часов"])],
    [pad(m), "мин"],
    [pad(s), "сек"],
  ];

  return (
    <section className="r-hero">
      <div className="r-cover r-cover-logo"><img src="/logo.png" alt="" /></div>
      <div>
        <div className="r-eyebrow"><span className="r-live">Сейчас не в эфире</span></div>
        {n ? (
          <>
            <h1 className="r-title">Следующий эфир — {DAY_RU[n.day].toLowerCase()}, {timeRu(n.starts_at)}</h1>
            <p className="r-artist">
              {dayMonthRu(n.starts_at)}
              {n.playlist_name && <> · {n.playlist_name}</>}
              {n.extra_playlists?.length ? <> + {n.extra_playlists.map((ep) => ep.name).join(", ")}</> : null}
              {" · "}{minutesRu(n.duration_min * 60)}
            </p>
            <div className="r-countdown">
              {units.map(([value, label]) => (
                <div key={label} className="r-cd"><b>{value}</b><span>{label}</span></div>
              ))}
            </div>
          </>
        ) : (
          <h1 className="r-title">Эфиры пока не запланированы</h1>
        )}
        <div className="r-hero-req"><RequestButton data={data} ui={reqUi} /></div>
      </div>
    </section>
  );
}

/** A show that was live is coming back after a server restart. */
function BackSoon() {
  return (
    <section className="r-hero">
      <div className="r-cover r-cover-logo"><img src="/logo.png" alt="" /></div>
      <div>
        <div className="r-eyebrow"><span className="r-live">Эфир возвращается</span></div>
        <h1 className="r-title">Небольшая техническая пауза</h1>
        <p className="r-artist">Эфир скоро вернётся.</p>
        <div style={{ display: "flex", alignItems: "center", gap: 12, color: "var(--muted)", marginTop: 18 }}>
          <Loader size="sm" type="bars" color="#01d5eb" /> Подключаемся к эфиру…
        </div>
      </div>
    </section>
  );
}

// ---------------------------------------------------------------- song requests

interface SearchResult {
  video_id: string;
  title: string;
  artist: string;
  thumbnail: string;
  duration: number;
}

type RequestTab = "queue" | "mine";

interface RequestToast {
  id: number;
  event: RequestUpdateEvent["event"];
  request: SongRequest;
}

const TOAST_MS = 9000;
const ACTIVE_STATUSES: SongRequest["status"][] = ["playing", "queued", "pending"];

const requestStatusRu = (status: SongRequest["status"], mine: boolean) => {
  switch (status) {
    case "playing": return "В эфире";
    case "queued": return mine ? "Одобрено · в очереди" : "В очереди";
    case "pending": return "На проверке";
    case "played": return "Прозвучал";
    case "rejected": return "Отклонено";
  }
};

/**
 * State of the song-request window: open/closed, tab, the listener's own requests,
 * the "something changed" dot and the floating toasts for live updates.
 */
function useRequestUi(auth: TelegramAuth) {
  const [open, setOpen] = useState(false);
  const [tab, setTab] = useState<RequestTab>("queue");
  const [mine, setMine] = useState<SongRequest[]>([]);
  const [unread, setUnread] = useState(false);
  const [toasts, setToasts] = useState<RequestToast[]>([]);
  const openRef = useRef(open);
  openRef.current = open;
  const unreadRef = useRef(unread);
  unreadRef.current = unread;
  const toastId = useRef(0);
  const timers = useRef(new Map<number, number>());

  const upsert = useCallback((r: SongRequest) => {
    setMine((list) => {
      const next = list.some((x) => x.id === r.id) ? list.map((x) => (x.id === r.id ? { ...x, ...r } : x)) : [r, ...list];
      return next.sort((a, b) => b.id - a.id);
    });
  }, []);

  const loadMine = useCallback(async () => {
    try {
      const res = await fetch("/api/requests/mine", { cache: "no-store", credentials: "same-origin" });
      if (!res.ok) return;
      const d = await res.json().catch(() => null);
      const list: SongRequest[] = Array.isArray(d) ? d : d?.requests ?? [];
      setMine([...list].sort((a, b) => b.id - a.id));
    } catch {
      /* the next open or update refreshes it */
    }
  }, []);

  useEffect(() => {
    if (!auth.user) {
      setMine([]);
      return;
    }
    void loadMine();
  }, [auth.user?.id]);

  useEffect(() => {
    if (open && auth.user) void loadMine();
  }, [open]);

  useEffect(() => () => timers.current.forEach((t) => window.clearTimeout(t)), []);

  const dismissToast = useCallback((id: number) => {
    window.clearTimeout(timers.current.get(id));
    timers.current.delete(id);
    setToasts((l) => l.filter((t) => t.id !== id));
  }, []);

  const onUpdate = (u: RequestUpdateEvent) => {
    upsert(u.request);
    if (!openRef.current) setUnread(true);
    if (u.event !== "approved" && u.event !== "rejected" && u.event !== "playing") return;
    const id = ++toastId.current;
    setToasts((l) => [...l.slice(-3), { id, event: u.event, request: u.request }]);
    timers.current.set(id, window.setTimeout(() => dismissToast(id), TOAST_MS));
  };

  const openRequests = (to?: RequestTab) => {
    if (to) setTab(to);
    else if (unreadRef.current) setTab("mine");
    setUnread(false);
    setOpen(true);
  };

  const close = () => setOpen(false);

  return { open, tab, setTab, mine, unread, toasts, upsert, onUpdate, openRequests, close, dismissToast };
}

type RequestUi = ReturnType<typeof useRequestUi>;

/** Opens the song-request window: big in the hero, compact in the sticky player bar. */
function RequestButton({ data, ui, size = "hero" }: { data: NowPayload; ui: RequestUi; size?: "hero" | "bar" }) {
  if (data.requests_enabled === false) return null;
  const n = (data.requests ?? []).filter((r) => ACTIVE_STATUSES.includes(r.status)).length;
  return (
    <button className="r-req-open" data-size={size} type="button" onClick={() => ui.openRequests()}
      title="Заказать трек"
      aria-label={ui.unread ? "Заказать трек: есть обновления по вашим заявкам" : "Заказать трек"}>
      <IconMusicPlus size={size === "hero" ? 18 : 16} />
      <span className="r-req-text">{size === "hero" ? "Заказать трек" : "Заказать"}</span>
      {n > 0 && <span className="r-req-count r-mono">{n}</span>}
      {ui.unread && <i className="r-req-dot" aria-hidden />}
    </button>
  );
}

function RequestToasts({ ui }: { ui: RequestUi }) {
  if (!ui.toasts.length) return null;
  return (
    <div className="r-toasts" aria-live="polite">
      {ui.toasts.map((t) => {
        const r = t.request;
        const head = t.event === "approved" ? "Одобрено"
          : t.event === "rejected" ? "Отклонено" : "В эфире ваша заявка!";
        const I = t.event === "approved" ? IconCircleCheck : t.event === "rejected" ? IconBan : IconBroadcast;
        const line = `${r.artist ? `${r.artist} — ` : ""}${r.title}`;
        return (
          <div key={t.id} className="r-toast" data-event={t.event}>
            <button className="r-toast-body" type="button"
              onClick={() => { ui.dismissToast(t.id); ui.openRequests("mine"); }}>
              <I size={20} stroke={1.9} />
              <span>
                <b>{head}</b>
                <em>{line}</em>
                {t.event === "rejected" && r.note && <small>{r.note}</small>}
              </span>
            </button>
            <button className="r-toast-x" type="button" onClick={() => ui.dismissToast(t.id)} aria-label="Закрыть">
              <IconX size={15} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

function RequestRow({ r, mine }: { r: SongRequest; mine: boolean }) {
  return (
    <li className="r-row" data-plain data-req-status={r.status}>
      <Cover src={r.thumbnail} size={48} />
      <div style={{ minWidth: 0 }}>
        <b>{r.title}</b>
        <span className="r-sub">
          <em>{r.artist}</em>
          {!mine && <span className="r-tag" data-req>от {r.requester_name}</span>}
        </span>
        {r.status === "rejected" && r.note && <span className="r-req-note">💬 {r.note}</span>}
      </div>
      <span className="r-row-end">
        <span className="r-dur r-mono">{clock(r.duration)}</span>
        <span className="r-req-status" data-status={r.status}>{requestStatusRu(r.status, mine)}</span>
      </span>
    </li>
  );
}

function SongRequestModal({ data, auth, ui }: { data: NowPayload; auth: TelegramAuth; ui: RequestUi }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState<SearchResult[] | null>(null);
  const [searching, setSearching] = useState(false);
  const [sending, setSending] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const seq = useRef(0);

  const queue = (data.requests ?? []).filter((r) => ACTIVE_STATUSES.includes(r.status));
  const canLogin = auth.loaded && auth.ready;

  const search = async (e?: React.FormEvent) => {
    e?.preventDefault();
    setNotice("");
    setError("");
    if (!auth.user) {
      if (canLogin) auth.openLogin();
      else setError("Вход через Telegram сейчас недоступен.");
      return;
    }
    const query = q.trim();
    if (!query) return;
    const mine = ++seq.current;
    setSearching(true);
    setResults(null);
    try {
      const res = await fetch(`/api/requests/search?q=${encodeURIComponent(query)}`, {
        cache: "no-store", credentials: "same-origin",
      });
      const d = await res.json().catch(() => ({}));
      if (seq.current !== mine) return;
      if (res.status === 401) {
        auth.openLogin();
        return;
      }
      if (!res.ok) throw new Error(d?.error || "Не удалось выполнить поиск. Попробуйте ещё раз.");
      const found: SearchResult[] = (d.results ?? []).slice(0, 5);
      setResults(found);
      if (!found.length) setError("Ничего не нашлось.");
    } catch (err) {
      if (seq.current === mine) setError(err instanceof Error ? err.message : String(err));
    } finally {
      if (seq.current === mine) setSearching(false);
    }
  };

  const order = async (r: SearchResult) => {
    setError("");
    setNotice("");
    setSending(r.video_id);
    try {
      const res = await fetch("/api/requests", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ video_id: r.video_id }),
      });
      const d = await res.json().catch(() => ({}));
      if (res.status === 401) {
        auth.openLogin();
        return;
      }
      if (!res.ok) throw new Error(d?.error || "Не удалось отправить заявку.");
      if (d?.request) ui.upsert(d.request as SongRequest);
      setNotice(d?.request?.status === "pending" ? "На проверке." : "В очереди!");
      ui.setTab("mine");
      setResults(null);
      setQ("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSending(null);
    }
  };

  const bot = auth.botUsername;
  const tabs: [RequestTab, string, number][] = [
    ["queue", "Очередь эфира", queue.length],
    ["mine", "Мои заявки", ui.mine.length],
  ];

  return (
    <Modal
      opened={ui.open}
      onClose={ui.close}
      centered
      size="lg"
      radius="lg"
      title={<span className="r-modal-title"><IconMusicPlus size={20} /> Заказать трек</span>}
      classNames={{ content: "r-modal", header: "r-modal-head", close: "r-modal-close" }}
    >
      <div className="r-req-body">
        <p className="r-req-help">
          {bot
            ? <>Закажите трек здесь или в <a href={`https://t.me/${bot}`} target="_blank" rel="noopener noreferrer">@{bot}</a></>
            : "Закажите трек в эфир"}
        </p>

        <form className="r-req-form" onSubmit={search}>
          <div className="r-req-field">
            <input className="r-req-input" type="text" value={q} maxLength={200}
              onChange={(e) => setQ(e.target.value)}
              placeholder="Трек, артист или ссылка YouTube…" aria-label="Поиск трека" />
            {q && (
              <button className="r-req-clear" type="button" aria-label="Очистить"
                onClick={() => { seq.current += 1; setSearching(false); setQ(""); setResults(null); setError(""); setNotice(""); }}>
                <IconX size={15} />
              </button>
            )}
          </div>
          {auth.user ? (
            <button className="r-req-btn" type="submit" disabled={searching}>
              {searching ? <Loader size={14} color="#03222b" /> : <IconSearch size={16} />}
              Найти
            </button>
          ) : (
            <button className="r-req-btn" type="submit" disabled={!canLogin}>
              <IconBrandTelegram size={16} />
              Войти
            </button>
          )}
        </form>

        {notice && <p className="r-req-msg" data-ok role="status">{notice}</p>}
        {error && <p className="r-req-msg" data-err role="alert">{error}</p>}

        {results && results.length > 0 && (
          <div className="r-req-results">
            <span className="r-req-label">Результаты поиска</span>
            <ul className="r-list">
            {results.map((r) => (
              <li key={r.video_id} className="r-row" data-plain>
                <Cover src={r.thumbnail} size={48} />
                <div style={{ minWidth: 0 }}>
                  <b>{r.title}</b>
                  <span className="r-sub"><em>{r.artist}</em></span>
                </div>
                <span className="r-row-end">
                  <span className="r-dur r-mono">{clock(r.duration)}</span>
                  <button className="r-req-order" type="button" disabled={sending !== null} onClick={() => order(r)}>
                    {sending === r.video_id ? <Loader size={12} color="#ff922b" /> : <IconMusicPlus size={14} />}
                    Заказать
                  </button>
                </span>
              </li>
            ))}
            </ul>
          </div>
        )}

        <div className="r-seg" role="tablist">
          {tabs.map(([key, label, n]) => (
            <button key={key} type="button" role="tab" aria-selected={ui.tab === key}
              data-on={ui.tab === key || undefined} onClick={() => ui.setTab(key)}>
              {label}<span className="r-mono">{n}</span>
            </button>
          ))}
        </div>

        {ui.tab === "queue" ? (
          queue.length ? (
            <ul className="r-list">{queue.map((r) => <RequestRow key={r.id} r={r} mine={false} />)}</ul>
          ) : (
            <p className="r-empty">Очередь пуста.</p>
          )
        ) : !auth.user ? (
          <p className="r-empty">Войдите через Telegram.</p>
        ) : ui.mine.length ? (
          <ul className="r-list">{ui.mine.map((r) => <RequestRow key={r.id} r={r} mine />)}</ul>
        ) : (
          <p className="r-empty">Заявок пока нет.</p>
        )}
      </div>
    </Modal>
  );
}

// ---------------------------------------------------------------- schedule

function Schedule({ data }: { data: NowPayload }) {
  const liveDay = data.on_air ? data.show?.day : undefined;
  const nextDay = data.on_air ? undefined : data.next_show?.day;
  return (
    <section className="r-section">
      <Head icon={IconCalendarEvent} title="Расписание"
        side={<><IconWorld size={15} />Время по вашему часовому поясу</>} />
      <ul className="r-sched">
        {data.schedule.map((d) => {
          const isLive = d.day === liveDay;
          const isNext = d.day === nextDay;
          return (
            <li key={d.day} className="r-sched-row" data-off={!d.enabled || undefined} data-hl={isLive || isNext || undefined}>
              <div className="r-sched-day">{DAY_RU[d.day]}</div>
              <div className={isLive || isNext ? "r-sched-time r-grad" : "r-sched-time"}>
                {d.enabled && d.next_start ? timeRu(d.next_start) : "—"}
              </div>
              <div className="r-sched-info">
                <b>{d.enabled ? d.playlist_name || "Плейлист скоро появится" : "Эфира нет"}</b>
                {d.enabled && (
                  <span>
                    {minutesRu(d.duration_min * 60)}
                    {d.next_start && ` · ближайший ${dayMonthRu(d.next_start)}`}
                    {d.extra_playlists?.length
                      ? ` · + ${d.extra_playlists.map((ep) => `${ep.name} (${ep.share_pct}%)`).join(", ")}`
                      : ""}
                  </span>
                )}
              </div>
              <div className="r-sched-tag">
                {isLive && <span className="r-pill" data-live><IconBroadcast size={13} />В эфире</span>}
                {isNext && <span className="r-pill">Следующий</span>}
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

function Footer({ data }: { data: NowPayload }) {
  const url = `${location.origin}${STREAM_PATH}`;
  return (
    <footer className="r-foot">
      <p className="r-foot-tag">{data.station.tagline || data.station.name}</p>
      <div className="r-stream">
        Слушать в своём плеере
        <code>{url}</code>
        <CopyButton value={url}>
          {({ copied, copy }) => (
            <Button size="xs" variant="light" color="#01d5eb" onClick={copy}
              leftSection={copied ? <IconCheck size={14} /> : <IconCopy size={14} />}>
              {copied ? "Скопировано" : "Копировать"}
            </Button>
          )}
        </CopyButton>
      </div>
    </footer>
  );
}

// ---------------------------------------------------------------- sticky player bar

function PlayerBar({ data, now, player, likes, reqUi, shown }: {
  data: NowPayload; now: number; player: Player; likes: Likes; reqUi: RequestUi; shown: boolean;
}) {
  const item = data.now!;
  const isVoice = item.type === "announcement";
  const elapsed = Math.min(item.duration, Math.max(0, now - item.started_at));
  const title = isVoice ? kindOf(item, undefined).label : item.title;
  return (
    <div className="r-player" data-shown={shown || undefined} aria-hidden={!shown}>
      <span className="r-player-progress" style={{ width: `${(elapsed / item.duration) * 100}%` }} />
      <div className="r-wrap r-player-in">
        <PlayButton player={player} size={46} />
        {!isVoice && item.thumbnail
          ? <Cover src={item.thumbnail} size={44} />
          : <img src="/logo.png" alt="" style={{ height: 44, width: "auto" }} />}
        <div className="r-player-meta">
          <b>{title}</b>
          <span>
            <span className="r-live" data-on style={{ fontSize: 10 }}>Live</span>
            <em>{isVoice ? data.station.name : item.artist}</em>
            {player.playing && <Eq />}
          </span>
        </div>
        {!isVoice && item.video_id && <LikeButton id={item.video_id} likes={likes} />}
        <RequestButton data={data} ui={reqUi} size="bar" />
        <VolumeControl player={player} />
      </div>
    </div>
  );
}
