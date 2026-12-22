import { useCallback, useEffect, useRef, useState } from "react";
import type { SongRequest } from "../api";
import type { RequestUpdateEvent } from "./useNowPlaying";
import type { TelegramAuth } from "./useTelegramAuth";

export type RequestTab = "queue" | "mine";

interface RequestToast {
  id: number;
  event: RequestUpdateEvent["event"];
  request: SongRequest;
}

const TOAST_MS = 9000;
export const ACTIVE_STATUSES: SongRequest["status"][] = ["playing", "queued", "pending"];

/**
 * State of the song-request window: open/closed, tab, the listener's own requests,
 * the "something changed" dot and the floating toasts for live updates.
 */
export function useRequestUi(auth: TelegramAuth) {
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

export type RequestUi = ReturnType<typeof useRequestUi>;
