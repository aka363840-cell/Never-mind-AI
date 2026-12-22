// Unified layer: merge providers, cross-resolve FULL-length audio,
// and always answer (never throw at the caller).
//
// Full songs only: no 30s preview fallback anywhere.

import * as jiosaavn from './jiosaavn.js';
import * as gaana from './gaana.js';
import * as pagalworld from './pagalworld.js';
import * as apple from './apple.js';
import * as spotify from './spotify.js';
import * as wynk from './wynk.js';
import { norm } from './http.js';
import { cache, dedupe } from './cache.js';

const PROVIDERS = { jiosaavn, gaana, pagalworld, apple, spotify, wynk };
export const PROVIDER_NAMES = Object.keys(PROVIDERS);

function canonicalSource(s) {
  const v = String(s || '').toLowerCase().trim();
  if (['jiosaavn', 'jio', 'saavn', 'jiosaavn.com'].includes(v)) return 'jiosaavn';
  if (['gaana', 'gaanamusic', 'gaana.com'].includes(v)) return 'gaana';
  if (['pagalworld', 'pagal', 'pw', 'pagalworld.is'].includes(v)) return 'pagalworld';
  if (['apple', 'applemusic', 'apple-music', 'itunes', 'am'].includes(v)) return 'apple';
  if (['spotify', 'sp'].includes(v)) return 'spotify';
  if (['wynk', 'wynkmusic'].includes(v)) return 'wynk';
  return v;
}

// ---------- similarity helpers ----------
function bigrams(s) {
  const out = [];
  for (let i = 0; i < s.length - 1; i++) out.push(s.slice(i, i + 2));
  return out;
}

function dice(a, b) {
  if (!a || !b) return 0;
  if (a === b) return 1;
  const A = bigrams(a);
  const B = bigrams(b);
  if (!A.length || !B.length) return 0;
  const m = new Map();
  for (const g of A) m.set(g, (m.get(g) || 0) + 1);
  let hit = 0;
  for (const g of B) {
    const c = m.get(g) || 0;
    if (c > 0) {
      hit++;
      m.set(g, c - 1);
    }
  }
  return (2 * hit) / (A.length + B.length);
}

function matchScore(target, cand) {
  const titleScore = dice(norm(target.title), norm(cand.title));
  const aNorm = norm(target.artist || (target.artists || []).join(' '));
  const bNorm = norm(cand.artist || (cand.artists || []).join(' '));
  const artistScore = aNorm && bNorm ? dice(aNorm, bNorm) : 0;
  let score = titleScore * 0.72 + artistScore * 0.28;
  if (target.duration && cand.duration && Math.abs(target.duration - cand.duration) <= 4) score += 0.08;
  return Math.min(1, score);
}

function isRealAudio(u) {
  return !!(u && u.url && u.quality !== 'preview' && !u.preview);
}

// ---------- search ----------
export async function search(q, { source = 'all', limit = 20, page = 0, country } = {}) {
  const src = canonicalSource(source);
  const names = src === 'all' ? PROVIDER_NAMES : PROVIDERS[src] ? [src] : [];
  if (!names.length) throw new Error(`unknown source: ${source}`);

  const perSource = await Promise.all(
    names.map(async (name) => {
      try {
        const opts = { limit, page };
        if (name === 'apple' && country) opts.country = country;
        const r = await PROVIDERS[name].search(q, opts);
        return { source: name, songs: r.songs || [], total: r.total || 0, ok: true };
      } catch (e) {
        return { source: name, songs: [], total: 0, ok: false, error: String((e && e.message) || e) };
      }
    }),
  );

  const merged = [];
  const seen = new Set();
  // interleave results so the top of each provider is visible when source=all
  const maxLen = Math.max(0, ...perSource.map((r) => r.songs.length));
  for (let i = 0; i < maxLen; i++) {
    for (const r of perSource) {
      const s = r.songs[i];
      if (!s) continue;
      const k = `${s.source}:${s.sourceId}`;
      if (seen.has(k)) continue;
      seen.add(k);
      merged.push(s);
    }
  }

  return {
    query: q,
    source: src,
    page,
    limit,
    count: merged.length,
    songs: merged,
    sources: perSource.map((r) => ({
      source: r.source,
      ok: r.ok,
      count: r.songs.length,
      total: r.total,
      ...(r.error ? { error: r.error } : {}),
    })),
  };
}

// ---------- single song ----------
export async function getSong(source, id, { country } = {}) {
  const src = canonicalSource(source);
  const p = PROVIDERS[src];
  if (!p) throw new Error(`unknown source: ${source}`);
  const opts = {};
  if (src === 'apple' && country) opts.country = country;
  const s = await p.song(id, opts);
  if (!s) throw new Error('song not found');
  return s;
}

