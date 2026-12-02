import { useEffect, useRef, useState } from "react";
import {
  ActionIcon, Badge, Blockquote, Box, Button, Card, Center, Code, Container, CopyButton, Flex, Group, Image,
  Loader, Paper, Progress, SimpleGrid, Slider, Stack, Text, Title,
} from "@mantine/core";
import type { Item, NowPayload, Section } from "../api";
import { clock } from "../format";
import { Cover } from "../Cover";
import { KIND_COLOR } from "../theme";
import { DAY_RU, dayMonthRu, minutesRu, plural, timeRu } from "./ru";
import { useNowPlaying, useTick } from "./useNowPlaying";
import "./timeline.css";

const STREAM_PATH = "/stream";

export function RadioPage() {
  const { data, clockOffset } = useNowPlaying();
  const now = () => Date.now() / 1000 + clockOffset;
  useTick(250);

  const player = usePlayer(!!data?.on_air);

  useEffect(() => {
    document.documentElement.lang = "ru";
    if (!data) return;
    document.title =
      data.on_air && data.now?.type === "track" ? `${data.now.title} · ${data.station.name}` : data.station.name;
  }, [data]);

  if (!data) {
    return (
      <Center h="60vh">
        <Group gap="sm"><Loader size="sm" /><Text c="dimmed">Настраиваемся на волну…</Text></Group>
      </Center>
    );
  }

  return (
    <Container size="md" py="xl">
      <Stack gap="lg">
        <Header data={data} />
        {data.on_air && data.show && data.now ? (
          <>
            <NowPlaying data={data} now={now()} player={player} />
            <ShowTimeline data={data} now={now()} />
            <SimpleGrid cols={{ base: 1, sm: 2 }}>
              <Card withBorder padding="lg">
                <Title order={4} mb="md">Далее в эфире</Title>
                <TrackList items={data.up_next ?? []} empty="Это последний трек сегодняшнего эфира." />
              </Card>
              <Card withBorder padding="lg">
                <Title order={4} mb="md">Недавно звучали</Title>
                <TrackList items={data.recent ?? []} empty="Эфир только начался." />
              </Card>
            </SimpleGrid>
          </>
        ) : (
          <OffAir data={data} now={now()} />
        )}
        <Schedule data={data} />
        <StreamFooter />
      </Stack>
    </Container>
  );
}

// ---------------------------------------------------------------- header

function Header({ data }: { data: NowPayload }) {
  return (
    <Group justify="space-between" wrap="nowrap" align="center">
      <Group gap="md" wrap="nowrap" miw={0}>
        <Image src="/logo.png" alt="SBA" h={{ base: 44, sm: 64 }} w="auto" fit="contain" />
        <Box miw={0}>
          <Title order={2} fz={{ base: 20, sm: 26 }}>{data.station.name}</Title>
          <Text c="dimmed" size="sm" visibleFrom="xs">{data.station.tagline}</Text>
        </Box>
      </Group>
      <Stack gap={4} align="flex-end" style={{ flex: "none" }}>
        <Badge size="lg" color={data.on_air ? "red" : "gray"} variant={data.on_air ? "filled" : "light"}>
          {data.on_air ? "В эфире" : "Не в эфире"}
        </Badge>
        {data.on_air && (
          <Text size="sm" c="dimmed" style={{ whiteSpace: "nowrap" }}>
            {data.listeners} {plural(data.listeners, ["слушатель", "слушателя", "слушателей"])}
          </Text>
        )}
      </Stack>
    </Group>
  );
}

// ---------------------------------------------------------------- player

