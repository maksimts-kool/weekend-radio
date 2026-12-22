import { IconBrandTelegram, IconLogout } from "@tabler/icons-react";
import type { NowPayload } from "../api";
import { plural } from "./ru";
import type { TelegramAuth } from "./useTelegramAuth";

export function TopBar({ data, auth }: { data: NowPayload; auth: TelegramAuth }) {
  const n = data.listeners;
  return (
    <header className="r-top">
      <a className="r-brand" href="/">
        <img src="/logo.png" alt="" width={43} height={54} />
        <span>
          <b>{data.station.name}</b>
          {data.on_air && (
            <span className="r-onair">В эфире{n > 0 && <i>, {n} {plural(n, ["слушает", "слушают", "слушают"])}</i>}</span>
          )}
        </span>
      </a>
      {auth.user ? (
        <div className="r-user">
          <span>{auth.user.name}</span>
          <button className="r-icon-btn" type="button" onClick={auth.logout} title="Выйти из Telegram" aria-label="Выйти из Telegram">
            <IconLogout size={18} stroke={1.6} />
          </button>
        </div>
      ) : auth.loaded && auth.ready ? (
        <button className="r-btn r-login" type="button" onClick={() => auth.openLogin()}
          title="Войти через Telegram, чтобы ставить лайки и заказывать треки">
          <IconBrandTelegram size={18} stroke={1.6} aria-hidden />Войти
        </button>
      ) : null}
    </header>
  );
}
