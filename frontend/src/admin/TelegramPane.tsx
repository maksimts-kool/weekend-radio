import { useCallback, useEffect, useState } from "react";
import {
  Anchor, Badge, Button, Card, Checkbox, Group, List, NumberInput, PasswordInput, SimpleGrid, Stack, Text, TextInput,
  Title,
} from "@mantine/core";
import { IconDeviceFloppy, IconPlugConnected, IconSearch, IconSend } from "@tabler/icons-react";
import { api, type TelegramConfig, type TelegramPreview, type TelegramView } from "../api";
import { useAdmin } from "./ctx";
import { PaneHeader, toNumber } from "./ui";

type Form = Omit<TelegramConfig, "token_set" | "token_hint" | "polling_ok" | "bot_username" | "polling_error"> & {
  token: string;
};
type Check = {
  bot: string; bot_name: string; chat?: string; chat_type?: string; status?: string; can_post?: boolean; can_pin?: boolean;
  forum?: boolean;
};
type Chat = { id: string; title: string; type: string; topics: { id: string; name: string }[] };

const fromState = (t: TelegramConfig): Form => ({
  enabled: t.enabled, chat_id: t.chat_id, site_url: t.site_url, announce_minutes: t.announce_minutes,
  button_text: t.button_text, queue_size: t.queue_size, thread_id: t.thread_id, pin_live: t.pin_live,
  song_button: t.song_button, like_button: t.like_button, queue_before_end: t.queue_before_end, token: "",
});

