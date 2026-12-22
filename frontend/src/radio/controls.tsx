// Buttons and small controls shared by the page, the lists and the sticky player bar.
import { useEffect, useRef } from "react";
import { Slider } from "@mantine/core";
import {
  IconHeart, IconHeartFilled, IconPlayerPauseFilled, IconPlayerPlayFilled, IconVolume, IconVolume2, IconVolume3,
} from "@tabler/icons-react";
import type { NowPayload } from "../api";
import { clock } from "../format";
import type { Likes } from "./useLikes";
import { useServerNow } from "./useNowPlaying";
import type { Player } from "./usePlayer";
import { ACTIVE_STATUSES, type RequestUi } from "./useRequestUi";

export function PlayButton({ player, compact }: { player: Player; compact?: boolean }) {
  const I = player.playing ? IconPlayerPauseFilled : IconPlayerPlayFilled;
  const label = player.playing ? "Пауза" : "Слушать эфир";
  return (
    <button className="r-play" type="button" data-compact={compact || undefined} onClick={player.toggle}
      aria-label={compact ? label : undefined}>
      <I size={20} aria-hidden />
      {!compact && label}
    </button>
  );
}

export function VolumeControl({ player }: { player: Player }) {
  const V = player.volume === 0 ? IconVolume3 : player.volume < 0.5 ? IconVolume2 : IconVolume;
  const lastLoud = useRef(1); // volume to come back to when unmuting
  useEffect(() => {
    if (player.volume > 0) lastLoud.current = player.volume;
  }, [player.volume]);
  const toggleMute = () => player.setVolume(player.volume === 0 ? lastLoud.current || 1 : 0);
  const label = player.volume === 0 ? "Включить звук" : "Выключить звук";
  return (
    <div className="r-volume">
      <button className="r-icon-btn" onClick={toggleMute} type="button" aria-label={label} title={label}>
        <V size={20} stroke={1.6} />
      </button>
      <Slider className="r-vol-slider" size={3} thumbSize={14} min={0} max={1} step={0.01} value={player.volume}
        onChange={player.setVolume} label={null} thumbLabel="Громкость" />
    </div>
  );
}

export function LikeButton({ id, title: song, likes, boxed }: { id: string; title: string; likes: Likes; boxed?: boolean }) {
  const on = likes.mine.has(id);
  const n = likes.count(id);
  const I = on ? IconHeartFilled : IconHeart;
  const hint = !likes.signedIn
    ? "Войти через Telegram, чтобы поставить лайк"
    : on
      ? "Вам нравится. Нажмите ещё раз, чтобы убрать"
      : "Нравится: самые любимые треки звучат в конце эфира";
  return (
    <button className={boxed ? "r-btn r-like" : "r-like"} type="button" data-on={on || undefined}
      onClick={() => likes.toggle(id)} aria-pressed={on} aria-label={`Нравится: ${song}${n ? `, отметок: ${n}` : ""}`} title={hint}>
      <I size={20} stroke={1.6} aria-hidden />
      {n > 0 && <span>{n}</span>}
    </button>
  );
}

/** Opens the song-request window. */
export function RequestButton({ data, ui, primary }: { data: NowPayload; ui: RequestUi; primary?: boolean }) {
  if (data.requests_enabled === false) return null;
  const n = (data.requests ?? []).filter((r) => ACTIVE_STATUSES.includes(r.status)).length;
  return (
    <button className={primary ? "r-play" : "r-btn"} type="button" onClick={() => ui.openRequests()}
      aria-label={ui.unread ? "Заказать трек: есть обновления по вашим заявкам" : undefined}
      title={n ? `Заявок в очереди: ${n}` : undefined}>
      Заказать трек
      {n > 0 && <span className="r-count">{n}</span>}
      {ui.unread && <i className="r-dot" aria-hidden />}
    </button>
  );
}

/** Progress of the current item; ticks on its own so the page around it stays still. */
export function Progress({ start, duration, clockOffset, times }: {
  start: number; duration: number; clockOffset: number; times?: boolean;
}) {
  const now = useServerNow(clockOffset, 250);
  const elapsed = Math.min(duration, Math.max(0, now - start));
  return (
    <div className="r-progress">
      <div className="r-bar" aria-hidden><i style={{ transform: `scaleX(${duration ? elapsed / duration : 0})` }} /></div>
      {times && <div className="r-times"><span>{clock(elapsed)}</span><span>{clock(duration)}</span></div>}
    </div>
  );
}
