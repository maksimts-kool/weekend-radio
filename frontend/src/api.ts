export type DayName = "friday" | "saturday" | "sunday";
export const DAYS: DayName[] = ["friday", "saturday", "sunday"];
export const DAY_LABEL: Record<DayName, string> = { friday: "Friday", saturday: "Saturday", sunday: "Sunday" };

export interface Item {
  type: "track" | "announcement";
  kind?: string;
  title: string;
  artist: string;
  duration: number;
  thumbnail?: string;
  source?: "playlist" | "extra" | "related" | "favorites" | "request";
  /** Listener who requested the song when source === "request". */
  requester?: string;
  request_id?: number;
  section: number;
  start: number;
  text?: string;
  video_id?: string;
  file?: string;
  via?: string;
  /** Additional playlist name when source === "extra". */
  playlist_name?: string;
  /** Most favorited: place by likes among tonight's favorites (1 = most liked). */
  rank?: number;
}

export interface Section {
  index: number;
  kind: "playlist" | "extra" | "related" | "favorites" | "requests";
  title: string;
  subtitle: string;
  seeds: string[];
  start: number;
  duration: number;
  tracks: number;
  playlist_id?: string;
  share_pct?: number;
}

export interface ExtraPlaylistRef {
  name: string;
  share_pct: number;
}

export interface ExtraPlaylistDaySlot {
  enabled: boolean;
  share_pct: number;
}

export interface ExtraPlaylistRecord {
  playlist_id: string;
  url: string;
  name: string;
  thumbnail: string;
  track_count: number;
  duration: number;
  days: Record<DayName, ExtraPlaylistDaySlot>;
}

export interface ExtraPlaylistConfig {
  url: string;
  playlist_id: string;
  name: string;
  thumbnail: string;
  track_count: number;
  duration: number;
  share_pct: number;
}

export interface ExtraPlaylistInfo {
  id: string;
  name: string;
  thumbnail: string;
  share_pct: number;
  track_count: number;
  total_tracks: number;
  duration: number;
  rotating: boolean;
}

export interface ScheduleDay {
  day: DayName;
  enabled: boolean;
  start_time: string;
  duration_min: number;
  playlist_name: string;
  period: string | null;
  period_label: string;
  note: string | null;
  next_start: string | null;
  extra_playlists?: ExtraPlaylistRef[];
}

export interface NextShow {
  day: DayName;
  starts_at: string;
  duration_min: number;
  playlist_name: string | null;
  period: string | null;
  period_label: string | null;
  extra_playlists?: ExtraPlaylistRef[];
}

export interface PlaylistInfo {
  id: string;
  name: string;
  author: string;
  thumbnail: string;
  track_count: number;
  total_tracks: number;
  duration: number;
  period: string | null;
  period_label: string;
  rotating: boolean;
}

export interface SongRequest {
  id: number;
  video_id: string;
  title: string;
  artist: string;
  thumbnail: string;
  duration: number;
  requester_id?: string;
  requester_name: string;
  source: "site" | "telegram" | "admin";
  status: "pending" | "queued" | "playing" | "played" | "rejected";
  show_id?: string;
  note?: string;
  created_at: string;
  played_at?: string | null;
}

export interface NowPayload {
  type: "now";
  station: { name: string; tagline: string };
  server_time: number;
  on_air: boolean;
  /** A show that was live before a server restart is coming back on air. */
  resuming?: boolean;
  listeners: number;
  next_show: NextShow | null;
  schedule: ScheduleDay[];
  timezone: string;
  show?: {
    id: string;
    day: DayName;
    playlist: PlaylistInfo;
    extra_playlists?: ExtraPlaylistInfo[];
    mode: "mixed" | "playlist_only";
    started_at: number;
    total: number;
    sections: Section[];
  };
  now?: Item & { index: number; started_at: number };
  up_next?: Item[];
  recent?: Item[];
  /** Likes of the songs above, by video id. */
  likes?: Record<string, number>;
  requests_enabled?: boolean;
  /** Active listener requests (pending, queued, playing). */
  requests?: SongRequest[];
}