function usePlayer(onAir: boolean) {
  const audio = useRef<HTMLAudioElement | null>(null);
  const [playing, setPlaying] = useState(false);
  const [message, setMessage] = useState("");
  const [volume, setVolume] = useState(() => Number(localStorage.getItem("wr-volume") ?? 0.9));

  if (!audio.current && typeof Audio !== "undefined") {
    audio.current = new Audio();
    audio.current.preload = "none";
  }

  const stop = (msg = "") => {
    const a = audio.current;
    if (a) {
      a.pause();
      a.removeAttribute("src");
      a.load();
    }
    setPlaying(false);
    setMessage(msg);
  };

  useEffect(() => {
    const a = audio.current!;
    a.volume = volume;
    localStorage.setItem("wr-volume", String(volume));
  }, [volume]);

  useEffect(() => {
    const a = audio.current!;
    const onError = () => a.getAttribute("src") && stop("Связь прервалась. Нажмите «плей», чтобы подключиться снова.");
    const onWaiting = () => setMessage("Буферизация…");
    const onPlaying = () => setMessage("");
    a.addEventListener("error", onError);
    a.addEventListener("waiting", onWaiting);
    a.addEventListener("playing", onPlaying);
    return () => {
      a.removeEventListener("error", onError);
      a.removeEventListener("waiting", onWaiting);
      a.removeEventListener("playing", onPlaying);
    };
  }, []);

  // The show ended while listening.
  useEffect(() => {
    if (!onAir && playing) stop("Эфир закончился. До встречи!");
  }, [onAir]);

  const toggle = async () => {
    const a = audio.current!;
    if (playing) return stop();
    if (!onAir) return;
    setMessage("Подключаемся…");
    a.src = `${STREAM_PATH}?t=${Date.now()}`;
    try {
      await a.play();
      setPlaying(true);
      setMessage("");
    } catch {
      stop("Не удалось начать воспроизведение. Нажмите ещё раз.");
    }
  };

  return { playing, message, volume, setVolume, toggle };
}

type Player = ReturnType<typeof usePlayer>;

const PlayIcon = () => (
  <svg viewBox="0 0 24 24" width="28" height="28"><path fill="currentColor" d="M8 5.5v13a1 1 0 0 0 1.5.86l10.6-6.5a1 1 0 0 0 0-1.72L9.5 4.64A1 1 0 0 0 8 5.5Z" /></svg>
);
const PauseIcon = () => (
  <svg viewBox="0 0 24 24" width="26" height="26"><rect x="6" y="5" width="4.2" height="14" rx="1.2" fill="currentColor" /><rect x="13.8" y="5" width="4.2" height="14" rx="1.2" fill="currentColor" /></svg>
);
const VolumeIcon = () => (
  <svg viewBox="0 0 24 24" width="20" height="20"><path fill="currentColor" d="M4 9v6h4l5 4V5L8 9H4Zm12.5 3a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4Z" /></svg>
);

// ---------------------------------------------------------------- now playing

const KIND_RU: Record<Section["kind"], string> = { playlist: "Из плейлиста", related: "Похожие треки" };

function NowPlaying({ data, now, player }: { data: NowPayload; now: number; player: Player }) {
  const item = data.now!;
  const show = data.show!;
  const sec = show.sections.find((s) => s.index === item.section);
  const isVoice = item.type === "announcement";
  const elapsed = Math.min(item.duration, Math.max(0, now - item.started_at));

  return (
    <Card withBorder padding="xl">
      <Flex gap="xl" direction={{ base: "column", sm: "row" }} align={{ base: "center", sm: "center" }}>
        <Box w={{ base: 240, sm: 260 }} style={{ flex: "none" }}>
          {!isVoice && item.thumbnail ? (
            <Cover src={item.thumbnail} size="100%" radius="md" />
          ) : (
            <Paper bg="dark.5" radius="md" style={{ aspectRatio: "1" }}>
              <Center h="100%"><Image src="/logo.png" alt="" w="55%" /></Center>
            </Paper>
          )}
        </Box>

        <Stack gap="xs" miw={0} w="100%">
          <Group gap="xs">
            <Badge variant="light" color={isVoice ? KIND_COLOR.voice : KIND_COLOR[sec?.kind ?? "playlist"]}>
              {isVoice ? (item.kind === "jingle" ? "Позывной" : "Голос эфира") : sec ? KIND_RU[sec.kind] : ""}
            </Badge>
            {!isVoice && sec?.kind === "related" && <Text size="sm" c="dimmed">{sec.subtitle}</Text>}
          </Group>
          <Title order={1} style={{ overflowWrap: "anywhere" }}>
            {isVoice && item.kind === "jingle" ? data.station.name : item.title}
          </Title>
          {!isVoice && <Text size="xl" c="dimmed">{item.artist}</Text>}
          {isVoice && item.kind !== "jingle" && item.text && (
            <Blockquote color={KIND_COLOR.voice} p="sm" mt="xs">{item.text}</Blockquote>
          )}

          <Box mt="md">
            <Progress value={(elapsed / item.duration) * 100} size="sm" transitionDuration={0} />
            <Group justify="space-between" mt={6}>
              <Text size="xs" c="dimmed" ff="monospace">{clock(elapsed)}</Text>
              <Text size="xs" c="dimmed" ff="monospace">-{clock(item.duration - elapsed)}</Text>
            </Group>
          </Box>

          <Group gap="lg" mt="sm">
            <Group gap="sm">
              <ActionIcon size={56} radius="xl" onClick={player.toggle} aria-label={player.playing ? "Пауза" : "Слушать"}>
                {player.playing ? <PauseIcon /> : <PlayIcon />}
              </ActionIcon>
              <Text fw={600}>{player.playing ? "Вы слушаете эфир" : "Слушать эфир"}</Text>
            </Group>
            <Group gap="xs" c="dimmed">
              <VolumeIcon />
              <Slider w={120} min={0} max={1} step={0.01} value={player.volume} onChange={player.setVolume}
                label={null} aria-label="Громкость" />
            </Group>
          </Group>
          <Text size="sm" c="dimmed" mih={20}>{player.message}</Text>
        </Stack>
      </Flex>
    </Card>
  );
}

