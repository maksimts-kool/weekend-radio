import { useEffect, useState } from "react";
import {
  ActionIcon, Badge, Button, Card, Group, NumberInput, Select, SimpleGrid, Stack, Table, Text, Title, Tooltip,
} from "@mantine/core";
import { IconDeviceFloppy, IconEye, IconEyeOff, IconHeartFilled, IconTrash } from "@tabler/icons-react";
import { api, DAY_LABEL, DAYS, type FavoriteSong, type Settings } from "../api";
import { Cover } from "../Cover";
import { clock, dateOf } from "../format";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader, Pills, toNumber } from "./ui";

type FavKey = "favorites_min_likes" | "favorites_days" | "favorites_rest_days" | "favorites_max_per_artist" | "favorites_order";
const KEYS: FavKey[] = ["favorites_min_likes", "favorites_days", "favorites_rest_days", "favorites_max_per_artist", "favorites_order"];
type FavForm = Pick<Settings, FavKey>;

const pickForm = (s: Settings): FavForm => Object.fromEntries(KEYS.map((k) => [k, s[k]])) as FavForm;

const STATUS: Record<FavoriteSong["status"], { label: string; color: string }> = {
  ready: { label: "Will play", color: "green" },
  resting: { label: "Resting", color: "yellow" },
  few_likes: { label: "Needs likes", color: "gray" },
  excluded: { label: "Excluded", color: "red" },
};

