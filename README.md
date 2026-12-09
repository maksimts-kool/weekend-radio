# SBA Weekend Radio

A self-hosted **Russian-language** internet radio station that is **on air only on Friday,
Saturday and Sunday**, for about two hours a night. It plays your YouTube Music playlists,
fills short ones with related songs, and sounds like real radio: a Russian announcer talks
over a music bed between sections, and produced station-ID jingles play between songs.

- **Public radio page** (Russian): branded banner, now playing with artwork, show
  timeline, up next, listener count, and a countdown plus weekly schedule while off air.
- **Control panel** (`/admin`, English): live controls, a two-month playlist library, the
  weekly schedule, every show's full timeline with audio previews, voice/sound/scripts, and
  a live log.

## How the playlists rotate

Each two-month period has one playlist:

| Day | Plays | Today (Dec 2026) | From January 2027 |
|---|---|---|---|
| Friday | current period | Nov–Dec 2026 | Jan–Feb 2027 |
| Saturday | previous period | Sep–Oct 2026 | Nov–Dec 2026 |
| Sunday | two periods back | Jul–Aug 2026 | Sep–Oct 2026 |

When a new period starts, add its playlist on **Playlists**. Every day then moves down one
step automatically. Until you add it, the newest playlist you have still counts as
"current", so nothing breaks in early January.

## How a show is built

A show is built 3 hours before air time (configurable):

1. **Read the playlist** for that day from the library.
2. **Too long?** Songs rotate: the show fits about 2 hours and picks songs that **never aired
   or aired longest ago**, keeping playlist order. Over a few weeks every song gets played.
   You can switch a day to "play every song" instead.
3. **Too short?** Related songs fill the gap, and the show alternates in **even sections**:

   ```
   Intro ─ Playlist 1 ─ Related 1 ─ Playlist 2 ─ Related 2 ─ Playlist 3 ─ Related 3 ─ Outro
   ```

   Each related section is inspired by the playlist songs just before it. MusicBrainz
   identifies each seed song, **ListenBrainz** suggests popular songs by similar artists,
   **Deezer**'s artist radio adds more, and each suggestion is found on YouTube. All three
   are free and need no key. YouTube's own "Mix" of each seed song can be mixed in, used
   only when the others run short (the default), or turned off. Each service has its own
   switch under **Settings → Related songs**.
4. **Download and normalize** every song once (yt-dlp → silence trimmed → loudness
   matched → Opus cache), so a show never stalls mid-air.
5. **Produce the voice parts** (see "Radio sound" below): an opening jingle, the intro and
   section announcements over a music bed, a jingle after every few songs, and the outro.

At air time the API pushes the whole timeline to Liquidsoap. Liquidsoap crossfades it into
Icecast, and every listener hears the same thing at the same time. If the server restarts
mid-show, the show picks up again at the right point.

## Radio sound

Built locally from the voice, generated effects and your own songs, with no extra downloads:

| Element | What it is |
|---|---|
| **Voice** | Piper TTS, Russian voice *Irina* by default (also *Ruslan*, *Denis*, *Dmitri*), with tuned VITS timing and speech normalization. Reads English song names with English pronunciation. |
| **Announcements** | The voice runs through an FM broadcast chain (chest warmth, anti-mud EQ, presence, soft leveling, subtle stereo studio reflection) over a selectable instrumental **music bed** (*Sunset lounge* Rhodes groove, *Midnight deep* synth pulse, or drumless *Warm ambient* pad) with 140 ms lookahead ducking and two-pass linear EBU R128 loudness mastering. |
| **Jingles** | Station IDs ("Пятница, суббота, воскресенье — Эс Би Эй Уикенд Радио!") riding on the **hook of a song from that night's playlist**: the pre-chorus builds under a silky air-riser, the chorus drops in on a deep sub impact, and **multiband vocal-pocket ducking** carves out the song's lead vocals while keeping its bass and drums grooving underneath the wide, punchy announcer voice and stereo ping-pong delay throw. One opens every show, then one after every 4 songs (configurable). A fully generated backing is available in Settings. |

Scripts, jingle texts, how the announcer pronounces the station name, the voice, the bed
and the jingle frequency are all editable on **Settings** in the control panel.

