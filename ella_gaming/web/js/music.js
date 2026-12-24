// Listen tab: catalogue (categories, rails, playlists, albums, search), one shared audio player, mini player, full player, queue.
// Songs stream straight from the CDN through ONE <audio> element that lives for the whole session, so music keeps playing while
// you browse games. Everything is built with text nodes / attributes only (no innerHTML).
import { h, icon } from "./dom.js?v=2";
import { tg } from "./tg.js";
import { api, ApiError, getToken } from "./api.js";

const audio = new Audio();
audio.preload = "auto";
// Bedroom (bedroom.js) borrows this element while a room is open: `room` = true pauses our own queue logic, `section` renders the Bedroom button on the Listen tab.
export const hooks = { room: false, section: null, together: null };
// unified songs (s.u) and Pandujaat songs (s.p) are resolved by our server; the rest play from their CDN
export const srcOf = (s) => (s.y ? "/api/y/audio?v=" + encodeURIComponent(s.y) + "&t=" + encodeURIComponent(getToken() || "")
  : s.u ? "/api/u/audio?k=" + encodeURIComponent(s.u) + "&t=" + encodeURIComponent(getToken() || "")
  : s.p ? "/api/p/audio?p=" + encodeURIComponent(s.p) + "&t=" + encodeURIComponent(getToken() || "") : s.url);
