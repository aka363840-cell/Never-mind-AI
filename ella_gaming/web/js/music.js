// Listen tab: catalogue (categories, rails, playlists, albums, search), one shared audio player, mini player, full player, queue.
// Songs stream straight from the CDN through ONE <audio> element that lives for the whole session, so music keeps playing while
// you browse games. Everything is built with text nodes / attributes only (no innerHTML).
import { h, icon } from "./dom.js?v=5";
import { tg } from "./tg.js";
import { api, ApiError, getToken } from "./api.js";
import { setDeps, library, loadLibrary, recordPlay, renderLibrary, songMenu, confirmSheet, toggleLike, isLiked, onLibrary } from "./library.js?v=5";

// Lightweight 60fps Music motion helpers (CSP-safe: uses CSS custom properties only)
const RIPPLE_SEL = ".mu-page .m-play, .mu-page .m-shuf, .mu-page .mu-spot, .mu-page .mu-tile, .mu-page .hm-room, .mu-page .m-cat, .mu-page .m-chip, .mu-page .lb-new, .mu-page .lb-row, .mu-page .ln-b, .mu-page .lt-b, .mu-page .m-more, .m-ov .m-play, .m-ov .m-shuf, .m-ov .m-chip, .m-ov .m-more, .fp .fp-btn, .fp .fp-tab, .fp .fp-roombar, .mini .ib, .lb-act, .lb-ok";
let rippleBound = false;
function bindRipples() {
  if (rippleBound) return;
  rippleBound = true;
  document.addEventListener("pointerdown", (e) => {
    const t = e.target && e.target.closest ? e.target.closest(RIPPLE_SEL) : null;
    if (!t || t.disabled) return;
    const r = t.getBoundingClientRect();
    if (!r.width || !r.height) return;
    const d = Math.max(r.width, r.height) * 2.1;
    const rip = document.createElement("span");
    rip.className = "mu-ripple";
    rip.style.setProperty("--rx", (e.clientX - r.left) + "px");
    rip.style.setProperty("--ry", (e.clientY - r.top) + "px");
    rip.style.setProperty("--rs", d + "px");
    t.append(rip);
    rip.addEventListener("animationend", () => rip.remove(), { once: true });
    setTimeout(() => rip.remove(), 700);
  }, { passive: true });
}
let burstLayer = null;
export function spawnBurst(anchor, glyphs = ["💗", "✨", "💖", "✦", "♪", "💕"]) {
  if (!anchor || window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (!burstLayer || !burstLayer.isConnected) {
    burstLayer = document.createElement("div");
    burstLayer.className = "mu-burst-layer";
    burstLayer.setAttribute("aria-hidden", "true");
    document.body.append(burstLayer);
  }
  const rect = anchor.getBoundingClientRect();
  const ox = rect.left + rect.width / 2, oy = rect.top + rect.height / 2;
  glyphs.slice(0, 8).forEach((g, i) => {
    const p = document.createElement("span");
    p.className = "mu-burst";
    p.textContent = g;
    const ang = (Math.PI * 2 * i) / Math.min(glyphs.length, 8) + (Math.random() - 0.5) * 0.45;
    const dist = 34 + Math.random() * 26;
    p.style.setProperty("--ox", ox + "px");
    p.style.setProperty("--oy", oy + "px");
    p.style.setProperty("--bx", (Math.cos(ang) * dist).toFixed(1) + "px");
    p.style.setProperty("--by", (Math.sin(ang) * dist - 14).toFixed(1) + "px");
    p.style.setProperty("--br", ((Math.random() - 0.5) * 70).toFixed(0) + "deg");
    p.style.setProperty("--bs", (11 + Math.random() * 6).toFixed(0) + "px");
    p.style.setProperty("--bd", (0.58 + Math.random() * 0.24).toFixed(2) + "s");
    burstLayer.append(p);
    p.addEventListener("animationend", () => p.remove(), { once: true });
    setTimeout(() => p.remove(), 950);
  });
}
const setStagger = (el, i, max = 12) => { if (el) el.style.setProperty("--st", String(Math.min(i, max))); return el; };

const audio = new Audio();
audio.preload = "auto";
// Bedroom (bedroom.js) borrows this element while a room is open: `room` = true pauses our own queue logic, `section` renders the Bedroom button on the Listen tab.
export const hooks = { room: false, section: null, together: null };
// unified songs (s.u) are resolved by our server; the rest play from their CDN
export const srcOf = (s) => (s.y ? "/api/y/audio?v=" + encodeURIComponent(s.y) + "&t=" + encodeURIComponent(getToken() || "")
  : s.u ? "/api/u/audio?k=" + encodeURIComponent(s.u) + "&t=" + encodeURIComponent(getToken() || "")
  : s.url);
const dupKey = (s) => ((s.title || "") + "|" + (s.artist || "").split(",")[0]).toLowerCase().replace(/[^\p{L}\p{N}|]+/gu, "");
export const qualityRank = (s) => (s && s.y ? 1 : s && (s.u || s.via) ? 2 : 0);
const NON_OFFICIAL = /\b(remix|re-?mix|mix|cover|lo-?fi|slowed|reverb|mashup|medley|instrumental|karaoke|8d|bass ?boosted|trap|dj|edit|nightcore|sped ?up|jhankar)\b/i;
export const officialRank = (s) => (NON_OFFICIAL.test(String((s && s.title) || "")) ? 1 : 0);
const songRank = (s) => officialRank(s) * 10 + qualityRank(s);
// Every row/queue entry shows where it came from, including sources that do not set `via`.
export const sourceOf = (s) => {
  const src = String((s && s.src) || "").toLowerCase();
  if (src === "jiosaavn") return "JioSaavn";
  const via = String((s && s.via) || "").trim();
  if (via) return via;
  if (s && s.u) return "Various Sources";
  const url = String((s && s.url) || "");
  if (url.includes("saavncdn") || url.includes("jiosaavn")) return "JioSaavn";
  return "";
};
export const sourceKey = (s) => s && s.y ? "yt" : s && (s.u || s.via) ? "uni" : "jio";
export const SOURCE_LABELS = { jio: "Saavn", yt: "YouTube", uni: "Various Sources" };
let YT = false;                                  // true once the server shows a YT Music rail (= cookies are set): the YT Music button is shown
export const ytOn = () => YT;
export function sortByQuality(rows) {
  // official first, then source order JioSaavn, YT Music, unified; relevance only breaks ties inside a source
  return (rows || []).map((s, i) => [s, i]).sort((a, b) => officialRank(a[0]) - officialRank(b[0]) || qualityRank(a[0]) - qualityRank(b[0]) || ((b[0].rel || 0) - (a[0].rel || 0)) || a[1] - b[1]).map((x) => x[0]);
}
export function addByQuality(rows, song) {
  const rank = songRank(song);
  let i = rows.findIndex((x) => songRank(x) > rank);
  rows.splice(i < 0 ? rows.length : i, 0, song);
}
export { audio, art, fmt };
let AUTO = true;                                         // autoplay is ON unless the listener switched it off (remembered)
try { AUTO = localStorage.getItem("ella.autoplay") !== "0"; } catch {}
const Q = { songs: [], order: [], pos: -1, shuffle: false, repeat: "off", playing: false, errors: 0, auto: AUTO, seed: "", pending: null, autoPage: 0, autoMore: false, autoFrom: null };
let CTX = null, miniEl = null, fullOpen = null;
const subs = new Set();                                  // UI listeners (mini player, full player, list rows)
const emit = () => subs.forEach((f) => { try { f(); } catch {} });

const cur = () => (Q.pos >= 0 ? Q.songs[Q.order[Q.pos]] : null);
const fmt = (s) => { s = Math.max(0, Math.floor(Number(s) || 0)); return Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0"); };
const nameOf = (e) => (e instanceof ApiError ? (e.code === "network" ? "No connection. Check your internet." : e.message) : "Something went wrong.");

function shuffled(n, first) {
  const a = [...Array(n).keys()].filter((i) => i !== first);
  for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; }
  return first == null ? a : [first, ...a];
}

// ------------------------------------------------------------------ player core
export function playList(songs, index = 0, shuffle = false) {
  if (!songs || !songs.length) return;
  Q.songs = songs.slice(); Q.shuffle = shuffle; Q.errors = 0; Q.autoPage = 0; Q.autoMore = false; Q.autoFrom = null;
  const first = shuffle ? Math.floor(Math.random() * songs.length) : index;
  Q.order = shuffle ? shuffled(songs.length, first) : [...songs.keys()];
  Q.pos = shuffle ? 0 : index;
  load(true);
}
// Some phones start a YT song with a running clock but NO sound until pause + play. Right after it starts, do that pause + play once ourselves.
let kick = 0;
audio.addEventListener("playing", () => {
  const s = cur();
  if (!s || !s.y || kick === s.y + "|" + audio.src) return;
  kick = s.y + "|" + audio.src;
  const src = audio.src;
  setTimeout(() => { if (audio.src === src && !audio.paused && audio.currentTime < 6) { audio.pause(); audio.play().catch(() => {}); } }, 450);
});
function load(autoplay) {
  const s = cur();
  if (!s) return;
  audio.src = srcOf(s);
  if (autoplay) audio.play().catch(() => { Q.playing = false; emit(); });
  remember(s); recordPlay(s);
  setSession(s); showMini(); emit(); fillAuto();
}
// Autoplay: when fewer than 2 songs are left, 12 songs like the current one are added once (4 JioSaavn, 4 unified, 2 YT Music, 2 PagalWorld);
// after that the "More" button of the queue adds the next 12.
function fillAuto(more = false) {
  const s = more ? Q.autoFrom : cur();
  if (!s || !Q.auto || hooks.room || Q.pending) return;
  if (!more) {
    if (Q.repeat === "all" || Q.seed === s.id || Q.autoPage > 0 || Q.order.length - Q.pos - 1 >= 2) return;
    Q.seed = s.id; Q.autoFrom = s;
  }
  const page = Q.autoPage + 1;
  Q.pending = (async () => {
    try {
      const d = await api.music(relQ(s, page));
      const seen = new Set(Q.songs.map(dupKey));
      const add = (d.songs || []).filter((x) => { const k = dupKey(x); if (seen.has(k)) return false; seen.add(k); return true; });
      add.forEach((x) => { Q.songs.push({ ...x, auto: true }); Q.order.push(Q.songs.length - 1); });
      Q.autoPage = page; Q.autoMore = !!d.more;
      emit();
    } catch (e) { if (more && CTX) CTX.toast(nameOf(e)); } finally { Q.pending = null; emit(); }
  })();
}
const relQ = (s, page = 1) => `related?page=${page}&title=${encodeURIComponent(s.title)}&artist=${encodeURIComponent(s.artist || "")}&album=${encodeURIComponent(s.album || "")}&id=${/^[\w-]{3,20}$/.test(String(s.id || "")) ? encodeURIComponent(s.id) : ""}&yt=${/^[\w-]{11}$/.test(String(s.y || "")) ? encodeURIComponent(s.y) : ""}`;
function setAuto() {
  Q.auto = !Q.auto; try { localStorage.setItem("ella.autoplay", Q.auto ? "1" : "0"); } catch {}
  if (Q.auto) { Q.seed = ""; fillAuto(); }
  CTX && CTX.toast(Q.auto ? "Autoplay on" : "Autoplay off"); emit();
}
export function playNext(s) {
  if (!Q.songs.length) { playList([s], 0); return; }
  Q.songs.push(s); Q.order.splice(Q.pos + 1, 0, Q.songs.length - 1); emit(); CTX && CTX.toast("Plays next");
}
export function addToQueue(s) {
  if (!Q.songs.length) { playList([s], 0); return; }
  Q.songs.push(s); Q.order.push(Q.songs.length - 1); emit(); CTX && CTX.toast("Added to queue");
}
function next(auto = false) {
  if (!Q.songs.length) return;
  if (Q.pos + 1 < Q.order.length) { Q.pos++; load(true); return; }
  if (auto && Q.auto && Q.pending && Q.repeat !== "all") {            // autoplay songs are still on their way
    Q.pending.then(() => { if (Q.pos + 1 < Q.order.length) { Q.pos++; load(true); } else { Q.playing = false; emit(); } });
    return;
  }
  if (Q.repeat === "all" || !auto) {
    if (Q.shuffle) Q.order = shuffled(Q.songs.length);
    Q.pos = 0; load(true); return;
  }
  Q.playing = false; emit();
}
function prev() {
  if (!Q.songs.length) return;
  if (audio.currentTime > 4 || Q.pos === 0) { audio.currentTime = 0; return; }
  Q.pos--; load(true);
}
function toggle() { if (!cur()) return; if (audio.paused) audio.play().catch(() => {}); else audio.pause(); }
function grip(p) {
  const g = h("button", { class: "q-act q-grip", type: "button", "aria-label": "Drag to reorder" }, icon("menu"));
  g.addEventListener("pointerdown", (e) => {
    e.preventDefault();
    const row = g.closest(".q-row"), rows = [...row.parentElement.querySelectorAll(".q-row")].filter((r) => Number(r.dataset.p) > Q.pos);
    const cs = rows.map((r) => { const b = r.getBoundingClientRect(); return b.top + b.height / 2; });
    const y0 = e.clientY, mine = cs[rows.indexOf(row)];
    g.setPointerCapture(e.pointerId); row.classList.add("drag"); tg.haptic("light");
    const move = (ev) => { row.style.setProperty("--dy", (ev.clientY - y0) + "px"); };
    const up = (ev) => {
      g.removeEventListener("pointermove", move); g.removeEventListener("pointerup", up); g.removeEventListener("pointercancel", up);
      row.classList.remove("drag"); row.style.removeProperty("--dy");
      const at = mine + (ev.clientY - y0);
      let best = 0; cs.forEach((c, i) => { if (Math.abs(c - at) < Math.abs(cs[best] - at)) best = i; });
      moveTo(p, Number(rows[best].dataset.p));
    };
    g.addEventListener("pointermove", move); g.addEventListener("pointerup", up); g.addEventListener("pointercancel", up);
  });
  return g;
}
function removeAt(p) {                                   // take a queued song out (never the one that is playing)
  if (p === Q.pos || p < 0 || p >= Q.order.length) return;
  const idx = Q.order[p];
  Q.order.splice(p, 1); Q.songs.splice(idx, 1);
  Q.order = Q.order.map((i) => (i > idx ? i - 1 : i));
  if (p < Q.pos) Q.pos--;
  emit();
}
function moveNext(p) {                                   // play this queued song right after the current one
  if (p <= Q.pos + 1 || p >= Q.order.length) return;
  const [i] = Q.order.splice(p, 1); Q.order.splice(Q.pos + 1, 0, i); emit(); CTX && CTX.toast("Plays next");
}
function moveTo(from, to) {                              // drag & drop in the queue: only songs after the current one move
  if (from <= Q.pos || to <= Q.pos || from === to || from >= Q.order.length || to >= Q.order.length) return;
  const [i] = Q.order.splice(from, 1); Q.order.splice(to, 0, i); emit();
}
function jump(pos) { Q.pos = pos; load(true); }
function setShuffle() {
  Q.shuffle = !Q.shuffle;
  const c = Q.order[Q.pos];
  Q.order = Q.shuffle ? shuffled(Q.songs.length, c) : [...Q.songs.keys()];
  Q.pos = Q.shuffle ? 0 : c; emit();
}
function setRepeat() { Q.repeat = Q.repeat === "off" ? "all" : Q.repeat === "all" ? "one" : "off"; emit(); }

audio.addEventListener("play", () => { Q.playing = true; document.body.classList.add("mu-playing"); emit(); });
audio.addEventListener("pause", () => { Q.playing = false; document.body.classList.remove("mu-playing"); emit(); });
audio.addEventListener("playing", () => { Q.errors = 0; setBusy(false); warmNext(); });
for (const ev of ["loadstart", "waiting"]) audio.addEventListener(ev, () => setBusy(!!audio.getAttribute("src")));
for (const ev of ["canplay", "pause", "error", "emptied"]) audio.addEventListener(ev, () => setBusy(false));
function setBusy(on) { document.body.classList.toggle("mu-busy", on); }         // every play button shows a spinner while a song is loading
// A YouTube song is fetched by our server on its first play (several seconds). Ask for the next one early so it starts at once.
let warmed = "";
function warmNext() {
  if (hooks.room) return;
  const n = Q.songs[Q.order[Q.pos + 1]];
  if (!n || !n.y || warmed === n.y) return;
  warmed = n.y;
  fetch(srcOf(n), { headers: { Range: "bytes=0-1" } }).catch(() => {});
}
audio.addEventListener("ended", () => { if (hooks.room) return; if (Q.repeat === "one") { audio.currentTime = 0; audio.play().catch(() => {}); } else next(true); });
audio.addEventListener("error", () => {
  if (hooks.room || !cur()) return;
  Q.errors++;
  if (Q.errors > 3 || Q.errors >= Q.songs.length) { CTX && CTX.toast("Can't play right now. Try again in a moment."); Q.playing = false; Q.errors = 0; emit(); return; }
  CTX && CTX.toast("That one won't play, skipping…"); setTimeout(() => next(true), 500);
});
function setSession(s) {
  if (!("mediaSession" in navigator)) return;
  try {
    navigator.mediaSession.metadata = new MediaMetadata({ title: s.title, artist: s.artist, album: s.album || "Ella", artwork: s.image ? [{ src: s.image, sizes: "500x500" }] : [] });
    const set = (a, f) => { try { navigator.mediaSession.setActionHandler(a, f); } catch {} };
    set("play", () => audio.play()); set("pause", () => audio.pause()); set("previoustrack", prev); set("nexttrack", () => next(false));
    set("seekto", (d) => { if (d.seekTime != null) audio.currentTime = d.seekTime; });
  } catch {}
}

// ------------------------------------------------------------------ small widgets
function art(src, cls = "", label = "", fallbackSrc = "") {
  const box = h("div", { class: "m-art " + cls }, h("span", {}, "♪"));
  const fallback = () => {
    const text = String(label || "").trim();
    if (!text) return;
    const initials = text.split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
    let hue = 0;
    for (const ch of text) hue = (hue * 31 + ch.codePointAt(0)) % 360;
    box.classList.add("gen");
    box.style.background = `linear-gradient(145deg,hsl(${hue} 46% 34%),hsl(${(hue + 46) % 360} 44% 17%))`;
    box.replaceChildren(h("b", { class: "m-art-ini" }, initials || "♪"));
  };
  if (src) {
    const img = h("img", { src, alt: "", loading: "lazy", decoding: "async", referrerpolicy: "no-referrer" });
    let triedFallback = false;
    img.addEventListener("load", () => box.classList.add("has"));
    img.addEventListener("error", () => {
      if (fallbackSrc && !triedFallback) { triedFallback = true; img.src = fallbackSrc; return; }
      img.remove(); fallback();
    });
    box.append(img);
  } else fallback();
  return box;
}
const bars = () => h("span", { class: "eq", "aria-hidden": "true" }, h("i", {}), h("i", {}), h("i", {}));

function songRow(s, list, i, single = false) {
  const row = h("div", { class: "m-row", dataset: { song: String(s.id) } },
    h("button", { class: "m-row-main", onclick: () => { tg.haptic("light"); if (single) playList([s], 0); else playList(list, i); } },       // a search result plays alone, autoplay then adds similar songs
      art(s.image, "sm", s.title, s.imageFallback), h("span", { class: "m-meta" }, h("b", {}, s.title), h("small", {}, s.artist)), sourceOf(s) ? h("i", { class: "m-via", title: "Source" }, sourceOf(s)) : null,
      h("span", { class: "m-dur" }, s.duration ? fmt(s.duration) : "")),
    h("button", { class: "m-plus", "aria-label": "More options", onclick: () => { tg.haptic("light"); songMenu(s); } }, "⋯"));
  setStagger(row, i || 0, 10);
  markRow(row);
  return row;
}
// the playing song is marked on every row / card / tile that shows it
function markRow(el) {
  const c = cur(), on = !!c && String(c.id) === el.dataset.song;
  el.classList.toggle("on", on); el.classList.toggle("paused", on && !Q.playing);
  if (!el.classList.contains("m-row")) return;
  const e = el.querySelector(".eq");
  if (on && !e) { const main = el.querySelector(".m-row-main"); main.insertBefore(bars(), main.querySelector(".m-dur")); }
  if (!on && e) e.remove();
}
subs.add(() => document.querySelectorAll("[data-song]").forEach(markRow));
function albumRow(c, ctx) {
  const sub = [c.track && c.track !== c.title ? c.track : c.subtitle || "Album", c.tracks ? `${c.tracks} songs` : ""].filter(Boolean).join(" · ");
  return h("div", { class: "m-row" },
    h("button", { class: "m-row-main", onclick: () => { tg.haptic("light"); openCollection(ctx, c); } },
      art(c.image, "sm", c.title), h("span", { class: "m-meta" }, h("b", {}, c.title), h("small", {}, sub)),
      c.via ? h("i", { class: "m-via", title: "Source" }, "✦ " + c.via) : null,
      h("span", { class: "m-dur" }, "›")));
}
const fab = () => h("span", { class: "m-fab", "aria-hidden": "true" }, icon("play"));
function songCard(s, list, i) {
  const cover = art(s.image, "md", s.title, s.imageFallback); cover.append(fab());
  return setStagger(h("button", { class: "m-card", dataset: { song: String(s.id) }, onclick: () => { tg.haptic("light"); playList(list, i); } }, cover, h("b", {}, s.title), h("small", {}, s.artist),
    sourceOf(s) ? h("i", { class: "m-via", title: "Source" }, "✦ " + sourceOf(s)) : null), i || 0, 8);
}
function collCard(c, ctx, i = 0) {
  const sub = [c.track && c.track !== c.title ? c.track : c.subtitle || (c.kind === "album" ? "Album" : "Playlist"), c.tracks ? `${c.tracks} songs` : ""].filter(Boolean).join(" · ");
  return setStagger(h("button", { class: "m-card", onclick: () => openCollection(ctx, c) }, art(c.image, "md"), h("b", {}, c.title),
    h("small", {}, sub), c.via ? h("i", { class: "m-via", title: "Source" }, "✦ " + c.via) : null), i, 8);
}
const skeleton = (n = 6) => h("div", { class: "m-skels" }, [...Array(n)].map(() => h("div", { class: "m-skel" })));
function errorBox(msg, retry) {
  return h("div", { class: "state" }, icon("offline"), h("h3", {}, "Can't load music"), h("p", {}, msg), h("button", { class: "btn", onclick: retry }, icon("refresh"), "Try again"));
}

// ------------------------------------------------------------------ overlay (collection / category / player share it)
function overlay(ctx, titleText, build) {
  let closed = false;
  const body = h("div", { class: "m-ov-body" });
  const el = h("div", { class: "player m-ov", role: "dialog", "aria-modal": "true", "aria-label": titleText },
    h("div", { class: "p-bar" }, h("button", { class: "back", onclick: close }, icon("back"), "Back"), h("div", { class: "p-title" }, titleText)), body);
  function close() {
    if (closed) return; closed = true;
    ctx.popLayer(close);
    el.classList.add("is-closing");
    setTimeout(() => { el.remove(); showMini(); }, 210);
  }
  body.addEventListener("scroll", () => el.classList.toggle("scrolled", body.scrollTop > 110), { passive: true });
  document.querySelector("#overlay-root").append(el); ctx.pushLayer(close); showMini();
  build(body, close);
  return { el, body, close };
}
function playBar(getSongs) {
  return h("div", { class: "m-actions" },
    h("button", { class: "m-play", onclick: () => playList(getSongs(), 0) }, icon("play"), "Play"),
    h("button", { class: "m-shuf", onclick: () => playList(getSongs(), 0, true) }, "⤮ Shuffle"));
}
async function openSongs(ctx, title, sub, image, loader) {
  overlay(ctx, title, async (body) => {
    const run = async () => {
      body.replaceChildren(skeleton(8));
      try {
        const d = await loader();
        const songs = d.songs || [];
        if (!songs.length) { body.replaceChildren(h("div", { class: "state" }, h("h3", {}, "Nothing here yet"), h("p", {}, "Try another one."))); return; }
        const list = h("div", { class: "m-list" }, songs.map((s, i) => songRow(s, songs, i)));
        body.replaceChildren(
          h("div", { class: "m-hero" }, art(d.image || image || songs[0].image, "lg"), h("div", {}, h("h2", {}, d.title || title), h("p", {}, d.subtitle || sub || songs.length + " songs"))),
          playBar(() => songs), list);
      } catch (e) { body.replaceChildren(errorBox(nameOf(e), run)); }
    };
    run();
  });
  ov.el.classList.add("collapse-title");
}
const openCollection = (ctx, c) => openSongs(ctx, c.title, c.subtitle, c.image, () => api.music(`${c.kind}/${encodeURIComponent(c.id)}`));
function openCategory(ctx, c) {
  const ov = overlay(ctx, `${c.emoji} ${c.title}`, (body) => {
    const run = async () => {
      body.replaceChildren(skeleton(8));
      try {
        const d = await api.music(`category/${encodeURIComponent(c.id)}`);
        const songs = d.songs || [], pls = d.playlists || [];
        if (!songs.length && !pls.length) { body.replaceChildren(h("div", { class: "state" }, h("h3", {}, "Nothing here yet"), h("p", {}, "Try another one."))); return; }
        const feat = pls[0];
        const hero = feat ? h("button", { class: "cat-feat", type: "button", onclick: () => { tg.haptic("light"); openCollection(ctx, feat); } },
          art(feat.image || (songs[0] && songs[0].image), "xl", feat.title), h("span", { class: "cat-feat-shade" }),
          h("span", { class: "cat-feat-copy" }, h("small", {}, "Featured playlist"), h("b", {}, feat.title), h("em", {}, feat.tracks ? feat.tracks + " songs" : (feat.subtitle || "Playlist")))) : null;
        // the list grows with "More songs": every page keeps the Saavn 4 : unified 3 : YT 3 blend of the category
        const list = h("div", { class: "m-list" }), foot = h("div", { class: "m-more-wrap" });
        const st = { page: 1, more: !!d.more, busy: false };
        const paint = () => {
          list.replaceChildren(...songs.map((s, i) => songRow(s, songs, i)));
          foot.replaceChildren(st.more ? h("button", { class: "m-more", type: "button", disabled: st.busy, onclick: more }, st.busy ? "Loading…" : "More songs") : null);
        };
        const more = async () => {
          if (st.busy || !st.more) return;
          st.busy = true; paint();
          try {
            const r = await api.music(`category/${encodeURIComponent(c.id)}?page=${st.page + 1}`);
            const have = new Set(songs.map((x) => x.id || dupKey(x)));
            const add = (r.songs || []).filter((x) => { const k = x.id || dupKey(x); if (have.has(k)) return false; have.add(k); return true; });
            songs.push(...add); st.page++; st.more = !!r.more && add.length > 0;
          } catch { st.more = false; }
          st.busy = false; paint();
        };
        paint();
        body.replaceChildren(...[hero,
          songs.length ? playBar(() => songs) : null,
          pls.length > 1 ? h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Playlists")), h("div", { class: "m-rail" }, pls.slice(1).map((x) => collCard(x, ctx)))) : null,
          songs.length ? h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, c.title)), list, foot) : null].filter(Boolean));
      } catch (e) { body.replaceChildren(errorBox(nameOf(e), run)); }
    };
    run();
  });
}

