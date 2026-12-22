import { useEffect, useState, type FormEvent } from "react";
import {
  ActionIcon, Badge, Button, Card, Checkbox, Group, Modal, NumberInput, SimpleGrid, Stack, Table, Text, TextInput, Title, Tooltip,
} from "@mantine/core";
import { IconCheck, IconDeviceFloppy, IconMusicPlus, IconTrash, IconX } from "@tabler/icons-react";
import { api, type Settings, type SongRequest } from "../api";
import { Cover } from "../Cover";
import { clock, dateTimeOf } from "../format";
import { TONE } from "../theme";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader, toNumber } from "./ui";

type ReqKey = "requests_enabled" | "requests_auto_approve" | "requests_max_per_user" | "requests_max_seconds"
  | "requests_cooldown_minutes";
const KEYS: ReqKey[] = ["requests_enabled", "requests_auto_approve", "requests_max_per_user", "requests_max_seconds",
  "requests_cooldown_minutes"];
type ReqForm = Pick<Settings, ReqKey>;

const pickForm = (s: Settings): ReqForm => Object.fromEntries(KEYS.map((k) => [k, s[k]])) as ReqForm;

const STATUS: Record<SongRequest["status"], { label: string; color: string }> = {
  pending: { label: "Pending", color: TONE.wait },
  queued: { label: "Queued", color: TONE.info },
  playing: { label: "Playing", color: TONE.good },
  played: { label: "Played", color: TONE.quiet },
  rejected: { label: "Rejected", color: TONE.bad },
};

