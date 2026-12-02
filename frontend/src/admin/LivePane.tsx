import { useState, type FormEvent } from "react";
import {
  Badge, Box, Button, Card, Center, Flex, Group, NumberInput, Paper, Progress, SegmentedControl, SimpleGrid, Stack, Text,
  Title,
} from "@mantine/core";
import { api, DAY_LABEL, DAYS, type DayName } from "../api";
import { clock, dateTimeOf, minutes, timeOf } from "../format";
import { useTick } from "../radio/useNowPlaying";
import { Cover } from "../Cover";
import { KIND_COLOR, STATUS_COLOR } from "../theme";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader, Pills } from "./ui";
import "./status.css";

export function LivePane() {
  const { state, run } = useAdmin();
  useTick(500);
  const now = state.now;
  const item = now.now;
  const offset = state.server_time - Date.now() / 1000;
  const elapsed = item ? Math.min(item.duration, Math.max(0, Date.now() / 1000 + offset - item.started_at)) : 0;
  const section = item && now.show?.sections.find((s) => s.index === item.section);
  const isVoice = item?.type === "announcement";

  return (
    <Stack gap="lg">
      <PaneHeader title="Live">
        <Group gap={10} wrap="nowrap">
          <span className="status-dot" data-live={now.on_air || undefined} />
          <Text fw={800} size="sm" tt="uppercase" lts={1} c={now.on_air ? "red.5" : "dimmed"}>
            {now.on_air ? "On air" : "Off air"}
          </Text>
        </Group>
      </PaneHeader>

      <Integrations />

      {now.on_air && item && (
      <Card withBorder padding="lg">
          <Flex gap="lg" direction={{ base: "column", md: "row" }} align={{ md: "center" }}>
            {item.thumbnail ? (
              <Cover src={item.thumbnail} size={120} radius="md" />
            ) : (
              <Paper w={120} h={120} bg="dark.5"><Center h="100%" fz={48}>🎙</Center></Paper>
            )}
            <Box miw={0} style={{ flex: 1 }}>
              <Group gap="xs">
                <Badge variant="light" color={isVoice ? KIND_COLOR.voice : KIND_COLOR[section?.kind ?? "playlist"]}>
                  {isVoice ? "Announcement" : section?.kind === "related" ? "Related" : "Playlist"}
                </Badge>
                <Text size="sm" c="dimmed">{section?.subtitle}</Text>
              </Group>
              <Title order={3} mt="xs" style={{ overflowWrap: "anywhere" }}>{item.title}</Title>
              <Text c="dimmed">{item.type === "track" ? item.artist : item.text}</Text>
              <Progress value={(elapsed / item.duration) * 100} size="sm" mt="md" transitionDuration={0} />
              <Group justify="space-between" mt={6}>
                <Text size="xs" c="dimmed" ff="monospace">{clock(elapsed)} / {clock(item.duration)}</Text>
                <Text size="xs" c="dimmed">
                  Show ends ~{now.show && timeOf(now.show.started_at + now.show.total)}
                </Text>
              </Group>
            </Box>
            <Stack gap="xs" w={{ md: 180 }}>
              <Paper bg="dark.6" p="sm" ta="center">
                <Text fz={26} fw={700}>{now.listeners}</Text>
                <Text size="xs" c="dimmed">listening (peak {state.engine.peak_listeners})</Text>
              </Paper>
              <Button variant="default" onClick={() => run(() => api("/api/admin/live/skip", { body: {} }), "Skipped")}>
                Skip ⏭
              </Button>
              <Button color="red" variant="light" onClick={() => confirmThen(
                "Stop the broadcast now? Listeners will be disconnected.", "Stop broadcast",
                () => run(() => api("/api/admin/live/stop", { body: {} }), "Broadcast stopped"),
              )}>
                Stop broadcast
              </Button>
            </Stack>
          </Flex>
      </Card>
      )}

      <AirNow />

      <Card withBorder padding="lg">
        <Title order={4} mb="md">Upcoming shows</Title>
        {state.upcoming.length === 0 && <Text c="dimmed">Nothing scheduled.</Text>}
        <SimpleGrid cols={{ base: 1, md: 2, xl: 3 }} spacing="sm">
          {state.upcoming.map((u) => {
            const show = state.shows.find((s) => s.id === u.id);
            const res = state.resolved[u.day];
            return (
              <Paper key={u.id} bg="dark.6" p="sm">
                <Group justify="space-between" wrap="nowrap" mb={6} gap="xs">
                  <Text fw={600} truncate miw={0}>{dateTimeOf(u.start)}</Text>
                  {show ? (
                    <Badge variant="light" color={STATUS_COLOR[show.status]} style={{ flexShrink: 0 }}>{show.status}</Badge>
                  ) : (
                    <Button size="xs" variant="default" style={{ flexShrink: 0 }}
                      onClick={() => run(() => api("/api/admin/shows/prepare", { body: { day: u.day } }), "Preparing…")}>
                      Prepare now
                    </Button>
                  )}
                </Group>
                {res ? (
                  <Pills items={[[u.day, res.name || "Playlist"], [u.day, res.period_label], ["time", minutes(u.duration_min * 60)]]} />
                ) : (
                  <Text size="sm" c="dimmed">No playlist yet</Text>
                )}
                {res?.note && <Text size="xs" c="yellow" mt={4}>{res.note}</Text>}
                {show?.error && <Text size="xs" c="red" mt={4}>{show.error}</Text>}
              </Paper>
            );
          })}
        </SimpleGrid>
      </Card>
    </Stack>
  );
}

