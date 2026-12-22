import { IconHeart } from "@tabler/icons-react";
import type { Item } from "../api";
import { Cover } from "../Cover";
import { clock } from "../format";
import { LikeButton } from "./controls";
import { ORIGIN_COLOR, originOf } from "./kinds";
import type { Likes } from "./useLikes";

/** Songs before or after the current one. Only songs that have played can be liked. */
export function TrackList({ id, title, items, empty, likes, played }: {
  id: string; title: string; items: Item[]; empty: string; likes: Likes; played?: boolean;
}) {
  return (
    <section className="r-section" aria-labelledby={id}>
      <h2 id={id}>{title}</h2>
      {items.length ? (
        <ol className="r-list">
          {items.map((t, i) => {
            const origin = originOf(t);
            const n = t.video_id ? likes.count(t.video_id) : 0;
            return (
              <li key={`${t.video_id ?? t.title}-${i}`} className="r-row">
                <Cover src={t.thumbnail} size={52} radius="xs" />
                <div className="r-row-text">
                  <b>{t.title}</b>
                  <span>{t.artist}{origin && <em style={{ color: ORIGIN_COLOR[t.source!] }}>{origin}</em>}</span>
                </div>
                {played ? (
                  t.video_id && <LikeButton id={t.video_id} title={t.title} likes={likes} />
                ) : (
                  <span className="r-row-end">
                    {n > 0 && <span className="r-likes" title="Отметки «нравится»"><IconHeart size={15} stroke={1.6} aria-hidden />{n}</span>}
                    {clock(t.duration)}
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      ) : (
        <p className="r-empty">{empty}</p>
      )}
    </section>
  );
}