function ShowTimeline({ data, now }: { data: NowPayload; now: number }) {
  const show = data.show!;
  const pos = Math.max(0, now - show.started_at);
  const pl = show.playlist;
  const secs = show.sections;
  const left = Math.max(0, show.total - pos);
  // Each section runs until the next one starts (announcements between them included).
  const segEnd = (i: number) => (i + 1 < secs.length ? secs[i + 1].start : show.total);
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" align="flex-start" mb="lg" wrap="nowrap">
        <Box miw={0}>
          <Title order={4}>Сегодня в эфире</Title>
          <Text size="sm" c="dimmed">
            {[pl.name, minutesRu(show.total)].filter(Boolean).join(" · ")}
          </Text>
        </Box>
        <Box ta="right" style={{ flex: "none" }}>
          <Text size="xs" c="dimmed" tt="uppercase" fw={600}>До конца эфира</Text>
          <Text fz={26} fw={700} ff="monospace" lh={1.2}>{clock(left)}</Text>
        </Box>
      </Group>
      <Box>
        {secs.map((s, i) => {
          const end = segEnd(i);
          const state = pos >= end ? "done" : pos >= s.start ? "active" : "next";
          const fill = state === "done" ? 100 : state === "active" ? ((pos - s.start) / Math.max(1, end - s.start)) * 100 : 0;
          const c = `var(--mantine-color-${KIND_COLOR[s.kind]}-6)`;
          return (
            <div key={s.index} className="tl-row" data-state={state} style={{ "--c": c } as React.CSSProperties}>
              <div className="tl-rail">
                <span className="tl-dot" data-state={state} />
                <div className="tl-line"><div className="tl-fill" style={{ height: `${fill}%` }} /></div>
              </div>
              <div className="tl-body">
                <Group justify="space-between" wrap="nowrap" gap="sm">
                  <Group gap="xs" miw={0}>
                    <Text fw={600} size="sm">{KIND_RU[s.kind]}</Text>
                    <Text size="sm" c="dimmed">{minutesRu(end - s.start)}</Text>
                  </Group>
                  {state === "active" && (
                    <Badge variant="light" color={KIND_COLOR[s.kind]} style={{ flex: "none" }}>
                      Сейчас
                    </Badge>
                  )}
                  {state === "next" && (
                    <Text size="sm" c="dimmed" ff="monospace" style={{ flex: "none" }}>через {clock(s.start - pos)}</Text>
                  )}
                </Group>
                <Text size="sm" c="dimmed">
                  {s.kind === "related" && `${s.subtitle} · `}{s.tracks} {plural(s.tracks, ["трек", "трека", "треков"])}
                </Text>
              </div>
            </div>
          );
        })}
        <div className="tl-row" style={{ "--c": "var(--mantine-color-dark-2)" } as React.CSSProperties}>
          <div className="tl-rail"><span className="tl-dot" data-state="end" /></div>
          <div className="tl-body" style={{ paddingBottom: 0 }}>
            <Text fw={600} size="sm">Конец эфира <Text span c="dimmed" fw={400}>~{timeRu(show.started_at + show.total)}</Text></Text>
          </div>
        </div>
      </Box>
      {pl.rotating && (
        <Text size="sm" c="dimmed" mt="md">Сегодня {pl.track_count} из {pl.total_tracks} треков плейлиста</Text>
      )}
    </Card>
  );
}

