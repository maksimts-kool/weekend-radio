import type { NowPayload } from "../api";
import { LargeCover } from "./Art";
import { LikeButton, PlayButton, Progress, RequestButton, VolumeControl } from "./controls";
import { headline, noteFor } from "./kinds";
import type { Likes } from "./useLikes";
import type { Player } from "./usePlayer";
import type { RequestUi } from "./useRequestUi";

/** The song on air: cover, title, progress and the main controls. */
export function NowPlaying({ data, clockOffset, player, likes, reqUi }: {
  data: NowPayload; clockOffset: number; player: Player; likes: Likes; reqUi: RequestUi;
}) {
  const item = data.now!;
  const sec = data.show!.sections.find((s) => s.index === item.section);
  const isVoice = item.type === "announcement";
  const { title, artist } = headline(item, data.station.name);
  const note = noteFor(item, sec);
  const status = likes.error || player.message;

  return (
    <section className="r-now" aria-label="Сейчас в эфире">
      <LargeCover src={isVoice ? undefined : item.thumbnail} />
      <div className="r-now-info">
        <h1 className="r-title" data-long={title.length > 44 ? "xl" : title.length > 22 ? "l" : undefined}>{title}</h1>
        <p className="r-artist">{artist}</p>
        {note && <p className="r-note">{note}</p>}
        {isVoice && item.kind !== "jingle" && item.text && <blockquote className="r-quote">{item.text}</blockquote>}
        <Progress start={item.started_at} duration={item.duration} clockOffset={clockOffset} times />
        <div className="r-actions">
          <PlayButton player={player} />
          <div className="r-actions-more">
            {!isVoice && item.video_id && <LikeButton id={item.video_id} title={item.title} likes={likes} boxed />}
            <RequestButton data={data} ui={reqUi} />
          </div>
          <VolumeControl player={player} />
        </div>
        <p className="r-status" role="status">{status}</p>
      </div>
    </section>
  );
}
