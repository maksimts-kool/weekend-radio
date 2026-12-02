import { createContext, useContext } from "react";
import { modals } from "@mantine/modals";
import type { AdminState } from "../api";

export interface AdminCtx {
  state: AdminState;
  refresh: () => Promise<void>;
  toast: (msg: string, kind?: "ok" | "error") => void;
  /** Run an API action; shows a toast on error (and on success if ``okMsg`` is given). */
  run: <T>(fn: () => Promise<T>, okMsg?: string) => Promise<T | undefined>;
}

export const Ctx = createContext<AdminCtx | null>(null);

export function useAdmin(): AdminCtx {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAdmin outside provider");
  return c;
}

/** Ask before doing something that is hard to undo. */
export function confirmThen(message: string, confirmLabel: string, onConfirm: () => void, danger = true) {
  modals.openConfirmModal({
    title: "Are you sure?",
    children: message,
    labels: { confirm: confirmLabel, cancel: "Cancel" },
    confirmProps: { color: danger ? "red" : undefined },
    onConfirm,
  });
}
