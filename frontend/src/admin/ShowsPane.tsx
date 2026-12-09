import { useEffect, useRef, useState } from "react";
import { ActionIcon, Alert, Badge, Button, Card, Group, Loader, Modal, Stack, Table, Text, Tooltip } from "@mantine/core";
import { IconMicrophone2, IconPlayerPlay, IconPlayerPlayFilled, IconPlayerStopFilled, IconTimeline, IconTrash } from "@tabler/icons-react";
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
          <Text c="dimmed">
            No shows yet. Shows are created automatically a few hours before air time, or use
            "Prepare next show" on the Schedule page.
          </Text>
        ) : (
          <Table.ScrollContainer minWidth={760}>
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
          </Table.ScrollContainer>
        )}
      </Card>
      {open && <TimelineModal id={open} onClose={() => setOpen(null)} />}
    </Stack>
  );
}

function ShowRow({ show: s, onOpen }: { show: ShowSummary; onOpen: () => void }) {
  const { run, state } = useAdmin();
  const canAir = !state.engine.on_air && ["ready", "done", "stopped", "missed"].includes(s.status) && !!s.total;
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
      <Table.Td><Text size="sm" ff="monospace">{s.total ? minutes(s.total) : "–"}</Text></Table.Td>
      <Table.Td>
        <Group gap={6} justify="flex-end" wrap="nowrap">
          {s.total ? <Button size="xs" variant="default" leftSection={<IconTimeline size={14} />} onClick={onOpen}>Timeline</Button> : null}
          {canAir && <AirButtons show={s} />}
          <EndButton show={s} />
          <Tooltip label="Delete">
            <ActionIcon variant="subtle" color="red" aria-label="Delete" onClick={() => confirmThen(
              `Delete ${s.id}?${s.status === "live" ? " This also stops the broadcast." : ""}`, "Delete",
              () => run(() => api(`/api/admin/shows/${s.id}`, { method: "DELETE" }), "Deleted"),
            )}>
              <IconTrash size={16} />
            </ActionIcon>
          </Tooltip>
        </Group>
      </Table.Td>
    </Table.Tr>
  );
}

/** Put a show on air: a stopped show continues where it stopped. */
function AirButtons({ show: s, onDone }: { show: ShowSummary; onDone?: () => void }) {
  const { run } = useAdmin();
  const airFromStart = () => confirmThen("Put this show on air from the start?", "Air now", () => {
    run(() => api(`/api/admin/shows/${s.id}/air`, { body: {} }), "On air");
    onDone?.();
  }, false);
  if (s.resume_at == null) {
    return <Button size="xs" variant="default" leftSection={<IconPlayerPlay size={14} />} onClick={() => airFromStart()}>Air now</Button>;
  }
  return (
    <>
      <Button size="xs" leftSection={<IconPlayerPlay size={14} />} onClick={() => {
        run(() => api(`/api/admin/shows/${s.id}/resume`, { body: {} }), "Show continued");
        onDone?.();
      }}>
        Continue from {clock(s.resume_at)}
      </Button>
    </>
  );
}

/** End a live or stopped show for good, so it can no longer be continued. */
function EndButton({ show: s, onDone }: { show: ShowSummary; onDone?: () => void }) {
  const { run } = useAdmin();
  if (s.status !== "live" && s.status !== "stopped") return null;
  return (
    <Button size="xs" variant="default" onClick={() => confirmThen(
      s.status === "live" ? "End this show now? The broadcast stops and listeners are disconnected."
        : "End this show? It can no longer be continued.",
      "End show",
      () => { run(() => api(`/api/admin/shows/${s.id}/end`, { body: {} }), "Show ended"); onDone?.(); },
      s.status === "live",
    )}>
      End
    </Button>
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
        {tl && summary && !state.engine.on_air && summary.status !== "preparing" && summary.status !== "planned" && (
          <Group gap={6}>
            <AirButtons show={summary} onDone={onClose} />
            <EndButton show={summary} onDone={onClose} />
          </Group>
        )}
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
                          <IconMicrophone2 size={15} color="var(--mantine-color-grape-4)" style={{ flex: "none", marginTop: 2 }} />
                          <Text size="sm" fs="italic" c="grape.2">{it.text}</Text>
                        </Group>
                      ) : (
                        <Text size="sm">
                          {it.rank ? <Text span c="red.4" ff="monospace">#{it.rank} </Text> : null}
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
