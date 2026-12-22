# Unified Music API

One JSON API for **JioSaavn, Gaana, PagalWorld, Apple Music, Spotify and Wynk** — no API keys, no cookies, no credentials.
Built to be called from a Telegram bot (or anything else that can do HTTP).

- Zero npm dependencies (Node 18+ / `node:server.js`)
- Unified `search`, `song`, `stream` endpoints
- Hot in-memory cache, retry + timeout on every upstream, per-source circuit breaker
- **Full songs only** — no 30-second previews anywhere. Metadata-only sources
  (Apple, Spotify, Wynk, Gaana) are cross-matched to a full-length track on
  JioSaavn / PagalWorld; if nothing matches, `/stream` returns
  `404 { ok:false, code:"NO_FULL_AUDIO" }` instead of a preview.
- `GAANA_READER=0` env var disables the public text-reader fallback used for Gaana (see notes)

---

## Run locally

```bash
node server.js
# Unified Music API listening on :8787
```

`PORT` env var overrides the port (default 8787).

Smoke test: `node test/smoke.mjs http://localhost:8787`

---

## Deploy on Railway

### Option A — from GitHub (recommended)

1. Create a new GitHub repo and push this folder:
   ```bash
   git init
   git add .
   git commit -m "unified music api"
   git branch -M main
   git remote add origin https://github.com/<you>/<repo>.git
   git push -u origin main
   ```
2. Railway → **New Project** → **Deploy from GitHub repo** → pick the repo.
3. Railway sees the `Dockerfile` and builds it automatically. No env vars needed
   (`PORT` is provided by Railway).
4. **Settings → Networking → Generate Domain** → you get
   `https://<something>.up.railway.app`.
5. Test: `https://<your-domain>/health`

### Option B — Railway CLI (no GitHub)

```bash
npm i -g @railway/cli
railway login
railway init
railway up
```

Then generate a domain in the dashboard (Settings → Networking → Generate Domain).

---

## Endpoints

### `GET /health`

```json
{ "ok": true, "sources": ["jiosaavn","gaana","pagalworld","apple","spotify","wynk"], "fullSongsOnly": true, "providers": {} }
```

### `GET /search`

```
/search?q=kesariya&source=all&limit=20&page=0
```

| param    | values                                                      |
|----------|-------------------------------------------------------------|
| `q`      | search text (required)                                      |
| `source` | `all` (default), `jiosaavn`, `gaana`, `pagalworld`, `apple`, `spotify`, `wynk` |
| `limit`  | 1–50, default 20                                            |
| `page`   | 0-based page                                                |
| `country`| Apple storefront, default `IN` (falls back to `US`)         |

Response:

```json
{
  "ok": true,
  "query": "kesariya",
  "count": 30,
  "songs": [
    {
      "id": "jiosaavn:KGfDrbWe",
      "source": "jiosaavn",
      "sourceId": "KGfDrbWe",
      "title": "Kesariya",
      "artists": ["Pritam", "Arijit Singh"],
      "artist": "Pritam, Arijit Singh",
      "album": "Brahmastra",
      "duration": 268,
      "year": "2022",
      "language": "hindi",
      "artwork": "https://...",
      "url": "https://www.jiosaavn.com/song/...",
      "isPreview": false,
      "previewUrl": null,
      "downloadUrls": [
        { "quality": "320kbps", "bitrate": 320, "mime": "audio/mp4", "url": "https://aac.saavncdn.com/..._320.mp4" }
      ]
    }
  ],
  "sources": [
    { "source": "jiosaavn",  "ok": true,  "count": 20, "total": 1258 },
    { "source": "gaana",     "ok": true,  "count": 20, "total": 25 },
    { "source": "pagalworld","ok": true,  "count": 20, "total": 20 },
    { "source": "apple",     "ok": true,  "count": 20, "total": 20 },
    { "source": "spotify",   "ok": false, "count": 0,  "error": "HTTP 429" },
    { "source": "wynk",      "ok": true,  "count": 1,  "total": 1 }
  ]
}
```

Search never fails because of one source: per-source errors are reported in
`sources[].error` and the rest still come back (`ok` stays `true`).

### `GET /song`

```
/song?source=jiosaavn&id=KGfDrbWe
/song/jiosaavn/KGfDrbWe
```

Returns `{ ok, song }`.

### `GET /stream`

```
/stream?source=jiosaavn&id=KGfDrbWe&quality=320
/stream/jiosaavn/KGfDrbWe?quality=320
```

| param      | meaning                                                         |
|------------|-----------------------------------------------------------------|
| `quality`  | `320` (default), `160`, `96`                                    |
| `redirect` | `1` → HTTP 302 straight to the audio URL (great for bots)       |

Response:

```json
{
  "ok": true,
  "quality": "320kbps",
  "bitrate": 320,
  "full": true,
  "matchedFrom": "jiosaavn",
  "fallback": false,
  "audio": { "quality": "320kbps", "bitrate": 320, "mime": "audio/mp4", "url": "https://aac.saavncdn.com/..._320.mp4" },
  "song": { ... }
}
```

Resolution order (full length only):

1. Provider has its own full audio (JioSaavn 320/160/96, PagalWorld 320/128 mp3) → return it.
2. Apple / Spotify / Wynk / Gaana (metadata only) → cross-match the same title+artist
   on JioSaavn first, then PagalWorld → return the full link
   (`fallback: true, matchedFrom: "jiosaavn" | "pagalworld"`, `matchScore`).
