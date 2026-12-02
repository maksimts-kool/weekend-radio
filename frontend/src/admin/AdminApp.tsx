import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  AppShell, Badge, Burger, Button, Center, Code, Group, Image, Loader, NavLink, Paper, PasswordInput, Stack, Text, Title,
} from "@mantine/core";
import { useDisclosure, useMediaQuery } from "@mantine/hooks";
import { ModalsProvider } from "@mantine/modals";
import { Notifications, notifications } from "@mantine/notifications";
import "@mantine/notifications/styles.css";
import { api, AuthError, type AdminState } from "../api";
import { Ctx, type AdminCtx } from "./ctx";
import { LivePane } from "./LivePane";
import { LogPane } from "./LogPane";
import { PlaylistsPane } from "./PlaylistsPane";
import { SchedulePane } from "./SchedulePane";
import { SettingsPane } from "./SettingsPane";
import { ShowsPane } from "./ShowsPane";

const PANES = [
  { id: "live", label: "Live", el: LivePane },
  { id: "playlists", label: "Playlists", el: PlaylistsPane },
  { id: "schedule", label: "Schedule", el: SchedulePane },
  { id: "shows", label: "Shows", el: ShowsPane },
  { id: "settings", label: "Settings", el: SettingsPane },
  { id: "log", label: "Log", el: LogPane },
] as const;
type PaneId = (typeof PANES)[number]["id"];

const paneFromHash = (): PaneId => {
  const h = location.hash.slice(1);
  return (PANES.find((p) => p.id === h)?.id ?? "live") as PaneId;
};

export function AdminApp() {
  return (
    <ModalsProvider>
      <Notifications position="bottom-right" />
      <Admin />
    </ModalsProvider>
  );
}

function Admin() {
  const [state, setState] = useState<AdminState | null>(null);
  const [needLogin, setNeedLogin] = useState(false);
  const [pane, setPane] = useState<PaneId>(paneFromHash);
  const [navOpen, nav] = useDisclosure(false);
  const desktop = useMediaQuery("(min-width: 48em)");

  const toast = useCallback((msg: string, kind: "ok" | "error" = "ok") => {
    notifications.show({
      message: msg,
      color: kind === "error" ? "red" : "green",
      autoClose: kind === "error" ? 6000 : 3000,
    });
  }, []);

  const refresh = useCallback(async () => {
    try {
      setState(await api<AdminState>("/api/admin/state"));
      setNeedLogin(false);
    } catch (e) {
      if (e instanceof AuthError) setNeedLogin(true);
    }
  }, []);

  const run = useCallback(
    async <T,>(fn: () => Promise<T>, okMsg?: string) => {
      try {
        const r = await fn();
        if (okMsg) toast(okMsg);
        await refresh();
        return r;
      } catch (e) {
        if (e instanceof AuthError) setNeedLogin(true);
        else toast(e instanceof Error ? e.message : String(e), "error");
        return undefined;
      }
    },
    [refresh, toast],
  );

  useEffect(() => {
    refresh();
    const t = window.setInterval(() => document.visibilityState === "visible" && refresh(), 3000);
    const onHash = () => {
      setPane(paneFromHash());
      nav.close();
    };
    window.addEventListener("hashchange", onHash);
    return () => {
      window.clearInterval(t);
      window.removeEventListener("hashchange", onHash);
    };
  }, [refresh]);

  useEffect(() => {
    document.documentElement.lang = "en";
    if (state) document.title = `Control panel · ${state.settings.station_name}`;
  }, [state?.settings.station_name]);

  const ctx = useMemo<AdminCtx | null>(() => (state ? { state, refresh, toast, run } : null), [state, refresh, toast, run]);

  if (needLogin) return <Login onDone={refresh} />;
  if (!ctx || !state) return <Center h="60vh"><Loader /></Center>;

  const Pane = PANES.find((p) => p.id === pane)!.el;
  const onAir = state.engine.on_air;
  const brand = (
    <Group gap="sm" wrap="nowrap">
      <Image src="/logo.png" alt="" h={36} w={30} fit="contain" />
      <div>
        <Text fw={700} size="sm" lh={1.2}>{state.settings.station_name}</Text>
        <Text size="xs" c="dimmed">Control panel</Text>
      </div>
    </Group>
  );

  return (
    <Ctx.Provider value={ctx}>
      <AppShell
        header={{ height: 56, collapsed: !!desktop }}
        navbar={{ width: 230, breakpoint: "sm", collapsed: { mobile: !navOpen } }}
        padding="lg"
        transitionDuration={0}
      >
        <AppShell.Header>
          <Group h="100%" px="md" justify="space-between">
            {brand}
            <Burger opened={navOpen} onClick={nav.toggle} size="sm" aria-label="Menu" />
          </Group>
        </AppShell.Header>

        <AppShell.Navbar p="md">
          <AppShell.Section visibleFrom="sm" mb="lg">{brand}</AppShell.Section>
          <AppShell.Section grow>
            {PANES.map((p) => (
              <NavLink
                key={p.id}
                href={`#${p.id}`}
                label={p.label}
                active={pane === p.id}
                rightSection={p.id === "live" && onAir ? <Badge size="xs" color="red">On air</Badge> : null}
              />
            ))}
          </AppShell.Section>
          <AppShell.Section>
            <Stack gap="xs">
              <Button component="a" href="/" target="_blank" rel="noreferrer" variant="default" size="xs">
                Open radio page ↗
              </Button>
              <Button variant="subtle" color="gray" size="xs"
                onClick={() => api("/api/admin/logout", { body: {} }).then(() => setNeedLogin(true))}>
                Log out
              </Button>
            </Stack>
          </AppShell.Section>
        </AppShell.Navbar>

        <AppShell.Main maw={1200}>
          <Pane />
        </AppShell.Main>
      </AppShell>
    </Ctx.Provider>
  );
}

function Login({ onDone }: { onDone: () => Promise<void> }) {
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api("/api/admin/login", { body: { password } });
      await onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Login failed");
    } finally {
      setBusy(false);
    }
  };
  return (
    <Center mih="100vh" p="md">
      <Paper withBorder p="xl" w={380} maw="100%">
        <form onSubmit={submit}>
          <Stack>
            <Image src="/logo.png" alt="" h={48} w={40} fit="contain" />
            <Title order={2}>Control panel</Title>
            <Text size="sm" c="dimmed">Enter the admin password from your <Code>.env</Code> file.</Text>
            <PasswordInput placeholder="Password" autoComplete="current-password" autoFocus required
              value={password} onChange={(e) => setPassword(e.currentTarget.value)} error={error || undefined} />
            <Button type="submit" loading={busy}>Log in</Button>
          </Stack>
        </form>
      </Paper>
    </Center>
  );
}
