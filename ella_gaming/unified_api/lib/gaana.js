// Gaana provider (no credentials).
//
// gaana.com sits behind Akamai bot protection, so direct requests can come back
// 403 depending on the network the API runs from. Each page is therefore tried
// directly first and, when blocked, fetched through a public text-reader mirror
// (r.jina.ai) which needs no key. Both paths return the same HTML, whose
// <script id="preloaded-state"> blob carries the full search / track payload.
//
// Gaana stream URLs are encrypted and are not used here: these records are
// metadata-only (downloadUrls = []), and the unified layer resolves full-length
// audio from the other sources by title + artist.

import { cache, dedupe } from './cache.js';
import {
  breakerAllows,
  breakerFailure,
  breakerSuccess,
  decodeEntities,
  fetchText,
  pickUA,
} from './http.js';

const BASE = 'https://gaana.com';
const READER = 'https://r.jina.ai/';

function siteHeaders() {
  return {
    'User-Agent': pickUA(),
    Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    Referer: BASE + '/',
  };
}

const readerEnabled = () => process.env.GAANA_READER !== '0';

async function fetchPage(url) {
  try {
    return await fetchText(url, { headers: siteHeaders(), timeoutMs: 7000, retries: 0 });
  } catch (directErr) {
    if (!readerEnabled()) throw directErr;
    return fetchText(READER + url, {
      headers: {
        'User-Agent': pickUA(),
        Accept: 'text/html,application/xhtml+xml',
        'X-Return-Format': 'html',
      },
      timeoutMs: 25000,
      retries: 1,
    });
  }
}

function readState(html) {
  const m = String(html).match(/<script[^>]*id="preloaded-state"[^>]*>([\s\S]*?)<\/script>/);
  if (!m) return null;
  try {
    return JSON.parse(m[1]);
  } catch {
    return null;
  }
}

function upgradeArt(url) {
  if (!url) return null;
  return String(url).replace(/\/size_[a-z]\.(jpg|jpeg|png|webp)(\?|$)/i, '/size_l.$1$2');
}

function artistNames(it) {
  const out = [];
  const push = (n) => {
    const v = decodeEntities(String(n || '')).trim();
    if (v && !out.includes(v)) out.push(v);
  };
  if (Array.isArray(it.artist)) {
    for (const a of it.artist) push(typeof a === 'string' ? a : a && (a.name || a.title));
  }
  if (Array.isArray(it.artists)) {
    for (const a of it.artists) push(typeof a === 'string' ? a : a && a.name);
  }
  if (it.sti) {
    for (const n of String(it.sti).split(/[,&]/)) push(n);
  }
  if (!out.length && it.alist) {
    const raw = String(it.alist).replace(/^\[|\]$/g, '').replace(/['"]/g, '');
    for (const n of raw.split(',')) push(n);
  }
  return out;
}

function normalizeTrack(it) {
  if (!it) return null;
  const seo = it.seo || it.seokey || it.seo_key;
  const title = decodeEntities(it.ti || it.track_title || it.title || '');
  if (!seo || !title) return null;
  const artists = artistNames(it);
  return {
    id: `gaana:${seo}`,
    source: 'gaana',
    sourceId: String(seo),
    gaanaId: it.iid || it.track_id || it.id || null,
    title,
    artists,
    artist: artists.join(', '),
    album: decodeEntities(it.album_title || it.albumName || ''),
    duration: Number(it.duration || 0) || 0,
    year: it.release_date ? String(it.release_date).slice(0, 4) : '',
    language: it.language || (Array.isArray(it.lang) ? it.lang[0] : '') || '',
    artwork: upgradeArt(it.aw || it.artwork || it.artwork_large || it.atw || null),
    url: `${BASE}/song/${seo}`,
    isPreview: false,
    previewUrl: null,
    downloadUrls: [],
  };
}

export async function search(q, { limit = 20, page = 0 } = {}) {
  const key = `gaana:search:${q}:${limit}:${page}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('gaana')) {
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw new Error('gaana temporarily unavailable');
  }
  return dedupe(key, async () => {
    try {
      const html = await fetchPage(`${BASE}/search/${encodeURIComponent(q)}`);
      const state = readState(html);
      const data = state && state.search && state.search.searchAll && state.search.searchAll.data;
      const groups = data && Array.isArray(data.gr) ? data.gr : [];
      const songs = [];
      const seen = new Set();
      for (const g of groups) {
        const items = Array.isArray(g.gd) ? g.gd : [];
        for (const it of items) {
          if ((it.ty || '').toLowerCase() !== 'track') continue;
          const s = normalizeTrack(it);
          if (!s || seen.has(s.sourceId)) continue;
          seen.add(s.sourceId);
          songs.push(s);
        }
      }
      const out = { songs: songs.slice(page * limit, page * limit + limit), total: songs.length };
      if (songs.length) cache.set(key, out, 5 * 60 * 1000);
      breakerSuccess('gaana');
      return out;
    } catch (e) {
      breakerFailure('gaana');
      const stale = cache.getStale(key);
      if (stale) return stale;
      throw e;
    }
  });
}

export async function song(id) {
  const seo = String(id || '').replace(/^https?:\/\/[^/]+/i, '').replace(/^\/?song\//, '').replace(/\/+$/, '');
  const key = `gaana:song:${seo}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('gaana')) throw new Error('gaana temporarily unavailable');
  return dedupe(key, async () => {
    try {
      const html = await fetchPage(`${BASE}/song/${encodeURIComponent(seo)}`);
      const state = readState(html);
      const detail = state && state.song && state.song.songDetail;
      const track = detail && Array.isArray(detail.tracks) ? detail.tracks[0] : null;
      const s = normalizeTrack(track || { seo });
      if (!s) throw new Error('gaana song not found');
      cache.set(key, s, 30 * 60 * 1000);
      breakerSuccess('gaana');
      return s;
    } catch (e) {
      breakerFailure('gaana');
      const stale = cache.getStale(key);
      if (stale) return stale;
      throw e;
    }
  });
}

export function resolveUrl(url) {
  const m = String(url).match(/gaana\.com\/song\/([A-Za-z0-9_-]+)/i);
  return m ? m[1] : null;
}
