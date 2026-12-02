import { useMemo } from "react";
import { Group, Stack, Text } from "@mantine/core";
import { IconAlertTriangle, IconHeadphones } from "@tabler/icons-react";
import { DAY_LABEL } from "../api";
import { dayMonthOf, timeOf } from "../format";
import { useTick } from "../radio/useNowPlaying";
import { useAdmin } from "./ctx";

/**
 * Station state in the sidebar, visible from every page. On the Live page (`compact`) it shows only
 * on/off air and listeners, because that page already shows the track, warnings and preparing shows.
 */
export function SideStatus({ compact }: { compact: boolean }) {
  const { state } = useAdmin();
  useTick(1000);
  const now = state.now;
  const offset = useMemo(() => state.server_time - Date.now() / 1000, [state.server_time]);
  const nowSec = Date.now() / 1000 + offset;
  const item = now.now;
  const preparing = state.shows.filter((s) => s.progress);

  return (
    <a className="side-status" href="#live" aria-label="Station status: open the Live page">
      <Group justify="space-between" wrap="nowrap" gap="xs">
        <Group gap={8} wrap="nowrap">
          <span className="live-dot" data-live={now.on_air || undefined} />
          <span className="live-label" data-live={now.on_air || undefined}>{now.on_air ? "On air" : "Off air"}</span>
        </Group>
        {now.on_air && (
          <Group gap={4} wrap="nowrap" c="dimmed">
            <IconHeadphones size={14} />
            <Text size="xs" ff="monospace">{now.listeners}</Text>
          </Group>
        )}
      </Group>

      {!compact && (
        <Stack gap={8} mt={10}>
          {now.on_air && item ? (
            <div>
              <b>{item.type === "announcement" ? "Announcement" : item.title}</b>
              <span className="sub">{item.type === "announcement" ? item.text : item.artist}</span>
              <div className="thin-bar" style={{ marginTop: 8 }}>
                <i style={{ width: `${(Math.min(item.duration, Math.max(0, nowSec - item.started_at)) / item.duration) * 100}%` }} />
              </div>
            </div>
          ) : now.next_show ? (
            <div>
              <span className="sub">Next show</span>
              <b>{DAY_LABEL[now.next_show.day]}, {dayMonthOf(now.next_show.starts_at)} · {timeOf(now.next_show.starts_at)}</b>
            </div>
          ) : (
            <span className="sub">No upcoming shows</span>
          )}
          {preparing.map((s) => (
            <div key={s.id}>
              <span className="sub">Preparing {DAY_LABEL[s.day]} · {s.progress!.done}/{s.progress!.total}</span>
              <div className="thin-bar" style={{ marginTop: 6, "--c": "var(--mantine-color-yellow-5)" } as React.CSSProperties}>
                <i style={{ width: `${(s.progress!.done / Math.max(1, s.progress!.total)) * 100}%` }} />
              </div>
            </div>
          ))}
          {!state.engine.liquidsoap && (
            <Group gap={6} wrap="nowrap" c="yellow.5">
              <IconAlertTriangle size={14} />
              <Text size="xs">Liquidsoap not reachable</Text>
            </Group>
          )}
        </Stack>
      )}
    </a>
  );
}