/** Start a show right away: continue the last stopped one, or build a new one from a day's playlist. */
function AirNow() {
  const { state, run } = useAdmin();
  const onAir = state.now.on_air;
  const preparing = state.shows.filter((s) => s.progress);
  const stopped = state.shows.find((s) => s.status === "stopped" && s.resume_at != null);

  const [day, setDay] = useState<DayName>("friday");
  const [duration, setDuration] = useState<number | string>(120);
  const res = state.resolved[day];
  const goLive = (e: FormEvent) => {
    e.preventDefault();
    run(() => api("/api/admin/live/start", { body: { day, duration_min: Number(duration) || 120 } }),
      "Preparing the show. It will go on air as soon as it's ready.");
  };

  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="md">
        <Title order={4}>Air now</Title>
        {onAir && <Text size="sm" c="dimmed">Stop the current broadcast to air something else</Text>}
      </Group>

      {stopped && stopped.total && (
        <Paper bg="dark.6" p="md" mb="lg">
          <Flex gap="md" direction={{ base: "column", sm: "row" }} align={{ sm: "center" }}>
            <Box miw={0} style={{ flex: 1 }}>
              <Group gap="xs" mb={6}>
                <Text fw={600}>Stopped show</Text>
                <Pills items={[[stopped.day, DAY_LABEL[stopped.day]], [stopped.day, stopped.playlist_name], [stopped.day, stopped.period_label]]} />
              </Group>
              <Progress value={(stopped.resume_at! / stopped.total) * 100} size="sm" color="gray" />
              <Text size="xs" c="dimmed" ff="monospace" mt={6}>
                Stopped at {clock(stopped.resume_at!)} / {clock(stopped.total)}
              </Text>
            </Box>
            <Button disabled={onAir}
              onClick={() => run(() => api(`/api/admin/shows/${stopped.id}/resume`, { body: {} }), "Show continued")}>
              Continue from {clock(stopped.resume_at!)}
            </Button>
          </Flex>
        </Paper>
      )}

      <Text fw={600} mb={4}>{stopped ? "Or start a new show" : "Start a new show"}</Text>
      <Text size="sm" c="dimmed" mb="md">
        Builds a show from a day's playlist and puts it on air as soon as it's ready. Use a short length for a quick test.
      </Text>
      <form onSubmit={goLive}>
        <Flex gap="md" align="flex-end" wrap="wrap">
          <Stack gap={4}>
            <Text size="sm" fw={500}>Day</Text>
            <SegmentedControl value={day} onChange={(v) => setDay(v as DayName)}
              data={DAYS.map((d) => ({ value: d, label: DAY_LABEL[d] }))} />
          </Stack>
          <NumberInput label="Length, min" w={120} min={5} max={360} step={10} value={duration} onChange={setDuration} />
          <Button type="submit" disabled={onAir || !res}>Prepare &amp; go live</Button>
        </Flex>
        <Box mt="sm">
          {res ? (
            <Pills items={[[day, res.name || "Playlist"], [day, res.period_label]]} />
          ) : (
            <Text size="sm" c="dimmed">No playlist for {DAY_LABEL[day]} yet. Add one on the Playlists page.</Text>
          )}
        </Box>
      </form>

      {preparing.length > 0 && (
        <Stack gap="sm" mt="md">
          {preparing.map((s) => (
            <Paper key={s.id} bg="dark.6" p="sm">
              <Group justify="space-between" mb={6} wrap="nowrap">
                <Text size="sm" fw={600} truncate>{s.id}</Text>
                <Group gap={6} wrap="nowrap">
                  <Badge variant="light" color="yellow" tt="none" fw={500} radius="sm">{s.progress!.stage}</Badge>
                  <Text size="sm" c="dimmed" ff="monospace">{s.progress!.done}/{s.progress!.total}</Text>
                </Group>
              </Group>
              <Progress value={(s.progress!.done / s.progress!.total) * 100} size="sm" />
            </Paper>
          ))}
        </Stack>
      )}
    </Card>
  );
}

function Integrations() {
  const { state } = useAdmin();
  const i = state.integrations;
  const items = [
    { ok: state.engine.liquidsoap, label: "Liquidsoap", bad: "not reachable" },
    { ok: i.youtube_api, label: "YouTube Data API", bad: "no key, using yt-dlp" },
    { ok: i.musicbrainz_contact, label: "MusicBrainz", bad: "set MUSICBRAINZ_CONTACT" },
    { ok: true, label: `Related songs: ${i.recommendations}`, bad: "" },
  ];
  return (
    <Group gap="xs">
      {items.map((x) => (
        <Badge key={x.label} variant="dot" color={x.ok ? "green" : "yellow"} tt="none" size="lg">
          {x.label}{x.ok ? "" : `: ${x.bad}`}
        </Badge>
      ))}
    </Group>
  );
}