// ---------- audio resolution ----------
function pickQuality(list, want = '320') {
  if (!list || !list.length) return null;
  const wantNum = Number(String(want).replace(/\D/g, '')) || 320;
  const scored = list
    .map((u) => ({ ...u, bitrate: Number(u.bitrate) || 128 }))
    .sort((a, b) => b.bitrate - a.bitrate);
  return scored.find((u) => u.bitrate <= wantNum && u.bitrate > 0) || scored[0];
}

async function matchJiosaavn(song) {
  const query = `${song.title} ${(song.artists && song.artists[0]) || song.artist || ''}`.trim();
  if (!query) return null;
  const r = await jiosaavn.search(query, { limit: 8, page: 0 });
  let best = null;
  let bestScore = 0;
  for (const cand of r.songs) {
    if (!cand.downloadUrls || !cand.downloadUrls.length) continue;
    let s = matchScore(song, cand);
    if (song.duration && cand.duration && Math.abs(song.duration - cand.duration) > 25) s -= 0.15;
    if (s > bestScore) {
      bestScore = s;
      best = cand;
    }
  }
  return bestScore >= 0.62 ? { song: best, score: Number(bestScore.toFixed(3)), via: 'jiosaavn' } : null;
}

async function matchPagalworld(song) {
  const query = `${song.title} ${(song.artists && song.artists[0]) || song.artist || ''}`.trim();
  if (!query) return null;
  const r = await pagalworld.search(query, { limit: 8, page: 0 });
  const ranked = r.songs
    .map((c) => ({ c, t: dice(norm(song.title), norm(c.title)) }))
    .filter((x) => x.t >= 0.7)
    .sort((a, b) => b.t - a.t)
    .slice(0, 3);
  let best = null;
  let bestScore = 0;
  for (const { c } of ranked) {
    let detail;
    try {
      detail = await pagalworld.song(c.sourceId);
    } catch {
      continue;
    }
    if (!detail || !detail.downloadUrls || !detail.downloadUrls.length) continue;
    const s = matchScore(song, detail);
    if (s > bestScore) {
      bestScore = s;
      best = detail;
    }
    if (bestScore >= 0.9) break;
  }
  return best && bestScore >= 0.6 ? { song: best, score: Number(bestScore.toFixed(3)), via: 'pagalworld' } : null;
}

async function matchFullAudio(song) {
  const key = `match:${norm(song.title)}|${norm(song.artist)}|${song.duration || 0}`;
  const hit = cache.get(key);
  if (hit !== undefined) return hit;

  let out = null;
  try {
    out = await matchJiosaavn(song);
  } catch {
    /* try next source */
  }
  if (!out) {
    try {
      out = await matchPagalworld(song);
    } catch {
      /* nothing matched */
    }
  }
  cache.set(key, out, 20 * 60 * 1000);
  return out;
}

export async function stream(source, id, { quality = '320', country } = {}) {
  const src = canonicalSource(source);
  const song = await getSong(src, id, { country });

  // 1) provider already has full-length audio (JioSaavn, PagalWorld, ...)
  const real = (song.downloadUrls || []).filter(isRealAudio);
  if (real.length) {
    const audio = pickQuality(real, quality);
    return {
      song,
      audio,
      quality: audio.quality,
      bitrate: audio.bitrate,
      full: true,
      matchedFrom: src,
      fallback: false,
    };
  }

  // 2) cross-match the same track on a source that has full audio
  if (song.title) {
    try {
      const m = await matchFullAudio(song);
      const cands = m && m.song ? (m.song.downloadUrls || []).filter(isRealAudio) : [];
      if (cands.length) {
        const audio = pickQuality(cands, quality);
        if (audio) {
          return {
            song,
            audio,
            quality: audio.quality,
            bitrate: audio.bitrate,
            full: true,
            matchedFrom: m.via,
            matched: m.song,
            matchScore: m.score,
            fallback: true,
          };
        }
      }
    } catch {
      /* fall through to the error below */
    }
  }

  // 3) no previews: report that no full-length audio exists for this track
  const err = new Error('no full-length audio found for this track');
  err.code = 'NO_FULL_AUDIO';
  throw err;
}

// ---------- link resolver ----------
export async function resolveLink(url) {
  const u = String(url || '');
  const jioId = jiosaavn.resolveUrl(u);
  if (jioId) return { source: 'jiosaavn', id: jioId };
  const gaanaId = gaana.resolveUrl(u);
  if (gaanaId) return { source: 'gaana', id: gaanaId };
  const pwId = pagalworld.resolveUrl(u);
  if (pwId) return { source: 'pagalworld', id: pwId };
  const appleId = apple.resolveUrl(u);
  if (appleId) return { source: 'apple', id: appleId };
  const sp = spotify.resolveUrl(u);
  if (sp) return { source: 'spotify', id: sp.id };
  const wy = wynk.resolveUrl(u);
  if (wy) return { source: 'wynk', id: wy };
  return null;
}