const dupKey = (s) => ((s.title || "") + "|" + (s.artist || "").split(",")[0]).toLowerCase().replace(/[^\p{L}\p{N}|]+/gu, "");
export const qualityRank = (s) => (s && s.y ? 1 : s && s.p ? 3 : s && s.src === "songspk" ? 4 : s && (s.u || s.via) ? 2 : 0);
const NON_OFFICIAL = /\b(remix|re-?mix|mix|cover|lo-?fi|slowed|reverb|mashup|medley|instrumental|karaoke|8d|bass ?boosted|trap|dj|edit|nightcore|sped ?up|jhankar)\b/i;
export const officialRank = (s) => (NON_OFFICIAL.test(String((s && s.title) || "")) ? 1 : 0);
const songRank = (s) => officialRank(s) * 10 + qualityRank(s);
// Every row/queue entry shows where it came from, including sources that do not set `via`.
export const sourceOf = (s) => {
  const src = String((s && s.src) || "").toLowerCase();
  if (src === "songspk") return "MP3.pm";
  if (src === "pandujaat") return "Apple Music";
  if (src === "jiosaavn") return "JioSaavn";
  const via = String((s && s.via) || "").trim();
  if (via) return via;
  if (s && s.u) return "Various Sources";
  const url = String((s && s.url) || "");
  if (url.includes("saavncdn") || url.includes("jiosaavn")) return "JioSaavn";
  if (url.includes("mp3.pm")) return "MP3.pm";
  return "";
};
export const sourceKey = (s) => s && s.y ? "yt" : s && s.p ? "p" : s && s.src === "songspk" ? "sp" : s && (s.u || s.via) ? "uni" : "jio";
export const SOURCE_LABELS = { all: "All", jio: "JioSaavn", yt: "YT Music", uni: "Various Sources", p: "Apple Music", sp: "MP3.pm" };
let YT = false;                                  // true once the server shows a YT Music rail (= cookies are set): the YT Music button is shown
export const ytOn = () => YT;
export function sortByQuality(rows) {
  // official first, then source order JioSaavn, YT Music, unified, Pandujaat, MP3.pm; relevance only breaks ties inside a source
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
const Q = { songs: [], order: [], pos: -1, shuffle: false, repeat: "off", playing: false, errors: 0, auto: AUTO, seed: "", pending: null };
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
  Q.songs = songs.slice(); Q.shuffle = shuffle; Q.errors = 0;
  const first = shuffle ? Math.floor(Math.random() * songs.length) : index;
  Q.order = shuffle ? shuffled(songs.length, first) : [...songs.keys()];
  Q.pos = shuffle ? 0 : index;
  load(true);
}
function load(autoplay) {
  const s = cur();
  if (!s) return;
  audio.src = srcOf(s);
  if (autoplay) audio.play().catch(() => { Q.playing = false; emit(); });
  setSession(s); showMini(); emit(); fillAuto();
}
// Autoplay: when fewer than 2 songs are left, songs like the current one (same artist, JioSaavn + unified API) are added to the queue and shown there.
function fillAuto() {
  const s = cur();
  if (!s || !Q.auto || hooks.room || Q.repeat === "all" || Q.pending || Q.seed === s.id) return;
  if (Q.order.length - Q.pos - 1 >= 2) return;
  Q.seed = s.id;
  Q.pending = (async () => {
    try {
      const d = await api.music(`related?title=${encodeURIComponent(s.title)}&artist=${encodeURIComponent(s.artist || "")}`);
      const seen = new Set(Q.songs.map(dupKey));
      const add = (d.songs || []).filter((x) => { const k = dupKey(x); if (seen.has(k)) return false; seen.add(k); return true; }).slice(0, 15);
      add.forEach((x) => { Q.songs.push({ ...x, auto: true }); Q.order.push(Q.songs.length - 1); });
      if (add.length) emit();
    } catch {} finally { Q.pending = null; }
  })();
}
function setAuto() {
  Q.auto = !Q.auto; try { localStorage.setItem("ella.autoplay", Q.auto ? "1" : "0"); } catch {}
  if (Q.auto) { Q.seed = ""; fillAuto(); }
  CTX && CTX.toast(Q.auto ? "Autoplay on" : "Autoplay off"); emit();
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
function jump(pos) { Q.pos = pos; load(true); }
function setShuffle() {
  Q.shuffle = !Q.shuffle;
  const c = Q.order[Q.pos];
  Q.order = Q.shuffle ? shuffled(Q.songs.length, c) : [...Q.songs.keys()];
  Q.pos = Q.shuffle ? 0 : c; emit();
}
function setRepeat() { Q.repeat = Q.repeat === "off" ? "all" : Q.repeat === "all" ? "one" : "off"; emit(); }

audio.addEventListener("play", () => { Q.playing = true; emit(); });
audio.addEventListener("pause", () => { Q.playing = false; emit(); });
audio.addEventListener("playing", () => { Q.errors = 0; });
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
  const row = h("div", { class: "m-row" },
    h("button", { class: "m-row-main", onclick: () => { tg.haptic("light"); if (single) playList([s], 0); else playList(list, i); } },       // a search result plays alone, autoplay then adds similar songs
      art(s.image, "sm", s.title, s.imageFallback), h("span", { class: "m-meta" }, h("b", {}, s.title), h("small", {}, s.artist)), sourceOf(s) ? h("i", { class: "m-via", title: "Source" }, "✦ " + sourceOf(s)) : null,
      h("span", { class: "m-dur" }, s.duration ? fmt(s.duration) : "")),
    h("button", { class: "m-plus", "aria-label": "Add to queue", onclick: () => addToQueue(s) }, "+"));
  const sync = () => { const c = cur(); const on = !!c && c.id === s.id; row.classList.toggle("on", on); row.classList.toggle("paused", on && !Q.playing); const e = row.querySelector(".eq"); if (on && !e) row.querySelector(".m-row-main").insertBefore(bars(), row.querySelector(".m-dur")); if (!on && e) e.remove(); };
  sync(); subs.add(sync);
  new MutationObserver((_, o) => { if (!row.isConnected) { subs.delete(sync); o.disconnect(); } }).observe(document.body, { childList: true, subtree: true });
  return row;
}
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
  return h("button", { class: "m-card", onclick: () => { tg.haptic("light"); playList(list, i); } }, cover, h("b", {}, s.title), h("small", {}, s.artist),
    sourceOf(s) && sourceOf(s) !== "JioSaavn" ? h("i", { class: "m-via", title: "Source" }, "✦ " + sourceOf(s)) : null);
}
function collCard(c, ctx) {
  const sub = [c.track && c.track !== c.title ? c.track : c.subtitle || (c.kind === "album" || c.kind === "palbum" ? "Album" : "Playlist"), c.tracks ? `${c.tracks} songs` : ""].filter(Boolean).join(" · ");
  return h("button", { class: "m-card", onclick: () => openCollection(ctx, c) }, art(c.image, "md"), h("b", {}, c.title),
    h("small", {}, sub), c.via ? h("i", { class: "m-via", title: "Source" }, "✦ " + c.via) : null);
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
  function close() { if (closed) return; closed = true; el.remove(); ctx.popLayer(close); showMini(); }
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
}
const openCollection = (ctx, c) => openSongs(ctx, c.title, c.subtitle, c.image, () => api.music(`${c.kind}/${encodeURIComponent(c.id)}`));
const openCategory = (ctx, c) => openSongs(ctx, `${c.emoji} ${c.title}`, "", "", () => api.music(`category/${encodeURIComponent(c.id)}`));

