import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import {
  AppShell, Badge, Burger, Button, Center, Group, Loader, NavLink, PasswordInput, Stack, Title,
} from "@mantine/core";
import {
  IconBrandTelegram, IconBroadcast, IconCalendarEvent, IconExternalLink, IconHeart, IconListDetails, IconLogout, IconMusicPlus,
  IconPlaylist, IconPlaylistAdd, IconSettings, IconTerminal2, type Icon,
} from "@tabler/icons-react";
import { useDisclosure, useMediaQuery } from "@mantine/hooks";
import { ModalsProvider } from "@mantine/modals";
import { Notifications, notifications } from "@mantine/notifications";
import "@mantine/notifications/styles.css";
import { api, AuthError, type AdminState } from "../api";
import { Ctx, type AdminCtx } from "./ctx";
import { AdditionalPlaylistsPane } from "./AdditionalPlaylistsPane";
import { FavoritesPane } from "./FavoritesPane";
import { LivePane } from "./LivePane";
import { LogPane } from "./LogPane";
import { PlaylistsPane } from "./PlaylistsPane";
import { RequestsPane } from "./RequestsPane";
import { SchedulePane } from "./SchedulePane";
import { SettingsPane } from "./SettingsPane";
import { SideStatus } from "./SideStatus";
import { TelegramPane } from "./TelegramPane";
import "./admin.css";
import { ShowsPane } from "./ShowsPane";

type PaneDef = { id: string; label: string; icon: Icon; el: () => React.JSX.Element };

const GROUPS: readonly { title: string; panes: readonly PaneDef[] }[] = [
  { title: "On air", panes: [
    { id: "live", label: "Live", icon: IconBroadcast, el: LivePane },
    { id: "schedule", label: "Schedule", icon: IconCalendarEvent, el: SchedulePane },
    { id: "shows", label: "Shows", icon: IconListDetails, el: ShowsPane },
  ] },
  { title: "Music", panes: [
    { id: "playlists", label: "Playlists", icon: IconPlaylist, el: PlaylistsPane },
    { id: "extras", label: "Additional playlists", icon: IconPlaylistAdd, el: AdditionalPlaylistsPane },
  ] },
  { title: "Listeners", panes: [
    { id: "requests", label: "Requests", icon: IconMusicPlus, el: RequestsPane },
    { id: "favorites", label: "Favorites", icon: IconHeart, el: FavoritesPane },
  ] },
  { title: "Setup", panes: [
    { id: "settings", label: "Settings", icon: IconSettings, el: SettingsPane },
    { id: "telegram", label: "Telegram", icon: IconBrandTelegram, el: TelegramPane },
    { id: "log", label: "Log", icon: IconTerminal2, el: LogPane },
  ] },
];
const PANES = GROUPS.flatMap((g) => g.panes);
type PaneId = string;

const paneFromHash = (): PaneId => {
  const h = location.hash.slice(1);
  return PANES.find((p) => p.id === h)?.id ?? "live";
};

export function AdminApp() {
  return (
    <ModalsProvider>
      <Notifications position="top-right" />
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
      color: kind === "error" ? "red" : "mint",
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
  const pendingRequests = (state.requests ?? []).filter((r) => r.status === "pending").length;
  const brand = (
    <div className="admin-brand">
      <img src="/logo.png" alt="" />
      <div style={{ minWidth: 0 }}>
        <b>{state.settings.station_name}</b>
        <small>Control panel</small>
      </div>
    </div>
  );

  return (
    <Ctx.Provider value={ctx}>
      <AppShell
        className="admin"
        header={{ height: 60, collapsed: !!desktop }}
        navbar={{ width: 248, breakpoint: "sm", collapsed: { mobile: !navOpen } }}
        padding="lg"
        transitionDuration={0}
      >
        <AppShell.Header>
          <Group h="100%" px="md" justify="space-between" wrap="nowrap">
            {brand}
            <Group gap="md" wrap="nowrap">
              <Group gap={8} wrap="nowrap">
                <span className="live-dot" data-live={state.now.on_air || undefined} />
                <span className="live-label" data-live={state.now.on_air || undefined}>{state.now.on_air ? "On air" : "Off air"}</span>
              </Group>
              <Burger opened={navOpen} onClick={nav.toggle} size="sm" aria-label="Menu" />
            </Group>
          </Group>
        </AppShell.Header>

        <AppShell.Navbar p="md">
          <AppShell.Section visibleFrom="sm" mb="lg">{brand}</AppShell.Section>
          <AppShell.Section grow className="admin-navs">
            {GROUPS.map((g) => (
              <nav key={g.title} className="admin-nav" aria-label={g.title}>
                <h2>{g.title}</h2>
                {g.panes.map((p) => (
                  <NavLink key={p.id} href={`#${p.id}`} label={p.label} active={pane === p.id}
                    aria-current={pane === p.id ? "page" : undefined}
                    leftSection={<p.icon size={18} stroke={1.6} />}
                    rightSection={p.id === "requests" && pendingRequests > 0
                      ? <Badge size="sm" circle c="black" aria-label={`${pendingRequests} waiting for approval`}>{pendingRequests}</Badge> : undefined} />
                ))}
              </nav>
            ))}
          </AppShell.Section>
          <AppShell.Section>
            <Stack gap="xs">
              <SideStatus compact={pane === "live"} />
              <Button component="a" href="/" target="_blank" rel="noreferrer" variant="default" size="xs"
                leftSection={<IconExternalLink size={14} />}>
                Open radio page
              </Button>
              {state.proxy_user ? (
                <Button component="a" href="/outpost.goauthentik.io/sign_out" variant="subtle" color="gray"
                  size="xs" leftSection={<IconLogout size={14} />} title={`Signed in as ${state.proxy_user}`}>
                  Log out {state.proxy_user}
                </Button>
              ) : (
                <Button variant="subtle" color="gray" size="xs" leftSection={<IconLogout size={14} />}
                  onClick={() => api("/api/admin/logout", { body: {} }).then(() => setNeedLogin(true))}>
                  Log out
                </Button>
              )}
            </Stack>
          </AppShell.Section>
        </AppShell.Navbar>

        <AppShell.Main maw={1200} pb={60}>
          <div className="admin-pane" key={pane}><Pane /></div>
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
    <main className="admin-login">
      <form onSubmit={submit}>
        <img src="/logo.png" alt="" width={72} height={90} />
        <Title order={1}>Control panel</Title>
        <PasswordInput label="Admin password" size="md" autoComplete="current-password" autoFocus required
          value={password} onChange={(e) => setPassword(e.currentTarget.value)} error={error || undefined} />
        <Button type="submit" size="md" loading={busy}>Log in</Button>
      </form>
    </main>
  );
}
