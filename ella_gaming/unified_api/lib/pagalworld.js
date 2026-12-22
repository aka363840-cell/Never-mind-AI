// PagalWorld (pagalworld.is) provider — direct MP3 download links (320 / 128 kbps).
// No credentials: the site is public WordPress; search is a slug page and each
// song page exposes the real file URL via data-file / data-year / data-month.

import { cache, dedupe } from './cache.js';
import {
  breakerAllows,
  breakerFailure,
  breakerSuccess,
  decodeEntities,
  fetchText,
  pickUA,
} from './http.js';

const BASE = 'https://pagalworld.is';

function headers() {
  return {
    'User-Agent': pickUA(),
    Accept: 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
    'Accept-Language': 'en-US,en;q=0.9',
    Referer: BASE + '/',
  };
}

function slugify(q) {
  return String(q || '')
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '');
}

function cleanSlug(id) {
  return String(id || '')
    .replace(/^https?:\/\/[^/]+/i, '')
    .replace(/^\/+/, '')
    .replace(/^song\//i, '')
    .replace(/\/+$/, '')
    .split(/[?#]/)[0];
}

function upgradeArt(url) {
  if (!url) return null;
  return String(url).replace(/-\d+x\d+\.(jpg|jpeg|png|webp)$/i, '-500x500.$1');
}

function parseSearch(html) {
  const songs = [];
  const seen = new Set();
  const blocks = html.match(/<li class="song-card">[\s\S]*?<\/li>/g) || [];
  for (const block of blocks) {
    const a = block.match(/href="(?:https?:\/\/pagalworld\.is)?\/song\/([^/"?#]+)\/?"/);
    if (!a) continue;
    const slug = decodeEntities(a[1]);
    if (seen.has(slug)) continue;
    const t = block.match(/<div class="b bk nw">([\s\S]*?)<\/div>/);
    const img = block.match(/data-src="([^"]+)"/);
    const title = decodeEntities((t ? t[1] : slug.replace(/-mp3-download$/, '').replace(/-/g, ' ')).replace(/<[^>]+>/g, '').trim());
    if (!title) continue;
    seen.add(slug);
    songs.push({
      id: `pagalworld:${slug}`,
      source: 'pagalworld',
      sourceId: slug,
      title,
      artists: [],
      artist: '',
      album: '',
      duration: 0,
      year: '',
      language: 'Hindi',
      artwork: upgradeArt(img ? img[1] : null),
      url: `${BASE}/song/${slug}/`,
      isPreview: false,
      previewUrl: null,
      downloadUrls: [],
    });
  }
  return songs;
}

function parseSongPage(html, slug) {
  let ld = null;
  const ldBocks = html.match(/<script[^>]*type="application\/ld\+json"[^>]*>[\s\S]*?<\/script>/g) || [];
  for (const b of ldBocks) {
    const body = b.replace(/^<script[^>]*>/, '').replace(/<\/script>$/, '');
    try {
      const parsed = JSON.parse(body);
      const arr = Array.isArray(parsed) ? parsed : [parsed];
      for (const it of arr) {
        const graph = it && it['@graph'] ? it['@graph'] : [it];
        for (const g of graph) {
          if (g && (g['@type'] === 'MusicRecording' || g['@type'] === 'MusicComposition')) ld = g;
        }
      }
    } catch {
      /* ignore malformed block */
    }
    if (ld) break;
  }

  const h1m = html.match(/<h1[^>]*>([\s\S]*?)<\/h1>/);
  let title = ld && ld.name ? decodeEntities(ld.name) : '';
  if (!title && h1m) {
    title = decodeEntities(h1m[1].replace(/<[^>]+>/g, ''))
      .replace(/\s*(song\s*)?download\s*$/i, '')
      .trim();
  }
  if (!title) title = slug.replace(/-mp3-download$/, '').replace(/-/g, ' ');

  const artists = [];
  if (ld && ld.byArtist) {
    const list = Array.isArray(ld.byArtist) ? ld.byArtist : [ld.byArtist];
    for (const a of list) {
      const n = typeof a === 'string' ? a : a && a.name;
      if (n && !artists.includes(n)) artists.push(decodeEntities(n));
    }
  }
  const album = ld && ld.inAlbum && ld.inAlbum.name ? decodeEntities(ld.inAlbum.name) : '';
  const artwork = upgradeArt(ld && ld.image ? (typeof ld.image === 'string' ? ld.image : ld.image.url) : null);
  const year = ld && ld.datePublished ? String(ld.datePublished).slice(0, 4) : '';

  // --- download buttons ---
  const urls = [];
  const seen = new Set();
  const anchors = html.match(/<a[^>]*class="dbutton[^"]*"[^>]*>/g) || [];
  for (const tag of anchors) {
    if (/class="[^"]*blocked[^"]*"/i.test(tag)) continue;
    const fileM = tag.match(/data-file="([^"]+)"/);
    const yearM = tag.match(/data-year="(\d{4})"/);
    const monthM = tag.match(/data-month="(\d{1,2})"/);
    if (!fileM || !yearM || !monthM) continue;
    const file = decodeEntities(fileM[1]);
    const url = `${BASE}/wp-content/uploads/${yearM[1]}/${String(monthM[1]).padStart(2, '0')}/${encodeURIComponent(file)}`;
    if (seen.has(url)) continue;
    seen.add(url);
    const brMatch = tag.match(/title="(\d+)\s*Kbps/i) || file.match(/\((\d+)\s*kbps\)/i);
    const bitrate = brMatch ? Number(brMatch[1]) : 128;
    urls.push({
      quality: `${bitrate}kbps`,
      bitrate,
      mime: 'audio/mpeg',
      url,
    });
  }
  urls.sort((a, b) => b.bitrate - a.bitrate);

  return {
    id: `pagalworld:${slug}`,
    source: 'pagalworld',
    sourceId: slug,
    title,
    artists,
    artist: artists.join(', '),
    album,
    duration: 0,
    year,
    language: (ld && ld.genre) || 'Hindi',
    artwork,
    url: `${BASE}/song/${slug}/`,
    isPreview: false,
    previewUrl: null,
    downloadUrls: urls,
  };
}

export async function search(q, { limit = 20, page = 0 } = {}) {
  const key = `pw:search:${q}:${limit}:${page}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('pagalworld')) {
    const stale = cache.getStale(key);
    if (stale) return stale;
    throw new Error('pagalworld temporarily unavailable');
  }
  return dedupe(key, async () => {
    const slug = slugify(q);
    try {
      let html = '';
      try {
        html = await fetchText(`${BASE}/search/${encodeURIComponent(slug)}/`, {
          headers: headers(),
          timeoutMs: 8000,
          retries: 1,
        });
      } catch {
        html = '';
      }
      let songs = html ? parseSearch(html) : [];
      if (!songs.length) {
        html = await fetchText(`${BASE}/?s=${encodeURIComponent(q)}`, {
          headers: headers(),
          timeoutMs: 8000,
          retries: 1,
        });
        songs = parseSearch(html);
      }
      const total = songs.length;
      const sliced = songs.slice(page * limit, page * limit + limit);
      const out = { songs: sliced, total };
      cache.set(key, out, 5 * 60 * 1000);
      breakerSuccess('pagalworld');
      return out;
    } catch (e) {
      breakerFailure('pagalworld');
      const stale = cache.getStale(key);
      if (stale) return stale;
      throw e;
    }
  });
}

export async function song(id) {
  const slug = cleanSlug(id);
  const key = `pw:song:${slug}`;
  const hit = cache.get(key);
  if (hit) return hit;
  if (!breakerAllows('pagalworld')) throw new Error('pagalworld temporarily unavailable');
  return dedupe(key, async () => {
    try {
      const html = await fetchText(`${BASE}/song/${encodeURIComponent(slug)}/`, {
        headers: headers(),
        timeoutMs: 8000,
        retries: 1,
      });
      const s = parseSongPage(html, slug);
      if (!s.downloadUrls.length && !s.title) throw new Error('pagalworld song not found');
      cache.set(key, s, 30 * 60 * 1000);
      breakerSuccess('pagalworld');
      return s;
    } catch (e) {
      breakerFailure('pagalworld');
      const stale = cache.getStale(key);
      if (stale) return stale;
      throw e;
    }
  });
}

export function resolveUrl(url) {
  const m = String(url).match(/pagalworld\.(?:is|com|in|org)\/song\/([^/?#]+)/i);
  return m ? m[1] : null;
}
