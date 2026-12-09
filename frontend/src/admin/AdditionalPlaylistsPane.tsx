import { useEffect, useState, type FormEvent } from "react";
import {
  ActionIcon, Badge, Box, Button, Card, Checkbox, Divider, Flex, Group, NumberInput, Paper, SimpleGrid, Stack, Switch,
  Text, TextInput, Title, Tooltip,
} from "@mantine/core";
import {
  IconDeviceFloppy, IconExternalLink, IconPlus, IconRefresh, IconTrash,
} from "@tabler/icons-react";
import { api, DAY_LABEL, DAYS, type DayName, type ExtraPlaylistDaySlot, type ExtraPlaylistRecord } from "../api";
import { Cover } from "../Cover";
import { minutes } from "../format";
import { DAY_COLOR } from "../theme";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader, toNumber } from "./ui";

const EXTRA_COLORS = ["#ffd43b", "#ffa94d", "#ff8787", "#74c0fc", "#da77f2", "#a9e34b", "#66d9e8", "#f783ac"];

export function AdditionalPlaylistsPane() {
  const { state } = useAdmin();
  const playlists = state.extra_playlists ?? [];

  return (
    <Stack gap="lg">
      <PaneHeader title="Additional playlists" />
      <Text size="sm" c="dimmed" mt={-8} maw={820}>
        Add YouTube Music playlists and choose which broadcast days they play on and what share (%) of the live show
        they take. Songs rotate least recently aired first and are split evenly across the show's sections.
      </Text>

      <AddPlaylistCard />

      {playlists.length === 0 ? (
        <Card withBorder padding="lg" radius="lg">
          <Text size="sm" c="dimmed">
            No additional playlists yet. Paste a YouTube Music playlist link above to add one.
          </Text>
        </Card>
      ) : (
        <Stack gap="md">
          {playlists.map((pl, idx) => (
            <PlaylistCard key={pl.playlist_id} playlist={pl} color={EXTRA_COLORS[idx % EXTRA_COLORS.length]} />
          ))}
        </Stack>
      )}

      {playlists.length > 0 && <DaySplitOverview playlists={playlists} />}
    </Stack>
  );
}

/** Add a new additional playlist and pick its initial days and share. */
function AddPlaylistCard() {
  const { run } = useAdmin();
  const [url, setUrl] = useState("");
  const [share, setShare] = useState(20);
  const [selectedDays, setSelectedDays] = useState<DayName[]>(["friday"]);
  const [busy, setBusy] = useState(false);

  const toggleDay = (day: DayName, checked: boolean) => {
    setSelectedDays((prev) => (checked ? [...new Set([...prev, day])] : prev.filter((d) => d !== day)));
  };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const raw = url.trim();
    if (!raw) return;
    const pct = Math.max(1, Math.min(90, Math.round(share || 20)));
    setBusy(true);
    const res = await run(
      () => api("/api/admin/extra-playlists", { body: { url: raw, share_pct: pct, days: selectedDays } }),
      "Additional playlist added",
    );
    if (res) setUrl("");
    setBusy(false);
  };

  return (
    <Card withBorder padding="lg" radius="lg">
      <form onSubmit={submit}>
        <Stack gap="md">
          <Title order={4}>Add playlist</Title>
          <Flex gap="sm" direction={{ base: "column", sm: "row" }} align={{ sm: "flex-end" }}>
            <TextInput style={{ flex: 1 }} label="YouTube Music playlist link" value={url}
              placeholder="https://music.youtube.com/playlist?list=…"
              onChange={(e) => setUrl(e.currentTarget.value)} />
            <NumberInput label="Share of live" w={{ base: "100%", sm: 130 }} min={1} max={90} suffix="%"
              allowDecimal={false} value={share} onChange={(v) => setShare(toNumber(v, 20))} />
            <Button type="submit" loading={busy} disabled={!url.trim()} leftSection={<IconPlus size={16} />}>
              Add playlist
            </Button>
          </Flex>
          <Group gap="md">
            <Text size="sm" c="dimmed">Play on:</Text>
            {DAYS.map((day) => (
              <Checkbox key={day} label={DAY_LABEL[day]} checked={selectedDays.includes(day)}
                onChange={(e) => toggleDay(day, e.currentTarget.checked)} />
            ))}
          </Group>
        </Stack>
      </form>
    </Card>
  );
}

