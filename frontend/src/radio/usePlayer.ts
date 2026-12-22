// The stream player: connecting, staying at the live edge, reconnecting, and lock-screen controls.
import { useEffect, useRef, useState } from "react";
import type { NowPayload } from "../api";

export const STREAM_PATH = "/stream";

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
export function usePlayer(onAir: boolean, resuming: boolean) {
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

export type Player = ReturnType<typeof usePlayer>;

/** Lock-screen / headset controls and "now playing" info. Pause there stops the stream. */
export function useMediaSession(data: NowPayload | null, player: Player) {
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