export function RequestsPane() {
  const { state, run } = useAdmin();
  const savedKey = JSON.stringify(pickForm(state.settings));
  const [form, setForm] = useState<ReqForm>(() => pickForm(state.settings));
  useEffect(() => setForm(JSON.parse(savedKey)), [savedKey]);
  const set = <K extends ReqKey>(k: K, v: ReqForm[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(form) !== savedKey;

  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(false);
  const add = async (e: FormEvent) => {
    e.preventDefault();
    const q = query.trim();
    if (!q) return;
    setBusy(true);
    try {
      const r = await run(() => api("/api/admin/requests", { body: { query: q } }), "Song queued");
      if (r !== undefined) setQuery("");
    } finally {
      setBusy(false);
    }
  };

  const [rejectTarget, setRejectTarget] = useState<SongRequest | null>(null);
  const [rejectNote, setRejectNote] = useState("");
  const [rejectBusy, setRejectBusy] = useState(false);
  const openReject = (r: SongRequest) => {
    setRejectNote("");
    setRejectTarget(r);
  };
  const closeReject = () => setRejectTarget(null);
  const submitReject = async (e: FormEvent) => {
    e.preventDefault();
    if (!rejectTarget) return;
    setRejectBusy(true);
    try {
      const r = await run(
        () => api(`/api/admin/requests/${rejectTarget.id}/reject`, { body: { note: rejectNote.trim() } }),
        "Request rejected",
      );
      if (r !== undefined) closeReject();
    } finally {
      setRejectBusy(false);
    }
  };

  const reqs = state.requests;
  const pending = reqs.filter((r) => r.status === "pending").length;
  const active = reqs.filter((r) => r.status === "queued" || r.status === "playing").length;

  return (
    <Stack gap="lg">
      <PaneHeader title="Song requests">
        <Button disabled={!dirty} leftSection={<IconDeviceFloppy size={16} />}
          onClick={() => run(() => api("/api/admin/settings", { method: "PUT", body: form }), "Saved")}>
          Save
        </Button>
      </PaneHeader>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Title order={4}>Settings</Title>
            <Checkbox label="Accept listener song requests"
              description="Site &amp; Telegram /request"
              checked={form.requests_enabled} onChange={(e) => set("requests_enabled", e.currentTarget.checked)} />
            <Checkbox label="Auto-approve requests"
              description="Queue immediately; off = manual approval"
              checked={form.requests_auto_approve} onChange={(e) => set("requests_auto_approve", e.currentTarget.checked)} />
            <SimpleGrid cols={{ base: 1, sm: 3 }}>
              <NumberInput label="Max requests per listener" description="Per 6 h" min={1} max={20}
                value={form.requests_max_per_user} onChange={(v) => set("requests_max_per_user", toNumber(v, 3))} />
              <NumberInput label="Longest song (sec)" description="420 = 7 min" min={60} max={1800} step={30}
                value={form.requests_max_seconds} onChange={(v) => set("requests_max_seconds", toNumber(v, 420))} />
              <NumberInput label="Cooldown per listener (min)" description="0 = off" min={0} max={1440}
                value={form.requests_cooldown_minutes}
                onChange={(v) => set("requests_cooldown_minutes", toNumber(v, 0))} />
            </SimpleGrid>
          </Stack>
        </Card>

        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Title order={4}>Add a song request</Title>
            <form onSubmit={add}>
              <Group gap="xs" align="flex-start" wrap="nowrap">
                <TextInput style={{ flex: 1 }} placeholder="Song name, artist or YouTube / YouTube Music link"
                  value={query} onChange={(e) => setQuery(e.currentTarget.value)} />
                <Button type="submit" loading={busy} disabled={!query.trim()} leftSection={<IconMusicPlus size={16} />}>
                  Queue song
                </Button>
              </Group>
            </form>
            <Group gap="xl" mt="xs">
              <div>
                <Text fz={30} fw={500} lh={1.2}>{pending}</Text>
                <Text size="xs" c="dimmed">pending</Text>
              </div>
              <div>
                <Text fz={30} fw={500} lh={1.2}>{active}</Text>
                <Text size="xs" c="dimmed">queued / playing</Text>
              </div>
              <div>
                <Text fz={30} fw={500} lh={1.2}>{reqs.length}</Text>
                <Text size="xs" c="dimmed">shown</Text>
              </div>
            </Group>
          </Stack>
        </Card>
      </SimpleGrid>

      <Card withBorder padding="lg" radius="lg">
        <Title order={4} mb="sm">Song requests</Title>
        {reqs.length ? <RequestsTable requests={reqs} onReject={openReject} /> : (
          <Text size="sm" c="dimmed">No requests yet.</Text>
        )}
      </Card>

      <Modal opened={rejectTarget !== null} onClose={closeReject} centered size="sm" radius="lg"
        title="Reject song request">
        {rejectTarget && (
          <form onSubmit={submitReject}>
            <Stack gap="sm">
              <div>
                <Text size="sm" fw={600}>{rejectTarget.title}</Text>
                <Text size="xs" c="dimmed">
                  {rejectTarget.artist} · requested by {rejectTarget.requester_name || "Admin"}
                </Text>
              </div>
              <TextInput label="Reason (optional)" description="Shown to listener."
                placeholder="Optional reason…" data-autofocus maxLength={300}
                value={rejectNote} onChange={(e) => setRejectNote(e.currentTarget.value)} />
              <Group justify="flex-end">
                <Button variant="default" onClick={closeReject}>Cancel</Button>
                <Button type="submit" color="red" loading={rejectBusy}>Reject</Button>
              </Group>
            </Stack>
          </form>
        )}
      </Modal>
    </Stack>
  );
}

function RequestsTable({ requests, onReject }: { requests: SongRequest[]; onReject: (r: SongRequest) => void }) {
  const { run } = useAdmin();
  const approve = (r: SongRequest) =>
    run(() => api(`/api/admin/requests/${r.id}/approve`, { body: {} }), "Request approved");
  return (
    <Table.ScrollContainer minWidth={720}>
      <Table verticalSpacing={6}>
        <Table.Thead>
          <Table.Tr>
            <Table.Th>Song</Table.Th>
            <Table.Th w={170}>Requested by</Table.Th>
            <Table.Th w={150}>Requested at</Table.Th>
            <Table.Th w={110}>Status</Table.Th>
            <Table.Th w={110} />
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {requests.map((r) => {
            const st = STATUS[r.status];
            return (
              <Table.Tr key={r.id}>
                <Table.Td>
                  <Group gap="sm" wrap="nowrap">
                    <Cover src={r.thumbnail} size={36} />
                    <div style={{ minWidth: 0 }}>
                      <Text size="sm" fw={600} truncate>{r.title}</Text>
                      <Text size="xs" c="dimmed" truncate>{r.artist} · {clock(r.duration)}</Text>
                    </div>
                  </Group>
                </Table.Td>
                <Table.Td>
                  <Group gap={6} wrap="nowrap">
                    <Text size="sm" truncate>{r.requester_name || "Admin"}</Text>
                    <Badge size="xs" variant="outline" color="gray">{r.source}</Badge>
                  </Group>
                </Table.Td>
                <Table.Td><Text size="sm" c="dimmed">{dateTimeOf(r.created_at)}</Text></Table.Td>
                <Table.Td>
                  <Tooltip label={r.note} disabled={!r.note} multiline maw={260}>
                    <Badge variant="light" color={st.color}>{st.label}</Badge>
                  </Tooltip>
                </Table.Td>
                <Table.Td>
                  <Group gap={2} wrap="nowrap">
                    {r.status === "pending" && (
                      <Tooltip label="Approve">
                        <ActionIcon variant="subtle" color="mint" aria-label="Approve"
                          onClick={() => approve(r)}>
                          <IconCheck size={16} />
                        </ActionIcon>
                      </Tooltip>
                    )}
                    {(r.status === "pending" || r.status === "queued") && (
                      <Tooltip label="Reject">
                        <ActionIcon variant="subtle" color="gray" aria-label="Reject"
                          onClick={() => onReject(r)}>
                          <IconX size={16} />
                        </ActionIcon>
                      </Tooltip>
                    )}
                    <Tooltip label="Delete">
                      <ActionIcon variant="subtle" color="red" aria-label="Delete"
                        onClick={() => confirmThen(`Delete the request for "${r.title}"?`, "Delete",
                          () => run(() => api(`/api/admin/requests/${r.id}`, { method: "DELETE" }), "Request deleted"))}>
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