export function TelegramPane() {
  const { state, run, toast } = useAdmin();
  const tg = state.telegram;
  const savedKey = JSON.stringify(fromState(tg));
  const [form, setForm] = useState<Form>(() => fromState(tg));
  useEffect(() => setForm(JSON.parse(savedKey)), [savedKey]);
  const set = <K extends keyof Form>(k: K, v: Form[K]) => setForm((f) => ({ ...f, [k]: v }));
  const dirty = JSON.stringify(form) !== savedKey;

  const [check, setCheck] = useState<Check | null>(null);
  const [chats, setChats] = useState<Chat[] | null>(null);
  const [busy, setBusy] = useState<"" | "check" | "chats" | "test">("");
  const [preview, setPreview] = useState<TelegramPreview | null>(null);

  const loadPreview = useCallback(() => {
    api<TelegramPreview>("/api/admin/telegram/preview").then(setPreview).catch(() => setPreview(null));
  }, []);
  useEffect(loadPreview, [loadPreview, savedKey]);

  const save = () => run(() => api("/api/admin/telegram", { method: "PUT", body: form }), "Telegram settings saved");

  const action = async <T,>(kind: typeof busy, fn: () => Promise<T>) => {
    setBusy(kind);
    try {
      return await fn();
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), "error");
      return undefined;
    } finally {
      setBusy("");
    }
  };

  const ready = tg.token_set && !!tg.chat_id;

  return (
    <Stack gap="lg">
      <PaneHeader title="Telegram">
        <Button disabled={!dirty} leftSection={<IconDeviceFloppy size={16} />} onClick={save}>Save</Button>
      </PaneHeader>

      <Text size="sm" c="dimmed" maw={760}>
        The bot keeps one message per show in your group and edits it as the show goes on: an announcement before air,
        the intro with the songs coming up, then every song as it starts, and a thank-you when the show ends. It also
        powers Telegram sign-in for likes on the radio page, so each listener has one identity across the site and chat.
      </Text>

      <SimpleGrid cols={{ base: 1, md: 2 }} spacing="lg">
        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Group justify="space-between">
              <Title order={4}>Bot and chat</Title>
              <Group gap="xs">
                {tg.token_set && (
                  <Badge variant="light" color={tg.polling_ok ? "cyan" : "yellow"}>
                    {tg.polling_ok ? `Likes & login${tg.bot_username ? ` (@${tg.bot_username})` : ""}` : "Polling off"}
                  </Badge>
                )}
                <Badge variant="light" color={tg.enabled && ready ? "green" : "gray"}>
                  {tg.enabled && ready ? "Posting" : tg.enabled ? "Not set up" : "Off"}
                </Badge>
              </Group>
            </Group>
            {tg.token_set && tg.polling_error && (
              <Text size="xs" c="yellow">
                Telegram likes &amp; website login unavailable: {tg.polling_error}
              </Text>
            )}
            <Checkbox label="Post show updates to the chat" checked={form.enabled}
              onChange={(e) => set("enabled", e.currentTarget.checked)} />
            <PasswordInput label="Bot token" autoComplete="off"
              description={tg.token_set ? `Saved (${tg.token_hint}). Leave empty to keep it.` : "From @BotFather: /newbot"}
              placeholder={tg.token_set ? "•••••••••• (saved)" : "123456789:AA…"}
              value={form.token} onChange={(e) => set("token", e.currentTarget.value.trim())} />
            <Group align="flex-end" gap="xs" wrap="nowrap">
              <TextInput style={{ flex: 1 }} label="Group chat ID" placeholder="-1001234567890"
                description="A number like -100…, or @channelname"
                value={form.chat_id} onChange={(e) => set("chat_id", e.currentTarget.value.trim())} />
              <Button variant="default" leftSection={<IconSearch size={16} />} loading={busy === "chats"}
                disabled={!tg.token_set}
                onClick={() => action("chats", async () => {
                  const r = await api<{ chats: Chat[] }>("/api/admin/telegram/chats");
                  setChats(r.chats);
                })}>
                Find chats
              </Button>
            </Group>
            {chats && (chats.length ? (
              <Stack gap={4}>
                <Text size="xs" c="dimmed">Chats the bot saw in the last 24 hours. Click one to use it:</Text>
                {chats.map((c) => [
                  <Button key={c.id} size="xs" variant={form.chat_id === c.id && !form.thread_id ? "light" : "subtle"}
                    justify="space-between" rightSection={<Text span size="xs" c="dimmed" ff="monospace">{c.id}</Text>}
                    onClick={() => setForm((f) => ({ ...f, chat_id: c.id, thread_id: "" }))}>
                    {c.title || c.id} <Text span size="xs" c="dimmed" ml={6}>{c.type}</Text>
                  </Button>,
                  ...c.topics.map((t) => (
                    <Button key={`${c.id}/${t.id}`} size="xs" pl={28} justify="space-between"
                      variant={form.chat_id === c.id && form.thread_id === t.id ? "light" : "subtle"}
                      rightSection={<Text span size="xs" c="dimmed" ff="monospace">topic {t.id}</Text>}
                      onClick={() => setForm((f) => ({ ...f, chat_id: c.id, thread_id: t.id }))}>
                      # {t.name}
                    </Button>
                  )),
                ])}
              </Stack>
            ) : (
              <Text size="xs" c="yellow">
                No groups yet. Add the bot to the group (or remove and re-add it), send any message there, then try again.
              </Text>
            ))}
            <Group gap="xs">
              <Button variant="default" leftSection={<IconPlugConnected size={16} />} loading={busy === "check"}
                disabled={!tg.token_set || dirty}
                onClick={() => action("check", async () => setCheck(await api<Check>("/api/admin/telegram/check", { body: {} })))}>
                Check connection
              </Button>
              {dirty && tg.token_set && <Text size="xs" c="dimmed">Save first</Text>}
            </Group>
            <TextInput label="Topic ID (optional)" placeholder="Main chat"
              description="For a group with topics: post into this topic. Find chats lists topics the bot has seen."
              value={form.thread_id} onChange={(e) => set("thread_id", e.currentTarget.value.trim())} />
            {check && (
              <Text size="sm">
                Bot <b>@{check.bot}</b>
                {check.chat !== undefined && (
                  <> · chat <b>{check.chat}</b> ({check.chat_type}) ·{" "}
                    <Text span c={check.can_post ? "green" : "red"} inherit>
                      {check.can_post ? `can post (${check.status})` : `can't post (${check.status})`}
                    </Text>
                    {form.pin_live && !check.can_pin && (
                      <Text span c="yellow" inherit> · can't pin: make it an admin with "Pin messages"</Text>
                    )}
                  </>
                )}
              </Text>
            )}
          </Stack>
        </Card>

        <Card withBorder padding="lg" radius="lg">
          <Stack gap="sm">
            <Title order={4}>Messages</Title>
            <TextInput label="Radio site link" placeholder="https://radio.example.com"
              description="The button under every message opens this. Telegram needs a public address (not localhost)."
              value={form.site_url} onChange={(e) => set("site_url", e.currentTarget.value.trim())} />
            <TextInput label="Button text" maxLength={60} value={form.button_text}
              onChange={(e) => set("button_text", e.currentTarget.value)} />
            <Checkbox label="Pin the message while on air" checked={form.pin_live}
              description="Pinned silently at the intro, unpinned after the show. The bot needs the 'Pin messages' admin right."
              onChange={(e) => set("pin_live", e.currentTarget.checked)} />
            <Checkbox label="YouTube Music button under each song" checked={form.song_button}
              onChange={(e) => set("song_button", e.currentTarget.checked)} />
            <Checkbox label="Like button under each song" checked={form.like_button}
              description="Counts with likes on the radio page, one per Telegram user; the most liked songs close each show."
              onChange={(e) => set("like_button", e.currentTarget.checked)} />
            <SimpleGrid cols={2}>
              <NumberInput label="Announce (min before air)" min={5} max={720} value={form.announce_minutes}
                onChange={(v) => set("announce_minutes", toNumber(v, 60))} />
              <NumberInput label="Songs listed as coming up" min={1} max={10} value={form.queue_size}
                onChange={(v) => set("queue_size", toNumber(v, 5))} />
            </SimpleGrid>
            <NumberInput label="Show what's next … s before a song ends" min={0} max={300}
              description="Adds the songs coming up to the message near the end of each song. 0 = only in the intro."
              value={form.queue_before_end} onChange={(v) => set("queue_before_end", toNumber(v, 0))} />
            <Group gap="xs" mt="xs">
              <Button leftSection={<IconSend size={16} />} variant="light" loading={busy === "test"}
                disabled={!ready || dirty}
                onClick={() => action("test", async () => {
                  const r = await api<{ states: number }>("/api/admin/telegram/test", { body: {} });
                  toast(`Test message sent: it steps through ${r.states} states, 5 s each`);
                })}>
                Send test message
              </Button>
              <Text size="xs" c="dimmed">One message that changes like a real show does. Delete it afterwards.</Text>
            </Group>
          </Stack>
        </Card>
      </SimpleGrid>

      <Card withBorder padding="lg" radius="lg">
        <Title order={4} mb="xs">Setting up</Title>
        <List size="sm" spacing={4} type="ordered">
          <List.Item>In Telegram, open <Anchor href="https://t.me/BotFather" target="_blank" rel="noreferrer">@BotFather</Anchor>,
            send <code>/newbot</code> and paste the token above. Save.</List.Item>
          <List.Item>Add the bot to your group. It only needs to send messages; it never reads the chat.</List.Item>
          <List.Item>Send any message in the group, press <b>Find chats</b> and pick the group. Save.</List.Item>
          <List.Item>Fill in the site link, tick <b>Post show updates</b>, save and press <b>Send test message</b>.</List.Item>
        </List>
      </Card>

      <Stack gap="xs">
        <Group justify="space-between">
          <Title order={4}>What the group sees</Title>
          <Button size="xs" variant="subtle" onClick={loadPreview}>Refresh</Button>
        </Group>
        <Text size="sm" c="dimmed">
          Filled with the next show and the newest built timeline. All of these are the same message, edited in place.
        </Text>
        {preview ? (
          <div className="tg-grid">
            {preview.views.map((v, i) => (
              <TgMessage key={i} view={v} label={stateLabel(v, form.announce_minutes)} />
            ))}
          </div>
        ) : (
          <Text size="sm" c="dimmed">Loading…</Text>
        )}
        {preview && !preview.views.some((v) => v.keyboard.length) && (
          <Text size="xs" c="yellow">No site link yet, so the messages have no button.</Text>
        )}
      </Stack>
    </Stack>
  );
}

