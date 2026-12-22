import { useEffect, useRef, useState } from "react";
import { Card, Checkbox, Code, ScrollArea, Stack } from "@mantine/core";
import { api, type LogLine } from "../api";
import { PaneHeader } from "./ui";

const LEVEL_COLOR: Record<string, string | undefined> = {
  WARNING: "var(--mantine-color-yellow-4)",
  ERROR: "var(--mantine-color-red-4)",
  CRITICAL: "var(--mantine-color-red-4)",
};

export function LogPane() {
  const [lines, setLines] = useState<LogLine[]>([]);
  const [follow, setFollow] = useState(true);
  const since = useRef(0);
  const viewport = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const { lines: fresh } = await api<{ lines: LogLine[] }>(`/api/admin/logs?since=${since.current}`);
        if (!alive || !fresh.length) return;
        since.current = fresh[fresh.length - 1].t;
        setLines((l) => [...l, ...fresh].slice(-1000));
      } catch {
        /* keep trying */
      }
    };
    load();
    const t = window.setInterval(load, 2000);
    return () => {
      alive = false;
      window.clearInterval(t);
    };
  }, []);

  useEffect(() => {
    if (follow && viewport.current) viewport.current.scrollTop = viewport.current.scrollHeight;
  }, [lines, follow]);

  return (
    <Stack gap="lg">
      <PaneHeader title="Log">
        <Checkbox label="Follow" checked={follow} onChange={(e) => setFollow(e.currentTarget.checked)} />
      </PaneHeader>
      <Card withBorder padding={0} radius="lg">
        <ScrollArea h="70vh" viewportRef={viewport}>
          <Code block className="admin-log" bg="transparent" fz={13} style={{ whiteSpace: "pre-wrap" }}>
            {lines.map((l, i) => (
              <div key={i} style={{ color: LEVEL_COLOR[l.level] }}>
                {new Date(l.t * 1000).toLocaleTimeString()} {l.level.padEnd(7)} {l.name}: {l.msg}
              </div>
            ))}
          </Code>
        </ScrollArea>
      </Card>
    </Stack>
  );
}
