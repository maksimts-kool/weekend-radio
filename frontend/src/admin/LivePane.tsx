import { useState, type FormEvent } from "react";
import {
  Badge, Box, Button, Card, Flex, Group, NumberInput, SegmentedControl, Stack, Text, Title,
} from "@mantine/core";
import {
  IconAlertTriangle, IconCircleCheck, IconHeadphones, IconMicrophone2, IconPlayerPlay, IconPlayerSkipForward,
  IconPlayerStop, IconRefresh,
} from "@tabler/icons-react";
import { api, DAY_LABEL, DAYS, type DayName } from "../api";
import { clock, dateTimeOf, minutes, timeOf } from "../format";
import { useTick } from "../radio/useNowPlaying";
import { Cover } from "../Cover";
import { KIND_COLOR, SECTION_LABEL, STATUS_COLOR } from "../theme";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader, Pills } from "./ui";

export function LivePane() {
  const { state } = useAdmin();
  return (
    <Stack gap="lg">
      <PaneHeader title="Live"><Integrations /></PaneHeader>
      {state.now.on_air && state.now.now && <NowOnAir />}
      <AirNow />
      <Upcoming />
    </Stack>
  );
}

/** Service health in one quiet line; problems stand out in yellow. */
function Integrations() {
  const { state } = useAdmin();
  const i = state.integrations;
  const items = [
    { ok: state.engine.liquidsoap, label: "Liquidsoap", bad: "not reachable" },
    { ok: i.youtube_api, label: "YouTube API", bad: "no key, using yt-dlp" },
    { ok: i.musicbrainz_contact, label: "MusicBrainz", bad: "set MUSICBRAINZ_CONTACT" },
  ];
  return (
    <Group gap="md">
      {items.map((x) => (
        <Group key={x.label} gap={5} wrap="nowrap" c={x.ok ? "dimmed" : "yellow.5"}>
          {x.ok ? <IconCircleCheck size={15} color="var(--mantine-color-teal-5)" /> : <IconAlertTriangle size={15} />}
          <Text size="sm">{x.label}{x.ok ? "" : `: ${x.bad}`}</Text>
        </Group>
      ))}
      <Text size="sm" c="dimmed">Related: {i.recommendations}</Text>
    </Group>
  );
}