function stateLabel(v: TelegramView, minutes: number): string {
  switch (v.state) {
    case "announce": return `${minutes} min before air`;
    case "intro": return "On air: the intro";
    case "song":
      if (v.caption.includes("Любимое слушателей")) return "A most favorited song starts";
      return v.caption.includes("Похожий трек") ? "A related song starts" : "A playlist song starts";
    case "next": return "The song is ending: what's next";
    case "ended": return "After the show";
    case "cancelled": return "If an announced show doesn't air";
  }
}

function TgMessage({ view, label }: { view: TelegramView; label: string }) {
  return (
    <div className="tg-item">
      <div className="tg-label">{label}</div>
      <div className="tg-bubble">
        <img className="tg-photo" src={view.photo || "/og.png"} alt=""
          onError={(e) => { e.currentTarget.src = "/og.png"; }} />
        {/* Server-built caption: every value in it is HTML-escaped. */}
        <div className="tg-caption" dangerouslySetInnerHTML={{ __html: view.caption }} />
      </div>
      {view.keyboard.map((row, r) => (
        <div className="tg-buttons" key={r}>
          {row.map((b) => b.url
            ? <a key={b.text} className="tg-button" href={b.url} target="_blank" rel="noreferrer">{b.text}</a>
            : <span key={b.text} className="tg-button">{b.text}</span>)}
        </div>
      ))}
    </div>
  );
}
