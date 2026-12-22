// Cover art for the song on air: a sharp cover, and the same picture blurred behind the page top.
import { useEffect, useState } from "react";

/**
 * The backend stores YouTube's 480 px thumbnail, whose centre square is only 270 px. Most videos
 * also have a 1280 px one; use it when it exists (YouTube answers with a 120 px stub when not).
 */
function useLargeCover(src: string | undefined): string | undefined {
  const [large, setLarge] = useState<{ from: string; url: string } | null>(null);
  useEffect(() => {
    if (!src || !/^https:\/\/i\.ytimg\.com\/vi\/[^/]+\/hqdefault\.jpg$/.test(src)) return;
    const url = src.replace("hqdefault", "maxresdefault");
    const img = new Image();
    img.onload = () => { if (img.naturalWidth > 480) setLarge({ from: src, url }); };
    img.src = url;
    return () => { img.onload = null; };
  }, [src]);
  return src && large?.from === src ? large.url : src;
}

export function LargeCover({ src }: { src?: string }) {
  const url = useLargeCover(src);
  if (!url) return <div className="r-cover r-cover-logo"><img src="/logo.png" alt="" width={454} height={564} /></div>;
  return <div className="r-cover" style={{ backgroundImage: `url("${url}")` }} />;
}

/** The page top takes its light from the cover; a new cover fades in over the previous one. */
export function Backdrop({ src }: { src?: string }) {
  const [layers, setLayers] = useState<string[]>(src ? [src] : []);
  // Announcements have no cover: keep the light of the last song.
  if (src && layers[layers.length - 1] !== src) setLayers([...layers.slice(-1), src]);
  return (
    <div className="r-backdrop" aria-hidden>
      {layers.map((s) => <i key={s} style={{ backgroundImage: `url("${s}")` }} />)}
    </div>
  );
}