**Use your own sound:** copy files into the data volume and they replace the generated ones:

```bash
docker compose cp bed.mp3 api:/data/assets/bed.mp3          # music bed under announcements
docker compose exec api mkdir -p /data/assets/jingles
docker compose cp my-jingle.mp3 api:/data/assets/jingles/    # finished jingles, rotated
```

Listen to examples in `branding/samples/`.

## Likes and "Most favorited"

Listeners like the song that is playing or one that played earlier in the show (songs coming up
show their likes but can't be liked yet) either on the radio page after signing in via Telegram
or directly via the like button under the song in the Telegram group chat. Both places share the
same Telegram user identity (`tg:<user_id>`), so each listener gets one like per song and heart
state stays synced in real time between Telegram and open browser tabs. Website sign-in uses a
one-tap bot deep-link (`/start login_…`) with no `@BotFather` domain setup required and keeps
live audio playing uninterrupted.

Every show ends with a **Most favorited** section: the most liked songs, as a countdown with the
most liked one last (or most liked first), introduced by its own announcement. They leave the
playlist for that night, and the playlist and related songs are planned around them. Configure it
on the **Favorites** page: how many likes a song needs, whether likes count from all time or the
last N days, how many days a song rests after it aired (any airing counts), songs per artist,
and the order. The page lists the most liked songs and whether each will play; a song can be
excluded, or its likes removed. The length is per day on **Schedule** ("Most favorited, min",
0 = off, at most half the show). With too few liked songs the section is shorter or left out.

## Telegram

The station can keep a group chat up to date (**Telegram** page in the control panel). One
message per show, edited in place as the show goes on:

1. **Before air** (1 hour by default): day, start time, length and the playlist.
2. **Intro**: on air, with the songs coming up next.
3. **Every song**: its cover, title, artist, the day, and whether it comes from the playlist or
   is a related song.
4. **After the show**: thanks, how many songs played, and when the next show is.

Every message has a button that opens the radio site, and each song also gets a like button and a
YouTube Music button (its title links there too). The like button counts together with the hearts on
the radio page (one like per Telegram user, a second press takes it back), so Telegram likes also
decide the "Most favorited" section. The bot receives the presses by polling Telegram, so it must not
have a webhook set; the button is left out while presses can't be received. Only the first message pings the group; the rest are silent
edits. While the show is on air the message is pinned (silently, if the bot has the "Pin
messages" admin right) and unpinned afterwards. Groups with topics are supported. To set it up: create a bot with
[@BotFather](https://t.me/BotFather), paste its token, add the bot to the group, send a message
there, press **Find chats**, fill in the site link and press **Send test message**. See
`branding/samples/telegram-messages.png` for what the messages look like.

## Branding

`branding/` holds the SBA logo (original + transparent cut-out), an app icon, and banners
for social media and link previews (`banner-1500x500.png`, `banner-1200x630.png`, also
served as `/og.png`), and a square `banner-1080x1080.png`, which is also the Telegram cover
(`backend/app/assets/telegram-cover.jpg`) for messages without song art. The banners are rendered from `branding/banner.html`:

```bash
"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" --headless=new --hide-scrollbars \
  --window-size=1500,500 --screenshot="$PWD/branding/banner-1500x500.png" \
  "file://$PWD/branding/banner.html?w=1500&h=500"
```

## Architecture

```
            ┌───────────── web (nginx) :8080 ─────────────┐
 browser ──►│  /            React + TypeScript app        │
            │  /admin       control panel                 │
            │  /api, /ws ─► api (FastAPI) ────────────────┼─► db (PostgreSQL)
            │  /stream ──► icecast ◄── liquidsoap ◄───────┤   telnet: queue, skip
            └─────────────────────────────────────────────┘   HTTP: "track started"
```

| Part | Tech |
|---|---|
| Frontend | React + TypeScript (Vite), served by nginx |
| Backend | FastAPI (Python 3.12), APScheduler, WebSocket for live metadata |
| Playlist metadata | YouTube Data API v3 (falls back to yt-dlp without a key) |
| Recommendations | MusicBrainz + ListenBrainz + Deezer + YouTube Mix (each can be switched off) |
| Database | PostgreSQL 18 |
| Radio automation | Liquidsoap 2.4 |
| Streaming server | Icecast 2.4 (MP3 192 kbps) |
| Audio | yt-dlp (+ Deno), FFmpeg, Piper TTS (Russian), numpy-generated music bed and jingle effects |
| Deployment | Docker Compose (5 services) |

## Quick start

```bash
cp .env.example .env        # then edit the passwords
docker compose up -d --build
```

- Radio: <http://localhost:8080>
- Control panel: <http://localhost:8080/admin> (password: `ADMIN_PASSWORD` from `.env`)
- Stream for VLC, other apps or smart speakers: `http://localhost:8080/stream`

First steps in the control panel:

1. **Playlists**: paste a YouTube Music playlist link for each two-month period. Or put
   them in `config/playlists.json` before the first start (see `config/README.md`).
2. **Schedule**: check the start times (default Fri 20:00, Sat 20:00, Sun 18:00) and the
   length (120 min).
3. **Live → Go live now** with a short length (e.g. 8 min) to hear a test show.

Playlists must be **public or unlisted**.

## Configuration (`.env`)

| Variable | |
|---|---|
| `ADMIN_PASSWORD` | Control panel password |
| `POSTGRES_PASSWORD`, `ICECAST_SOURCE_PASSWORD`, `ICECAST_ADMIN_PASSWORD`, `INTERNAL_TOKEN` | Internal secrets; any long random strings |
| `YOUTUBE_API_KEY` | Optional. [YouTube Data API v3](https://console.cloud.google.com/apis/library/youtube.googleapis.com) key; the free quota (10,000 units/day) is plenty |
| `MUSICBRAINZ_CONTACT` | Your email or website; MusicBrainz asks API clients to identify themselves and throttles anonymous ones |
| `TZ` | Station timezone (default `Europe/Tallinn`) |
| `HTTP_PORT` | Port for the website and stream (default 8080) |

Everything else (station name, voice, scripts, timing, related-song rules) is in the
control panel.

## Operating it

- **Restarts and redeploys**: a show that was on air comes back by itself. If only the API
  restarted, Liquidsoap keeps playing and the API picks the show up without a gap; if
  Liquidsoap restarted too, the show is queued again at the point it would have reached. A
  "Go live now" that was still preparing carries on preparing and goes live. Listeners don't
  need to do anything: the page reconnects and starts the sound again by itself.
- **Update yt-dlp**: it updates itself on every API start (`YTDLP_AUTO_UPDATE=true`).
  If downloads start failing, run `docker compose restart api`.
- **"Sign in to confirm you're not a bot"**: YouTube blocks most cloud IPs (Azure, AWS,
  GCP…). Try these in order, then `docker compose up -d`:
  1. Make sure the `pot` service (PO-token provider) is running: `docker compose ps pot`.
  2. Add cookies. In a private browser window, log in to YouTube with a **throwaway**
     account, export cookies for youtube.com to `config/cookies.txt` (Netscape format,
     e.g. with the "Get cookies.txt LOCALLY" extension), then close that window without
     logging out so the cookies stay valid. YouTube may ban accounts used this way.
  3. Set `YTDLP_PROXY` in `.env` to a proxy, ideally residential.
- **Icecast admin**: uncomment the `ports` of the `icecast` service, then open
  `http://localhost:8000/admin/`.
- **HTTPS**: put a reverse proxy (Caddy, Traefik, Cloudflare Tunnel…) in front of port
  8080. The stream, API and WebSocket all go through that one port.
- **Backups**: the `pgdata` volume holds settings, the library, show history and the
  song-rotation history. The `radio-data` volume is cache; it can be rebuilt.

## Development

```bash
# backend unit tests (planner, rotation, matching)
docker compose run --rm --no-deps --entrypoint sh api -c "pip install --user -q pytest && python -m pytest -q tests"

# frontend with hot reload against the running stack
cd frontend && npm install && npm run dev      # http://localhost:5173
```

## A note on rights

Rebroadcasting music publicly usually needs a licence from your local collecting society
(in Estonia: EAÜ / EFÜ), and downloading from YouTube is against YouTube's terms of
service. Fine for a private or friends-and-family station; check before you make it
public.