setDeps({ art, songRow, songCard, overlay: (t, b) => overlay(CTX, t, b), playBar, addToQueue, playNext, spawnBurst,
  toast: (m) => CTX && CTX.toast(m), pushLayer: (f) => CTX.pushLayer(f), popLayer: (f) => CTX.popLayer(f) });

// ------------------------------------------------------------------ the tab
export function renderListen(ctx) {
  CTX = ctx;
  const view = ctx.view, alive = ctx.alive;
  const results = h("div", {});
  const home = h("div", { class: "mu-home" }, homeSkeleton());
  const cats = h("section", { class: "section m-cats-sec" }, h("div", { class: "sec-head" }, h("h2", {}, "Browse categories")), h("div", { class: "m-cats" }, MOODS.map((m, i) => moodTile(ctx, m, i))));
  const libPane = h("div", {});
  let timer = null, seq = 0;
  const input = h("input", { type: "search", placeholder: "Search songs or artists", "aria-label": "Search music", enterkeyhint: "search", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
  const search = h("label", { class: "m-search" }, icon("search"), input);
  let state = null;
  async function doSearch(q) {
    const my = ++seq;
    if (q.length < 2) { state = null; results.replaceChildren(); cats.hidden = false; return; }
    cats.hidden = true;
    const local = { q, songs: [], page: 0, more: true, loading: false };
    state = local;
    const head = h("div", { class: "sec-head" }, h("h2", {}, "Songs"));
    const list = h("div", { class: "m-list" });
    const foot = h("div", { class: "m-more-wrap" });
    results.replaceChildren(h("section", { class: "section" }, head, list, foot));
    const paint = () => {
      if (state !== local || my !== seq) return;
      if (local.loading && !local.songs.length) list.replaceChildren(skeleton(5));
      else if (!local.songs.length) list.replaceChildren(h("div", { class: "state" }, h("h3", {}, "No songs found"), h("p", {}, "Check the spelling or try another name.")));
      else list.replaceChildren(...local.songs.map((s, i) => songRow(s, local.songs, i, true)));
      if (local.more && !local.loading) foot.replaceChildren(h("button", { class: "m-more", type: "button", onclick: load }, "More songs"));
      else if (local.loading && local.songs.length) foot.replaceChildren(h("button", { class: "m-more", type: "button", disabled: true }, "Loading…"));
      else foot.replaceChildren();
    };
    const load = async () => {
      if (local.loading || (local.page && !local.more)) return;
      local.loading = true;
      paint();
      const page = local.page + 1;
      try {
        const r = await api.music(`search?type=songs&page=${page}&q=${encodeURIComponent(q)}`);
        if (state !== local || my !== seq) return;
        const have = new Set(local.songs.map((x) => x.id || dupKey(x)));
        const add = (r.songs || []).filter((x) => { const k = x.id || dupKey(x); if (have.has(k)) return false; have.add(k); return true; });
        local.songs.push(...add);
        local.page = page;
        local.more = !!r.more && add.length > 0;
      } catch (e) { if (state === local && my === seq) { local.more = false; local.error = nameOf(e); } }
      finally { local.loading = false; if (state === local && my === seq) paint(); }
    };
    paint();
    load();
  }
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => doSearch(input.value.trim()), 350); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(timer); input.blur(); doSearch(input.value.trim()); } });

  // Solo = search + browse, Together = rooms (create / join / live). The last choice is remembered.
  const lsGet = () => { try { return localStorage.getItem("ella.lmode"); } catch { return null; } };
  let mode = hooks.together && lsGet() === "together" ? "together" : "solo";
  const searchPane = h("div", {}, search, cats, results);
  const SECS = [["home", "Home", "home"], ["search", "Search", "search"], ["library", "Library", "queue"]];
  const subBtns = SECS.map(([k, label, ic]) => h("button", { class: "ln-b", type: "button", role: "tab", onclick: () => setSec(k) }, icon(ic), h("span", {}, label)));
  const subNav = h("nav", { class: "ln", role: "tablist", "aria-label": "Listen sections" }, h("i", { class: "ln-pill" }), ...subBtns);
  const lnHead = (title) => h("div", { class: "ln-head" }, h("h1", { class: "ln-h1" }, title),
    ctx.openProfile ? h("button", { class: "ln-me", type: "button", "aria-label": "Profile", onclick: () => ctx.openProfile() }, ctx.avatar ? ctx.avatar({ ...(ctx.me || {}) }) : null) : null);
  const homeHead = lnHead("Listen Now");
  const panes = { home, search: searchPane, library: libPane };
  let sec = "home";
  function setSec(k) {
    sec = k; tg.haptic("light");
    SECS.forEach(([key], i) => { subBtns[i].classList.toggle("on", key === k); subBtns[i].setAttribute("aria-selected", String(key === k)); });
    subNav.style.setProperty("--i", String(SECS.findIndex(([key]) => key === k)));
    homeHead.hidden = k !== "home";
    for (const [key, el] of Object.entries(panes)) { el.hidden = key !== k; if (key === k) { el.classList.remove("pane-in"); void el.offsetWidth; el.classList.add("pane-in"); } }
    if (k === "library") libPane.replaceChildren(lnHead("Library"), renderLibrary(ctx)); else libPane.replaceChildren();
    barTitle.textContent = k === "search" ? "Search" : k === "library" ? "Library" : "Home"; subNav.classList.remove("compact"); window.scrollTo(0, 0); bar.classList.remove("on");
  }
  const barTitle = h("b", {}), bar = h("div", { class: "ln-bar", "aria-hidden": "true" }, barTitle);
  searchPane.prepend(lnHead("Search")); libPane.dataset.h1 = "Library";
  document.querySelectorAll(".ln,.ln-bar").forEach((x) => x.remove());          // one Listen screen at a time
  document.body.append(subNav, bar);
  const solo = h("div", { class: "listen-solo" }, homeHead, home, searchPane, libPane), tog = h("div", {});
  const segBtn = (k, emo, label) => h("button", { class: "lt-b", role: "tab", onclick: () => setMode(k) }, h("span", { class: "lt-emo", "aria-hidden": "true" }, emo), h("span", {}, label));
  const bSolo = segBtn("solo", "🎧", "Solo"), bTog = segBtn("together", "🎶", "Music room");
  let seg = null;
  function setMode(k) {
    mode = k; try { localStorage.setItem("ella.lmode", k); } catch {}
    if (seg) seg.style.setProperty("--mi", mode === "together" ? "1" : "0");
    for (const [b, m] of [[bSolo, "solo"], [bTog, "together"]]) { b.classList.toggle("on", mode === m); b.setAttribute("aria-selected", String(mode === m)); }
    solo.hidden = mode !== "solo"; tog.hidden = mode !== "together"; subNav.hidden = mode !== "solo"; document.body.classList.toggle("has-lnav", mode === "solo");
    if (mode === "together") tog.replaceChildren(hooks.together(ctx));
    else tog.replaceChildren();
  }
  const hr = new Date().getHours();
  const [hello, helloEmo] = hr < 5 ? ["Late night vibes", "🌙"] : hr < 12 ? ["Good morning", "☀️"] : hr < 17 ? ["Good afternoon", "🌤️"] : hr < 22 ? ["Good evening", "✨"] : ["Late night vibes", "🌙"];
  seg = hooks.together ? h("div", { class: "lt-seg", role: "tablist" }, h("i", { class: "lt-pill", "aria-hidden": "true" }), bSolo, bTog) : null;
  const livePill = h("span", { class: "mu-live-pill", "aria-hidden": "true" },
    h("span", { class: "mu-live-eq" }, h("i", {}), h("i", {}), h("i", {})), "Studio");
  bindRipples();
  view.replaceChildren(h("div", { class: "mu-page" },
    h("header", { class: "mu-head" },
      h("div", { class: "mu-head-copy" }, h("small", {}, h("span", { class: "mu-greet-ico", "aria-hidden": "true" }, helloEmo), hello), h("h1", {}, "Listen")),
      livePill), seg, solo, tog));
  // the section bar folds into a compact pill while you scroll down and opens again when you scroll up; it hides under the keyboard
  let lastY = window.scrollY;
  let tick = 0;
  const paintScroll = () => {
    tick = 0;
    const y = window.scrollY, d = y - lastY;
    if (Math.abs(d) > 6) { subNav.classList.toggle("compact", d > 0 && y > 80); lastY = y; }
    bar.classList.toggle("on", y > 90 && !subNav.hidden);
  };
  const onScroll = () => { if (!tick) tick = requestAnimationFrame(paintScroll); };         // at most one style update per frame
  const cleanup = () => { window.removeEventListener("scroll", onScroll); document.removeEventListener("pointerdown", outside, true); clearInterval(poll); subNav.remove(); bar.remove(); document.body.classList.remove("has-lnav", "kb-open"); };
  const poll = setInterval(() => { if (!solo.isConnected && !tog.isConnected) cleanup(); }, 400);
  window.addEventListener("scroll", onScroll, { passive: true });
  const outside = (e) => { if (document.activeElement === input && !e.target.closest(".m-search")) input.blur(); };   // a tap elsewhere closes the keyboard and brings the pill back
  document.addEventListener("pointerdown", outside, true);
  input.addEventListener("focus", () => document.body.classList.add("kb-open"));
  input.addEventListener("blur", () => document.body.classList.remove("kb-open"));
  setMode(mode); setSec("home");

  const startSearch = (q) => { setSec("search"); input.value = q; doSearch(q); input.blur(); };
  async function load() {
    home.replaceChildren(homeSkeleton());
    try {
      const d = await api.music("home");
      if (!alive()) return;
      YT = (d.rails || []).some((r) => r.id === "ytmusic");
      const rails = (d.rails || []).filter((r) => (r.songs || []).length);
      if (!rails.length) { home.replaceChildren(h("div", { class: "state" }, h("h3", {}, "No music right now"), h("p", {}, "Try again in a little while."))); return; }
      const lead = rails[0].songs;
      const top = lead[0];
      const spot = h("button", { class: "mu-spot", dataset: { song: String(top.id) }, onclick: () => { tg.haptic("light"); playList(lead, 0); } },
        art(top.image, "xl", top.title, top.imageFallback),
        h("span", { class: "mu-spot-shade" }),
        h("span", { class: "mu-spot-copy" }, h("small", {}, "✦ Today's pick"), h("b", {}, top.title), h("em", {}, top.artist)),
        h("span", { class: "mu-spot-play", "aria-hidden": "true" }, icon("play")));
      const picks = lead.slice(1, 7);
      const quick = picks.length ? h("section", { class: "section" },
        h("div", { class: "sec-head" }, h("h2", {}, "Quick picks"), h("button", { class: "more", onclick: () => playList(lead, 0, true) }, "Shuffle all")),
        h("div", { class: "mu-quick" }, picks.map((s, i) => {
          const tile = setStagger(h("button", { class: "mu-tile", dataset: { song: String(s.id) }, onclick: () => { tg.haptic("light"); playList(lead, i + 1); } },
            art(s.image, "xs", s.title, s.imageFallback), h("span", { class: "m-meta" }, h("b", {}, s.title), h("small", {}, s.artist))), i, 6);
          markRow(tile); return tile;
        }))) : null;
      const rail = (title, songs, more) => h("section", { class: "section" },
        h("div", { class: "sec-head" }, h("h2", {}, title), more),
        h("div", { class: "m-rail" }, songs.map((s, i) => { const card = songCard(s, songs, i); markRow(card); return card; })));
      const recent = recentSongs();
      markRow(spot);
      const extras = homeExtras(ctx, rail, setMode);
      home.replaceChildren(...[extras.rooms, spot, quick,
        recent.length ? rail("Recently played", recent, null) : null,
        extras.made, extras.albums, extras.top,
        ...rails.map((r, ri) => {
          const songs = ri === 0 ? r.songs.slice(7) : r.songs;
          if (!songs.length) return null;
          return rail(RAIL_NAMES[r.id] || r.title, songs, r.seeAll === false ? null : h("button", { class: "more", onclick: () => startSearch(r.query || "new hindi songs", r.source || "various") }, "See all"));
        })].filter(Boolean));
    } catch (e) { if (alive()) home.replaceChildren(errorBox(nameOf(e), load)); }
  }
  load();
}
// category ids of the server (ella_server/music.py CATEGORIES) with a colour each
const MOODS = [["trending", "Trending", "🔥", 14], ["romantic", "Romantic", "💞", 336], ["bollywood", "Bollywood", "🎬", 278], ["lofi", "Lo-fi", "🌙", 228],
  ["punjabi", "Punjabi", "🕺", 38], ["party", "Party", "🎉", 305], ["sad", "Sad", "💔", 205], ["workout", "Workout", "💪", 152],
  ["devotional", "Devotional", "🪔", 28], ["retro", "Retro", "📻", 185], ["english", "English", "🎧", 250], ["tamil", "Tamil", "🎶", 120], ["telugu", "Telugu", "🎵", 355]];
