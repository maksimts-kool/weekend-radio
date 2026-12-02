import { useEffect, useState } from "react";
import {
  Button, Card, Checkbox, Group, NumberInput, Paper, Select, SimpleGrid, Stack, Switch, Text, TextInput, Title,
} from "@mantine/core";
import { api, DAY_LABEL, DAYS, type DayConfig, type DayName } from "../api";
import { dateTimeOf } from "../format";
import { useAdmin } from "./ctx";
import { PaneHeader, toNumber } from "./ui";

const OFFSETS = ["Current period", "Previous period", "Two periods back", "Three periods back"];

export function SchedulePane() {
  const { state } = useAdmin();
  return (
    <Stack gap="lg">
      <PaneHeader title="Schedule">
        <Text size="sm" c="dimmed">Times are in {state.timezone}</Text>
      </PaneHeader>
      <SimpleGrid cols={{ base: 1, md: 2, xl: 3 }} spacing="lg">
        {DAYS.map((d) => <DayCard key={d} day={d} />)}
      </SimpleGrid>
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
  const next = state.now.schedule.find((s) => s.day === day)?.next_start;

  const save = async () => {
    setBusy(true);
    await run(() => api(`/api/admin/days/${day}`, { method: "PUT", body: form }), `${DAY_LABEL[day]} saved`);
    setBusy(false);
  };

  return (
    <Card withBorder padding="lg">
      <Stack gap="sm">
        <Group justify="space-between">
          <Title order={3}>{DAY_LABEL[day]}</Title>
          <Switch checked={form.enabled} onChange={(e) => set("enabled", e.currentTarget.checked)}
            label={form.enabled ? "On air" : "Off"} labelPosition="left" />
        </Group>

        <Paper bg="dark.6" p="sm">
          <Text size="xs" c="dimmed">{form.enabled && next ? `Next show: ${dateTimeOf(next)}` : "No show"}</Text>
          {res ? (
            <>
              <Text fw={600} size="sm">{res.name || "Playlist"}</Text>
              <Text size="sm" c="dimmed">{res.period_label}</Text>
            </>
          ) : (
            <Text size="sm" c="dimmed">No playlist yet. Add one on the Playlists page.</Text>
          )}
          {res?.note && <Text size="xs" c="yellow" mt={4}>{res.note}</Text>}
        </Paper>

        <SimpleGrid cols={3} spacing="xs">
          <TextInput label="Start" type="time" value={form.start_time} onChange={(e) => set("start_time", e.currentTarget.value)} />
          <NumberInput label="Length (min)" min={10} max={360} value={form.duration_min}
            onChange={(v) => set("duration_min", toNumber(v, form.duration_min))} />
          <NumberInput label="Sections" min={1} max={8} value={form.sections}
            title="How many playlist ↔ related blocks the show alternates between"
            onChange={(v) => set("sections", toNumber(v, form.sections))} />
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

        <Select label="When the playlist is longer than the show" allowDeselect={false} value={form.long_playlist}
          onChange={(v) => v && set("long_playlist", v as DayConfig["long_playlist"])}
          data={[
            { value: "rotate", label: "Fit the show (rotate songs weekly)" },
            { value: "all", label: "Play every song (runs longer)" },
          ]} />
        <Checkbox label="Shuffle playlist order" checked={form.shuffle}
          onChange={(e) => set("shuffle", e.currentTarget.checked)} />
        <Text size="xs" c="dimmed">
          Shorter playlists are filled with related songs: the show alternates playlist and related sections of even length.
        </Text>

        <Group>
          <Button onClick={save} disabled={!dirty} loading={busy}>Save</Button>
          <Button variant="default" disabled={busy || !res}
            onClick={() => run(() => api("/api/admin/shows/prepare", { body: { day } }), `Preparing the next ${DAY_LABEL[day]} show`)}>
            Prepare next show
          </Button>
        </Group>
      </Stack>
    </Card>
  );
}
