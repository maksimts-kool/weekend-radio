import type { NowPayload } from "../api";
import { Cover } from "../Cover";
import { LikeButton, PlayButton, Progress, RequestButton, VolumeControl } from "./controls";
import { headline } from "./kinds";
import type { Likes } from "./useLikes";
import type { Player } from "./usePlayer";
import type { RequestUi } from "./useRequestUi";

/** The same controls, pinned to the bottom once the main ones have scrolled away. */
export function PlayerBar({ data, clockOffset, player, likes, reqUi, shown }: {
  data: NowPayload; clockOffset: number; player: Player; likes: Likes; reqUi: RequestUi; shown: boolean;
}) {
  const item = data.now!;
  const isVoice = item.type === "announcement";
  const { title, artist } = headline(item, data.station.name);
  return (
    <div className="r-player" data-shown={shown || undefined} inert={!shown}>
      <Progress start={item.started_at} duration={item.duration} clockOffset={clockOffset} />
      <div className="r-wrap">
        <PlayButton player={player} compact />
        {!isVoice && item.thumbnail && <Cover src={item.thumbnail} size={48} radius="xs" />}
        <div className="r-row-text">
          <b>{title}</b>
          <span>{artist}</span>
        </div>
        {!isVoice && item.video_id && <LikeButton id={item.video_id} title={item.title} likes={likes} />}
        <RequestButton data={data} ui={reqUi} />
        <VolumeControl player={player} />
      </div>
    </div>
  );
}
