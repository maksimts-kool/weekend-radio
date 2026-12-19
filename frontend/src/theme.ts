import { createTheme, type MantineColorsTuple } from "@mantine/core";
import type { DayName, Section, ShowStatus } from "./api";

/** SBA brand cyan (#01d5eb at shade 6), from the logo / branding/banner.html. */
const sba: MantineColorsTuple = [
  "#dcfdff", "#b5f6fc", "#87eff8", "#57e7f3", "#2fe0ef", "#12dbed", "#01d5eb", "#00b3c6", "#008fa0", "#006d7a",
];

/**
 * Dark palette matched to the public page: flat near-black teal body (7), slightly lighter
 * surfaces for cards and inputs (6), hairline borders (4), muted text (2).
 */
const dark: MantineColorsTuple = [
  "#eaf6f8", "#b9d0d6", "#86a3ab", "#56717a", "#22373e", "#172a30", "#0b1b21", "#050e12", "#040b0e", "#020708",
];

export const theme = createTheme({
  primaryColor: "sba",
  colors: { sba, dark },
  autoContrast: true,
  primaryShade: { light: 6, dark: 6 },
  defaultRadius: "md",
  fontFamily: '"Inter Variable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif',
  fontFamilyMonospace: '"JetBrains Mono Variable", ui-monospace, Menlo, Consolas, monospace',
  headings: { fontFamily: '"Unbounded Variable", ui-sans-serif, system-ui, sans-serif', fontWeight: "600" },
});

/** Colour of a show section (and its tracks) everywhere in the UI. */
export const KIND_COLOR: Record<Section["kind"] | "voice", string> = {
  playlist: "teal",
  extra: "yellow",
  related: "blue",
  favorites: "red",
  requests: "orange",
  voice: "grape",
};

export const SECTION_LABEL: Record<Section["kind"], string> = {
  playlist: "Playlist",
  extra: "Extra playlist",
  related: "Related",
  favorites: "Most favorited",
  requests: "Requests",
};

/** Colour of each broadcast day, kept clear of the section colours above. */
export const DAY_COLOR: Record<DayName, string> = { friday: "orange", saturday: "pink", sunday: "lime" };

export const STATUS_COLOR: Record<ShowStatus, string> = {
  planned: "yellow",
  preparing: "yellow",
  ready: "green",
  live: "red",
  failed: "red",
  done: "gray",
  stopped: "gray",
  missed: "gray",
};