// Search tiles show a cover of their category: fetched once per category, slowly, and kept for a week.
const ART_KEY = "ella.catart";
let artQueue = Promise.resolve();
function tileArt(tile, id) {
  let cache = {};
  try { cache = JSON.parse(localStorage.getItem(ART_KEY) || "{}"); } catch {}
  const put = (src) => { if (!src || !tile.isConnected && false) return; tile.append(h("img", { class: "m-cat-art", src, alt: "", loading: "lazy", decoding: "async" })); };
  const hit = cache[id];
  if (hit && hit.t > Date.now() - 6048e5) { put(hit.i); return; }
  artQueue = artQueue.then(() => new Promise((r) => setTimeout(r, 350))).then(async () => {
    try {
      const d = await api.music("category/" + encodeURIComponent(id));
      const i = ((d.songs || []).find((x) => x.image) || {}).image;
      if (!i) return;
      put(i); cache[id] = { i, t: Date.now() };
      try { localStorage.setItem(ART_KEY, JSON.stringify(cache)); } catch {}
    } catch {}
  });
}
function moodTile(ctx, [id, title, emoji, hue], i = 0) {
  const tile = h("button", { class: "mu-mood m-cat", dataset: { mood: id }, onclick: () => { tg.haptic("light"); openCategory(ctx, { id, title, emoji }); } }, h("b", {}, title), h("span", { "aria-hidden": "true" }, emoji));
  tile.style.setProperty("--hue", hue);                       // the CSP blocks style="" attributes
  tileArt(tile, id);
  setStagger(tile, i, 12);
  return tile;
}
// Home sections that fill themselves in after the first paint (rooms, Made for you, Albums, Top songs with genre chips).
function homeExtras(ctx, rail, setMode) {
  const rooms = hooks.together ? h("div", { class: "hm-rooms" }) : null;
  if (rooms) {
    const eq = h("span", { class: "hm-eq", "aria-hidden": "true" }, h("i", {}), h("i", {}), h("i", {}), h("i", {}));
    rooms.replaceChildren(
      h("button", { class: "hm-room mine hm-room-start", type: "button", onclick: () => { tg.haptic("light"); setMode("together"); } },
        h("span", { class: "hm-room-top" }, h("span", { class: "hm-room-ico", "aria-hidden": "true" }, "🎧"), eq),
        h("small", {}, "Listen together"), h("b", {}, "Start a Music room"), h("em", {}, "Same song, same second, with friends.")));
  }
  const made = h("div", {}), albums = h("div", {}), top = h("div", {});
  // Made for you: songs like the latest song you liked or played
  loadLibrary().catch(() => {}).then(async () => {
    const L = library();
    const seed = (L.recent[0] || L.likes[0] || recentSongs()[0]);
    if (!seed) return;
    const d = await api.music(relQ(seed));
    const songs = (d.songs || []).slice(0, 14);
    if (songs.length) made.replaceChildren(rail("Made for you", songs, h("small", { class: "m-hint" }, "Because you played " + seed.title)));
  }).catch(() => {});
  api.music("search?type=album&q=" + encodeURIComponent("new hindi albums")).then((d) => {
    const items = (d.items || []).slice(0, 12);
    if (!items.length) return;
    albums.replaceChildren(h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Albums for you")),
      h("div", { class: "m-rail" }, items.map((c, i) => { const card = collCard(c, ctx, i); card.classList.add("is-new"); return card; }))));
  }).catch(() => {});
  const CHIPS = [["trending", "All"], ["punjabi", "Punjabi"], ["bollywood", "Hindi"], ["english", "English"], ["sad", "Sad"], ["party", "Party"]];
  const cache = {}, chips = h("div", { class: "m-chips m-genre-tabs" }), list = h("div", { class: "m-list" });
  let active = "trending";
  const show = async (id) => {
    active = id;
    chips.replaceChildren(...CHIPS.map(([k, l]) => h("button", { class: "m-chip" + (k === id ? " on" : ""), type: "button", onclick: () => show(k) }, l)));
    if (!cache[id]) {
      list.replaceChildren(skeleton(5));
      try { cache[id] = ((await api.music("category/" + id)).songs || []).slice(0, 10); } catch { cache[id] = []; }
    }
    if (active !== id) return;
    const songs = cache[id];
    list.replaceChildren(...(songs.length ? songs.map((s, i) => songRow(s, songs, i)) : [h("div", { class: "state" }, h("p", {}, "Nothing right now."))]));
  };
  top.replaceChildren(h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Top songs this week")), chips, list));
  show("trending");
  return { rooms, made, albums, top };
}
const RAIL_NAMES = { ytmusic: "From YouTube Music", mixed: "Fresh for you" };
const homeSkeleton = () => h("div", { class: "mu-skel" }, h("i", { class: "hero" }), h("div", {}, ...[...Array(6)].map(() => h("i", {}))));
function recentSongs() {
  try { return (JSON.parse(localStorage.getItem("ella.recent")) || []).filter((s) => s && s.id && s.title).slice(0, 12); } catch { return []; }
}
function remember(s) {
  const { auto, ...song } = s;
  try { localStorage.setItem("ella.recent", JSON.stringify([song, ...recentSongs().filter((x) => x.id !== s.id)].slice(0, 12))); } catch {}
}