3. Nothing full-length matches → `404 { ok:false, error:"no full-length audio found for this track", code:"NO_FULL_AUDIO" }`.
   A 30-second preview is never returned.

### `GET /resolve`

```
/resolve?url=https://open.spotify.com/track/0VjIjW4GlUZAMYd2vXMi3b
/resolve?url=https://music.apple.com/in/album/kesariya/1635013814?i=1635014240
/resolve?url=https://www.jiosaavn.com/song/kesariya/Oy8NdQZSYFY
/resolve?url=https://gaana.com/song/tumhiho
/resolve?url=https://pagalworld.is/song/kesariya-mp3-download/
```

Parses a share link, returns `{ ok, source, id, song }` — then call `/stream`.

---

## Telegram bot example (Node, no deps)

```js
// npm i node-telegram-bot-api   (or use raw fetch to Bot API)
const API = process.env.MUSIC_API || 'https://your-app.up.railway.app';
const BOT = process.env.BOT_TOKEN;

async function onMessage(msg) {
  const chatId = msg.chat.id;
  const text = (msg.text || '').trim();

  if (text.startsWith('/song ')) {
    const q = text.slice(6);
    const r = await fetch(`${API}/search?q=${encodeURIComponent(q)}&source=all&limit=5`).then(r => r.json());
    const top = r.songs[0];
    if (!top) return send(chatId, 'No results.');

    // 320kbps full-length link
    const st = await fetch(`${API}/stream?source=${top.source}&id=${top.sourceId}&quality=320`).then(r => r.json());
    return send(chatId, `${top.title} — ${top.artist}\n${st.audio.url}`);
  }

  if (/^https?:\/\//.test(text)) {
    const r = await fetch(`${API}/resolve?url=${encodeURIComponent(text)}`).then(r => r.json());
    if (!r.ok) return send(chatId, 'Link not recognised.');
    const st = await fetch(`${API}/stream?source=${r.source}&id=${r.id}&quality=320`).then(r => r.json());
    return send(chatId, st.audio.url);
  }
}

async function send(chatId, text) {
  await fetch(`https://api.telegram.org/bot${BOT}/sendMessage`, {
    method: 'POST',
    headers: { 'content-type': 'application/json' },
    body: JSON.stringify({ chat_id: chatId, text, disable_web_page_preview: true }),
  });
}
```

For sending the audio itself, pass the URL to `sendAudio`
(`https://api.telegram.org/bot<token>/sendAudio` with `audio=<url>`).

---

## How each source works (no credentials)

| source | search | metadata | full audio | notes |
|--------|--------|----------|------------|-------|
| `jiosaavn`  | ✅ public web API | ✅ | ✅ 320/160/96 kbps direct (`audio/mp4`) | URL from decrypting `encrypted_media_url` (single DES, key `38346591`), then `_96.mp4` → `_320.mp4`. |
| `gaana`     | ✅ search page → embedded `preloaded-state` JSON | ✅ (title, artists, album, duration, artwork) | cross-matched via JioSaavn → PagalWorld | gaana.com is behind Akamai; direct requests are tried first, and if blocked the page is fetched through `r.jina.ai` (no key). Gaana's own stream URLs are encrypted and are not used. |
| `pagalworld`| ✅ `/search/<slug>/` | ✅ JSON-LD (artists, album, year) | ✅ 320 / 128 kbps direct MP3 | Real file URL is built from `data-year` / `data-month` / `data-file` → `/wp-content/uploads/YYYY/MM/<file>`. |
| `apple`     | ✅ iTunes Search API (full catalogue) | ✅ | cross-matched via JioSaavn → PagalWorld | Apple's own full stream is DRM-only. No previews are returned. |
| `spotify`   | ⚠️ anonymous web token is rate-limited (429) → often empty | ✅ via embed page | cross-matched via JioSaavn → PagalWorld | Track lookup by ID or share link is reliable; preview URLs are dropped. |
| `wynk`      | ⚠️ partial (autocomplete when full search is empty) | partial | cross-matched | Wynk search API expects signed anonymous session headers, so coverage is limited. |

Resilience details:

- 7s timeout, 2 retries with backoff on every upstream call
- per-source circuit breaker (3 failures → 45s cooldown) so one dead upstream never breaks the response
- 5 min cache for searches, 30 min for songs, plus stale-while-error fallback
- in-flight request dedupe (concurrent identical lookups share one upstream call)

---

## Notes

- No API key / auth on this service. If you put it on a public domain, add a simple
  IP allowlist or token check in `server.js` if you don't want strangers using it.
- **Gaana / Akamai**: from many datacenter IPs `gaana.com` answers 403 (bot check).
  Each Gaana page is tried directly first; when blocked it is fetched through the
  public `r.jina.ai` text reader (no key, free tier is rate-limited to a few
  requests per minute). Results are cached 5–30 min, so normal use stays well
  under that. Set `GAANA_READER=0` to turn the fallback off.
- Any provider going down (403 / timeout / 429) never breaks `/search` — the error
  shows up in `sources[].error` and the other sources still respond. `/stream`
  simply skips dead cross-match sources.
- Only full-length tracks are served. If no full-length match exists for a
  metadata-only track you get `NO_FULL_AUDIO` (404) instead of a 30s preview.
