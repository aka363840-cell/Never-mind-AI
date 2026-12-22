// Tiny TTL cache (Map based, LRU-ish eviction). No dependencies.

export class TTLCache {
  constructor(max = 4000) {
    this.max = max;
    this.map = new Map();
  }

  get(key) {
    const e = this.map.get(key);
    if (!e) return undefined;
    if (e.expires <= Date.now()) return undefined;
    this.map.delete(key);
    this.map.set(key, e);
    return e.value;
  }

  // value even if expired (used as last-resort fallback when upstream fails)
  getStale(key) {
    const e = this.map.get(key);
    return e ? e.value : undefined;
  }

  set(key, value, ttlMs) {
    if (this.map.has(key)) this.map.delete(key);
    this.map.set(key, { value, expires: Date.now() + ttlMs });
    if (this.map.size > this.max) {
      const oldest = this.map.keys().next().value;
      this.map.delete(oldest);
    }
    return value;
  }

  delete(key) {
    this.map.delete(key);
  }

  get size() {
    return this.map.size;
  }
}

export const cache = new TTLCache(4000);

// in-flight request dedupe: identical concurrent lookups share one upstream call
const inflight = new Map();

export async function dedupe(key, fn) {
  if (inflight.has(key)) return inflight.get(key);
  const p = (async () => {
    try {
      return await fn();
    } finally {
      inflight.delete(key);
    }
  })();
  inflight.set(key, p);
  return p;
}
