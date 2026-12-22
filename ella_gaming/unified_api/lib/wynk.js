// Wynk Music provider.
// The public web search endpoint (search.wynk.in) answers anonymously and is
// tried first; zapsearch (autocomplete) is used as a fallback so the provider
// still returns something when the full search endpoint returns empty.

import { cache, dedupe } from './cache.js';
import {
  breakerAllows,
  breakerFailure,
  breakerSuccess,
  fetchJson,
  pickUA,
} from './http.js';

function headers() {
  return {
    'User-Agent': pickUA(),
    Accept: 'application/json, text/plain, */*',
    Origin: 'https://wynk.in',
    Referer: 'https://wynk.in/music',
  };
}

function normalize(it) {
  if (!it) return null;
  const id = it.id || it.contentId || it.cid || it.asid || it.songId;
  const title = it.title || it.songName || it.name || it.asname;
  if (!id || !title) return null;
  const artists = [];
  if (it.artistName) artists.push(String(it.artistName));
  if (Array.isArray(it.artists)) {
    for (const a of it.artists) artists.push(typeof a === 'string' ? a : a && (a.name || a.title));
  }
  if (Array.isArray(it.singers)) {
    for (const a of it.singers) artists.push(typeof a === 'string' ? a : a && (a.name || a.title));
  }
  const artwork = it.imageUrl || it.image || it.thumbnailUrl || (it.images && (it.images.medium || it.images.large)) || null;
  const duration = Number(it.duration || it.durationSec || 0) || 0;
  const streams = [];
  const candidates = [it.streamUrl, it.playUrl, it.downloadUrl, it.url];
  for (const c of candidates) {
    if (c && /^https?:\/\//.test(c) && /\.(mp3|m4a|mp4|aac)(\?|$)/i.test(c)) {
      streams.push({ quality: 'unknown', bitrate: 0, mime: 'audio/mpeg', url: c });
    }
  }
  return {
    id: `wynk:${id}`,
    source: 'wynk',
    sourceId: String(id),
    title: String(title),
    artists: artists.filter(Boolean),
    artist: artists.filter(Boolean).join(', '),
    album: String(it.albumName || it.album || ''),
    duration,
    year: '',
    language: it.language || '',
    artwork,
    url: it.shortUrl || (it.permaUrl ? `https://wynk.in${it.permaUrl}` : ''),
    isPreview: !streams.length,
    previewUrl: streams.length ? null : null,
    downloadUrls: streams,
  };
}

export async function search(q, { limit = 20, page = 0 } = {}) {
  const key = `wynk:search:${q}:${limit}:${page}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('wynk')) {
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw new Error('wynk temporarily unavailable');
  }
  return dedupe(key, async () => {
    let songs = [];
    let total = 0;
    try {
      const url = `https://search.wynk.in/music/v4/search?display=true&count=${limit}&offset=${page * limit}&q=${encodeURIComponent(q)}&filter=all`;
      const data = await fetchJson(url, { headers: headers(), timeoutMs: 6000, retries: 1 });
      const items = data.items || data.data || [];
      songs = (Array.isArray(items) ? items : []).map(normalize).filter(Boolean);
      total = Number(data.total || songs.length);
    } catch (e) {
      /* fall through to zapsearch */
    }
    if (!songs.length) {
      try {
        const url = `https://search.wynk.in/music/v2/zapsearch?q=${encodeURIComponent(q)}&display=true&count=${limit}&offset=${page * limit}`;
        const data = await fetchJson(url, { headers: headers(), timeoutMs: 6000, retries: 1 });
        const items = data.data || [];
        songs = (Array.isArray(items) ? items : [])
          .filter((it) => it && (it.astype === 'song' || it.astype === 'album' || it.astype === 'playlist'))
          .map(normalize)
          .filter(Boolean);
        total = songs.length;
      } catch (e) {
        /* ignore */
      }
    }
    const out = { songs, total };
    if (songs.length) cache.set(key, out, 5 * 60 * 1000);
    breakerSuccess('wynk');
    return out;
  });
}

export async function song(id) {
  const key = `wynk:song:${id}`;
  const hit = cache.get(key);
  if (hit) return hit;
  try {
    const url = `https://content.wynk.in/music/v4/content?id=${encodeURIComponent(id)}&type=song`;
    const data = await fetchJson(url, { headers: headers(), timeoutMs: 6000, retries: 1 });
    const s = normalize(data);
    if (s) {
      cache.set(key, s, 30 * 60 * 1000);
      return s;
    }
  } catch {
    /* ignore */
  }
  throw new Error('wynk song lookup unavailable');
}

export function resolveUrl(url) {
  const m = String(url).match(/wynk\.in\/music\/song\/[^/]+\/([A-Za-z0-9_-]+)/);
  return m ? m[1] : null;
}
