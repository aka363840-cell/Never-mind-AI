// JioSaavn provider.
// Uses the public web API (no credentials) + DES decrypt of encrypted_media_url
// to build direct 320/160/96 kbps audio URLs.

import crypto from 'node:crypto';
import { cache, dedupe } from './cache.js';
import {
  breakerAllows,
  breakerFailure,
  breakerSuccess,
  decodeEntities,
  fetchJson,
  pickUA,
} from './http.js';

const BASE = 'https://www.jiosaavn.com/api.php';
// JioSaavn media URLs are single-DES encrypted; 3DES with the key repeated == DES.
const DES_KEY = Buffer.from('383465913834659138346591', 'utf8');

function browserHeaders() {
  return {
    'User-Agent': pickUA(),
    Accept: 'application/json, text/plain, */*',
    'Accept-Language': 'en-US,en;q=0.9',
    Referer: 'https://www.jiosaavn.com/search/basic',
    Origin: 'https://www.jiosaavn.com',
    'sec-ch-ua': '"Chromium";v="126", "Google Chrome";v="126"',
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"Windows"',
    'Sec-Fetch-Dest': 'empty',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Site': 'same-origin',
  };
}

export function decryptMediaUrl(enc) {
  const raw = Buffer.from(String(enc), 'base64');
  const d = crypto.createDecipheriv('des-ede3', DES_KEY, null);
  d.setAutoPadding(false);
  let out = Buffer.concat([d.update(raw), d.final()]).toString('utf8');
  out = out.replace(/[\u0000-\u001f]+$/g, '');
  return out;
}

export function qualityUrls(enc, has320) {
  let plain;
  try {
    plain = decryptMediaUrl(enc);
  } catch {
    return [];
  }
  if (!/^https?:\/\//.test(plain)) return [];
  const m = plain.match(/^(.*)_(\d+)\.(mp4|m4a)$/);
  if (!m) return [{ quality: 'unknown', bitrate: 0, mime: 'audio/mp4', url: plain }];
  const stem = m[1];
  const ext = m[3];
  const allow320 = String(has320) === 'true' || has320 === true;
  const out = [];
  if (allow320) out.push({ quality: '320kbps', bitrate: 320, mime: 'audio/mp4', url: `${stem}_320.${ext}` });
  out.push({ quality: '160kbps', bitrate: 160, mime: 'audio/mp4', url: `${stem}_160.${ext}` });
  out.push({ quality: '96kbps', bitrate: 96, mime: 'audio/mp4', url: `${stem}_96.${ext}` });
  return out;
}

export function normalize(raw) {
  if (!raw || !raw.id) return null;
  const mi = raw.more_info || {};
  const am = mi.artistMap || {};
  const primary = Array.isArray(am.primary_artists) ? am.primary_artists : [];
  const featuring = Array.isArray(am.featured_artists) ? am.featured_artists : [];
  let artists = [...primary, ...featuring].map((a) => decodeEntities(a.name || '')).filter(Boolean);
  if (!artists.length && mi.music) {
    artists = String(mi.music)
      .split(',')
      .map((s) => s.trim())
      .filter(Boolean);
  }
  const cover = raw.image ? String(raw.image).replace(/-\d+x\d+\.(jpg|jpeg|png|webp)$/i, '-500x500.$1') : null;
  const downloads = mi.encrypted_media_url ? qualityUrls(mi.encrypted_media_url, mi['320kbps']) : [];
  const song = {
    id: `jiosaavn:${raw.id}`,
    source: 'jiosaavn',
    sourceId: String(raw.id),
    title: decodeEntities(raw.title || raw.name || ''),
    artists,
    artist: artists.join(', '),
    album: decodeEntities(mi.album || ''),
    duration: Number(mi.duration || 0) || 0,
    year: String(raw.year || (mi.release_date ? String(mi.release_date).slice(0, 4) : '') || ''),
    language: raw.language || '',
    artwork: cover,
    url: raw.perma_url || '',
    isPreview: false,
    previewUrl: null,
    downloadUrls: downloads,
    lyricsSnippet: mi.lyrics_snippet ? decodeEntities(mi.lyrics_snippet) : null,
  };
  return song;
}

function remember(song) {
  if (song && song.sourceId) cache.set(`jio:song:${song.sourceId}`, song, 30 * 60 * 1000);
  return song;
}

export async function search(q, { limit = 20, page = 0 } = {}) {
  const key = `jio:search:${q}:${limit}:${page}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('jiosaavn')) {
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw new Error('jiosaavn temporarily unavailable');
  }
  return dedupe(key, async () => {
    const url = `${BASE}?__call=search.getResults&q=${encodeURIComponent(q)}&_format=json&_marker=0&api_version=4&ctx=web6dot0&n=${limit}&p=${page + 1}`;
    try {
      const data = await fetchJson(url, { headers: browserHeaders(), timeoutMs: 7000, retries: 2 });
      const rows = data.results || (data.songs && data.songs.data) || (Array.isArray(data) ? data : []);
      const songs = (Array.isArray(rows) ? rows : []).map(normalize).filter(Boolean).map(remember);
      const out = { songs, total: Number(data.total || songs.length) };
      cache.set(key, out, 5 * 60 * 1000);
      breakerSuccess('jiosaavn');
      return out;
    } catch (e) {
      breakerFailure('jiosaavn');
      const stale = cache.getStale(key);
      if (stale) return stale;
      throw e;
    }
  });
}

export async function song(id) {
  const key = `jio:song:${id}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('jiosaavn')) throw new Error('jiosaavn temporarily unavailable');
  return dedupe(key, async () => {
    const attempts = [
      `${BASE}?__call=song.getDetails&pids=${encodeURIComponent(id)}&_format=json&_marker=0&api_version=4&ctx=web6dot0&cc=in`,
      `${BASE}?__call=webapi.get&token=${encodeURIComponent(id)}&type=song&_format=json&_marker=0`,
    ];
    let lastErr;
    for (const url of attempts) {
      try {
        const data = await fetchJson(url, { headers: browserHeaders(), timeoutMs: 7000, retries: 1 });
        const rows = Array.isArray(data.songs) ? data.songs : Array.isArray(data) ? data : data.song ? [data.song] : [];
        const s = rows.map(normalize).filter(Boolean)[0];
        if (s) {
          remember(s);
          breakerSuccess('jiosaavn');
          return s;
        }
        lastErr = new Error('song not found');
      } catch (e) {
        lastErr = e;
      }
    }
    breakerFailure('jiosaavn');
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw lastErr || new Error('jiosaavn song lookup failed');
  });
}

export function resolveUrl(url) {
  const m = String(url).match(/jiosaavn\.com\/song\/[^/]+\/([A-Za-z0-9_-]+)/);
  return m ? m[1] : null;
}
