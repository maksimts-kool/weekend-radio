// Ordering a song: search, the queue, the listener's own requests and their live updates.
import { useRef, useState } from "react";
import { Loader, Modal } from "@mantine/core";
import { IconBan, IconBrandTelegram, IconBroadcast, IconCircleCheck, IconSearch, IconX } from "@tabler/icons-react";
import type { NowPayload, SongRequest } from "../api";
import { Cover } from "../Cover";
import { clock } from "../format";
import { MODAL_CLASSES } from "./TelegramLogin";
import type { TelegramAuth } from "./useTelegramAuth";
import { ACTIVE_STATUSES, type RequestTab, type RequestUi } from "./useRequestUi";

interface SearchResult {
  video_id: string;
  title: string;
  artist: string;
  thumbnail: string;
  duration: number;
}

const requestStatusRu = (status: SongRequest["status"], mine: boolean) => {
  switch (status) {
    case "playing": return "В эфире";
    case "queued": return mine ? "Одобрено, в очереди" : "В очереди";
    case "pending": return "На проверке";
    case "played": return "Прозвучал";
    case "rejected": return "Отклонено";
  }
};

const TOAST = {
  approved: { head: "Заявка одобрена", icon: IconCircleCheck },
  rejected: { head: "Заявка отклонена", icon: IconBan },
  playing: { head: "Ваша заявка в эфире", icon: IconBroadcast },
};

export function RequestToasts({ ui }: { ui: RequestUi }) {
  return (
    <div className="r-toasts" aria-live="polite">
      {ui.toasts.map((t) => {
        const r = t.request;
        const { head, icon: I } = TOAST[t.event];
        return (
          <div key={t.id} className="r-toast" data-event={t.event}>
            <button className="r-toast-body" type="button"
              onClick={() => { ui.dismissToast(t.id); ui.openRequests("mine"); }}>
              <I size={20} stroke={1.6} aria-hidden />
              <span>
                <b>{head}</b>
                <span>{r.artist ? `${r.artist}, ` : ""}{r.title}</span>
                {t.event === "rejected" && r.note && <small>{r.note}</small>}
              </span>
            </button>
            <button className="r-icon-btn" type="button" onClick={() => ui.dismissToast(t.id)} aria-label="Закрыть">
              <IconX size={16} stroke={1.6} />
            </button>
          </div>
        );
      })}
    </div>
  );
}

function RequestRow({ r, mine }: { r: SongRequest; mine: boolean }) {
  return (
    <li className="r-row">
      <Cover src={r.thumbnail} size={52} radius="xs" />
      <div className="r-row-text">
        <b>{r.title}</b>
        <span>{r.artist}{!mine && <em>от {r.requester_name}</em>}</span>
        {r.status === "rejected" && r.note && <span className="r-row-note">{r.note}</span>}
      </div>
      <span className="r-row-end r-req-status" data-status={r.status}>{requestStatusRu(r.status, mine)}</span>
    </li>
  );
}

export function SongRequestModal({ data, auth, ui }: { data: NowPayload; auth: TelegramAuth; ui: RequestUi }) {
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
      if (!found.length) setError("Ничего не нашлось. Попробуйте другое название или ссылку YouTube.");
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
      setNotice(d?.request?.status === "pending" ? "Заявка отправлена на проверку." : "Готово, трек в очереди.");
      ui.setTab("mine");
      setResults(null);
      setQ("");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setSending(null);
    }
  };

  const clear = () => {
    seq.current += 1;
    setSearching(false);
    setQ("");
    setResults(null);
    setError("");
    setNotice("");
  };

  const bot = auth.botUsername;
  const tabs: [RequestTab, string, number][] = [
    ["queue", "Очередь эфира", queue.length],
    ["mine", "Мои заявки", ui.mine.length],
  ];
  const shown = ui.tab === "queue" ? queue : ui.mine;
  const empty = ui.tab === "queue" ? "Очередь пуста. Закажите первый трек."
    : auth.user ? "Вы ещё ничего не заказывали." : "Войдите через Telegram, чтобы увидеть свои заявки.";

  return (
    <Modal opened={ui.open} onClose={ui.close} centered size="lg" radius={6} title="Заказать трек"
      classNames={MODAL_CLASSES} closeButtonProps={{ "aria-label": "Закрыть" }}>
      <p className="r-modal-text">
        Найдите песню, и она прозвучит в эфире.
        {bot && <> Можно и в Telegram: <a href={`https://t.me/${bot}`} target="_blank" rel="noopener noreferrer">@{bot}</a></>}
      </p>

      <form className="r-search" onSubmit={search}>
        <div className="r-field">
          <input type="text" name="q" value={q} maxLength={200} autoComplete="off" enterKeyHint="search"
            onChange={(e) => setQ(e.target.value)}
            placeholder="Трек, артист или ссылка YouTube…" aria-label="Поиск трека" />
          {q && (
            <button className="r-icon-btn" type="button" aria-label="Очистить" onClick={clear}><IconX size={16} stroke={1.6} /></button>
          )}
        </div>
        {auth.user ? (
          <button className="r-play" type="submit" disabled={searching}>
            {searching ? <Loader size={18} color="currentColor" /> : <IconSearch size={18} aria-hidden />}Найти
          </button>
        ) : (
          <button className="r-play" type="submit" disabled={!canLogin}><IconBrandTelegram size={18} aria-hidden />Войти</button>
        )}
      </form>

      {notice && <p className="r-msg" data-ok role="status">{notice}</p>}
      {error && <p className="r-msg" data-err role="alert">{error}</p>}

      {results && results.length > 0 && (
        <section className="r-results">
          <h3>Нашлось</h3>
          <ul className="r-list">
            {results.map((r) => (
              <li key={r.video_id} className="r-row">
                <Cover src={r.thumbnail} size={52} radius="xs" />
                <div className="r-row-text">
                  <b>{r.title}</b>
                  <span>{r.artist}<em>{clock(r.duration)}</em></span>
                </div>
                <button className="r-btn" type="button" disabled={sending !== null} onClick={() => order(r)}
                  aria-label={`Заказать: ${r.title}`}>
                  {sending === r.video_id && <Loader size={14} color="currentColor" />}Заказать
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="r-tabs" role="tablist">
        {tabs.map(([key, label, n]) => (
          <button key={key} type="button" role="tab" id={`r-tab-${key}`} aria-controls="r-tabpanel"
            aria-selected={ui.tab === key} onClick={() => ui.setTab(key)}>
            {label}<span>{n}</span>
          </button>
        ))}
      </div>
      <div role="tabpanel" id="r-tabpanel" aria-labelledby={`r-tab-${ui.tab}`}>
        {shown.length
          ? <ul className="r-list">{shown.map((r) => <RequestRow key={r.id} r={r} mine={ui.tab === "mine"} />)}</ul>
          : <p className="r-empty">{empty}</p>}
      </div>
    </Modal>
  );
}
