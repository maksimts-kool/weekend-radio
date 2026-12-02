import type { ReactNode } from "react";
import { Badge, Group, Title } from "@mantine/core";
import type { DayName } from "../api";
import { DAY_COLOR } from "../theme";

export function PaneHeader({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <Group justify="space-between">
      <Title order={2}>{title}</Title>
      {children}
    </Group>
  );
}

/** NumberInput reports "" while the field is empty; keep the old value then. */
export const toNumber = (v: number | string, fallback: number) => (typeof v === "number" ? v : Number(v) || fallback);

/** What a pill is about: a day's show (in that day's colour) or a plain duration. */
export type PillKind = "time" | DayName;
const PILL_COLOR: Record<PillKind, string> = { time: "gray", ...DAY_COLOR };

/** Short facts shown as pills instead of "a · b · c" text: [kind, label] pairs; empty labels are skipped. */
export function Pills({ items }: { items: [PillKind, ReactNode | null | undefined][] }) {
  return (
    <Group gap={6}>
      {items.filter(([, x]) => x != null && x !== "").map(([kind, x], i) => (
        <Badge key={i} variant="light" color={PILL_COLOR[kind]} tt="none" fw={500} radius="sm">{x}</Badge>
      ))}
    </Group>
  );
}