// ------------------------------------------------------------------ mini player
export function initMini(ctx) {
  CTX = ctx;
  miniEl = h("div", { class: "mini", hidden: true });
  document.body.append(miniEl);
  const nav = document.querySelector("#nav");
  new MutationObserver(showMini).observe(nav, { attributes: true, attributeFilter: ["hidden"] });
  const fill = h("i", {});
  const btn = (label, ico, fn) => h("button", { class: "ib", "aria-label": label, onclick: (e) => { e.stopPropagation(); fn(); } }, ico);
  const play = btn("Play / pause", icon("play"), toggle);
  const title = h("b", {}), artist = h("small", {}), cover = h("span", { class: "mini-art" });
  miniEl.append(h("div", { class: "mini-bar" }, fill), h("div", { class: "mini-main", role: "button", tabindex: "0", onclick: () => openFull(ctx) },
    cover, h("span", { class: "m-meta" }, title, artist), play, btn("Next", icon("next"), () => next(false))));
  swipe(miniEl, { left: () => next(false), right: prev });
  subs.add(() => {
    const s = cur(); if (!s) return;
    title.textContent = s.title; artist.textContent = s.artist + (sourceOf(s) ? " · " + sourceOf(s) : "");
    cover.replaceChildren(art(s.image, "xs", s.title, s.imageFallback));
    play.replaceChildren(Q.playing ? icon("pause") : icon("play"));
  });
  audio.addEventListener("timeupdate", () => { const d = audio.duration || (cur() && cur().duration) || 0; fill.style.width = d ? Math.min(100, (audio.currentTime / d) * 100) + "%" : "0%"; });
}
function showMini() {
  if (!miniEl) return;
  const nav = document.querySelector("#nav");
  miniEl.hidden = !cur() || nav.hidden || hooks.room;
  document.body.classList.toggle("has-mini", !miniEl.hidden);
  if (!miniEl.hidden) emit();
}