function NowOnAir() {
  const { state, run } = useAdmin();
  useTick(500);
  const now = state.now;
  const item = now.now!;
  const offset = state.server_time - Date.now() / 1000;
  const elapsed = Math.min(item.duration, Math.max(0, Date.now() / 1000 + offset - item.started_at));
  const section = now.show?.sections.find((s) => s.index === item.section);
  const isVoice = item.type === "announcement";
  const color = isVoice ? KIND_COLOR.voice : KIND_COLOR[section?.kind ?? "playlist"];

  return (
    <Card withBorder padding="lg" radius="lg">
      <Flex gap="lg" direction={{ base: "column", md: "row" }} align={{ md: "center" }}>
        {!isVoice && item.thumbnail ? (
          <Cover src={item.thumbnail} size={112} radius="md" />
        ) : (
          <div className="cover-tile" style={{ width: 112, height: 112 }}><IconMicrophone2 size={40} stroke={1.6} /></div>
        )}
        <Box miw={0} style={{ flex: 1 }}>
          <Group gap="xs">
            <Badge variant="light" color={color}>
              {isVoice ? "Announcement" : SECTION_LABEL[section?.kind ?? "playlist"]}{item.rank ? ` · #${item.rank}` : ""}
            </Badge>
            {!isVoice && (section?.kind === "related" || section?.kind === "extra") && <Text size="sm" c="dimmed">{section.subtitle}</Text>}
          </Group>
          <Title order={3} mt={8} style={{ overflowWrap: "anywhere" }}>{isVoice ? "Voice" : item.title}</Title>
          <Text c="dimmed">{isVoice ? item.text : item.artist}</Text>
          <div className="thin-bar" style={{ marginTop: 14, "--c": `var(--mantine-color-${color}-5)` } as React.CSSProperties}>
            <i style={{ width: `${(elapsed / item.duration) * 100}%` }} />
          </div>
          <Group justify="space-between" mt={6}>
            <Text size="xs" c="dimmed" ff="monospace">{clock(elapsed)} / {clock(item.duration)}</Text>
            {now.show && <Text size="xs" c="dimmed" ff="monospace">show ends {timeOf(now.show.started_at + now.show.total)}</Text>}
          </Group>
        </Box>
        <Stack gap="xs" w={{ md: 190 }}>
          <Group gap={8} wrap="nowrap" mb={4}>
            <IconHeadphones size={18} color="var(--mantine-color-dark-2)" />
            <Text fw={700} fz={22} ff="monospace">{now.listeners}</Text>
            <Text size="sm" c="dimmed">listening · peak {state.engine.peak_listeners}</Text>
          </Group>
          <Button variant="default" leftSection={<IconPlayerSkipForward size={16} />}
            onClick={() => run(() => api("/api/admin/live/skip", { body: {} }), "Skipped")}>
            Skip
          </Button>
          <Button color="red" variant="light" leftSection={<IconPlayerStop size={16} />} onClick={() => confirmThen(
            "Stop the broadcast now? Listeners will be disconnected.", "Stop broadcast",
            () => run(() => api("/api/admin/live/stop", { body: {} }), "Broadcast stopped"),
          )}>
            Stop broadcast
          </Button>
        </Stack>
      </Flex>
    </Card>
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
    <Card withBorder padding="lg" radius="lg">
      <Group justify="space-between" mb="md">
        <Title order={4}>Air now</Title>
        {onAir && <Text size="sm" c="dimmed">Stop the current broadcast to air something else</Text>}
      </Group>

      <div className="rows">
        {stopped && stopped.total && (
          <div className="row">
            <Flex gap="md" direction={{ base: "column", sm: "row" }} align={{ sm: "center" }}>
              <Box miw={0} style={{ flex: 1 }}>
                <Group gap="xs" mb={8}>
                  <Text fw={600}>Stopped show</Text>
                  <Pills items={[[stopped.day, DAY_LABEL[stopped.day]], ["time", stopped.playlist_name], ["time", stopped.period_label]]} />
                </Group>
                <div className="thin-bar" style={{ "--c": "var(--mantine-color-dark-2)" } as React.CSSProperties}>
                  <i style={{ width: `${(stopped.resume_at! / stopped.total) * 100}%` }} />
                </div>
                <Text size="xs" c="dimmed" ff="monospace" mt={6}>
                  stopped at {clock(stopped.resume_at!)} / {clock(stopped.total)}
                </Text>
              </Box>
              <Button disabled={onAir} leftSection={<IconPlayerPlay size={16} />}
                onClick={() => run(() => api(`/api/admin/shows/${stopped.id}/resume`, { body: {} }), "Show continued")}>
                Continue from {clock(stopped.resume_at!)}
              </Button>
            </Flex>
          </div>
        )}

        <form className="row" onSubmit={goLive}>
          <Text fw={600} mb={4}>{stopped ? "Or start a new show" : "Start a new show"}</Text>
          <Text size="sm" c="dimmed" mb="md">
            Builds a show from a day's playlist and puts it on air as soon as it's ready. Use a short length for a quick test.
          </Text>
          <Flex gap="md" align="flex-end" wrap="wrap">
            <Stack gap={4}>
              <Text size="sm" fw={500}>Day</Text>
              <SegmentedControl value={day} onChange={(v) => setDay(v as DayName)}
                data={DAYS.map((d) => ({ value: d, label: DAY_LABEL[d] }))} />
            </Stack>
            <NumberInput label="Length, min" w={120} min={5} max={360} step={10} value={duration} onChange={setDuration} />
            <Button type="submit" disabled={onAir || !res} leftSection={<IconPlayerPlay size={16} />}>Prepare &amp; go live</Button>
          </Flex>
          <Box mt="sm">
            {res ? (
              <Pills items={[
                ["time", res.name || "Playlist"],
                ["time", res.period_label],
                ...(state.days[day].extra_playlists ?? []).map((ep): ["time", string] => ["time", `+ ${ep.name || "Extra"} (${ep.share_pct}%)`]),
              ]} />
            ) : (
              <Text size="sm" c="dimmed">No playlist for {DAY_LABEL[day]} yet. Add one on the Playlists page.</Text>
            )}
          </Box>
        </form>

        {preparing.map((s) => (
          <div className="row" key={s.id}>
            <Group justify="space-between" mb={8} wrap="nowrap">
              <Group gap={8} wrap="nowrap" miw={0}>
                <IconRefresh size={15} color="var(--mantine-color-yellow-5)" />
                <Text size="sm" fw={600} truncate>Preparing {DAY_LABEL[s.day]}</Text>
                <Text size="sm" c="dimmed" truncate>{s.progress!.stage}</Text>
              </Group>
              <Text size="sm" c="dimmed" ff="monospace">{s.progress!.done}/{s.progress!.total}</Text>
            </Group>
            <div className="thin-bar" style={{ "--c": "var(--mantine-color-yellow-5)" } as React.CSSProperties}>
              <i style={{ width: `${(s.progress!.done / Math.max(1, s.progress!.total)) * 100}%` }} />
            </div>
          </div>
        ))}
      </div>
    </Card>
  );
}

function Upcoming() {
  const { state, run } = useAdmin();
  return (
    <Card withBorder padding="lg" radius="lg">
      <Title order={4} mb="md">Upcoming shows</Title>
      {state.upcoming.length === 0 && <Text c="dimmed">Nothing scheduled.</Text>}
      <div className="rows">
        {state.upcoming.map((u) => {
          const show = state.shows.find((s) => s.id === u.id);
          const res = state.resolved[u.day];
          return (
            <div className="row" key={u.id}>
              <Flex gap="md" align={{ sm: "center" }} direction={{ base: "column", sm: "row" }}>
                <Text fw={600} ff="monospace" w={{ sm: 190 }} style={{ flex: "none" }}>{dateTimeOf(u.start)}</Text>
                <Box miw={0} style={{ flex: 1 }}>
                  {res ? (
                    <Pills items={[
                      [u.day, res.name || "Playlist"],
                      ["time", res.period_label],
                      ...(state.days[u.day].extra_playlists ?? []).map((ep): ["time", string] => ["time", `+ ${ep.name || "Extra"} (${ep.share_pct}%)`]),
                      ["time", minutes(u.duration_min * 60)],
                    ]} />
                  ) : (
                    <Text size="sm" c="dimmed">No playlist yet</Text>
                  )}
                  {res?.note && <Text size="xs" c="yellow" mt={4}>{res.note}</Text>}
                  {show?.error && <Text size="xs" c="red" mt={4}>{show.error}</Text>}
                </Box>
                {show ? (
                  <Badge variant="light" color={STATUS_COLOR[show.status]} style={{ flexShrink: 0 }}>{show.status}</Badge>
                ) : (
                  <Button size="xs" variant="default" style={{ flexShrink: 0 }}
                    onClick={() => run(() => api("/api/admin/shows/prepare", { body: { day: u.day } }), "Preparing…")}>
                    Prepare now
                  </Button>
                )}
              </Flex>
            </div>
          );
        })}
      </div>
    </Card>
  );
}
