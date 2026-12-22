import { useEffect, useRef, useState } from "react";
import { ActionIcon, Alert, Badge, Button, Card, Group, Loader, Menu, Modal, Stack, Table, Text } from "@mantine/core";
import {
  IconDots, IconMicrophone2, IconPlayerPlay, IconPlayerPlayFilled, IconPlayerStop, IconPlayerStopFilled, IconTrash,
} from "@tabler/icons-react";
import { api, DAY_LABEL, type Show, type ShowSummary } from "../api";
import { clock, dateTimeOf, minutes } from "../format";
import { KIND_COLOR, SECTION_LABEL, STATUS_COLOR } from "../theme";
import { confirmThen, useAdmin } from "./ctx";
import { PaneHeader } from "./ui";

const VIA_LABEL: Record<string, string> = {
  listenbrainz: "ListenBrainz",
  deezer: "Deezer",
  "youtube-mix": "YouTube Mix",
  likes: "listener likes",
};

export function ShowsPane() {
  const { state } = useAdmin();
  const [open, setOpen] = useState<string | null>(null);

  return (
    <Stack gap="lg">
      <PaneHeader title="Shows" />
      <Card withBorder padding="lg" radius="lg">
        {state.shows.length === 0 ? (
          <Text c="dimmed">No shows yet.</Text>
        ) : (
          <div className="shows">
            <Table highlightOnHover verticalSpacing="sm">
              <Table.Thead>
                <Table.Tr>
                  <Table.Th>Start</Table.Th><Table.Th>Playlist</Table.Th>
                  <Table.Th>Status</Table.Th><Table.Th>Length</Table.Th><Table.Th />
                </Table.Tr>
              </Table.Thead>
              <Table.Tbody>
                {state.shows.map((s) => <ShowRow key={s.id} show={s} onOpen={() => setOpen(s.id)} />)}
              </Table.Tbody>
            </Table>
          </div>
        )}
      </Card>
      {open && <TimelineModal id={open} onClose={() => setOpen(null)} />}
    </Stack>
  );
}

function ShowRow({ show: s, onOpen }: { show: ShowSummary; onOpen: () => void }) {
  return (
    <Table.Tr>
      <Table.Td>
        <Text size="sm" ff="monospace">{dateTimeOf(s.scheduled_start)}</Text>
        {s.manual && <Text size="xs" c="dimmed">manual · {DAY_LABEL[s.day]} playlist</Text>}
      </Table.Td>
      <Table.Td>
        {s.playlist_name ?? <Text span c="dimmed">–</Text>}
        {s.period_label && <Text size="xs" c="dimmed">{s.period_label}</Text>}
      </Table.Td>
      <Table.Td>
        <Badge variant="light" color={STATUS_COLOR[s.status]}>{s.status}</Badge>
        {s.progress && <Text size="xs" c="dimmed">{s.progress.stage} {s.progress.done}/{s.progress.total}</Text>}
        {s.error && <Text size="xs" c="red" maw={420}>{s.error}</Text>}
      </Table.Td>
      <Table.Td><Text size="sm" ff="monospace" style={{ whiteSpace: "nowrap" }}>{s.total ? minutes(s.total) : "–"}</Text></Table.Td>
      <Table.Td className="show-actions">
        <Group gap={8} justify="flex-end" wrap="nowrap">
          <MainAction show={s} />
          {s.total ? <Button size="xs" variant="default" onClick={onOpen}>View songs</Button> : null}
          <MoreActions show={s} />
        </Group>
      </Table.Td>
    </Table.Tr>
  );
}