export interface TelegramUser {
  id: number;
  name: string;
  username?: string;
}

export interface AuthMe {
  user: TelegramUser | null;
  telegram_ready: boolean;
  bot_username: string | null;
}

// ------------------------------------------------------------------ admin

export interface Settings {
  station_name: string;
  station_spoken: string;
  tagline: string;
  tts_engine: "piper" | "espeak";
  voice: string;
  voice_cyrillic: string;
  music_bed: boolean;
  bed_style: "lounge" | "deep" | "ambient";
  jingle_every: number;
  jingle_music: "songs" | "generated";
  jingles: string;
  prep_lead_minutes: number;
  related_listenbrainz: boolean;
  related_deezer: boolean;
  related_youtube_mix: "off" | "fallback" | "always";
  related_max_per_artist: number;
  related_min_seconds: number;
  related_max_seconds: number;
  cache_days: number;
  favorites_min_likes: number;
  /** Count likes from the last N days; 0 = all time. */
  favorites_days: number;
  favorites_rest_days: number;
  favorites_max_per_artist: number;
  favorites_order: "countdown" | "top";
  no_repeat_days: number;
  requests_enabled: boolean;
  requests_auto_approve: boolean;
  requests_max_per_user: number;
  requests_max_seconds: number;
  requests_cooldown_minutes: number;
  templates: Record<string, string>;
}

export interface DayConfig {
  enabled: boolean;
  source: "rotation" | "fixed";
  rotation_offset: number;
  playlist_url: string;
  playlist_name: string;
  start_time: string;
  duration_min: number;
  sections: number;
  shuffle: boolean;
  long_playlist: "rotate" | "all";
  /** Minutes of most favorited songs at the end of the show; 0 = none. */
  favorites_min: number;
  /** Additional playlists mixed into the show, each taking a share (%) of the broadcast. */
  extra_playlists: ExtraPlaylistConfig[];
}

export interface LibraryEntry {
  period: string;
  url: string;
  playlist_id: string;
  name: string;
  thumbnail: string;
  track_count: number;
  duration: number;
  checked_at: string | null;
}

export interface Resolved {
  url: string;
  name: string;
  period: string | null;
  period_label: string;
  note: string | null;
}

export interface Progress {
  stage: string;
  done: number;
  total: number;
}

export type ShowStatus = "planned" | "preparing" | "ready" | "live" | "done" | "stopped" | "missed" | "failed";

/** What the backend allows doing with a show right now. */
export type ShowAction = "resume" | "air" | "end" | "delete";

export interface ShowSummary {
  id: string;
  day: DayName;
  scheduled_start: string;
  duration_min: number;
  manual: boolean;
  status: ShowStatus;
  playlist_name: string | null;
  period_label: string | null;
  error: string | null;
  started_at: string | null;
  ended_at: string | null;
  total: number | null;
  progress: Progress | null;
  /** Seconds into a stopped show where it can be continued from. */
  resume_at: number | null;
  actions: ShowAction[];
}

export interface Timeline {
  show_id: string;
  day: DayName;
  playlist: PlaylistInfo;
  extra_playlists?: ExtraPlaylistInfo[];
  target: number;
  total: number;
  mode: "mixed" | "playlist_only";
  sections: Section[];
  items: Item[];
  warnings: string[];
  built_at: string;
  /** Songs in the most favorited section. */
  favorites?: number;
}

export interface FavoriteSong {
  video_id: string;
  title: string;
  artist: string;
  thumbnail: string;
  duration: number;
  hidden: boolean;
  /** Likes in the counting window (Settings: favorites_days). */
  likes: number;
  total_likes: number;
  last_liked: string;
  last_aired: string | null;
  status: "ready" | "few_likes" | "resting" | "excluded";
  rest_until: string | null;
}

