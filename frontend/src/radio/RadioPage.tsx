import { useCallback, useEffect, useRef, useState } from "react";
import { Button, CopyButton, Loader, Modal, Slider, Tooltip } from "@mantine/core";
import {
  IconBrandTelegram, IconBroadcast, IconCalendarEvent, IconCheck, IconCopy, IconExternalLink, IconHeadphones,
  IconHeart, IconHeartFilled, IconHistory, IconLogout, IconMicrophone2, IconMusic, IconPlayerPauseFilled,
  IconPlayerPlayFilled, IconPlaylist, IconSparkles, IconTimeline, IconVolume, IconVolume2, IconVolume3, IconWorld,
  type Icon,
} from "@tabler/icons-react";
import type { AuthMe, Item, NowPayload, Section, TelegramUser } from "../api";
import { clock } from "../format";
import { Cover } from "../Cover";
import { DAY_RU, dayMonthRu, hoursRu, minutesRu, plural, timeRu, untilRu } from "./ru";
import { useNowPlaying, useTick } from "./useNowPlaying";
import "./radio.css";

const STREAM_PATH = "/stream";

const KIND_RU: Record<Section["kind"], string> = {
  playlist: "Из плейлиста", extra: "Доп. плейлист", related: "Похожие треки", favorites: "Любимое слушателей",
};
const KIND_SHORT: Record<Section["kind"], string> = {
  playlist: "Плейлист", extra: "Доп.", related: "Похожие", favorites: "Любимое",
};
// "related" is a lighter shade of the brand blue so it stays readable on the dark background.
const KIND_HEX: Record<Section["kind"] | "voice", string> = {
  playlist: "#01f5a9", extra: "#ffb84d", related: "#5aa2ff", favorites: "#ff7ab6", voice: "#b197fc",
};
const KIND_ICON: Record<Section["kind"], Icon> = {
  playlist: IconMusic, extra: IconPlaylist, related: IconSparkles, favorites: IconHeart,
};

const css = (vars: Record<string, string | number>) => vars as React.CSSProperties;

export function RadioPage() {
  const auth = useTelegramAuth();
  const remoteLike = useRef<(videoId: string, liked: boolean) => void>(() => {});
  const { data, clockOffset } = useNowPlaying({
    reconnectKey: auth.user?.id ?? null,
    onMyLike: (videoId, liked) => remoteLike.current(videoId, liked),
  });
  const now = Date.now() / 1000 + clockOffset;
  useTick(250);

  const player = usePlayer(!!data?.on_air, !!data?.resuming);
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
            <div ref={heroRef}><NowPlaying data={live} now={now} player={player} likes={likes} /></div>
            <ShowTimeline data={live} now={now} />
            <div className="r-cols">
              <section className="r-section">
                <Head icon={IconPlaylist} title="Далее в эфире" />
                <TrackList items={live.up_next ?? []} empty="Это последний трек сегодняшнего эфира." numbered likes={likes} />
              </section>
              <section className="r-section">
                <Head icon={IconHistory} title="Недавно звучали" />
                <TrackList items={live.recent ?? []} empty="Эфир только начался." likes={likes} canLike />
              </section>
            </div>
          </>
        ) : data.resuming ? (
          <BackSoon player={player} />
        ) : (
          <NextShow data={data} now={now} />
        )}
        <Schedule data={data} />
        <Footer data={data} />
      </div>
      {live && <PlayerBar data={live} now={now} player={player} likes={likes} shown={!heroVisible} />}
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
  return (
    <div className="r-volume">
      <V size={20} />
      <Slider w={110} size="sm" color="#01d5eb" min={0} max={1} step={0.01} value={player.volume}
        onChange={player.setVolume} label={null} aria-label="Громкость" />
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
      </div>
    </header>
  );
}

// ---------------------------------------------------------------- player

const LISTENING_KEY = "wr-listening"; // when this tab last listened: carry on after a reload
const RESUME_AFTER_RELOAD_MS = 10 * 60 * 1000;

/**
 * The stream player. Once the listener presses play it keeps them connected: if the stream
 * drops (a redeploy, a server restart, a network blip) it reconnects by itself, and if the
 * show goes off air because the server restarted, it waits and rejoins when the show is back.
 */
