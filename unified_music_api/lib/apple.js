// Apple Music provider via the public iTunes Search API (no credentials, no bot check).
// Metadata only: full audio is cross-resolved by the unified layer
// (JioSaavn / PagalWorld). Previews are never returned.

import { cache, dedupe } from './cache.js';
import {
  breakerAllows,
  breakerFailure,
  breakerSuccess,
  decodeEntities,
  fetchJson,
} from './http.js';

function normalize(r) {
  if (!r || r.wrapperType !== 'track' || (!r.trackId && !r.collectionId)) return null;
  const artwork = r.artworkUrl100
    ? String(r.artworkUrl100).replace(/\/\d+x\d+bb\.(jpg|png)$/i, '/600x600bb.$1')
    : null;
  const duration = r.trackTimeMillis ? Math.round(Number(r.trackTimeMillis) / 1000) : 0;
  const year = r.releaseDate ? String(r.releaseDate).slice(0, 4) : '';
  return {
    id: `apple:${r.trackId}`,
    source: 'apple',
    sourceId: String(r.trackId),
    title: decodeEntities(r.trackName || ''),
    artists: r.artistName ? [decodeEntities(r.artistName)] : [],
    artist: decodeEntities(r.artistName || ''),
    album: decodeEntities(r.collectionName || ''),
    duration,
    year,
    language: '',
    artwork,
    url: r.trackViewUrl || '',
    // metadata only — full audio is cross-resolved by the unified layer
    isPreview: false,
    previewUrl: null,
    downloadUrls: [],
  };
}

function remember(song) {
  if (song && song.sourceId) cache.set(`apple:song:${song.sourceId}`, song, 30 * 60 * 1000);
  return song;
}

export async function search(q, { limit = 20, page = 0, country = 'IN' } = {}) {
  const key = `apple:search:${q}:${limit}:${page}:${country}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('apple')) {
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw new Error('apple temporarily unavailable');
  }
  return dedupe(key, async () => {
    const countries = [country, 'US', 'GB'];
    let lastErr;
    for (const c of countries) {
      try {
        const url = `https://itunes.apple.com/search?term=${encodeURIComponent(q)}&entity=song&limit=${limit}&offset=${page * limit}&country=${c}`;
        const data = await fetchJson(url, { timeoutMs: 6000, retries: 1 });
        const songs = (data.results || []).map(normalize).filter(Boolean).map(remember);
        const out = { songs, total: Number(data.resultCount || songs.length) };
        cache.set(key, out, 5 * 60 * 1000);
        breakerSuccess('apple');
        return out;
      } catch (e) {
        lastErr = e;
      }
    }
    breakerFailure('apple');
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw lastErr || new Error('apple search failed');
  });
}

export async function song(id, { country = 'IN' } = {}) {
  const key = `apple:song:${id}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('apple')) throw new Error('apple temporarily unavailable');
  return dedupe(key, async () => {
    let lastErr;
    for (const c of [country, 'US']) {
      try {
        const url = `https://itunes.apple.com/lookup?id=${encodeURIComponent(id)}&entity=song&country=${c}`;
        const data = await fetchJson(url, { timeoutMs: 6000, retries: 1 });
        const s = (data.results || []).map(normalize).filter(Boolean)[0];
        if (s) {
          remember(s);
          breakerSuccess('apple');
          return s;
        }
        lastErr = new Error('song not found');
      } catch (e) {
        lastErr = e;
      }
    }
    breakerFailure('apple');
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw lastErr || new Error('apple song lookup failed');
  });
}

export function resolveUrl(url) {
  const m = String(url).match(/music\.apple\.com\/[a-z]{2}\/(?:album\/[^/]+\/)?song\/[^/]*\/?(\d+)/i);
  if (m) return m[1];
  const q = String(url).match(/[?&]i=(\d+)/);
  return q ? q[1] : null;
}