/** The show actions with their questions and messages. Which ones apply comes from the backend. */
function useShowActions(s: ShowSummary, onDone?: () => void) {
  const { run, state } = useAdmin();
  const name = `the ${DAY_LABEL[s.day]} show of ${dateTimeOf(s.scheduled_start)}`;
  const post = (action: string, done: string) => {
    run(() => api(`/api/admin/shows/${s.id}/${action}`, { body: {} }), done);
    onDone?.();
  };
  const comesBack = state.upcoming.some((u) => u.id === s.id && Date.parse(u.start) > state.server_time * 1000);
  return {
    resume: () => post("resume", "Show continued"),
    air: () => confirmThen(`Put ${name} on air from the beginning?`, "Play on air", () => post("air", "On air"), false),
    end: () => (s.status === "live"
      ? confirmThen(`Take ${name} off air? You won't be able to continue it. To pause it instead, use Stop broadcast on the Live page.`,
        "End the show", () => post("end", "Show ended"))
      : confirmThen(`Mark ${name} as finished? You won't be able to continue it from ${clock(s.resume_at ?? 0)}.`,
        "Mark as finished", () => post("end", "Marked as finished"), false)),
    remove: () => confirmThen(
      `Delete ${name}?${s.status === "live" ? " This takes it off air." : ""}${
        comesBack ? " It is still on the schedule, so a new one will be built in its place." : ""}`,
      "Delete",
      () => { run(() => api(`/api/admin/shows/${s.id}`, { method: "DELETE" }), "Deleted"); onDone?.(); },
    ),
  };
}

/** The one thing you would most likely do with this show: continue a stopped one, or air one that hasn't played. */
function MainAction({ show: s, onDone }: { show: ShowSummary; onDone?: () => void }) {
  const act = useShowActions(s, onDone);
  if (s.actions.includes("resume")) {
    return (
      <Button size="xs" leftSection={<IconPlayerPlay size={14} />} onClick={act.resume}>
        Continue from {clock(s.resume_at ?? 0)}
      </Button>
    );
  }
  if (s.actions.includes("air") && s.status !== "done") {
    return <Button size="xs" leftSection={<IconPlayerPlay size={14} />} onClick={act.air}>Play on air</Button>;
  }
  return null;
}

/** Everything else, in words, behind the button at the end of the row. */
function MoreActions({ show: s }: { show: ShowSummary }) {
  const act = useShowActions(s);
  const airIsMain = !s.actions.includes("resume") && s.status !== "done";
  return (
    <Menu position="bottom-end" width={250}>
      <Menu.Target>
        <ActionIcon variant="subtle" color="gray" size={30} aria-label={`More actions for ${dateTimeOf(s.scheduled_start)}`}>
          <IconDots size={18} />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown>
        {s.actions.includes("air") && !airIsMain && (
          <Menu.Item leftSection={<IconPlayerPlay size={16} />} onClick={act.air}>Play from the beginning</Menu.Item>
        )}
        {s.actions.includes("end") && (
          <Menu.Item leftSection={<IconPlayerStop size={16} />} onClick={act.end}>
            {s.status === "live" ? "End the show" : "Mark as finished"}
          </Menu.Item>
        )}
        <Menu.Item color="red" leftSection={<IconTrash size={16} />} onClick={act.remove}>Delete</Menu.Item>
      </Menu.Dropdown>
    </Menu>
  );
}

