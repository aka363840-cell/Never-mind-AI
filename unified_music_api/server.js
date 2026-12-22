// Unified Music API — JioSaavn / Gaana / PagalWorld / Apple Music / Spotify / Wynk
// Zero dependencies. No credentials required. Full-length audio only (no previews).

import http from 'node:http';
import { URL } from 'node:url';
import { search, getSong, stream, resolveLink, PROVIDER_NAMES } from './lib/unify.js';
import { breakerSnapshot, sleep } from './lib/http.js';
import { cache } from './lib/cache.js';

const PORT = Number(process.env.PORT || 8787);
const START = Date.now();

const CORS = {
  'Access-Control-Allow-Origin': '*',
  'Access-Control-Allow-Methods': 'GET,OPTIONS',
  'Access-Control-Allow-Headers': 'Content-Type, Authorization',
};

function send(res, status, body, headers = {}) {
  const payload = typeof body === 'string' ? body : JSON.stringify(body);
  res.writeHead(status, {
    'Content-Type': typeof body === 'string' ? 'text/plain; charset=utf-8' : 'application/json; charset=utf-8',
    'Cache-Control': 'no-store',
    ...CORS,
    ...headers,
  });
  res.end(payload);
}

const doc = {
  name: 'Unified Music API',
  version: '2.0.0',
  sources: PROVIDER_NAMES,
  fullSongsOnly: true,
  endpoints: {
    'GET /search': '?q=<query>&source=all|jiosaavn|gaana|pagalworld|apple|spotify|wynk&limit=20&page=0',
    'GET /song': '?source=<src>&id=<id>  (or /song/<src>/<id>)',
    'GET /stream': '?source=<src>&id=<id>&quality=320|160|96  (&redirect=1 to 302) — full length only',
    'GET /resolve': '?url=<jiosaavn|gaana|pagalworld|spotify|apple music|wynk link>',
    'GET /health': 'health + provider status',
  },
  example: '/search?q=kesariya&source=all&limit=10',
};

async function handle(req, res) {
  if (req.method === 'OPTIONS') {
    res.writeHead(204, CORS);
    res.end();
    return;
  }
  if (req.method !== 'GET') {
    return send(res, 405, { ok: false, error: 'method not allowed' });
  }

  const url = new URL(req.url, `http://${req.headers.host || 'localhost'}`);
  const path = url.pathname.replace(/\/+$/, '') || '/';
  const qp = url.searchParams;

  if (path === '/' || path === '/docs') return send(res, 200, doc);

  if (path === '/health') {
    return send(res, 200, {
      ok: true,
      uptimeSec: Math.round((Date.now() - START) / 1000),
      sources: PROVIDER_NAMES,
      fullSongsOnly: true,
      gaanaReaderFallback: process.env.GAANA_READER !== '0',
      cacheEntries: cache.size,
      providers: breakerSnapshot(),
      time: new Date().toISOString(),
    });
  }

  if (path === '/search') {
    const q = (qp.get('q') || qp.get('query') || qp.get('term') || '').trim();
    if (!q) return send(res, 400, { ok: false, error: 'missing query param: q' });
    const source = qp.get('source') || qp.get('src') || 'all';
    const limit = Math.min(50, Math.max(1, Number(qp.get('limit')) || 20));
    const page = Math.max(0, Number(qp.get('page')) || 0);
    const country = qp.get('country') || undefined;
    try {
      const out = await search(q, { source, limit, page, country });
      return send(res, 200, { ok: true, ...out });
    } catch (e) {
      return send(res, 200, { ok: false, query: q, error: String(e.message || e), songs: [], sources: [] });
    }
  }

  // /song or /song/:source/:id
  if (path === '/song' || path.startsWith('/song/')) {
    let source = qp.get('source') || qp.get('src');
    let id = qp.get('id');
    if (path.startsWith('/song/')) {
      const parts = path.split('/').filter(Boolean);
      if (parts.length >= 3) {
        source = decodeURIComponent(parts[1]);
        id = decodeURIComponent(parts.slice(2).join('/'));
      }
    }
    if (!source || !id) return send(res, 400, { ok: false, error: 'need source and id' });
    try {
      const song = await getSong(source, id, { country: qp.get('country') || undefined });
      return send(res, 200, { ok: true, song });
    } catch (e) {
      return send(res, 404, { ok: false, error: String(e.message || e) });
    }
  }

  // /stream or /stream/:source/:id
  if (path === '/stream' || path.startsWith('/stream/')) {
    let source = qp.get('source') || qp.get('src');
    let id = qp.get('id');
    if (path.startsWith('/stream/')) {
      const parts = path.split('/').filter(Boolean);
      if (parts.length >= 3) {
        source = decodeURIComponent(parts[1]);
        id = decodeURIComponent(parts.slice(2).join('/'));
      }
    }
    if (!source || !id) return send(res, 400, { ok: false, error: 'need source and id' });
    const quality = qp.get('quality') || '320';
    try {
      const out = await stream(source, id, { quality, country: qp.get('country') || undefined });
      if (qp.get('redirect') === '1' || qp.get('redirect') === 'true') {
        res.writeHead(302, { Location: out.audio.url, ...CORS });
        res.end();
        return;
      }
      return send(res, 200, { ok: true, ...out });
    } catch (e) {
      return send(res, 404, {
        ok: false,
        error: String(e.message || e),
        ...(e && e.code ? { code: e.code } : {}),
      });
    }
  }

  if (path === '/resolve') {
    const link = qp.get('url') || qp.get('link') || '';
    if (!link) return send(res, 400, { ok: false, error: 'missing url' });
    const r = await resolveLink(link);
    if (!r) return send(res, 400, { ok: false, error: 'unsupported or unrecognized link' });
    try {
      const song = await getSong(r.source, r.id);
      return send(res, 200, { ok: true, source: r.source, id: r.id, song });
    } catch (e) {
      return send(res, 404, { ok: true, source: r.source, id: r.id, error: String(e.message || e) });
    }
  }

  return send(res, 404, { ok: false, error: 'not found', see: '/' });
}

const server = http.createServer((req, res) => {
  handle(req, res).catch(async (e) => {
    try {
      send(res, 500, { ok: false, error: String((e && e.message) || e) });
    } catch {
      /* ignore */
    }
  });
});

server.keepAliveTimeout = 65000;
server.headersTimeout = 70000;

server.listen(PORT, '0.0.0.0', () => {
  console.log(`Unified Music API listening on :${PORT}`);
});

process.on('SIGTERM', () => server.close(() => process.exit(0)));
process.on('SIGINT', () => server.close(() => process.exit(0)));
