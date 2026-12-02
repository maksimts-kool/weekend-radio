import { useState } from "react";
import { Anchor, Badge, Box, Button, Card, Flex, Group, Paper, Stack, Text, TextInput } from "@mantine/core";
import { api, DAY_LABEL, DAYS, type DayName, type LibraryEntry } from "../api";
import { minutes } from "../format";
import { Cover } from "../Cover";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader } from "./ui";

const DAY_COLOR: Record<DayName, string> = { friday: "cyan", saturday: "blue", sunday: "grape" };

export function PlaylistsPane() {
  const { state } = useAdmin();
  const byPeriod = new Map(state.library.map((e) => [e.period, e]));
  // Periods around today, plus any older ones in the library.
  const keys = [...new Set([...state.periods.map((p) => p.key), ...state.library.map((e) => e.period)])].sort().reverse();
  const labels = new Map(state.periods.map((p) => [p.key, p.label]));

  return (
    <Stack gap="lg">
      <PaneHeader title="Playlists" />
      <Card withBorder padding="lg">
        <Text c="dimmed" mb="md" maw={820}>
          One playlist per two-month period. <b>Friday</b> plays the current period, <b>Saturday</b> the one before,
          <b> Sunday</b> the one before that. When a new period starts, add its playlist and every day moves one step back.
          Until you add it, the newest playlist you have counts as current.
        </Text>
        <Stack gap="sm">
          {keys.map((k) => (
            <LibraryRow key={k} period={k} label={labels.get(k) ?? periodLabel(k)} entry={byPeriod.get(k)}
              current={k === state.current_period} future={k > state.current_period} />
          ))}
        </Stack>
      </Card>
    </Stack>
  );
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
function periodLabel(key: string) {
  const [y, m] = key.split("-").map(Number);
  return `${MONTHS[m - 1]}–${MONTHS[m]} ${y}`;
}

function LibraryRow({ period, label, entry, current, future }: {
  period: string; label: string; entry?: LibraryEntry; current: boolean; future: boolean;
}) {
  const { state, run } = useAdmin();
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const plays = DAYS.filter((d) => state.resolved[d]?.period === period && state.days[d].source === "rotation");

  const save = async () => {
    setBusy(true);
    await run(() => api("/api/admin/library", { body: { period, url } }), `Saved ${label}`);
    setUrl("");
    setBusy(false);
  };
  const refresh = async () => {
    setBusy(true);
    await run(() => api(`/api/admin/library/${period}/refresh`, { body: {} }), "Playlist re-checked");
    setBusy(false);
  };
  const remove = () => confirmThen(`Remove the ${label} playlist from the library?`, "Remove",
    () => run(() => api(`/api/admin/library/${period}`, { method: "DELETE" }), "Removed"));

  return (
    <Paper withBorder p="md" bg="dark.6" opacity={future ? 0.6 : 1}
      style={current ? { borderColor: "var(--mantine-color-teal-7)" } : undefined}>
      <Flex gap="md" direction={{ base: "column", sm: "row" }}>
        <Box w={{ sm: 150 }} style={{ flex: "none" }}>
          <Text fw={700}>{label}</Text>
          {(current || future) && <Text size="xs" c="dimmed">{current ? "current period" : "upcoming"}</Text>}
          <Group gap={4} mt={6}>
            {plays.map((d) => <Badge key={d} size="sm" variant="light" color={DAY_COLOR[d]}>{DAY_LABEL[d]}</Badge>)}
          </Group>
        </Box>
        <Stack gap="sm" miw={0} style={{ flex: 1 }}>
          {entry ? (
            <Group wrap="nowrap" gap="sm">
              {entry.thumbnail && <Cover src={entry.thumbnail} size={44} />}
              <Box miw={0} style={{ flex: 1 }}>
                <Text fw={600} truncate>{entry.name || "Playlist"}</Text>
                <Text size="sm" c="dimmed">
                  {entry.track_count ? `${entry.track_count} songs · ${minutes(entry.duration)}` : "Not checked yet"}
                  {entry.duration > 2.2 * 3600 && " · longer than a show: songs rotate week to week"}
                  {" · "}<Anchor href={entry.url} target="_blank" rel="noreferrer" size="sm">open ↗</Anchor>
                </Text>
              </Box>
              <Group gap={6} wrap="nowrap">
                <Button size="xs" variant="default" onClick={refresh} disabled={busy}>Re-check</Button>
                <Button size="xs" color="red" variant="light" onClick={remove} disabled={busy}>Remove</Button>
              </Group>
            </Group>
          ) : (
            <Text size="sm" c="dimmed">No playlist for this period yet.</Text>
          )}
          <form onSubmit={(e) => { e.preventDefault(); save(); }}>
            <Group gap="xs" wrap="nowrap">
              <TextInput style={{ flex: 1 }} size="sm" value={url} onChange={(e) => setUrl(e.currentTarget.value)}
                placeholder={entry ? "Replace with another playlist link…" : "Paste a YouTube Music playlist link…"} />
              <Button size="sm" type="submit" disabled={!url.trim()} loading={busy}>Save</Button>
            </Group>
          </form>
        </Stack>
      </Flex>
    </Paper>
  );
}
