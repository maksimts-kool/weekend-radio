import { useEffect, useRef, useState } from "react";
import {
  Button, Card, Checkbox, Code, Group, NumberInput, Select, SimpleGrid, Stack, Text, TextInput, Textarea, Title,
} from "@mantine/core";
import { IconDeviceFloppy, IconPlayerPlay } from "@tabler/icons-react";
import { api, type Settings } from "../api";
import { useAdmin } from "./ctx";
import { PaneHeader, toNumber } from "./ui";

const TEMPLATE_LABELS: Record<string, string> = {
  intro: "Intro (start of the show)",
  playlist: "Back to the playlist",
  extra: "Additional playlist section",
  related: "Related songs section",
  favorites: "Most favorited section",
  break: "Station break (playlist-only shows)",
  outro: "Outro (end of the show)",
};
const PLACEHOLDERS = ["station", "greeting", "weekday", "weekday_on", "daypart", "this_daypart", "duration", "playlist",
  "extra_playlist", "period", "plus_extra", "plus_related", "plus_favorites", "first_title", "first_artist", "seeds",
  "next_show", "next_show_line", "tagline"];
const isRussianVoice = (v: string) => /^(ru|uk|be|bg|sr|mk|kk)_/.test(v);

type NumKey = { [K in keyof Settings]: Settings[K] extends number ? K : never }[keyof Settings];

