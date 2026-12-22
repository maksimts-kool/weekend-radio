import { Loader, Modal } from "@mantine/core";
import { IconBrandTelegram } from "@tabler/icons-react";
import type { TelegramAuth } from "./useTelegramAuth";

export const MODAL_CLASSES = { content: "r-modal", header: "r-modal-head", title: "r-modal-title", close: "r-modal-close" };

export function TelegramLoginModal({ auth }: { auth: TelegramAuth }) {
  return (
    <Modal opened={auth.modalOpen} onClose={auth.closeLogin} zIndex={400} centered size="sm" radius={6}
      title="Вход через Telegram" classNames={MODAL_CLASSES} closeButtonProps={{ "aria-label": "Закрыть" }}>
      <p className="r-modal-text">Вход нужен, чтобы ставить лайки и заказывать треки.</p>

      {auth.status === "loading" && <p className="r-wait" role="status"><Loader size={16} color="var(--mint)" />Готовим ссылку…</p>}

      {auth.status === "waiting" && auth.loginUrl && (
        <>
          <a className="r-play" href={auth.loginUrl} target="_blank" rel="noopener noreferrer">
            <IconBrandTelegram size={20} aria-hidden />Открыть Telegram
          </a>
          <p className="r-wait" role="status"><Loader size={16} color="var(--mint)" />Нажмите «Запустить» в боте. Окно закроется само.</p>
        </>
      )}

      {(auth.status === "expired" || auth.status === "error") && (
        <>
          <p className="r-msg" data-err role="alert">{auth.status === "expired" ? "Ссылка устарела." : auth.error}</p>
          <button className="r-play" type="button" onClick={auth.retry}>
            {auth.status === "expired" ? "Получить новую ссылку" : "Попробовать снова"}
          </button>
        </>
      )}
    </Modal>
  );
}
