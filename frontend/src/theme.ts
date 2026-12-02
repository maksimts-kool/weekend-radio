import { createTheme } from "@mantine/core";
import type { DayName, Section, ShowStatus } from "./api";

export const theme = createTheme({
  primaryColor: "cyan",
  defaultRadius: "md",
  fontFamily: 'ui-sans-serif, system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif',
  fontFamilyMonospace: 'ui-monospace, "SF Mono", Menlo, Consolas, monospace',
});

/** Colour of a show section (and its tracks) everywhere in the UI. */
export const KIND_COLOR: Record<Section["kind"] | "voice", string> = {
  playlist: "teal",
  related: "blue",
  voice: "grape",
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