function TrackList({ items, empty }: { items: Item[]; empty: string }) {
  if (!items.length) return <Text size="sm" c="dimmed">{empty}</Text>;
  return (
    <Stack gap="sm">
      {items.map((t, i) => (
        <Group key={`${t.video_id ?? t.title}-${i}`} gap="sm" wrap="nowrap">
          <Cover src={t.thumbnail} size={44} />
          <Box miw={0} style={{ flex: 1 }}>
            <Text fw={600} size="sm" truncate>{t.title}</Text>
            <Group gap={6} wrap="nowrap">
              <Text size="xs" c="dimmed" truncate>{t.artist}</Text>
              {t.source === "related" && <Badge size="xs" variant="light" color={KIND_COLOR.related}>похожий</Badge>}
            </Group>
          </Box>
          <Text size="xs" c="dimmed" ff="monospace">{clock(t.duration)}</Text>
        </Group>
      ))}
    </Stack>
  );
}

// ---------------------------------------------------------------- off air

function OffAir({ data, now }: { data: NowPayload; now: number }) {
  const n = data.next_show;
  let left = n ? Math.max(0, new Date(n.starts_at).getTime() / 1000 - now) : 0;
  const d = Math.floor(left / 86400); left -= d * 86400;
  const h = Math.floor(left / 3600); left -= h * 3600;
  const m = Math.floor(left / 60);
  const s = Math.floor(left - m * 60);
  const pad = (x: number) => String(x).padStart(2, "0");
  const units: [string, string][] = [
    [String(d), plural(d, ["день", "дня", "дней"])],
    [pad(h), plural(h, ["час", "часа", "часов"])],
    [pad(m), "мин"],
    [pad(s), "сек"],
  ];
  return (
    <Card withBorder padding="xl">
      <Stack align="center" gap="md" ta="center">
        <Text size="sm" c="dimmed" tt="uppercase" fw={600}>Сейчас мы не в эфире</Text>
        <Title order={2}>{n ? "До следующего эфира" : "Эфиры пока не запланированы"}</Title>
        {n && (
          <>
            <SimpleGrid cols={4} spacing="sm" w="100%" maw={440}>
              {units.map(([value, label]) => (
                <Paper key={label} withBorder p="sm" bg="dark.6">
                  <Text fz={32} fw={700} ff="monospace" lh={1.2}>{value}</Text>
                  <Text size="xs" c="dimmed" tt="uppercase">{label}</Text>
                </Paper>
              ))}
            </SimpleGrid>
            <Text c="dimmed">
              <Text span fw={700} c="bright">{DAY_RU[n.day]}</Text>, {dayMonthRu(n.starts_at)}, в{" "}
              <Text span fw={700} c="bright">{timeRu(n.starts_at)}</Text>
            </Text>
          </>
        )}
      </Stack>
    </Card>
  );
}

function Schedule({ data }: { data: NowPayload }) {
  const nextDay = data.next_show?.day;
  return (
    <Card withBorder padding="lg">
      <Group justify="space-between" mb="md">
        <Title order={4}>Расписание эфиров</Title>
        <Text size="sm" c="dimmed">Время указано по вашему часовому поясу</Text>
      </Group>
      <SimpleGrid cols={{ base: 1, sm: 3 }}>
        {data.schedule.map((d) => {
          const isNext = d.day === nextDay && !data.on_air;
          return (
            <Paper key={d.day} withBorder p="md" bg="dark.6" opacity={d.enabled ? 1 : 0.5}
              style={isNext ? { borderColor: "var(--mantine-primary-color-filled)" } : undefined}>
              <Group justify="space-between">
                <Text fw={700}>{DAY_RU[d.day]}</Text>
                {isNext && <Badge size="sm" variant="light">Следующий</Badge>}
              </Group>
              <Text fz={26} fw={700} ff="monospace">{d.enabled && d.next_start ? timeRu(d.next_start) : "—"}</Text>
              <Text size="sm">{d.enabled ? d.playlist_name || "Плейлист скоро появится" : "Эфира нет"}</Text>
              {d.enabled && (
                <Text size="sm" c="dimmed">{minutesRu(d.duration_min * 60)}</Text>
              )}
              {d.enabled && d.next_start && <Text size="xs" c="dimmed" mt="xs">Ближайший: {dayMonthRu(d.next_start)}</Text>}
            </Paper>
          );
        })}
      </SimpleGrid>
    </Card>
  );
}

function StreamFooter() {
  const url = `${location.origin}${STREAM_PATH}`;
  return (
    <Group justify="center" gap="sm" py="md">
      <Text size="sm" c="dimmed">Слушать в своём плеере:</Text>
      <Code>{url}</Code>
      <CopyButton value={url}>
        {({ copied, copy }) => (
          <Button size="xs" variant="default" onClick={copy}>{copied ? "Скопировано" : "Копировать"}</Button>
        )}
      </CopyButton>
    </Group>
  );
}