export function SettingsPane() {
  const { state, run, toast } = useAdmin();
  const savedKey = JSON.stringify(state.settings);
  const [form, setForm] = useState<Settings>(state.settings);
  useEffect(() => setForm(JSON.parse(savedKey)), [savedKey]);
  const set = <K extends keyof Settings>(k: K, v: Settings[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(form) !== savedKey;

  const num = (k: NumKey, label: string, min: number, max: number) => (
    <NumberInput label={label} min={min} max={max} value={form[k]}
      onChange={(v) => set(k, toNumber(v, form[k]))} />
  );

  const known = state.voices.some((v) => v.id === form.voice);
  const [customVoice, setCustomVoice] = useState(!known);
  useEffect(() => { if (!known) setCustomVoice(true); }, [known]);
  const [voiceText, setVoiceText] = useState(
    `Добрый вечер! Вы слушаете ${state.settings.station_spoken || state.settings.station_name}. Сегодня пятница, и впереди два часа отличной музыки.`,
  );
  const [voiceBusy, setVoiceBusy] = useState(false);
  const [jingleBusy, setJingleBusy] = useState(false);
  const audio = useRef<HTMLAudioElement>(null);

  const testVoice = async () => {
    setVoiceBusy(true);
    try {
      const blob = await api<Blob>("/api/admin/tts/preview", {
        body: {
          kind: "announcement",
          text: voiceText,
          voice: form.voice,
          voice_cyrillic: form.voice_cyrillic,
          tts_engine: form.tts_engine,
          music_bed: form.music_bed,
          bed_style: form.bed_style,
        },
      });
      const a = audio.current!;
      a.src = URL.createObjectURL(blob);
      await a.play();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setVoiceBusy(false);
    }
  };

  const testJingle = async () => {
    setJingleBusy(true);
    try {
      const station = form.station_spoken || form.station_name;
      const lines = form.jingles.split("\n").map((s) => s.trim()).filter((s) => s && !s.startsWith("#"));
      const raw = lines[Math.floor(Math.random() * Math.max(lines.length, 1))] ?? `{station}!`;
      const text = raw.replaceAll("{station}", station);
      const blob = await api<Blob>("/api/admin/tts/preview", {
        body: {
          kind: "jingle",
          text,
          voice: form.voice,
          voice_cyrillic: form.voice_cyrillic,
          tts_engine: form.tts_engine,
          jingle_music: form.jingle_music,
        },
      });
      const a = audio.current!;
      a.src = URL.createObjectURL(blob);
      await a.play();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
    } finally {
      setJingleBusy(false);
    }
  };

  return (
    <Stack gap="lg">
      <PaneHeader title="Settings">
        <Button disabled={!dirty} leftSection={<IconDeviceFloppy size={16} />}
          onClick={() => run(() => api("/api/admin/settings", { method: "PUT", body: form }), "Settings saved")}>
          Save settings
        </Button>
      </PaneHeader>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Title order={4}>Station</Title>
            <TextInput label="Name" maxLength={200} value={form.station_name}
              onChange={(e) => set("station_name", e.currentTarget.value)} />
            <TextInput label="How the announcer says it" description="Used for {station} in scripts and jingles"
              maxLength={200} value={form.station_spoken} onChange={(e) => set("station_spoken", e.currentTarget.value)} />
            <TextInput label="Tagline" maxLength={200} value={form.tagline}
              onChange={(e) => set("tagline", e.currentTarget.value)} />
            <SimpleGrid cols={2}>
              {num("prep_lead_minutes", "Prepare shows (min before)", 20, 1440)}
              {num("cache_days", "Keep audio cache (days)", 1, 365)}
            </SimpleGrid>

            <Text size="xs" c="dimmed">The stream is 192 kbps MP3; change it in <Code>liquidsoap/radio.liq</Code>.</Text>
          </Stack>
        </Card>

        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Title order={4}>Voice</Title>
            <SimpleGrid cols={2}>
              <Select label="Engine" allowDeselect={false} value={form.tts_engine}
                onChange={(v) => v && set("tts_engine", v as Settings["tts_engine"])}
                data={[
                  { value: "piper", label: "Piper (natural, offline)" },
                  { value: "espeak", label: "espeak-ng (robotic, tiny)" },
                ]} />
              <Select label="Voice" allowDeselect={false} searchable value={known && !customVoice ? form.voice : "__custom"}
                onChange={(v) => {
                  if (!v) return;
                  setCustomVoice(v === "__custom");
                  if (v !== "__custom") set("voice", v);
                }}
                data={[...state.voices.map((v) => ({ value: v.id, label: v.label })), { value: "__custom", label: "Other (type below)" }]} />
            </SimpleGrid>
            {customVoice && (
              <TextInput label="Piper voice ID"
                description="Any voice from rhasspy.github.io/piper-samples, e.g. de_DE-thorsten-high"
                value={form.voice} onChange={(e) => set("voice", e.currentTarget.value.trim())} />
            )}
            {!isRussianVoice(form.voice) && (
              <Select label="Voice for Russian names (when the main voice isn't Russian)" allowDeselect={false}
                value={form.voice_cyrillic} onChange={(v) => v && set("voice_cyrillic", v)}
                data={state.cyrillic_voices.map((v) => ({ value: v.id, label: v.label }))} />
            )}
            <Textarea label="Try the announcer (with radio voice & bed)" autosize minRows={2} value={voiceText}
              onChange={(e) => setVoiceText(e.currentTarget.value)} />
            <Button variant="default" w="fit-content" onClick={testVoice} loading={voiceBusy}
              leftSection={<IconPlayerPlay size={16} />}>Preview announcement</Button>
            <audio ref={audio} hidden />
          </Stack>
        </Card>
      </SimpleGrid>

      <Card withBorder padding="lg" radius="lg">
        <Title order={4}>Related songs</Title>
        <Text size="sm" c="dimmed" mb="md">
          Which services suggest songs for the related sections when a playlist is shorter than the show.
        </Text>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
          <Stack gap="sm">
            <Checkbox label="ListenBrainz" description="Popular songs by artists listeners pair with the seed"
              checked={form.related_listenbrainz}
              onChange={(e) => set("related_listenbrainz", e.currentTarget.checked)} />
            <Checkbox label="Deezer" description="Deezer's artist radio"
              checked={form.related_deezer} onChange={(e) => set("related_deezer", e.currentTarget.checked)} />
            <Select label="YouTube Mix" description="YouTube's own radio for each seed song" allowDeselect={false}
              value={form.related_youtube_mix}
              onChange={(v) => v && set("related_youtube_mix", v as Settings["related_youtube_mix"])}
              data={[
                { value: "always", label: "Mixed in with the others" },
                { value: "fallback", label: "Only when the others run short" },
                { value: "off", label: "Off" },
              ]} />
            {!form.related_listenbrainz && !form.related_deezer && form.related_youtube_mix === "off" && (
              <Text size="xs" c="yellow">All services are off: short playlists won't be filled, so shows run shorter.</Text>
            )}
          </Stack>
          <Stack gap="sm">
            {num("related_max_per_artist", "Max songs per artist in a section", 1, 10)}
            <SimpleGrid cols={2}>
              {num("related_min_seconds", "Shortest song (sec)", 30, 600)}
              {num("related_max_seconds", "Longest song (sec)", 60, 1800)}
            </SimpleGrid>
          </Stack>
        </SimpleGrid>
      </Card>

      <Card withBorder padding="lg" radius="lg">
        <Title order={4} mb="sm">Radio sound</Title>
        <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
          <Stack gap="sm">
            <Checkbox label="Music bed under announcements" description="Smoothly ducks under the announcer's voice"
              checked={form.music_bed} onChange={(e) => set("music_bed", e.currentTarget.checked)} />
            <Select label="Music bed style" allowDeselect={false} disabled={!form.music_bed}
              value={form.bed_style ?? "lounge"}
              onChange={(v) => v && set("bed_style", v as Settings["bed_style"])}
              data={[
                { value: "lounge", label: "Sunset lounge (warm Rhodes & soft groove)" },
                { value: "deep", label: "Midnight deep (warm synth & bass pulse)" },
                { value: "ambient", label: "Warm ambient (velvet pad, no drums)" },
              ]} />
            <Select label="Jingle music" allowDeselect={false} value={form.jingle_music}
              onChange={(v) => v && set("jingle_music", v as Settings["jingle_music"])}
              data={[
                { value: "songs", label: "Hooks of tonight's songs (a different song each time)" },
                { value: "generated", label: "Generated groove" },
              ]} />
            <NumberInput label="Jingle after every … songs" description="0 = no jingles" min={0} max={20}
              value={form.jingle_every} onChange={(v) => set("jingle_every", toNumber(v, 0))} />
            <Text size="xs" c="dimmed">
              Jingles take the chorus of a song from the show; the whoosh, snare roll and impact are generated
              effects. The bed under announcements is generated (royalty-free). To use your own, put{" "}
              <Code>bed.mp3</Code> or finished jingles in <Code>jingles/*.mp3</Code> into <Code>/data/assets</Code>{" "}
              (<Code>docker compose cp bed.mp3 api:/data/assets/</Code>).
            </Text>
          </Stack>
          <Stack gap="xs">
            <Textarea label="Jingle texts" description="One per line; {station} = the spoken name"
              autosize minRows={6} value={form.jingles} onChange={(e) => set("jingles", e.currentTarget.value)} />
            <Group gap="xs">
              <Button size="xs" variant="default" onClick={testJingle} loading={jingleBusy}
                leftSection={<IconPlayerPlay size={14} />}>
                Preview jingle
              </Button>
              <Button size="xs" variant="subtle" onClick={() => set("jingles", state.defaults.jingles)}>
                Reset jingle texts
              </Button>
            </Group>
          </Stack>
        </SimpleGrid>
      </Card>

      <Card withBorder padding="lg" radius="lg">
        <Group justify="space-between" mb="xs">
          <Title order={4}>Announcement scripts</Title>
          <Button size="xs" variant="subtle" onClick={() => set("templates", { ...state.defaults.templates })}>
            Reset to defaults
          </Button>
        </Group>
        <Text size="sm" c="dimmed" mb="md">
          One version per line; each show picks one at random. Placeholders:{" "}
          {PLACEHOLDERS.map((p) => <Code key={p} mr={4}>{`{${p}}`}</Code>)}
        </Text>
        <SimpleGrid cols={{ base: 1, md: 2 }}>
          {Object.keys(TEMPLATE_LABELS).map((k) => (
            <Textarea key={k} label={TEMPLATE_LABELS[k]} autosize minRows={4} value={form.templates[k] ?? ""}
              onChange={(e) => set("templates", { ...form.templates, [k]: e.currentTarget.value })} />
          ))}
        </SimpleGrid>
      </Card>
    </Stack>
  );
}
