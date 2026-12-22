import { useCallback, useEffect, useRef, useState } from "react";
import type { TelegramAuth } from "./useTelegramAuth";

/**
 * Likes: tied to the signed-in Telegram account (shared with the Telegram group like button).
 * Counts arrive with every "now playing" update; personal heart state stays synced over WebSocket.
 */
export function useLikes(counts: Record<string, number> | undefined, auth: TelegramAuth) {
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

export type Likes = ReturnType<typeof useLikes>;