/** One additional playlist: metadata at top, per-day schedule and share controls inside. */
function PlaylistCard({ playlist: pl, color }: { playlist: ExtraPlaylistRecord; color: string }) {
  const { state, run } = useAdmin();
  const savedKey = JSON.stringify(pl.days);
  const [days, setDays] = useState<Record<DayName, ExtraPlaylistDaySlot>>(pl.days);
  const [saving, setSaving] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  useEffect(() => setDays(JSON.parse(savedKey)), [savedKey]);

  const dirty = JSON.stringify(days) !== savedKey;
  const activeDays = DAYS.filter((d) => days[d]?.enabled);

  // Check if any day would exceed 90% combining other playlists with this card's draft values.
  const otherPlaylists = (state.extra_playlists ?? []).filter((x) => x.playlist_id !== pl.playlist_id);
  const dayTotal = (d: DayName) =>
    otherPlaylists.reduce((s, x) => s + (x.days[d]?.enabled ? x.days[d].share_pct : 0), 0)
    + (days[d]?.enabled ? days[d].share_pct : 0);
  const overDays = DAYS.filter((d) => dayTotal(d) > 90);

  const setDay = (d: DayName, patch: Partial<ExtraPlaylistDaySlot>) => {
    setDays((prev) => ({ ...prev, [d]: { ...prev[d], ...patch } }));
  };

  const save = async () => {
    setSaving(true);
    await run(
      () => api(`/api/admin/extra-playlists/${encodeURIComponent(pl.playlist_id)}`, { method: "PUT", body: { days } }),
      `Saved "${pl.name || "playlist"}"`,
    );
    setSaving(false);
  };

  const refresh = async () => {
    setRefreshing(true);
    await run(
      () => api(`/api/admin/extra-playlists/${encodeURIComponent(pl.playlist_id)}/refresh`, { body: {} }),
      `Re-checked "${pl.name || "playlist"}"`,
    );
    setRefreshing(false);
  };

  const remove = () => confirmThen(
    `Remove "${pl.name || pl.url}" from Additional playlists?`,
    "Remove",
    () => run(() => api(`/api/admin/extra-playlists/${encodeURIComponent(pl.playlist_id)}`, { method: "DELETE" }), "Removed"),
  );

  return (
    <Card withBorder padding="lg" radius="lg">
      <Stack gap="md">
        <Flex gap="md" direction={{ base: "column", sm: "row" }} align={{ sm: "center" }}>
          <Group gap="sm" wrap="nowrap" miw={0} style={{ flex: 1 }}>
            <Box style={{ width: 4, height: 52, borderRadius: 4, background: color, flexShrink: 0 }} />
            {pl.thumbnail && <Cover src={pl.thumbnail} size={52} />}
            <Box miw={0} style={{ flex: 1 }}>
              <Text fw={700} fz={16} truncate>{pl.name || pl.url}</Text>
              <Text size="sm" c="dimmed">
                {pl.track_count ? `${pl.track_count} songs · ${minutes(pl.duration)}` : "Not checked yet"}
              </Text>
              <Group gap={6} mt={6}>
                {activeDays.length === 0 ? (
                  <Badge size="sm" variant="light" color="gray" tt="none" fw={500}>Inactive</Badge>
                ) : activeDays.map((d) => (
                  <Badge key={d} size="sm" variant="dot" color={DAY_COLOR[d]} tt="none" fw={500}>
                    {DAY_LABEL[d]} · {days[d].share_pct}%
                  </Badge>
                ))}
              </Group>
            </Box>
          </Group>

          <Group gap={6} wrap="nowrap" justify="flex-end">
            {dirty && (
              <Button size="xs" onClick={save} disabled={overDays.length > 0} loading={saving}
                leftSection={<IconDeviceFloppy size={14} />}>
                Save
              </Button>
            )}
            <Tooltip label="Open on YouTube Music">
              <ActionIcon component="a" href={pl.url} target="_blank" rel="noreferrer" variant="subtle" color="gray"
                aria-label="Open on YouTube Music">
                <IconExternalLink size={16} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Re-check playlist">
              <ActionIcon variant="subtle" color="gray" loading={refreshing} onClick={() => void refresh()}
                aria-label="Re-check playlist">
                <IconRefresh size={16} />
              </ActionIcon>
            </Tooltip>
            <Tooltip label="Delete playlist">
              <ActionIcon variant="subtle" color="red" onClick={remove} aria-label="Delete playlist">
                <IconTrash size={16} />
              </ActionIcon>
            </Tooltip>
          </Group>
        </Flex>

        <Divider />

        <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="sm">
          {DAYS.map((d) => {
            const slot = days[d];
            const dayCfg = state.days[d];
            const estMin = Math.max(1, Math.round((dayCfg.duration_min * (Number(slot.share_pct) || 0)) / 100));
            const total = dayTotal(d);
            const isOver = total > 90;
            const shortPl = slot.enabled && pl.duration > 0 && pl.duration < estMin * 60 - 120;
            return (
              <Paper key={d} withBorder p="sm" radius="md" bg="dark.7" style={{ opacity: slot.enabled ? 1 : 0.65 }}>
                <Stack gap={8}>
                  <Group justify="space-between" wrap="nowrap">
                    <Badge size="sm" variant="dot" color={DAY_COLOR[d]} tt="none" fw={600}>{DAY_LABEL[d]}</Badge>
                    <Switch size="xs" checked={slot.enabled}
                      onChange={(e) => setDay(d, { enabled: e.currentTarget.checked })}
                      aria-label={`Play on ${DAY_LABEL[d]}`} />
                  </Group>
                  <Group gap="xs" align="center" wrap="nowrap">
                    <NumberInput size="xs" w={80} min={1} max={90} suffix="%" allowDecimal={false}
                      disabled={!slot.enabled} value={slot.share_pct}
                      aria-label={`${DAY_LABEL[d]} share (%)`}
                      onChange={(v) => setDay(d, { share_pct: Math.max(1, Math.min(90, toNumber(v, slot.share_pct))) })} />
                    <Text size="xs" c="dimmed" ff="monospace">
                      {slot.enabled ? `~${estMin}m / ${dayCfg.duration_min}m` : "off"}
                    </Text>
                  </Group>
                  {isOver && (
                    <Text size="xs" c="red">{DAY_LABEL[d]} total is {total}% (max 90%)</Text>
                  )}
                  {!isOver && shortPl && (
                    <Text size="xs" c="yellow">Playlist is {minutes(pl.duration)} — all songs will play</Text>
                  )}
                </Stack>
              </Paper>
            );
          })}
        </SimpleGrid>
      </Stack>
    </Card>
  );
}