// ------------------------------------------------------------------ the tab
export function renderListen(ctx) {
  CTX = ctx;
  const view = ctx.view, alive = ctx.alive;
  const results = h("div", {});
  const home = h("div", {}, skeleton(6));
  let timer = null, seq = 0;
  const revealObserver = "IntersectionObserver" in window ? new IntersectionObserver((entries) => {
    if (!alive()) { revealObserver.disconnect(); return; }
    entries.forEach(({ target, isIntersecting }) => {
      if (!target.isConnected) { revealObserver.unobserve(target); return; }
      if (isIntersecting) { target.classList.add("in-view"); revealObserver.unobserve(target); }
    });
  }, { threshold: 0.12, rootMargin: "0px 0px -24px 0px" }) : null;
  const watchReveal = (root) => {
    const targets = root.querySelectorAll(".m-intro,.m-chips,.m-hero-rail,.section,.m-card,.m-hc,.m-list .m-row,.m-hero");
    targets.forEach((el, i) => {
      el.classList.add("scroll-reveal");
      el.style.setProperty("--reveal-delay", `${(i % 7) * 42}ms`);
      if (revealObserver) revealObserver.observe(el);
      else el.classList.add("in-view");
    });
  };
  const input = h("input", { type: "search", placeholder: "Search songs, artists, albums", "aria-label": "Search music", enterkeyhint: "search", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
  const search = h("label", { class: "m-search" }, icon("search"), input);
  async function doSearch(q) {
    const my = ++seq;
    if (q.length < 2) { results.replaceChildren(); home.hidden = false; return; }
    home.hidden = true; results.replaceChildren(skeleton(6));
    try {
      const [s, p, a] = await Promise.all([api.music("search?type=songs&q=" + encodeURIComponent(q)), api.music("search?type=playlist&q=" + encodeURIComponent(q)).catch(() => ({ items: [] })), api.music("search?type=album&q=" + encodeURIComponent(q)).catch(() => ({ items: [] }))]);
      if (my !== seq || !alive()) return;
      const songs = sortByQuality(s.songs || []), albums = s.albums || [], cols = [...(a.items || []), ...(p.items || [])].filter((c) => c.kind !== "palbum");
      const srcKey = sourceKey;
      let src = "all";
      const list = h("div", { class: "m-list" });
      const chips = h("div", { class: "m-chips" });
      const paintSongs = () => {
        const shown = songs.filter((x) => src === "all" || srcKey(x) === src);
        const rows = shown.map((x) => [x, songs.indexOf(x)]);
        const top = rows.filter(([x]) => !officialRank(x) && qualityRank(x) <= 3);
        const rest = rows.filter(([x]) => officialRank(x) || qualityRank(x) > 3);
        const albumRows = src === "all" || src === "p" ? albums.map((c) => albumRow(c, ctx)) : [];
        list.replaceChildren(...top.map(([x, i]) => songRow(x, songs, i, true)), ...albumRows, ...rest.map(([x, i]) => songRow(x, songs, i, true)));
      };
      const counts = { all: songs.length, jio: 0, uni: 0, p: 0, yt: 0, sp: 0 };
      for (const x of songs) counts[srcKey(x)] = (counts[srcKey(x)] || 0) + 1;
      const drawChips = () => {
        chips.replaceChildren(...Object.entries(SOURCE_LABELS).filter(([k]) => k !== "yt" || counts.yt || YT).map(([k, label]) => h("button", { class: "m-chip" + (src === k ? " on" : ""), type: "button", onclick: () => { src = k; drawChips(); paintSongs(); } },
          label + (counts[k] ? " · " + counts[k] : ""))));
      };
      drawChips(); paintSongs();
      results.replaceChildren(
        h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Songs")), chips, list),
        cols.length ? h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Albums & playlists"), h("small", { class: "m-hint" }, "Tap for the full track list")), h("div", { class: "m-rail" }, cols.map((c) => collCard(c, ctx)))) : null,
        !songs.length && !albums.length && !cols.length ? h("div", { class: "state" }, h("h3", {}, "No results"), h("p", {}, "Check the spelling or try the artist's name.")) : null);
      watchReveal(results);
    } catch (e) { if (my === seq) results.replaceChildren(errorBox(nameOf(e), () => doSearch(q))); }
  }
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(() => doSearch(input.value.trim()), 350); });
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(timer); input.blur(); doSearch(input.value.trim()); } });

  // Solo = search + browse, Together = rooms (create / join / live). The last choice is remembered.
  const lsGet = () => { try { return localStorage.getItem("ella.lmode"); } catch { return null; } };
  let mode = hooks.together && lsGet() === "together" ? "together" : "solo";
  const solo = h("div", { class: "listen-solo" }, search, results, home), tog = h("div", {});
  const segBtn = (k, label) => h("button", { class: "lt-b", role: "tab", onclick: () => setMode(k) }, label);
  const bSolo = segBtn("solo", "🎧 Solo"), bTog = segBtn("together", "🎶 Music room");
  function setMode(k) {
    mode = k; try { localStorage.setItem("ella.lmode", k); } catch {}
    for (const [b, m] of [[bSolo, "solo"], [bTog, "together"]]) { b.classList.toggle("on", mode === m); b.setAttribute("aria-selected", String(mode === m)); }
    solo.hidden = mode !== "solo"; tog.hidden = mode !== "together";
    if (mode === "together") tog.replaceChildren(hooks.together(ctx));
    else tog.replaceChildren();
  }
  view.replaceChildren(
    h("div", { class: "m-head" }, h("div", {}, h("small", {}, (() => { const hr = new Date().getHours(); return hr < 5 ? "Late night vibes" : hr < 12 ? "Good morning" : hr < 17 ? "Good afternoon" : hr < 22 ? "Good evening" : "Late night vibes"; })()), h("h1", {}, "Listen")), h("div", { class: "m-note" }, "Free music, streamed")),
    hooks.together ? h("div", { class: "lt-seg", role: "tablist" }, bSolo, bTog) : null, solo, tog);
  setMode(mode);

  async function load() {
    home.replaceChildren(skeleton(6));
    try {
      const d = await api.music("home");
      if (!alive()) return;
      YT = d.rails.some((r) => r.id === "ytmusic");
      const lead = d.rails[0] ? d.rails[0].songs.filter((x) => x.image).slice(0, 6) : [];
      const heroCard = (x, i) => h("button", { class: "m-hc", onclick: () => { tg.haptic("light"); playList(lead, i); } },
        (() => { const bgEl = h("i", { class: "m-hc-bg" }); bgEl.style.backgroundImage = `url("${String(x.image).replace(/"/g, "%22")}")`; return bgEl; })(),
        art(x.image, "hc", x.title), h("span", { class: "m-hc-t" }, h("small", {}, "In the spotlight"), h("b", {}, x.title), h("em", {}, x.artist)), fab());
      home.replaceChildren(
        h("div", { class: "m-intro" },
          h("div", { class: "m-intro-copy" }, h("small", {}, "CURATED FOR YOUR MOOD"), h("h2", {}, "Find your next favorite."), h("p", {}, "Fresh sounds for wherever the moment takes you.")),
          h("span", { class: "m-intro-wave", "aria-hidden": "true" }, [...Array(9)].map(() => h("i", {}))),
        ),
        h("div", { class: "m-browse-label" }, h("span", {}, "Browse by mood"), h("span", {}, "A little bit of everything")),
        h("div", { class: "m-chips" }, d.categories.map((c) => h("button", { class: "m-chip", type: "button", onclick: () => openCategory(ctx, c) }, h("span", {}, c.emoji), c.title))),
        lead.length ? h("div", { class: "m-hero-rail" }, lead.map(heroCard)) : null,
        ...d.rails.map((r) => {
          const songs = r.songs;                      // already curated on the server: official songs, most played first
          const sec = h("section", { class: "section" });
          sec.append(
            h("div", { class: "sec-head" }, h("h2", {}, `${r.emoji} ${r.title}`), r.seeAll === false ? null : h("button", { class: "more", onclick: () => openCategory(ctx, r) }, "See all")),
            h("div", { class: "m-rail" }, songs.map((s, i) => songCard(s, songs, i))));
          return sec;
        }),
        d.playlists.length ? h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "💿 Playlists")), h("div", { class: "m-rail" }, d.playlists.map((c) => collCard(c, ctx)))) : null,
        d.albums.length ? h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "🆕 New albums")), h("div", { class: "m-rail" }, d.albums.map((c) => collCard(c, ctx)))) : null);
      watchReveal(home);
    } catch (e) { if (alive()) home.replaceChildren(errorBox(nameOf(e), load)); }
  }
  load();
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