export interface Show extends ShowSummary {
  timeline: Timeline | null;
}

export interface TelegramConfig {
  enabled: boolean;
  chat_id: string;
  site_url: string;
  announce_minutes: number;
  button_text: string;
  queue_size: number;
  /** Topic in a group with topics; empty = the main chat. */
  thread_id: string;
  pin_live: boolean;
  song_button: boolean;
  /** A like button under each song (the same likes as the radio page). */
  like_button: boolean;
  /** Seconds before a song ends to add the songs coming up; 0 = off. */
  queue_before_end: number;
  token_set: boolean;
  /** "123456:…abcd": enough to recognise the saved token. */
  token_hint: string;
  /** Live update poller status (powers chat likes and website Telegram login). */
  polling_ok?: boolean;
  bot_username?: string;
  polling_error?: string;
}

export interface TelegramView {
  state: "announce" | "intro" | "song" | "next" | "ended" | "cancelled";
  /** Picture URL; empty = the station cover. */
  photo: string;
  /** Telegram HTML (b, i, a, blockquote), escaped by the server. */
  caption: string;
  /** Inline keyboard rows as they will be sent. */
  keyboard: { text: string; url?: string; callback_data?: string }[][];
}

export interface TelegramPreview {
  views: TelegramView[];
}

export interface AdminState {
  now: NowPayload;
  engine: {
    on_air: boolean;
    show_id: string | null;
    index: number;
    title: string;
    listeners: number;
    peak_listeners: number;
    liquidsoap: boolean;
  };
  settings: Settings;
  defaults: { templates: Record<string, string>; jingles: string };
  favorites: FavoriteSong[];
  requests: SongRequest[];
  days: Record<DayName, DayConfig>;
  extra_playlists: ExtraPlaylistRecord[];
  resolved: Record<DayName, Resolved | null>;
  library: LibraryEntry[];
  periods: { key: string; label: string }[];
  current_period: string;
  voices: { id: string; label: string }[];
  cyrillic_voices: { id: string; label: string }[];
  shows: ShowSummary[];
  upcoming: { id: string; day: DayName; start: string; duration_min: number }[];
  timezone: string;
  server_time: number;
  /** Signed in through the auth proxy (Authentik): no password, log out there. */
  proxy_user: string | null;
  telegram: TelegramConfig;
  integrations: {
    youtube_api: boolean;
    musicbrainz_contact: boolean;
    recommendations: string;
    cookies: boolean;
  };
}

export interface LogLine {
  t: number;
  level: string;
  name: string;
  msg: string;
}

// ------------------------------------------------------------------ fetch

export class AuthError extends Error {}

export async function api<T = unknown>(path: string, opts: { method?: string; body?: unknown } = {}): Promise<T> {
  const hasBody = opts.body !== undefined;
  const res = await fetch(path, {
    method: opts.method ?? (hasBody ? "POST" : "GET"),
    headers: hasBody ? { "Content-Type": "application/json" } : undefined,
    body: hasBody ? JSON.stringify(opts.body) : undefined,
    credentials: "same-origin",
    // Our API never redirects; a redirect means the auth proxy wants a fresh sign-in.
    redirect: "manual",
  });
  if (res.type === "opaqueredirect") {
    window.location.reload(); // the page load goes through the proxy's sign-in
    throw new AuthError("Signed out");
  }
  if (res.status === 401 && !path.endsWith("/login")) throw new AuthError("Login required");
  const isJson = (res.headers.get("content-type") ?? "").includes("json");
  const data: unknown = isJson ? await res.json() : await res.blob();
  if (!res.ok) {
    const msg = isJson && data && typeof data === "object" && "error" in data ? String((data as { error: unknown }).error) : res.statusText;
    throw new Error(msg || `HTTP ${res.status}`);
  }
  return data as T;
}