/** Compact overview of how each broadcast day's live time is split across main + additional playlists. */
function DaySplitOverview({ playlists }: { playlists: ExtraPlaylistRecord[] }) {
  const { state } = useAdmin();
  return (
    <Card withBorder padding="lg" radius="lg">
      <Title order={4} mb="sm">Live split per day</Title>
      <SimpleGrid cols={{ base: 1, sm: 3 }} spacing="md">
        {DAYS.map((d) => {
          const cfg = state.days[d];
          const active = playlists
            .map((pl, idx) => ({ pl, idx, pct: pl.days[d]?.enabled ? pl.days[d].share_pct : 0 }))
            .filter((x) => x.pct > 0);
          const extraPct = active.reduce((s, x) => s + x.pct, 0);
          const mainPct = Math.max(0, 100 - extraPct);
          return (
            <Stack key={d} gap={6}>
              <Group justify="space-between" wrap="nowrap">
                <Text size="sm" fw={600}>{DAY_LABEL[d]}</Text>
                <Text size="xs" c="dimmed" ff="monospace">
                  Main {mainPct}%{extraPct > 0 ? ` · Extra ${extraPct}%` : ""}
                </Text>
              </Group>
              <Box style={{ display: "flex", height: 7, borderRadius: 999, overflow: "hidden", gap: 2, background: "var(--mantine-color-dark-5)" }}>
                {mainPct > 0 && (
                  <Tooltip label={`Main & related: ${mainPct}% (~${Math.round(cfg.duration_min * mainPct / 100)} min)`}>
                    <Box style={{ flexGrow: mainPct, background: "var(--mantine-color-teal-5)" }} />
                  </Tooltip>
                )}
                {active.map(({ pl, idx, pct }) => (
                  <Tooltip key={pl.playlist_id}
                    label={`${pl.name || "Extra"}: ${pct}% (~${Math.round(cfg.duration_min * pct / 100)} min)`}>
                    <Box style={{ flexGrow: pct, background: EXTRA_COLORS[idx % EXTRA_COLORS.length] }} />
                  </Tooltip>
                ))}
              </Box>
            </Stack>
          );
        })}
      </SimpleGrid>
    </Card>
  );
}
