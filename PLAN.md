# SBA Weekend Radio — plan

## Requirements (from the brief)

- On air **only Friday, Saturday, Sunday**, about **2 hours** per show.
- Each day plays a YouTube Music playlist, rotating by **two-month periods**:
  Friday = current period, Saturday = previous, Sunday = two back. A new period moves
  everything down one day.
- Playlist **shorter** than the show → add **related songs**, alternating in **even
  sections** (playlist → related → playlist → related …).
- Playlist **longer** than the show → fit ~2 h and **rotate songs** week to week (least
  recently aired first), so every song still gets played.
- Spoken **intro, section announcements and outro**.
- **Public radio page** + **control panel**, all in **Docker**.

## Stack

React + TypeScript · FastAPI · YouTube Data API · MusicBrainz + ListenBrainz + Deezer · PostgreSQL ·
APScheduler · Liquidsoap · Icecast · FFmpeg · WebSocket · Docker Compose

## Services

| Service | Image | Role |
|---|---|---|
| `web` | nginx + built React app | public page, `/admin`, proxies `/api`, `/ws`, `/stream` |
| `api` | Python 3.12 (FastAPI) | scheduling, show building, downloads, TTS, admin API, WebSocket |
| `liquidsoap` | savonet/liquidsoap 2.4 | plays the show queue with crossfades → Icecast; reports track changes |
| `icecast` | libretime/icecast 2.4 | serves the MP3 stream to listeners |
| `db` | postgres 18 | settings, library, shows + timelines, play history, lookup caches |

## Show lifecycle

`planned → preparing → ready → live → done` (or `failed` / `stopped` / `missed`)

1. APScheduler `sync` (every 30 s) creates *prepare* and *air* date jobs per slot.
2. *Prepare* (3 h before): resolve the playlist (rotation) → rotate/trim → download and
   normalize → plan sections → related songs (MusicBrainz → ListenBrainz + Deezer → YouTube search) →
   record announcements → store the timeline in Postgres.
3. *Air*: push all items to Liquidsoap's `show` queue (with `liq_cue_in` when rejoining
   after a restart). Liquidsoap POSTs `/api/internal/track` on each item → the API records
   the play (for song rotation) and pushes "now playing" to every WebSocket client.
4. Watchdog ends the show after the last item; the Icecast mount disappears.

## Fallbacks

- No YouTube API key / quota used up → yt-dlp reads playlists and searches.
- Not enough suggestions → YouTube "Mix" of the seed songs.
- MusicBrainz busy (HTTP 503) → spaced-out retries; ListenBrainz is skipped for that seed, Deezer still works.
- A song fails to download → skipped; rotation mode pulls the next song in line.
- Piper fails → espeak-ng.