export function FavoritesPane() {
  const { state, run } = useAdmin();
  const savedKey = JSON.stringify(pickForm(state.settings));
  const [form, setForm] = useState<FavForm>(() => pickForm(state.settings));
  useEffect(() => setForm(JSON.parse(savedKey)), [savedKey]);
  const set = <K extends FavKey>(k: K, v: FavForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(form) !== savedKey;

  const songs = state.favorites;
  const ready = songs.filter((s) => s.status === "ready");
  const readyMinutes = Math.round(ready.reduce((a, s) => a + s.duration, 0) / 60);
  const windowLabel = form.favorites_days ? `last ${form.favorites_days} days` : "all time";

  return (
    <Stack gap="lg">
      <PaneHeader title="Most favorited">
        <Button disabled={!dirty} leftSection={<IconDeviceFloppy size={16} />}
          onClick={() => run(() => api("/api/admin/settings", { method: "PUT", body: form }), "Saved")}>
          Save
        </Button>
      </PaneHeader>
      <Text size="sm" c="dimmed" mt={-8}>
        Listeners sign in with Telegram on the radio page (or tap the like button in the Telegram group chat) to like
        a song that is playing or has just played — one vote per Telegram account across both places. Each show ends
        with a section of the most liked songs; they leave the playlist for that night, and the rest of the show is
        planned around them.
      </Text>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Title order={4}>Which songs play</Title>
            <SimpleGrid cols={2}>
              <NumberInput label="Likes a song needs" description="To be played" min={1} max={1000} value={form.favorites_min_likes}
                onChange={(v) => set("favorites_min_likes", toNumber(v, 1))} />
              <NumberInput label="Count likes from (days)" description="The last N days; 0 = all time" min={0} max={3650}
                value={form.favorites_days} onChange={(v) => set("favorites_days", toNumber(v, 0))} />
              <NumberInput label="Rest after airing (days)" description="0 = can play every show" min={0} max={365}
                value={form.favorites_rest_days} onChange={(v) => set("favorites_rest_days", toNumber(v, 0))} />
              <NumberInput label="Songs per artist" description="In one section" min={1} max={20}
                value={form.favorites_max_per_artist} onChange={(v) => set("favorites_max_per_artist", toNumber(v, 2))} />
            </SimpleGrid>
            <Select label="Order" allowDeselect={false} value={form.favorites_order}
              onChange={(v) => v && set("favorites_order", v as FavForm["favorites_order"])}
              data={[
                { value: "countdown", label: "Countdown: the most liked song plays last" },
                { value: "top", label: "Most liked first" },
              ]} />
            <Text size="xs" c="dimmed">
              "Rest" counts every airing, in any section, so the same hits don't come back every night. The
              announcement before the section is on Settings → Announcement scripts.
            </Text>
          </Stack>
        </Card>

        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Title order={4}>Length per day</Title>
            <Pills items={DAYS.map((d) => {
              const m = state.days[d].favorites_min;
              return [d, `${DAY_LABEL[d]}: ${m ? `${m} min` : "off"}`];
            })} />
            <Text size="sm" c="dimmed">
              Set on the Schedule page ("Most favorited, min"). At most half of the show; with too few liked songs
              the section is shorter or left out, and the playlist fills the time.
            </Text>
            <Group gap="xl" mt="xs">
              <div>
                <Text fz={28} fw={700} ff="monospace">{ready.length}</Text>
                <Text size="xs" c="dimmed">songs ready to play</Text>
              </div>
              <div>
                <Text fz={28} fw={700} ff="monospace">{readyMinutes}m</Text>
                <Text size="xs" c="dimmed">of music ready</Text>
              </div>
              <div>
                <Text fz={28} fw={700} ff="monospace">{songs.length}</Text>
                <Text size="xs" c="dimmed">liked songs</Text>
              </div>
            </Group>
          </Stack>
        </Card>
      </SimpleGrid>

      <Card withBorder padding="lg" radius="lg">
        <Group justify="space-between" mb="sm">
          <Title order={4}>Most liked songs</Title>
          <Text size="sm" c="dimmed">Likes counted from {windowLabel}</Text>
        </Group>
        {songs.length ? <FavoritesTable songs={songs} /> : (
          <Text size="sm" c="dimmed">
            No likes yet. They appear here once listeners press the heart while a show is on air.
          </Text>
        )}
      </Card>
    </Stack>
  );
}

function FavoritesTable({ songs }: { songs: FavoriteSong[] }) {
  const { run } = useAdmin();
  return (
    <Table.ScrollContainer minWidth={640}>
      <Table verticalSpacing={6}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th w={36}>#</Table.Th>
            <Table.Th>Song</Table.Th>
            <Table.Th w={90}>Likes</Table.Th>
            <Table.Th w={120}>Last aired</Table.Th>
            <Table.Th w={130}>Status</Table.Th>
            <Table.Th w={80} />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {songs.map((s, i) => {
            const st = STATUS[s.status];
            const tip = s.status === "resting" && s.rest_until ? `Can play again from ${dateOf(s.rest_until)}`
              : s.status === "few_likes" ? "Not enough likes yet (see Likes a song needs)" : undefined;
            return (
              <Table.Tr key={s.video_id} style={{ opacity: s.hidden ? 0.6 : 1 }}>
                <Table.Td><Text size="sm" c="dimmed" ff="monospace">{i + 1}</Text></Table.Td>
                <Table.Td>
                  <Group gap="sm" wrap="nowrap">
                    <Cover src={s.thumbnail} size={36} />
                    <div style={{ minWidth: 0 }}>
                      <Text size="sm" fw={600} truncate>{s.title}</Text>
                      <Text size="xs" c="dimmed" truncate>{s.artist} · {clock(s.duration)}</Text>
                    </div>
                  </Group>
                </Table.Td>
                <Table.Td>
                  <Group gap={4} wrap="nowrap">
                    <IconHeartFilled size={14} color="var(--mantine-color-red-5)" />
                    <Text size="sm" fw={600} ff="monospace">{s.likes}</Text>
                    {s.total_likes !== s.likes && <Text size="xs" c="dimmed">/ {s.total_likes}</Text>}
                  </Group>
                </Table.Td>
                <Table.Td><Text size="sm" c="dimmed">{s.last_aired ? dateOf(s.last_aired) : "—"}</Text></Table.Td>
                <Table.Td>
                  <Tooltip label={tip} disabled={!tip}>
                    <Badge variant="light" color={st.color}>{st.label}</Badge>
                  </Tooltip>
                </Table.Td>
                <Table.Td>
                  <Group gap={2} wrap="nowrap">
                    <Tooltip label={s.hidden ? "Include in the section again" : "Never play in the section"}>
                      <ActionIcon variant="subtle" color="gray" aria-label={s.hidden ? "Include" : "Exclude"}
                        onClick={() => run(() => api(`/api/admin/favorites/${encodeURIComponent(s.video_id)}`,
                          { method: "PUT", body: { hidden: !s.hidden } }), s.hidden ? "Included" : "Excluded")}>
                        {s.hidden ? <IconEye size={16} /> : <IconEyeOff size={16} />}
                      </ActionIcon>
                    </Tooltip>
                    <Tooltip label="Remove all its likes">
                      <ActionIcon variant="subtle" color="red" aria-label="Remove likes"
                        onClick={() => confirmThen(`Remove all ${s.total_likes} likes of "${s.title}"?`, "Remove likes",
                          () => run(() => api(`/api/admin/favorites/${encodeURIComponent(s.video_id)}`, { method: "DELETE" }),
                            "Likes removed"))}>
                        <IconTrash size={16} />
                      </ActionIcon>
                    </Tooltip>
                  </Group>
                </Table.Td>
              </Table.Tr>
            );
          })}
        </Table.Tbody>
      </Table>
    </Table.ScrollContainer>
  );
}