function TimelineModal({ id, onClose }: { id: string; onClose: () => void }) {
  const { toast, state } = useAdmin();
  const [show, setShow] = useState<Show | null>(null);
  const audio = useRef<HTMLAudioElement>(null);
  const [playingFile, setPlayingFile] = useState<string | null>(null);

  useEffect(() => {
    api<Show>(`/api/admin/shows/${id}`).then(setShow).catch((e) => toast(String(e.message ?? e), "error"));
  }, [id, toast]);

  const preview = (file?: string) => {
    const a = audio.current;
    if (!a || !file) return;
    if (playingFile === file) {
      a.pause();
      setPlayingFile(null);
      return;
    }
    a.src = `/api/admin/media?path=${encodeURIComponent(file)}`;
    a.play().catch(() => toast("Could not play preview", "error"));
    setPlayingFile(file);
  };

  const tl = show?.timeline;
  const summary = state.shows.find((x) => x.id === id);
  const liveIndex = state.engine.on_air && state.engine.show_id === id ? state.engine.index : -1;

  return (
    <Modal opened onClose={onClose} size="xl" transitionProps={{ duration: 0 }}
      title={
        <div>
          <Text fw={700}>{tl ? `${DAY_LABEL[tl.day]} · ${tl.playlist.name}` : id}</Text>
          {tl && (
            <Text size="sm" c="dimmed">
              {tl.playlist.period_label}
              {tl.extra_playlists?.length
                ? ` · + ${tl.extra_playlists.map((ep) => `${ep.name} (${ep.share_pct}%)`).join(", ")}`
                : ""}
              {" · "}{minutes(tl.total)} of {minutes(tl.target)} ·{" "}
              {tl.items.filter((i) => i.type === "track").length} songs
            </Text>
          )}
        </div>
      }>
      <Stack gap="sm">
        {tl && summary && <Group><MainAction show={summary} onDone={onClose} /></Group>}
        {tl?.warnings.map((w) => <Alert key={w} color="yellow" variant="light" p="xs">{w}</Alert>)}
        {!tl && <Loader size="sm" />}
        {tl?.sections.map((sec) => (
          <div key={sec.index}>
            <Group gap="sm" mt="sm" mb={4}>
              <Badge variant="light" color={KIND_COLOR[sec.kind]}>{SECTION_LABEL[sec.kind]}</Badge>
              {(sec.kind === "related" || sec.kind === "extra") && (
                <Text fw={600}>{sec.subtitle}{sec.kind === "extra" && sec.share_pct ? ` (${sec.share_pct}%)` : ""}</Text>
              )}
              <Text size="sm" c="dimmed">{sec.tracks} songs · {minutes(sec.duration)}</Text>
            </Group>
            <Table striped verticalSpacing={4}>
              <Table.Tbody>
                {tl.items.map((it, idx) => it.section !== sec.index ? null : (
                  <Table.Tr key={idx} bg={idx === liveIndex ? "var(--mantine-primary-color-light)" : undefined}>
                    <Table.Td w={64}><Text size="xs" c="dimmed" ff="monospace">{clock(it.start)}</Text></Table.Td>
                    <Table.Td>
                      {it.type === "announcement" ? (
                        <Group gap={6} wrap="nowrap" align="flex-start">
                          <IconMicrophone2 size={15} color="var(--mantine-color-dark-2)" style={{ flex: "none", marginTop: 2 }} />
                          <Text size="sm" c="dimmed">{it.text}</Text>
                        </Group>
                      ) : (
                        <Text size="sm">
                          {it.rank ? <Text span c={KIND_COLOR.favorites} ff="monospace">#{it.rank} </Text> : null}
                          {it.title} <Text span c="dimmed">· {it.artist}</Text>
                          {it.via && <Text span size="xs" c="dimmed"> · via {VIA_LABEL[it.via] ?? it.via}</Text>}
                        </Text>
                      )}
                    </Table.Td>
                    <Table.Td w={60}><Text size="xs" c="dimmed" ff="monospace">{clock(it.duration)}</Text></Table.Td>
                    <Table.Td w={40}>
                      <ActionIcon variant="subtle" color="gray" onClick={() => preview(it.file)}
                        aria-label={playingFile === it.file ? "Stop preview" : "Preview"}>
                        {playingFile === it.file ? <IconPlayerStopFilled size={14} /> : <IconPlayerPlayFilled size={14} />}
                      </ActionIcon>
                    </Table.Td>
                  </Table.Tr>
                ))}
              </Table.Tbody>
            </Table>
          </div>
        ))}
      </Stack>
      <audio ref={audio} onEnded={() => setPlayingFile(null)} hidden />
    </Modal>
  );
}
