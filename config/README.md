# config/

Mounted read-only into the API container at `/config`. Everything here is optional and
ignored by git.

| File | What it does |
|---|---|
| `playlists.json` | Imported into the playlist library on first start (only while the library is empty). Format: `{"2026-11": "https://music.youtube.com/playlist?list=…"}`; the key is the first month of the two-month period. See `playlists.example.json`. |
| `cookies.txt` | Netscape-format YouTube cookies for yt-dlp, if YouTube starts asking to "confirm you're not a bot". |
