import { createTheme, type MantineColorsTuple } from "@mantine/core";
import type { DayName, Section, ShowStatus } from "./api";

/** The logo's three colours, each at shade 6: mint for actions and what is live, cyan and blue beside it. */
const mint: MantineColorsTuple = [
  "#e2fff5", "#c5ffeb", "#9dfddb", "#72fbcb", "#48f8bd", "#22f6b2", "#01f5a9", "#00c98b", "#009a6b", "#006c4b",
];
const sba: MantineColorsTuple = [
  "#dcfdff", "#b5f6fc", "#87eff8", "#57e7f3", "#2fe0ef", "#12dbed", "#01d5eb", "#00b3c6", "#008fa0", "#006d7a",
];
const blue: MantineColorsTuple = [
  "#e4f0ff", "#c6deff", "#a3c9ff", "#7fb3ff", "#5c9eff", "#428fff", "#2a80fb", "#1a68d6", "#1252ab", "#0b3c80",
];

/** Supporting colours, toned to sit on the blue-green panels: quiet tags, warnings and errors. */
const gray: MantineColorsTuple = [
  "#eaf1f3", "#d3e0e4", "#b9ccd2", "#a9bec5", "#8ba5ae", "#6f8992", "#4f6a74", "#34505b", "#24404b", "#1a333d",
];
const yellow: MantineColorsTuple = [
  "#fff8e6", "#ffefc9", "#ffe3a0", "#ffd77a", "#ffcf66", "#ffc857", "#f0b63f", "#b98623", "#5a4a26", "#3a3a2a",
];
const red: MantineColorsTuple = [
  "#fff0ef", "#ffdad8", "#ffbdb9", "#ffa09a", "#ff857e", "#f96c64", "#e5534b", "#b93a35", "#6e2f35", "#452a33",
];

/** Dark blue-green surfaces shared with the radio page: body (7), panels (6), lines (4), muted text (2). */
const dark: MantineColorsTuple = [
  "#f0f6f7", "#d3e0e4", "#a9bec5", "#6f8992", "#24404b", "#15303a", "#0e222b", "#07151c", "#051016", "#030a0e",
];

const font = '"Golos Text Variable", ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif';

export const theme = createTheme({
  primaryColor: "mint",
  colors: { mint, sba, blue, gray, yellow, red, dark },
  black: "#03222b", // text on mint
  autoContrast: true,
  primaryShade: { light: 6, dark: 6 },
  radius: { xs: "2px", sm: "3px", md: "4px", lg: "6px", xl: "8px" },
  defaultRadius: "md",
  cursorType: "pointer",
  fontFamily: font,
  fontFamilyMonospace: font, // times line up through tabular figures, no second typeface
  headings: { fontFamily: font, fontWeight: "500" },
  components: {
    Badge: { defaultProps: { tt: "none", fw: 500, radius: "sm" } },
    Button: { defaultProps: { fw: 500 } },
    Loader: { defaultProps: { type: "oval" } },
  },
});

/** One colour per kind of section, the same on the radio page and in the control panel. */
export const KIND_COLOR: Record<Section["kind"] | "voice", string> = {
  playlist: "#01f5a9",
  extra: "#01d5eb",
  related: "#4f97ff",
  favorites: "#ff8fb3",
  requests: "#ffc857",
  voice: "#a9bec5",
};

export const SECTION_LABEL: Record<Section["kind"], string> = {
  playlist: "Playlist",
  extra: "Extra playlist",
  related: "Related",
  favorites: "Most favorited",
  requests: "Requests",
};

export const DAY_COLOR: Record<DayName, string> = { friday: "mint", saturday: "sba", sunday: "blue" };

/** Status tags: good, waiting, wrong or merely past. */
export const TONE = { good: "#01f5a9", info: "#01d5eb", wait: "#ffc857", bad: "#ffa09a", quiet: "#a9bec5" };

export const STATUS_COLOR: Record<ShowStatus, string> = {
  planned: TONE.quiet,
  preparing: TONE.wait,
  ready: TONE.good,
  live: TONE.good,
  failed: TONE.bad,
  done: TONE.quiet,
  stopped: TONE.wait,
  missed: TONE.quiet,
};
