import { useEffect, useState } from "react";
import {
  Anchor, Box, Button, Card, Checkbox, Divider, Group, NumberInput, Select, SimpleGrid, Stack, Switch, Text, TextInput, Title,
} from "@mantine/core";
import { api, DAY_LABEL, DAYS, type DayConfig, type DayName } from "../api";
import { dayMonthOf, timeOf } from "../format";
import { useAdmin } from "./ctx";
import { IconClockPlay, IconDeviceFloppy } from "@tabler/icons-react";
import { PaneHeader, Pills, toNumber } from "./ui";

const OFFSETS = ["Current period", "Previous period", "Two periods back", "Three periods back"];

export function SchedulePane() {
  const { state } = useAdmin();
  return (
    <Stack gap="lg">
      <PaneHeader title="Schedule">
        <Text size="sm" c="dimmed">Times are in {state.timezone}</Text>
      </PaneHeader>
      <Text size="sm" c="dimmed" mt={-8}>
        Shorter playlists are filled with related songs: the show alternates playlist and related sections of even
        length. Sections sets how many of each. Manage extra playlists per day on{" "}
        <Anchor href="#extras" size="sm">Additional playlists</Anchor>.
      </Text>
      <Box style={{
        display: "grid",
        gap: "var(--mantine-spacing-lg)",
        gridTemplateColumns: "repeat(auto-fill, minmax(min(100%, 400px), 1fr))",
      }}>
        {DAYS.map((d) => <DayCard key={d} day={d} />)}
      </Box>
    </Stack>
  );
}

function DayCard({ day }: { day: DayName }) {
  const { state, run } = useAdmin();
  const saved = state.days[day];
  const [form, setForm] = useState<DayConfig>(saved);
  const [busy, setBusy] = useState(false);
  const savedKey = JSON.stringify(saved);
  useEffect(() => setForm(JSON.parse(savedKey)), [savedKey]);

  const set = <K extends keyof DayConfig>(k: K, v: DayConfig[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(form) !== savedKey;
  const res = state.resolved[day];
  const extras = saved.extra_playlists ?? [];
  const next = state.now.schedule.find((s) => s.day === day)?.next_start;

  const save = async () => {
    setBusy(true);
    await run(() => api(`/api/admin/days/${day}`, { method: "PUT", body: form }), `${DAY_LABEL[day]} saved`);
    setBusy(false);
  };

  return (
    <Card withBorder padding="lg" radius="lg" style={{ opacity: form.enabled ? 1 : 0.75 }}>
      <Stack gap="md" h="100%">
        <Group justify="space-between" wrap="nowrap">
          <Title order={3} fz={20}>{DAY_LABEL[day]}</Title>
          <Switch checked={form.enabled} onChange={(e) => set("enabled", e.currentTarget.checked)}
            label={form.enabled ? "Enabled" : "Off"} labelPosition="left" />
        </Group>

        <Box>
          <Group gap={6} wrap="nowrap" c="dimmed" mb={8}>
            <IconClockPlay size={15} />
            <Text size="sm" ff="monospace">{form.enabled && next ? `${dayMonthOf(next)} · ${timeOf(next)}` : "No show scheduled"}</Text>
          </Group>
          {res ? (
            <Pills items={[
              [day, res.name || "Playlist"],
              ["time", res.period_label],
              ...extras.map((ep): ["time", string] => ["time", `+ ${ep.name || "Extra"} (${ep.share_pct}%)`]),
            ]} />
          ) : (
            <Text size="sm" c="dimmed">No playlist yet. Add one on the Playlists page.</Text>
          )}
          {res?.note && <Text size="xs" c="yellow" mt={6}>{res.note}</Text>}
        </Box>
        <Divider />

        <SimpleGrid cols={2} spacing="sm" verticalSpacing="sm">
          <TextInput label="Start" type="time" value={form.start_time}
            onChange={(e) => set("start_time", e.currentTarget.value)} />
          <NumberInput label="Length, min" min={10} max={360} step={10} value={form.duration_min}
            onChange={(v) => set("duration_min", toNumber(v, form.duration_min))} />
          <NumberInput label="Sections" min={1} max={8} value={form.sections}
            title="How many playlist ↔ related blocks the show alternates between"
            onChange={(v) => set("sections", toNumber(v, form.sections))} />
          <NumberInput label="Most favorited, min" min={0} max={180} step={5} value={form.favorites_min}
            title="Listeners' most liked songs at the end of the show; 0 = none"
            onChange={(v) => set("favorites_min", toNumber(v, 0))} />
          <Select label="Long playlist" allowDeselect={false} value={form.long_playlist}
            title="When the playlist is longer than the show"
            onChange={(v) => v && set("long_playlist", v as DayConfig["long_playlist"])}
            data={[
              { value: "rotate", label: "Fit the show" },
              { value: "all", label: "Play all songs" },
            ]} />
        </SimpleGrid>

        <Select label="Playlist" allowDeselect={false}
          value={form.source === "fixed" ? "fixed" : String(form.rotation_offset)}
          onChange={(v) => {
            if (!v) return;
            if (v === "fixed") set("source", "fixed");
            else setForm((f) => ({ ...f, source: "rotation", rotation_offset: Number(v) }));
          }}
          data={[
            ...OFFSETS.map((label, i) => ({ value: String(i), label: `${label} (rotation)` })),
            { value: "fixed", label: "A fixed playlist…" },
          ]} />
        {form.source === "fixed" && (
          <TextInput label="Playlist link" value={form.playlist_url} placeholder="https://music.youtube.com/playlist?list=…"
            onChange={(e) => set("playlist_url", e.currentTarget.value)} />
        )}

        <Checkbox label="Shuffle playlist order" checked={form.shuffle}
          onChange={(e) => set("shuffle", e.currentTarget.checked)} />

        <Stack gap="md" mt="auto">
          <Divider />
          <Group justify="space-between">
            <Button variant="default" disabled={busy || !res}
              onClick={() => run(() => api("/api/admin/shows/prepare", { body: { day } }), `Preparing the next ${DAY_LABEL[day]} show`)}>
              Prepare next show
            </Button>
            <Button onClick={save} disabled={!dirty} loading={busy} leftSection={<IconDeviceFloppy size={16} />}>Save</Button>
          </Group>
        </Stack>
      </Stack>
    </Card>
  );
}
