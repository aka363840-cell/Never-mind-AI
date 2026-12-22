// Spotify provider (no credentials).
// - Track metadata + 30s preview: scraped from the public embed page (__NEXT_DATA__).
// - Search: anonymous web-player token pulled from the embed page, then Web API.
//   The anonymous token has a very tight quota, so failures are reported as a
//   soft error instead of breaking the response.

import { cache, dedupe } from './cache.js';
import {
  breakerAllows,
  breakerFailure,
  breakerSuccess,
  fetchJson,
  fetchText,
  pickUA,
} from './http.js';

const UA = () => pickUA();

function headers() {
  return {
    'User-Agent': UA(),
    Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
  };
}

function parseNextData(html) {
  const m = html.match(/<script id="__NEXT_DATA__"[^>]*>([\s\S]*?)<\/script>/);
  if (!m) return null;
  try {
    return JSON.parse(m[1]);
  } catch {
    return null;
  }
}

function normalizeEntity(ent, oembed) {
  if (!ent || !ent.id) return null;
  const artists = Array.isArray(ent.artists) ? ent.artists.map((a) => a.name).filter(Boolean) : [];
  const duration = ent.duration ? Math.round(Number(ent.duration) / 1000) : 0;
  const year = ent.releaseDate && ent.releaseDate.isoString ? String(ent.releaseDate.isoString).slice(0, 4) : '';
  const entityType = ent.type || 'track';
  return {
    id: `spotify:${ent.id}`,
    source: 'spotify',
    sourceId: String(ent.id),
    title: ent.name || ent.title || (oembed && oembed.title) || '',
    artists,
    artist: artists.join(', '),
    album: '',
    duration,
    year,
    language: '',
    artwork: (oembed && oembed.thumbnail_url) || null,
    url: `https://open.spotify.com/${entityType}/${ent.id}`,
    isPreview: false,
    previewUrl: null,
    downloadUrls: [],
  };
}

export async function song(id) {
  const key = `spotify:song:${id}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('spotify')) throw new Error('spotify temporarily unavailable');
  return dedupe(key, async () => {
    try {
      const html = await fetchText(`https://open.spotify.com/embed/track/${encodeURIComponent(id)}`, {
        timeoutMs: 7000,
        retries: 1,
        headers: headers(),
      });
      const data = parseNextData(html);
      const entity =
        data &&
        data.props &&
        data.props.pageProps &&
        data.props.pageProps.state &&
        data.props.pageProps.state.data &&
        data.props.pageProps.state.data.entity;
      const tokMatch = html.match(/"accessToken":"([^"]+)"/);
      if (tokMatch) cache.set('spotify:anonToken', tokMatch[1], 15 * 60 * 1000);
      if (!entity) throw new Error('spotify embed structure changed');
      let oembed = null;
      try {
        oembed = await fetchJson(
          `https://open.spotify.com/oembed?url=${encodeURIComponent(`https://open.spotify.com/track/${id}`)}`,
          { timeoutMs: 5000, retries: 0 },
        );
      } catch {
        /* optional */
      }
      const s = normalizeEntity(entity, oembed);
      if (!s) throw new Error('spotify entity empty');
      cache.set(key, s, 30 * 60 * 1000);
      breakerSuccess('spotify');
      return s;
    } catch (e) {
      breakerFailure('spotify');
      const stale = cache.getStale(key);
      if (stale) return stale;
      throw e;
    }
  });
}

async function getToken() {
  const cached = cache.get('spotify:anonToken');
  if (cached) return cached;
  // pulling any embed page gives us a fresh anonymous web-player token
  const html = await fetchText('https://open.spotify.com/embed/track/0VjIjW4GlUZAMYd2vXMi3b', {
    timeoutMs: 7000,
    retries: 1,
    headers: headers(),
  });
  const m = html.match(/"accessToken":"([^"]+)"/);
  if (!m) throw new Error('no anonymous token');
  cache.set('spotify:anonToken', m[1], 15 * 60 * 1000);
  return m[1];
}

export async function search(q, { limit = 20, page = 0 } = {}) {
  const key = `spotify:search:${q}:${limit}:${page}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('spotify')) {
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw new Error('spotify temporarily unavailable');
  }
  return dedupe(key, async () => {
    try {
      const token = await getToken();
      const offset = page * limit;
      const url = `https://api.spotify.com/v1/search?q=${encodeURIComponent(q)}&type=track&limit=${limit}&offset=${offset}`;
      const data = await fetchJson(url, {
        timeoutMs: 7000,
        retries: 1,
        headers: { Authorization: `Bearer ${token}`, Accept: 'application/json' },
      });
      const songs = ((data.tracks && data.tracks.items) || [])
        .map((t) => {
          if (!t || !t.id) return null;
          const artists = (t.artists || []).map((a) => a.name).filter(Boolean);
          const s = {
            id: `spotify:${t.id}`,
            source: 'spotify',
            sourceId: String(t.id),
            title: t.name || '',
            artists,
            artist: artists.join(', '),
            album: (t.album && t.album.name) || '',
            duration: t.duration_ms ? Math.round(t.duration_ms / 1000) : 0,
            year: t.album && t.album.release_date ? String(t.album.release_date).slice(0, 4) : '',
            language: '',
            artwork:
              t.album && t.album.images && t.album.images.length
                ? t.album.images[0].url
                : null,
            url: (t.external_urls && t.external_urls.spotify) || '',
            isPreview: false,
            previewUrl: null,
            downloadUrls: [],
          };
          cache.set(`spotify:song:${t.id}`, s, 30 * 60 * 1000);
          return s;
        })
        .filter(Boolean);
      const out = { songs, total: Number((data.tracks && data.tracks.total) || songs.length) };
      cache.set(key, out, 5 * 60 * 1000);
      breakerSuccess('spotify');
      return out;
    } catch (e) {
      breakerFailure('spotify');
      const stale = cache.getStale(key);
      if (stale) return stale;
      throw e;
    }
  });
}

export function resolveUrl(url) {
  const s = String(url);
  let m = s.match(/open\.spotify\.com\/(?:intl-[a-z-]+\/)?track\/([A-Za-z0-9]{22})/);
  if (m) return { type: 'track', id: m[1] };
  m = s.match(/spotify:track:([A-Za-z0-9]{22})/);
  if (m) return { type: 'track', id: m[1] };
  return null;
}
