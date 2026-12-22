// What kind of thing is playing, in words.
import type { Item, Section } from "../api";
import { KIND_COLOR } from "../theme";
import { timeRu } from "./ru";

export const KIND_RU: Record<Section["kind"], string> = {
  playlist: "Из плейлиста", extra: "Доп. плейлист", related: "Похожие треки", favorites: "Любимое слушателей",
  requests: "Заявки слушателей",
};

/** The same in one word, for the narrow parts of the timeline. */
export const KIND_SHORT: Record<Section["kind"], string> = {
  playlist: "Плейлист", extra: "Доп.", related: "Похожие", favorites: "Любимое", requests: "Заявки",
};

/** Name of a section on the timeline; an additional playlist goes by its own name. */
export const sectionName = (s: Section) => (s.kind === "extra" && s.subtitle ? s.subtitle : KIND_RU[s.kind]);

export const timeRange = (from: number, to: number) => `${timeRu(from)}–${timeRu(to)}`;

/** The headline and second line for whatever is on air: a song, a jingle or the voice. */
export function headline(item: Item, stationName: string): { title: string; artist: string } {
  if (item.type !== "announcement") return { title: item.title, artist: item.artist };
  if (item.kind === "jingle") return { title: stationName, artist: "Позывной" };
  return { title: item.title || "Голос эфира", artist: "Голос эфира" };
}

/** Why this song is on: the request, the playlist or the artists it resembles. */
export function noteFor(item: Item, sec: Section | undefined): string {
  if (item.type === "announcement") return "";
  if (item.source === "request") return item.requester ? `По заявке: ${item.requester}` : "По заявке слушателя";
  switch (sec?.kind) {
    case "extra": return sec.subtitle ? `Плейлист «${sec.subtitle}»` : KIND_RU.extra;
    case "related": return sec.subtitle || KIND_RU.related;
    case "favorites": return item.rank ? `№${item.rank} среди любимых треков слушателей` : sec.subtitle || KIND_RU.favorites;
    default: return KIND_RU.playlist;
  }
}

/** Short origin of a song in a list; empty for ordinary playlist songs. */
export function originOf(t: Item): string {
  switch (t.source) {
    case "extra": return t.playlist_name || "доп. плейлист";
    case "related": return "похожий трек";
    case "favorites": return "любимое слушателей";
    case "request": return t.requester ? `заявка: ${t.requester}` : "заявка";
    default: return "";
  }
}

export const ORIGIN_COLOR: Record<NonNullable<Item["source"]>, string> = { ...KIND_COLOR, request: KIND_COLOR.requests };
