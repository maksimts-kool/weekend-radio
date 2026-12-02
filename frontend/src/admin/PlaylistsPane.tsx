import { useState } from "react";
import { ActionIcon, Badge, Box, Button, Card, Flex, Group, Stack, Text, TextInput, Tooltip } from "@mantine/core";
import { IconExternalLink, IconRefresh, IconTrash } from "@tabler/icons-react";
import { api, DAY_LABEL, DAYS, type LibraryEntry } from "../api";
import { minutes } from "../format";
import { Cover } from "../Cover";
import { DAY_COLOR } from "../theme";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader } from "./ui";


export function PlaylistsPane() {
  const { state } = useAdmin();
  const byPeriod = new Map(state.library.map((e) => [e.period, e]));
  // Periods around today, plus any older ones in the library.
  const keys = [...new Set([...state.periods.map((p) => p.key), ...state.library.map((e) => e.period)])].sort().reverse();
  const labels = new Map(state.periods.map((p) => [p.key, p.label]));

  return (
    <Stack gap="lg">
      <PaneHeader title="Playlists" />
      <Card withBorder padding="lg" radius="lg">
        <Text c="dimmed" size="sm" mb="lg" maw={820}>
          One playlist per two-month period. <b>Friday</b> plays the current period, <b>Saturday</b> the one before,
          <b> Sunday</b> the one before that. When a new period starts, add its playlist and every day moves one step back.
          Until you add it, the newest playlist you have counts as current.
        </Text>
        <div className="rows">
          {keys.map((k) => (
            <LibraryRow key={k} period={k} label={labels.get(k) ?? periodLabel(k)} entry={byPeriod.get(k)}
              current={k === state.current_period} future={k > state.current_period} />
          ))}
        </div>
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
    <div className="row" style={{ opacity: future ? 0.6 : 1 }}>
      <Flex gap="md" direction={{ base: "column", sm: "row" }}>
        <Box w={{ sm: 170 }} style={{ flex: "none" }}>
          <Text fw={600} ff="monospace" style={{ whiteSpace: "nowrap" }}>{label}</Text>
          <Group gap={4} mt={6}>
            {current && <Badge size="sm" variant="light" tt="none" fw={500}>current</Badge>}
            {future && <Badge size="sm" variant="light" color="gray" tt="none" fw={500}>upcoming</Badge>}
            {plays.map((d) => <Badge key={d} size="sm" variant="dot" color={DAY_COLOR[d]} tt="none" fw={500}>{DAY_LABEL[d]}</Badge>)}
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
                </Text>
              </Box>
              <Group gap={4} wrap="nowrap">
                <Tooltip label="Open on YouTube Music">
                  <ActionIcon component="a" href={entry.url} target="_blank" rel="noreferrer" variant="subtle" color="gray"
                    aria-label="Open on YouTube Music"><IconExternalLink size={16} /></ActionIcon>
                </Tooltip>
                <Tooltip label="Re-check">
                  <ActionIcon variant="subtle" color="gray" onClick={refresh} disabled={busy} aria-label="Re-check">
                    <IconRefresh size={16} />
                  </ActionIcon>
                </Tooltip>
                <Tooltip label="Remove">
                  <ActionIcon variant="subtle" color="red" onClick={remove} disabled={busy} aria-label="Remove">
                    <IconTrash size={16} />
                  </ActionIcon>
                </Tooltip>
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
    </div>
  );
}
