import type { ReactNode } from "react";
import { Badge, Group, Title } from "@mantine/core";
import type { DayName } from "../api";
import { DAY_COLOR, TONE } from "../theme";

export function PaneHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Group justify="space-between" mb={4} mih={36}>
      <Title order={1} fz={30} lh={1.2}>{title}</Title>
      {children}
    </Group>
  );
}

/** NumberInput reports "" while the field is empty; keep the old value then. */
export const toNumber = (v: number | string, fallback: number) => (typeof v === "number" ? v : Number(v) || fallback);

/** What a pill is about: a day's show or a plain fact such as a duration. */
export type PillKind = "time" | DayName;

/**
 * Short facts as quiet pills: [kind, label] pairs; empty labels are skipped.
 * Only the first fact about a day carries that day's colour (as a dot), so a row never turns into a rainbow.
 */
export function Pills({ items }: { items: [PillKind, ReactNode | null | undefined][] }) {
  const shown = items.filter(([, x]) => x != null && x !== "");
  const firstDay = shown.findIndex(([k]) => k !== "time");
  return (
    <Group gap={6}>
      {shown.map(([kind, x], i) => (
        <Badge key={i} tt="none" fw={500} radius="sm" size="md"
          variant={i === firstDay ? "dot" : "light"} color={i === firstDay ? DAY_COLOR[kind as DayName] : TONE.quiet}>
          {x}
        </Badge>
      ))}
    </Group>
  );
}