function usePlayer(onAir: boolean, resuming: boolean) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false); // listening, or reconnecting to listen
  const [message, setMessage] = useState("");
  const [volume, setVolume] = useState(() => Number(localStorage.getItem("wr-volume") ?? 0.9));
  // Pressed play and not pause (or did so in this tab a few minutes ago, before a reload).
  const want = useRef(Date.now() - Number(sessionStorage.getItem(LISTENING_KEY) || 0) < RESUME_AFTER_RELOAD_MS);
  const retryTimer = useRef<number | undefined>(undefined);
  const attempts = useRef(0);
  const live = useRef({ onAir, resuming });
  live.current = { onAir, resuming };

  if (!audio.current && typeof Audio !== "undefined") {
    audio.current = new Audio();
    audio.current.preload = "none";
  }

  const setWant = (on: boolean) => {
    want.current = on;
    if (on) sessionStorage.setItem(LISTENING_KEY, String(Date.now()));
    else sessionStorage.removeItem(LISTENING_KEY);
  };

  const release = () => {
    window.clearTimeout(retryTimer.current);
    const a = audio.current;
    if (a && a.getAttribute("src")) {
      a.pause();
      a.removeAttribute("src");
      a.load();
    }
  };

  const stop = (msg = "") => {
    setWant(false);
    release();
    setPlaying(false);
    setMessage(msg);
  };

  const connect = async () => {
    window.clearTimeout(retryTimer.current);
    const a = audio.current!;
    a.src = `${STREAM_PATH}?t=${Date.now()}`;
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

  useEffect(() => {
    const a = audio.current!;
    a.volume = volume;
    localStorage.setItem("wr-volume", String(volume));
  }, [volume]);

  useEffect(() => {
    const a = audio.current!;
    const lost = () => a.getAttribute("src") && reconnect();
    const onWaiting = () => setMessage("Буферизация…");
    const onPlaying = () => {
      attempts.current = 0;
      setMessage("");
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
    a.addEventListener("error", lost);
    a.addEventListener("ended", lost);
    a.addEventListener("waiting", onWaiting);
    a.addEventListener("playing", onPlaying);
    return () => {
      window.clearInterval(stallTimer);
      a.removeEventListener("error", lost);
      a.removeEventListener("ended", lost);
      a.removeEventListener("waiting", onWaiting);
      a.removeEventListener("playing", onPlaying);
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
    setWant(true);
    attempts.current = 0;
    setPlaying(true);
    setMessage("Подключаемся…");
    await connect();
  };

  return { playing, message, volume, setVolume, toggle };
}

type Player = ReturnType<typeof usePlayer>;

// ---------------------------------------------------------------- Telegram auth & likes

type LoginStatus = "idle" | "loading" | "waiting" | "expired" | "error";

/**
 * Listener sign-in via Telegram bot deep-link. Keeps the radio page (and audio stream) open
 * while the listener taps Start in Telegram, then applies any pending like automatically.
 */
function useTelegramAuth() {
  const [user, setUser] = useState<TelegramUser | null>(null);
  const [ready, setReady] = useState(false);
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
    user, ready, loaded, modalOpen, loginUrl, status, error, pendingLike,
    openLogin, closeLogin, retry: startChallenge, logout, onUnauthenticated, clearPendingLike,
  };
}

type TelegramAuth = ReturnType<typeof useTelegramAuth>;

function TelegramLoginModal({ auth }: { auth: TelegramAuth }) {
  return (
    <Modal
      opened={auth.modalOpen}
      onClose={auth.closeLogin}
      centered
      size="sm"
      radius="lg"
      title={<span className="r-modal-title"><IconBrandTelegram size={20} /> Вход через Telegram</span>}
      classNames={{ content: "r-modal", header: "r-modal-head", close: "r-modal-close" }}
    >
      <div className="r-modal-body">
        <p className="r-modal-text">
          Войдите через Telegram, чтобы ставить лайки. Один аккаунт работает на сайте и в чате эфира — музыка не прервётся.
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
              <span>Нажмите «Запустить» в боте — страница обновится сама.</span>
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

function NowPlaying({ data, now, player, likes }: { data: NowPayload; now: number; player: Player; likes: Likes }) {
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
          {!isVoice && sec?.kind === "extra" && sec.subtitle && <p className="r-note">Плейлист «{sec.subtitle}»</p>}
          {!isVoice && sec?.kind === "related" && <p className="r-note">{sec.subtitle}</p>}
          {!isVoice && sec?.kind === "favorites" && (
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
        {(["playlist", "extra", "related", "favorites"] as const).filter((k) => k === "playlist" || secs.some((s) => s.kind === k)).map((k) => {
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

function NextShow({ data, now }: { data: NowPayload; now: number }) {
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
      </div>
    </section>
  );
}

/** A show that was live is coming back after a server restart. */
function BackSoon({ player }: { player: Player }) {
  return (
    <section className="r-hero">
      <div className="r-cover r-cover-logo"><img src="/logo.png" alt="" /></div>
      <div>
        <div className="r-eyebrow"><span className="r-live">Эфир возвращается</span></div>
        <h1 className="r-title">Небольшая техническая пауза</h1>
        <p className="r-artist">
          Эфир вернётся через минуту-другую.{" "}
          {player.playing ? "Звук включится сам, ничего нажимать не нужно." : "Страница обновится сама."}
        </p>
        <div style={{ display: "flex", alignItems: "center", gap: 12, color: "var(--muted)", marginTop: 18 }}>
          <Loader size="sm" type="bars" color="#01d5eb" /> Подключаемся к эфиру…
        </div>
      </div>
    </section>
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

function PlayerBar({ data, now, player, likes, shown }: {
  data: NowPayload; now: number; player: Player; likes: Likes; shown: boolean;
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
        <VolumeControl player={player} />
      </div>
    </div>
  );
}
