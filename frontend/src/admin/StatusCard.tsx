import { useMemo } from "react";
import { Box, Center, Group, Paper, Progress, SimpleGrid, Stack, Text } from "@mantine/core";
import { DAY_LABEL } from "../api";
import { Cover } from "../Cover";
import { clock, dayMonthOf, timeOf } from "../format";
import { useTick } from "../radio/useNowPlaying";
import { KIND_COLOR } from "../theme";
import { useAdmin } from "./ctx";
import "./status.css";

/** Current station status, floating in the bottom-right corner of every admin page.
 *  ``brief`` (on the Live page, which shows the details itself) shows only the on/off-air line. */
export function StatusCard({ brief = false }: { brief?: boolean }) {
  const { state } = useAdmin();
  useTick(1000);
  const now = state.now;
  const onAir = now.on_air;
  // Server clock offset, measured when each state arrives, so the progress bar moves every second.
  const offset = useMemo(() => state.server_time - Date.now() / 1000, [state.server_time]);
  const nowSec = Date.now() / 1000 + offset;
  const preparing = state.shows.filter((s) => s.progress);

  const head = (
    <Group justify="space-between" wrap="nowrap" gap="md">
      <Group gap={10} wrap="nowrap">
        <span className="status-dot" data-live={onAir || undefined} />
        <Text fw={800} size="sm" tt="uppercase" lts={1} c={onAir ? "red.5" : "dimmed"}>
          {onAir ? "On air" : "Off air"}
        </Text>
      </Group>
      {onAir && !brief && (
        <Text size="sm" c="dimmed">
          <Text span fw={700} c="bright">{now.listeners}</Text> listening
        </Text>
      )}
    </Group>
  );

  if (brief) {
    return (
      <Paper withBorder radius="xl" px="md" py={8} className="status-card" data-brief data-live={onAir || undefined}>
        {head}
      </Paper>
    );
  }

  return (
    <Paper component="a" href="#live" withBorder radius="lg" p="md" className="status-card"
      data-live={onAir || undefined} aria-label="Station status: open the Live page">
      <Stack gap="md">
        {head}
        {onAir && now.now ? <NowBlock nowSec={nowSec} /> : <NextBlock nowSec={nowSec} />}
        {!state.engine.liquidsoap && (
          <Text size="xs" c="yellow">⚠ Liquidsoap is not reachable</Text>
        )}
        {preparing.map((s) => (
          <Box key={s.id}>
            <Group justify="space-between" gap="xs" wrap="nowrap" mb={4}>
              <Text size="xs" fw={600} truncate>Preparing {DAY_LABEL[s.day]}</Text>
              <Text size="xs" c="dimmed" style={{ flex: "none" }}>{s.progress!.done}/{s.progress!.total}</Text>
            </Group>
            <Progress value={(s.progress!.done / s.progress!.total) * 100} size="sm" animated />
            <Text size="xs" c="dimmed" mt={4} truncate>{s.progress!.stage}</Text>
          </Box>
        ))}
      </Stack>
    </Paper>
  );
}

function NowBlock({ nowSec }: { nowSec: number }) {
  const { state } = useAdmin();
  const now = state.now;
  const item = now.now!;
  const show = now.show;
  const isVoice = item.type === "announcement";
  const section = show?.sections.find((s) => s.index === item.section);
  const elapsed = Math.min(item.duration, Math.max(0, nowSec - item.started_at));
  const color = isVoice ? KIND_COLOR.voice : KIND_COLOR[section?.kind ?? "playlist"];

  return (
    <Stack gap="sm">
      <Group gap="md" wrap="nowrap">
        {!isVoice && item.thumbnail ? (
          <Cover src={item.thumbnail} size={64} radius="md" />
        ) : (
          <Paper w={64} h={64} bg="dark.5" radius="md" style={{ flex: "none" }}>
            <Center h="100%" fz={28}>🎙</Center>
          </Paper>
        )}
        <Box miw={0}>
          <Text size="xs" c={`${color}.4`} fw={600} tt="uppercase">
            {isVoice ? "Announcement" : section?.kind === "related" ? "Related" : "Playlist"}
          </Text>
          <Text fw={700} size="md" lh={1.3} lineClamp={2}>{isVoice ? item.text || item.title : item.title}</Text>
          {!isVoice && <Text size="sm" c="dimmed" truncate>{item.artist}</Text>}
        </Box>
      </Group>
      <Box>
        <Progress value={(elapsed / item.duration) * 100} size="sm" color={color} transitionDuration={0} />
        <Group justify="space-between" mt={4}>
          <Text size="xs" c="dimmed" ff="monospace">{clock(elapsed)}</Text>
          <Text size="xs" c="dimmed" ff="monospace">-{clock(item.duration - elapsed)}</Text>
        </Group>
      </Box>
      {show && (
        <Text size="xs" c="dimmed" truncate>
          {show.playlist.name} · ends ~{timeOf(show.started_at + show.total)}
        </Text>
      )}
    </Stack>
  );
}

function NextBlock({ nowSec }: { nowSec: number }) {
  const { state } = useAdmin();
  const n = state.now.next_show;
  if (!n) return <Text size="sm" c="dimmed">No upcoming shows. Turn on a day on the Schedule page.</Text>;

  let left = Math.max(0, new Date(n.starts_at).getTime() / 1000 - nowSec);
  const d = Math.floor(left / 86400); left -= d * 86400;
  const h = Math.floor(left / 3600); left -= h * 3600;
  const m = Math.floor(left / 60);
  const s = Math.floor(left - m * 60);
  const pad = (x: number) => String(x).padStart(2, "0");
  const units: [string, string][] = [[String(d), "days"], [pad(h), "hours"], [pad(m), "min"], [pad(s), "sec"]];

  return (
    <Stack gap="sm">
      <Box>
        <Text size="xs" c="dimmed" tt="uppercase" fw={600}>Next show</Text>
        <Text fw={700} size="lg" lh={1.3}>{DAY_LABEL[n.day]}, {dayMonthOf(n.starts_at)} · {timeOf(n.starts_at)}</Text>
        {n.playlist_name && <Text size="sm" c="dimmed" truncate>{n.playlist_name}</Text>}
      </Box>
      <SimpleGrid cols={4} spacing={6}>
        {units.map(([value, label]) => (
          <Paper key={label} bg="dark.7" radius="md" py={6} ta="center">
            <Text fw={700} size="lg" ff="monospace" lh={1.2}>{value}</Text>
            <Text size="10px" c="dimmed" tt="uppercase">{label}</Text>
          </Paper>
        ))}
      </SimpleGrid>
    </Stack>
  );
}
