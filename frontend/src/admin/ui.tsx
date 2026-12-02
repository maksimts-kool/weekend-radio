import type { ReactNode } from "react";
import { Group, Title } from "@mantine/core";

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
