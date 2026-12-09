import { useEffect, useRef, useState } from "react";
import type { NowPayload } from "../api";

export interface NowPlayingOptions {
  /** Reconnect when the signed-in Telegram user changes so the server binds the socket to their id. */
  reconnectKey?: number | null;
  /** Called when the signed-in user toggles a like from Telegram or another browser tab. */
  onMyLike?: (videoId: string, liked: boolean) => void;
}

/** Live "now playing" state over WebSocket, falling back to polling while disconnected. */
export function useNowPlaying(opts: NowPlayingOptions = {}) {
  const { reconnectKey = null, onMyLike } = opts;
  const [data, setData] = useState<NowPayload | null>(null);
  const [clockOffset, setClockOffset] = useState(0); // server time - local time, seconds
  const [connected, setConnected] = useState(false);
  const onMyLikeRef = useRef(onMyLike);
  onMyLikeRef.current = onMyLike;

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
        apply(await (await fetch("/api/now", { cache: "no-store" })).json());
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

    poll();
    connect();
    return () => {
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
