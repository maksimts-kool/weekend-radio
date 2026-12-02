import { useState, type FormEvent } from "react";
import {
  Badge, Box, Button, Card, Center, Flex, Group, NumberInput, Paper, Progress, Select, SimpleGrid, Stack, Text, Title,
} from "@mantine/core";
import { api, DAY_LABEL, DAYS, type DayName } from "../api";
import { clock, dateTimeOf, minutes, timeOf } from "../format";
import { useTick } from "../radio/useNowPlaying";
import { Cover } from "../Cover";
import { KIND_COLOR, STATUS_COLOR } from "../theme";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader } from "./ui";

export function LivePane() {
  const { state, run } = useAdmin();
  useTick(500);
  const now = state.now;
  const item = now.now;
  const offset = state.server_time - Date.now() / 1000;
  const elapsed = item ? Math.min(item.duration, Math.max(0, Date.now() / 1000 + offset - item.started_at)) : 0;
  const section = item && now.show?.sections.find((s) => s.index === item.section);
  const preparing = state.shows.filter((s) => s.progress);
  const isVoice = item?.type === "announcement";

  const [day, setDay] = useState<DayName>("friday");
  const [duration, setDuration] = useState<number | string>(120);
  const goLive = (e: FormEvent) => {
    e.preventDefault();
    run(() => api("/api/admin/live/start", { body: { day, duration_min: Number(duration) || 120 } }),
      "Preparing the show. It will go on air as soon as it's ready.");
  };

  return (
    <Stack gap="lg">
      <PaneHeader title="Live">
        <Badge size="lg" color={now.on_air ? "red" : "gray"} variant={now.on_air ? "filled" : "light"}>
          {now.on_air ? "On air" : "Off air"}
        </Badge>
      </PaneHeader>

      <Integrations />

      <Card withBorder padding="lg">
        {now.on_air && item ? (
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
                  {now.show?.playlist.name} · ends ~{now.show && timeOf(now.show.started_at + now.show.total)}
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
        ) : (
          <>
            <Title order={3}>Off air</Title>
            <Text c="dimmed">
              {now.next_show
                ? `Next: ${DAY_LABEL[now.next_show.day]} ${dateTimeOf(now.next_show.starts_at)}${now.next_show.playlist_name ? ` · ${now.next_show.playlist_name}` : ""}`
                : "No upcoming shows. Enable a day on the Schedule page."}
            </Text>
          </>
        )}
      </Card>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
        <Card withBorder padding="lg">
          <Title order={4} mb="md">Upcoming shows</Title>
          <Stack gap="sm">
            {state.upcoming.length === 0 && <Text c="dimmed">Nothing scheduled.</Text>}
            {state.upcoming.map((u) => {
              const show = state.shows.find((s) => s.id === u.id);
              const res = state.resolved[u.day];
              return (
                <Paper key={u.id} bg="dark.6" p="sm">
                  <Group justify="space-between" wrap="nowrap">
                    <Text fw={600}>{DAY_LABEL[u.day]} {dateTimeOf(u.start)}</Text>
                    {show ? (
                      <Badge variant="light" color={STATUS_COLOR[show.status]}>{show.status}</Badge>
                    ) : (
                      <Button size="xs" variant="default"
                        onClick={() => run(() => api("/api/admin/shows/prepare", { body: { day: u.day } }), "Preparing…")}>
                        Prepare now
                      </Button>
                    )}
                  </Group>
                  <Text size="sm" c="dimmed">
                    {res ? `${res.period_label} · ${res.name || "playlist"}` : "No playlist yet"} · {minutes(u.duration_min * 60)}
                  </Text>
                  {res?.note && <Text size="xs" c="yellow">{res.note}</Text>}
                  {show?.error && <Text size="xs" c="red">{show.error}</Text>}
                </Paper>
              );
            })}
          </Stack>
        </Card>

        <Card withBorder padding="lg">
          <Title order={4} mb="xs">Go live now</Title>
          <Text size="sm" c="dimmed" mb="md">
            Builds a show from a day's playlist right now and puts it on air as soon as it's ready.
            Use a short length for a quick test.
          </Text>
          <form onSubmit={goLive}>
            <Group align="flex-end">
              <Select label="Day" value={day} allowDeselect={false} onChange={(v) => v && setDay(v as DayName)}
                data={DAYS.map((d) => ({
                  value: d,
                  label: `${DAY_LABEL[d]}${state.resolved[d] ? ` · ${state.resolved[d]!.period_label}` : ""}`,
                }))} />
              <NumberInput label="Length (min)" w={120} min={5} max={360} value={duration} onChange={setDuration} />
              <Button type="submit" disabled={now.on_air}>Prepare &amp; go live</Button>
            </Group>
          </form>
          {preparing.length > 0 && (
            <Stack gap="sm" mt="md">
              {preparing.map((s) => (
                <Paper key={s.id} bg="dark.6" p="sm">
                  <Group justify="space-between" mb={6}>
                    <Text size="sm" fw={600}>{s.id}</Text>
                    <Text size="sm" c="dimmed">{s.progress!.stage} · {s.progress!.done}/{s.progress!.total}</Text>
                  </Group>
                  <Progress value={(s.progress!.done / s.progress!.total) * 100} size="sm" />
                </Paper>
              ))}
            </Stack>
          )}
        </Card>
      </SimpleGrid>
    </Stack>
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
