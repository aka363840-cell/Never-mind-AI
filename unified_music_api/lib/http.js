// Shared HTTP helpers: timeout, retry, UA rotation, text helpers, circuit breaker.

export const UA_LIST = [
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36',
  'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36',
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 Edg/124.0.0.0',
  'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/127.0.0.0 Safari/537.36',
];

export function pickUA() {
  return UA_LIST[Math.floor(Math.random() * UA_LIST.length)];
}

export const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export function decodeEntities(s = '') {
  return String(s)
    .replace(/&quot;/g, '"')
    .replace(/&#0?39;/g, "'")
    .replace(/&apos;/g, "'")
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/&#(\d+);/g, (_, n) => String.fromCharCode(Number(n)))
    .replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCharCode(parseInt(h, 16)))
    .replace(/&amp;/g, '&');
}

export function norm(s = '') {
  return decodeEntities(String(s))
    .toLowerCase()
    .normalize('NFKD')
    .replace(/[^a-z0-9\u0900-\u097F\u0600-\u06FF\u0E00-\u0E7F\u4e00-\u9fff]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

export async function fetchOnce(url, opts = {}, timeoutMs = 8000) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), timeoutMs);
  try {
    return await fetch(url, { ...opts, signal: ctl.signal });
  } finally {
    clearTimeout(timer);
  }
}

export async function fetchJson(
  url,
  { timeoutMs = 8000, retries = 2, backoff = 300, headers = {}, ...rest } = {},
) {
  let lastErr;
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await fetchOnce(url, { headers, ...rest }, timeoutMs);
      const text = await res.text();
      if (!res.ok) {
        const err = new Error(`HTTP ${res.status}`);
        err.status = res.status;
        err.body = text.slice(0, 300);
        throw err;
      }
      try {
        return JSON.parse(text);
      } catch {
        const err = new Error('invalid json from upstream');
        err.body = text.slice(0, 200);
        throw err;
      }
    } catch (e) {
      lastErr = e;
      if (attempt < retries) await sleep(backoff * (attempt + 1) + Math.random() * 200);
    }
  }
  throw lastErr;
}

export async function fetchText(url, { timeoutMs = 8000, retries = 1, backoff = 300, headers = {} } = {}) {
  let lastErr;
  for (let attempt = 0; attempt <= retries; attempt++) {
    try {
      const res = await fetchOnce(url, { headers }, timeoutMs);
      const text = await res.text();
      if (!res.ok) {
        const err = new Error(`HTTP ${res.status}`);
        err.status = res.status;
        throw err;
      }
      return text;
    } catch (e) {
      lastErr = e;
      if (attempt < retries) await sleep(backoff * (attempt + 1));
    }
  }
  throw lastErr;
}

// --- circuit breaker: per-provider, keeps the API alive when one upstream dies ---
const breakerState = new Map(); // name -> { failures, openUntil }

export function breakerAllows(name, failThreshold = 3, coolDownMs = 45_000) {
  const st = breakerState.get(name);
  if (!st) return true;
  if (st.failures < failThreshold) return true;
  return Date.now() >= st.openUntil;
}

export function breakerSuccess(name) {
  breakerState.set(name, { failures: 0, openUntil: 0 });
}

export function breakerFailure(name, failThreshold = 3, coolDownMs = 45_000) {
  const st = breakerState.get(name) || { failures: 0, openUntil: 0 };
  st.failures += 1;
  if (st.failures >= failThreshold) st.openUntil = Date.now() + coolDownMs;
  breakerState.set(name, st);
}

export function breakerSnapshot() {
  const out = {};
  for (const [k, v] of breakerState.entries()) {
    out[k] = { failures: v.failures, open: v.failures >= 3 && Date.now() < v.openUntil };
  }
  return out;
}