// a short finger swipe on `el`; the click that would follow is swallowed
function swipe(el, { left, right, down }) {
  let x = 0, y = 0, live = false, moved = false;
  el.addEventListener("pointerdown", (e) => { live = !e.target.closest("input"); moved = false; x = e.clientX; y = e.clientY; });
  el.addEventListener("pointercancel", () => { live = false; });
  el.addEventListener("pointerup", (e) => {
    if (!live) return; live = false;
    const dx = e.clientX - x, dy = e.clientY - y;
    const f = Math.abs(dx) > 60 && Math.abs(dx) > Math.abs(dy) * 1.5 ? (dx < 0 ? left : right) : dy > 90 && dy > Math.abs(dx) * 1.5 ? down : null;
    if (f) { moved = true; tg.haptic("light"); f(); }
  });
  el.addEventListener("click", (e) => { if (moved) { moved = false; e.stopPropagation(); e.preventDefault(); } }, true);
}

// ------------------------------------------------------------------ full player
function openFull(ctx) {
  if (fullOpen || !cur()) return;
  let closed = false, drag = false, showQueue = false, showLyr = false, lyr = null, lyrFor = "", lyrIdx = -2;
  const bg = h("div", { class: "fp-bg" });
  const cover = h("div", { class: "fp-cover" });
  const title = h("h2", {}), artist = h("p", {}), srcPill = h("small", { class: "fp-src" }), addedBy = h("small", { class: "fp-by" });
  const seek = h("input", { type: "range", min: "0", max: "1000", value: "0", class: "fp-seek", "aria-label": "Seek" });
  const t0 = h("span", {}, "0:00"), t1 = h("span", {}, "0:00");
  const mk = (label, fn, cls = "") => h("button", { class: "fp-btn " + cls, "aria-label": label, onclick: fn });
  const bShuf = mk("Shuffle", setShuffle), bPrev = mk("Previous", prev), bPlay = mk("Play / pause", toggle, "big"), bNext = mk("Next", () => next(false)), bRep = mk("Repeat", setRepeat);
  bShuf.replaceChildren(icon("shuffle")); bPrev.replaceChildren(icon("previous")); bNext.replaceChildren(icon("next"));
    const heartBtn = h("button", { class: "ib fp-heart", "aria-label": "Like", onclick: () => { const s = cur(); if (!s) return; const willLike = !isLiked(s); toggleLike(s); if (willLike) spawnBurst(heartBtn); } }, icon("heart"));
  const queueEl = h("div", { class: "fp-queue", hidden: true });
  const lyrEl = h("div", { class: "fp-lyrics", hidden: true, "aria-live": "off" });
  const tab = (ic, label, fn) => h("button", { class: "fp-tab", type: "button", "aria-label": label, onclick: () => { tg.haptic("light"); fn(); } }, icon(ic), h("span", {}, label));
  const bLyr = tab("lyrics", "Lyrics", () => { showLyr = !showLyr; if (showLyr) showQueue = false; paint(); if (showLyr) loadLyrics(); });
  const bAuto = tab("infinity", "Autoplay", setAuto);
  bAuto.classList.add("is-auto");
  const qBadge = h("i", { class: "fp-badge" });
  let lastBadge = "";
  const bQ = tab("queue", "Queue", () => { showQueue = !showQueue; if (showQueue) showLyr = false; paint(); });
  bQ.append(qBadge);
  const startTogether = () => {
    const songs = Q.order.map((i) => Q.songs[i]).slice(Q.pos);
    confirmSheet("Listen together", `Start a Music room with this queue (${songs.length} song${songs.length === 1 ? "" : "s"})? You become the host and can invite friends with a link.`, "Start room", () => { close(); hooks.startRoom(ctx, songs); });
  };
  const roomBtn = hooks.startRoom ? h("button", { class: "fp-tab fp-room", type: "button", "aria-label": "Listen together", onclick: () => { tg.haptic("light"); startTogether(); } }, icon("listen"), h("span", {}, "Together")) : null;
  const moreBtn = h("button", { class: "fp-more", type: "button", "aria-label": "More options", onclick: () => { const s = cur(); if (s) { tg.haptic("light"); songMenu(s); } } }, icon("more"));
  const tabs = h("div", { class: "fp-tabs", role: "toolbar", "aria-label": "Player sections" }, bLyr, bAuto, roomBtn, bQ);
  // volume: the phone's own buttons control it on iOS (the page cannot), so the slider only shows where the page can set it
  const canVol = (() => { try { const v = audio.volume; audio.volume = v > 0.5 ? 0.4 : 0.9; const ok = audio.volume !== v; audio.volume = v; return ok; } catch { return false; } })();
  let savedVol = 1; try { savedVol = Number(localStorage.getItem("ella.vol")); if (!(savedVol >= 0 && savedVol <= 1) || localStorage.getItem("ella.vol") == null) savedVol = 1; } catch {}
  const vol = h("input", { type: "range", min: "0", max: "100", value: String(Math.round(savedVol * 100)), class: "fp-seek fp-vol", "aria-label": "Volume" });
  const volRow = canVol ? h("div", { class: "fp-volrow" }, icon("volLow"), vol, icon("volHigh")) : null;
  if (canVol) {
    audio.volume = savedVol; vol.style.setProperty("--p", vol.value + "%");
    vol.addEventListener("input", () => { audio.volume = vol.value / 100; vol.style.setProperty("--p", vol.value + "%"); try { localStorage.setItem("ella.vol", String(vol.value / 100)); } catch {} });
  }
  const main = h("div", { class: "fp-main" }, cover, lyrEl, h("div", { class: "fp-titlerow" }, h("div", { class: "fp-info" }, title, artist, addedBy, srcPill), h("div", { class: "fp-acts" }, heartBtn, moreBtn)),
    h("div", { class: "fp-seekrow" }, seek, h("div", {}, t0, t1)), h("div", { class: "fp-ctrl" }, bPrev, bPlay, bNext), volRow,
    null);
  const el = h("div", { class: "player fp", role: "dialog", "aria-modal": "true", "aria-label": "Now playing" },
    bg, h("div", { class: "p-bar" }, h("button", { class: "back", "aria-label": "Close", onclick: close }, icon("back")), h("div", { class: "p-title" }, "Now playing")), main, queueEl, tabs);
  swipe(cover, { left: () => next(false), right: prev, down: close });
  // Live spring-tilt feedback while dragging the cover art
  {
    let cx = 0, cy = 0, live = false;
    const reset = () => { live = false; cover.classList.remove("dragging"); cover.style.removeProperty("--sx"); cover.style.removeProperty("--sy"); cover.style.removeProperty("--sr"); };
    cover.addEventListener("pointerdown", (e) => { live = true; cx = e.clientX; cy = e.clientY; cover.classList.add("dragging"); });
    cover.addEventListener("pointermove", (e) => {
      if (!live) return;
      const dx = Math.max(-70, Math.min(70, (e.clientX - cx) * 0.45));
      const dy = Math.max(-18, Math.min(75, (e.clientY - cy) * 0.42));
      cover.style.setProperty("--sx", dx.toFixed(1) + "px");
      cover.style.setProperty("--sy", dy.toFixed(1) + "px");
      cover.style.setProperty("--sr", (dx * 0.09).toFixed(2) + "deg");
    });
    cover.addEventListener("pointerup", reset); cover.addEventListener("pointercancel", reset);
  }
  swipe(el.querySelector(".p-bar"), { down: close });
  const progress = () => seek.style.setProperty("--p", (seek.value / 10) + "%");
  function paint() {
    const s = cur(); if (!s) { close(); return; }
    title.textContent = s.title; artist.textContent = s.artist;
    addedBy.textContent = s.auto ? "Autoplay · similar to your song" : "Added by you";
    srcPill.textContent = sourceOf(s) || "Ella Music"; srcPill.hidden = !sourceOf(s);
    if (cover.dataset.id !== s.id) {
      cover.dataset.id = s.id; cover.replaceChildren(art(s.image, "xl", s.title, s.imageFallback));
      cover.classList.remove("swap"); void cover.offsetWidth; cover.classList.add("swap");
      bg.style.backgroundImage = s.image ? `url("${s.image}")` : "none";
    }
    cover.classList.toggle("spin", Q.playing);
    const liked = isLiked(s); heartBtn.classList.toggle("on", liked); heartBtn.setAttribute("aria-pressed", String(liked));
    bAuto.classList.toggle("on", Q.auto); bAuto.setAttribute("aria-pressed", String(Q.auto)); bAuto.querySelector("span").textContent = Q.auto ? "Autoplay on" : "Autoplay off";
    bQ.classList.toggle("on", showQueue); const left = Math.max(0, Q.order.length - Q.pos - 1); const bTxt = left > 99 ? "99+" : String(left); qBadge.textContent = bTxt; qBadge.hidden = !left;
    if (bTxt !== lastBadge && left) { lastBadge = bTxt; qBadge.classList.remove("pop"); void qBadge.offsetWidth; qBadge.classList.add("pop"); }
    bPlay.replaceChildren(Q.playing ? icon("pause") : icon("play"));
    bShuf.classList.toggle("on", Q.shuffle);
    bShuf.setAttribute("aria-pressed", String(Q.shuffle));
    bRep.replaceChildren(icon("repeat"), ...(Q.repeat === "one" ? [h("sup", {}, "1")] : []));
    bRep.setAttribute("aria-label", Q.repeat === "off" ? "Repeat off" : Q.repeat === "one" ? "Repeat one" : "Repeat all");
    bRep.classList.toggle("on", Q.repeat !== "off");
    el.classList.toggle("is-paused", !Q.playing);
    main.hidden = showQueue; queueEl.hidden = !showQueue;
    cover.hidden = showLyr; bLyr.setAttribute("aria-pressed", String(showLyr)); bLyr.classList.toggle("on", showLyr);
    lyrEl.hidden = !showLyr; main.classList.toggle("with-lyrics", showLyr);
    if (showLyr && lyrFor !== s.id) loadLyrics();
    if (showQueue) {
      const rows = [];
      Q.order.forEach((idx, p) => {
        const q = Q.songs[idx];
        if (q.auto && !(Q.songs[Q.order[p - 1]] || {}).auto) rows.push(h("div", { class: "q-sep" }, "Autoplay · similar songs"));
        const row = h("div", { class: "q-row" + (p === Q.pos ? " on" : ""), dataset: { p: String(p) } },
          h("button", { class: "q-main", type: "button", onclick: () => jump(p) }, art(q.image, "sm", q.title, q.imageFallback), h("span", { class: "m-meta" }, h("b", {}, q.title), h("small", {}, q.artist)), sourceOf(q) ? h("i", { class: "m-via", title: "Source" }, "✦ " + sourceOf(q)) : null, p === Q.pos ? bars() : null),
          p > Q.pos + 1 ? h("button", { class: "q-act", type: "button", "aria-label": "Play next", onclick: () => moveNext(p) }, icon("play")) : null,
          p !== Q.pos ? h("button", { class: "q-act", type: "button", "aria-label": "Remove from queue", onclick: () => removeAt(p) }, icon("close")) : null,
          p > Q.pos ? grip(p) : null);
        rows.push(row);
      });
      queueEl.replaceChildren(h("div", { class: "q-head" }, h("h3", {}, "Up next"), bShuf, bRep, h("button", { class: "fp-pill" + (Q.auto ? " on" : ""), "aria-pressed": String(Q.auto), onclick: setAuto }, Q.auto ? "Autoplay on" : "Autoplay off")), ...rows,
        ...[Q.pending ? h("div", { class: "fp-lyr-note" }, "Finding similar songs…") : null,
          Q.auto && Q.autoPage > 0 && Q.autoMore && !Q.pending ? h("button", { class: "q-more", type: "button", onclick: () => { tg.haptic("light"); fillAuto(true); } }, "More similar songs") : null].filter(Boolean));
    }
  }
  async function loadLyrics() {
    const s = cur(); if (!s || lyrFor === s.id) return;
    lyrFor = s.id; lyr = null; lyrIdx = -2;
    lyrEl.replaceChildren(h("div", { class: "fp-lyr-note" }, "Finding lyrics…"));
    try {
      const d = await api.music(`lyrics?t=${encodeURIComponent(s.title)}&a=${encodeURIComponent(s.artist)}&d=${s.duration || 0}`);
      if (closed || lyrFor !== s.id) return;
      if (!d.lines || !d.lines.length) { lyrEl.replaceChildren(h("div", { class: "fp-lyr-note" }, "No lyrics found for this song.")); return; }
      lyr = d;
      lyrEl.replaceChildren(h("div", { class: "fp-lyr-pad" }), ...d.lines.map((l, i) => h("button", { class: "fp-line" + (d.synced ? "" : " plain"), "data-i": String(i), onclick: () => { if (d.synced) { audio.currentTime = l.t; if (audio.paused) audio.play().catch(() => {}); } } }, l.x || "♪")), h("div", { class: "fp-lyr-pad" }));
      if (!d.synced) lyrEl.prepend(h("div", { class: "fp-lyr-note" }, "Lyrics aren't timed for this song."));
    } catch (e) { if (!closed && lyrFor === s.id) { lyrFor = ""; lyrEl.replaceChildren(h("div", { class: "fp-lyr-note" }, "Can't load lyrics right now.")); } }
  }
  function lyrSync() {
    if (!lyr || !lyr.synced || lyrEl.hidden) return;
    let i = -1; const t = audio.currentTime + 0.25;
    for (let k = 0; k < lyr.lines.length; k++) { if (lyr.lines[k].t <= t) i = k; else break; }
    if (i === lyrIdx) return;
    lyrIdx = i;
    const kids = lyrEl.querySelectorAll(".fp-line");
    kids.forEach((n, k) => { n.classList.toggle("now", k === i); n.classList.toggle("past", k < i); });
    const n = kids[i]; if (n) lyrEl.scrollTo({ top: n.offsetTop - lyrEl.clientHeight / 2 + n.clientHeight / 2, behavior: "smooth" });
  }
  const tick = () => {
    lyrSync();
    const d = audio.duration || (cur() && cur().duration) || 0;
    t0.textContent = fmt(audio.currentTime); t1.textContent = fmt(d);
    if (!drag && d) seek.value = String(Math.round((audio.currentTime / d) * 1000));
    progress();
  };
  seek.addEventListener("pointerdown", () => { drag = true; });
  seek.addEventListener("input", () => { const d = audio.duration || (cur() && cur().duration) || 0; t0.textContent = fmt((seek.value / 1000) * d); progress(); });
  seek.addEventListener("change", () => { const d = audio.duration || (cur() && cur().duration) || 0; if (d) audio.currentTime = (seek.value / 1000) * d; drag = false; });
  audio.addEventListener("timeupdate", tick); audio.addEventListener("loadedmetadata", tick);
  subs.add(paint); const offLib = onLibrary(paint); loadLibrary().catch(() => {});
  function close() {
    if (closed) return; closed = true; fullOpen = null; subs.delete(paint); offLib();
    audio.removeEventListener("timeupdate", tick); audio.removeEventListener("loadedmetadata", tick);
    ctx.popLayer(close);
    el.classList.add("is-closing");
    setTimeout(() => { el.remove(); showMini(); }, 220);
  }
  fullOpen = close;
  document.querySelector("#overlay-root").append(el); ctx.pushLayer(close); showMini(); paint(); tick();
}