// ------------------------------------------------------------------ full player
function openFull(ctx) {
  if (fullOpen || !cur()) return;
  let closed = false, drag = false, showQueue = false, showLyr = false, lyr = null, lyrFor = "", lyrIdx = -2;
  const bg = h("div", { class: "fp-bg" });
  const cover = h("div", { class: "fp-cover" });
  const title = h("h2", {}), artist = h("p", {});
  const seek = h("input", { type: "range", min: "0", max: "1000", value: "0", class: "fp-seek", "aria-label": "Seek" });
  const t0 = h("span", {}, "0:00"), t1 = h("span", {}, "0:00");
  const mk = (label, fn, cls = "") => h("button", { class: "fp-btn " + cls, "aria-label": label, onclick: fn });
  const bShuf = mk("Shuffle", setShuffle), bPrev = mk("Previous", prev), bPlay = mk("Play / pause", toggle, "big"), bNext = mk("Next", () => next(false)), bRep = mk("Repeat", setRepeat);
  bShuf.replaceChildren(icon("shuffle")); bPrev.replaceChildren(icon("previous")); bNext.replaceChildren(icon("next"));
  const queueBtn = h("button", { class: "ib", "aria-label": "Queue", onclick: () => { showQueue = !showQueue; paint(); } }, icon("queue"));
  const queueEl = h("div", { class: "fp-queue", hidden: true });
  const lyrEl = h("div", { class: "fp-lyrics", hidden: true, "aria-live": "off" });
  const bLyr = h("button", { class: "fp-pill", "aria-pressed": "false", onclick: () => { showLyr = !showLyr; paint(); if (showLyr) loadLyrics(); } }, "Lyrics");
  const main = h("div", { class: "fp-main" }, cover, h("div", { class: "fp-info" }, title, artist), lyrEl,
    h("div", { class: "fp-seekrow" }, t0, seek, t1), h("div", { class: "fp-ctrl" }, bShuf, bPrev, bPlay, bNext, bRep), bLyr);
  const el = h("div", { class: "player fp", role: "dialog", "aria-modal": "true", "aria-label": "Now playing" },
    bg, h("div", { class: "p-bar" }, h("button", { class: "back", onclick: close }, icon("back"), "Close"), h("div", { class: "p-title" }, "Now playing"), queueBtn), main, queueEl);
  function paint() {
    const s = cur(); if (!s) { close(); return; }
    title.textContent = s.title; artist.textContent = s.artist + (sourceOf(s) ? " · " + sourceOf(s) : "");
    if (cover.dataset.id !== s.id) {
      cover.dataset.id = s.id; cover.replaceChildren(art(s.image, "xl", s.title, s.imageFallback));
      bg.style.backgroundImage = s.image ? `url("${s.image}")` : "none";
    }
    cover.classList.toggle("spin", Q.playing);
    bPlay.replaceChildren(Q.playing ? icon("pause") : icon("play"));
    bShuf.classList.toggle("on", Q.shuffle);
    bShuf.setAttribute("aria-pressed", String(Q.shuffle));
    bRep.replaceChildren(icon("repeat"), ...(Q.repeat === "one" ? [h("sup", {}, "1")] : []));
    bRep.setAttribute("aria-label", Q.repeat === "off" ? "Repeat off" : Q.repeat === "one" ? "Repeat one" : "Repeat all");
    bRep.classList.toggle("on", Q.repeat !== "off");
    queueBtn.setAttribute("aria-expanded", String(showQueue));
    main.hidden = showQueue; queueEl.hidden = !showQueue;
    cover.hidden = showLyr; bLyr.setAttribute("aria-pressed", String(showLyr)); bLyr.classList.toggle("on", showLyr);
    lyrEl.hidden = !showLyr; main.classList.toggle("with-lyrics", showLyr);
    if (showLyr && lyrFor !== s.id) loadLyrics();
    if (showQueue) {
      const rows = [];
      Q.order.forEach((idx, p) => {
        const q = Q.songs[idx];
        if (q.auto && !(Q.songs[Q.order[p - 1]] || {}).auto) rows.push(h("div", { class: "q-sep" }, "Autoplay · similar songs"));
        rows.push(h("button", { class: "q-row" + (p === Q.pos ? " on" : ""), onclick: () => jump(p) }, art(q.image, "sm", q.title, q.imageFallback), h("span", { class: "m-meta" }, h("b", {}, q.title), h("small", {}, q.artist)), sourceOf(q) ? h("i", { class: "m-via", title: "Source" }, "✦ " + sourceOf(q)) : null, p === Q.pos ? bars() : h("span", { class: "m-dur" }, q.duration ? fmt(q.duration) : "")));
      });
      queueEl.replaceChildren(h("div", { class: "q-head" }, h("h3", {}, "Up next"), h("button", { class: "fp-pill" + (Q.auto ? " on" : ""), "aria-pressed": String(Q.auto), onclick: setAuto }, Q.auto ? "Autoplay on" : "Autoplay off")), ...rows,
        Q.pending ? h("div", { class: "fp-lyr-note" }, "Finding similar songs…") : null);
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
  };
  seek.addEventListener("pointerdown", () => { drag = true; });
  seek.addEventListener("input", () => { const d = audio.duration || (cur() && cur().duration) || 0; t0.textContent = fmt((seek.value / 1000) * d); });
  seek.addEventListener("change", () => { const d = audio.duration || (cur() && cur().duration) || 0; if (d) audio.currentTime = (seek.value / 1000) * d; drag = false; });
  audio.addEventListener("timeupdate", tick); audio.addEventListener("loadedmetadata", tick);
  subs.add(paint);
  function close() {
    if (closed) return; closed = true; fullOpen = null; subs.delete(paint);
    audio.removeEventListener("timeupdate", tick); audio.removeEventListener("loadedmetadata", tick);
    el.remove(); ctx.popLayer(close); showMini();
  }
  fullOpen = close;
  document.querySelector("#overlay-root").append(el); ctx.pushLayer(close); showMini(); paint(); tick();
}
