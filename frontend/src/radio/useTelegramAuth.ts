import { useCallback, useEffect, useRef, useState } from "react";
import type { AuthMe, TelegramUser } from "../api";

type LoginStatus = "idle" | "loading" | "waiting" | "expired" | "error";

/**
 * Listener sign-in via Telegram bot deep-link. Keeps the radio page (and audio stream) open
 * while the listener taps Start in Telegram, then applies any pending like automatically.
 */
export function useTelegramAuth() {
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

export type TelegramAuth = ReturnType<typeof useTelegramAuth>;
