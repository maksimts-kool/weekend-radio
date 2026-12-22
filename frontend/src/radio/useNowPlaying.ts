import { useEffect, useRef, useState } from "react";
import type { NowPayload, SongRequest } from "../api";

/** The signed-in listener's own song request was approved, declined or went on air. */
export interface RequestUpdateEvent {
  event: "approved" | "rejected" | "playing";
  request: SongRequest;
}

export interface NowPlayingOptions {
  /** Called when one of the signed-in listener's song requests changes state. */
  onRequestUpdate?: (u: RequestUpdateEvent) => void;
  /** Reconnect when the signed-in Telegram user changes so the server binds the socket to their id. */
  reconnectKey?: number | null;
  /** Called when the signed-in user toggles a like from Telegram or another browser tab. */
  onMyLike?: (videoId: string, liked: boolean) => void;
}

/** Live "now playing" state over WebSocket, falling back to polling while disconnected. */
export function useNowPlaying(opts: NowPlayingOptions = {}) {
  const { reconnectKey = null, onMyLike, onRequestUpdate } = opts;
  const [data, setData] = useState<NowPayload | null>(null);
  const [clockOffset, setClockOffset] = useState(0); // server time - local time, seconds
  const [connected, setConnected] = useState(false);
  const onMyLikeRef = useRef(onMyLike);
  onMyLikeRef.current = onMyLike;
  const onRequestUpdateRef = useRef(onRequestUpdate);
  onRequestUpdateRef.current = onRequestUpdate;

  useEffect(() => {
    let ws: WebSocket | null = null;
    let stopped = false;
    let retryMs = 1000;
    let pollTimer: number | undefined;
    let pingTimer: number | undefined;
    let reconnectTimer: number | undefined;

    const apply = (d: NowPayload) => {
      setClockOffset(d.server_time - Date.now() / 1000);
      setData(d);
    };
    const poll = async () => {
      try {
        const res = await fetch("/api/now", { cache: "no-store" });
        if (res.ok) apply(await res.json());
      } catch {
        /* try again on the next tick */
      }
    };
    const startPolling = () => {
      if (pollTimer === undefined) pollTimer = window.setInterval(poll, 8000);
    };
    const stopPolling = () => {
      window.clearInterval(pollTimer);
      pollTimer = undefined;
    };

    const connect = () => {
      const proto = location.protocol === "https:" ? "wss" : "ws";
      ws = new WebSocket(`${proto}://${location.host}/ws`);
      ws.onopen = () => {
        retryMs = 1000;
        setConnected(true);
        stopPolling();
        pingTimer = window.setInterval(() => ws?.readyState === WebSocket.OPEN && ws.send("ping"), 30000);
      };
      ws.onmessage = (e) => {
        const d = JSON.parse(e.data);
        if (d?.type === "now") apply(d);
        else if (d?.type === "my_like" && typeof d.video_id === "string") {
          onMyLikeRef.current?.(d.video_id, Boolean(d.liked));
        } else if (d?.type === "request_update" && d.request && typeof d.event === "string") {
          onRequestUpdateRef.current?.({ event: d.event, request: d.request });
        }
      };
      ws.onclose = () => {
        setConnected(false);
        window.clearInterval(pingTimer);
        if (stopped) return;
        startPolling();
        reconnectTimer = window.setTimeout(connect, retryMs);
        retryMs = Math.min(retryMs * 2, 30000);
      };
    };

    // A tab waking up (or the network coming back) refreshes the clock and live state at once.
    const wake = () => {
      if (stopped) return;
      if (ws?.readyState === WebSocket.OPEN) {
        ws.send("ping");
      } else {
        void poll();
        if (!ws || ws.readyState === WebSocket.CLOSED) {
          window.clearTimeout(reconnectTimer);
          connect();
        }
      }
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") wake();
    };
    document.addEventListener("visibilitychange", onVisible);
    window.addEventListener("online", wake);

    poll();
    connect();
    return () => {
      document.removeEventListener("visibilitychange", onVisible);
      window.removeEventListener("online", wake);
      stopped = true;
      ws?.close();
      stopPolling();
      window.clearInterval(pingTimer);
      window.clearTimeout(reconnectTimer);
    };
  }, [reconnectKey]);

  return { data, clockOffset, connected };
}

/** Re-render every ``ms`` milliseconds (progress bars, countdowns). */
export function useTick(ms = 250) {
  const [, setN] = useState(0);
  useEffect(() => {
    const t = window.setInterval(() => setN((n) => n + 1), ms);
    return () => window.clearInterval(t);
  }, [ms]);
}

/**
 * The current server time in seconds, refreshed every ``ms`` milliseconds. Call it in the small
 * component that shows the time, so a tick redraws only that and not the whole page.
 */
export function useServerNow(clockOffset: number, ms = 250) {
  useTick(ms);
  return Date.now() / 1000 + clockOffset;
}
