// Music library: liked songs, playlists and listening history, saved on the server (ella_server/library.py).
// music.js hands over its own helpers with `setDeps` (no import of music.js here, so the cache-busting ?v= number stays in ONE place).
import { h, icon } from "./dom.js?v=5";
import { tg } from "./tg.js";
import { api, ApiError } from "./api.js";

const L = { likes: [], recent: [], playlists: [], loaded: false };
const subs = new Set();
let D = null, pending = null;
export const setDeps = (d) => { D = d; };
export const onLibrary = (fn) => { subs.add(fn); return () => subs.delete(fn); };
const emit = () => subs.forEach((f) => { try { f(); } catch {} });
const say = (m) => D && D.toast && D.toast(m);
const nameOf = (e) => (e instanceof ApiError ? (e.code === "network" ? "No connection. Check your internet." : e.message) : "Something went wrong.");
const strip = ({ auto, by, ...s }) => s;

export function loadLibrary(force = false) {
  if (L.loaded && !force) return Promise.resolve(L);
  if (!pending) pending = api.lib("GET", "").then((d) => {
    L.likes = d.likes || []; L.recent = d.recent || []; L.playlists = d.playlists || []; L.loaded = true; emit(); return L;
  }).finally(() => { pending = null; });
  return pending;
}
export const library = () => L;
export const isLiked = (s) => !!s && L.likes.some((x) => x.id === s.id);

export async function toggleLike(s) {
  if (!s) return false;
  const on = !isLiked(s);
  const before = L.likes;
  L.likes = on ? [strip(s), ...before] : before.filter((x) => x.id !== s.id);
  emit(); tg.haptic("light");
  try {
    await api.lib(on ? "PUT" : "DELETE", "/likes", on ? { song: strip(s) } : { id: s.id });
    say(on ? "Added to Liked Songs" : "Removed from Liked Songs");
  } catch (e) { L.likes = before; emit(); say(nameOf(e)); }
  return on;
}

// Every song that starts playing is remembered on the server (newest first, 100 kept).
const sent = new Map();
export function recordPlay(s) {
  if (!s || !s.id || (sent.get(s.id) || 0) > Date.now() - 30000) return;
  sent.set(s.id, Date.now());
  L.recent = [strip(s), ...L.recent.filter((x) => x.id !== s.id)].slice(0, 100);
  emit();
  api.lib("POST", "/history", { song: strip(s) }).catch(() => {});
}

// ------------------------------------------------------------------ bottom sheet
function sheet(titleNode, build) {
  const scrim = h("div", { class: "lb-scrim" });
  const el = h("div", { class: "lb-sheet", role: "dialog", "aria-modal": "true" }, h("div", { class: "lb-grab" }), titleNode);
  let closed = false;
  const close = () => {
    if (closed) return; closed = true;
    el.classList.add("out"); scrim.classList.add("out");
    setTimeout(() => { el.remove(); scrim.remove(); D.popLayer(close); }, 220);
  };
  scrim.addEventListener("click", close);
  const root = document.querySelector("#overlay-root");
  root.append(scrim, el); D.pushLayer(close);
  build(el, close);
  return close;
}
const action = (ic, label, fn, on) => h("button", { class: "lb-act" + (on ? " on" : ""), type: "button", onclick: fn }, icon(ic), h("span", {}, label));

export function songMenu(s) {
  const head = h("div", { class: "lb-song" }, D.art(s.image, "sm", s.title, s.imageFallback), h("span", { class: "m-meta" }, h("b", {}, s.title), h("small", {}, s.artist)));
  sheet(head, (el, close) => {
    const likeBtn = action("heart", "", async () => { const willLike = !isLiked(s); if (willLike && D && D.spawnBurst) D.spawnBurst(likeBtn); await toggleLike(s); paint(); }, false);
    const paint = () => { const on = isLiked(s); likeBtn.classList.toggle("on", on); likeBtn.lastChild.textContent = on ? "Remove from Liked Songs" : "Add to Liked Songs"; };
    paint();
    el.append(likeBtn,
      action("queue", "Add to playlist", () => { close(); setTimeout(() => playlistPicker(s), 240); }),
      action("play", "Play next", () => { D.playNext(s); close(); }),
      action("clock", "Add to queue", () => { D.addToQueue(s); close(); }));
  });
}

function nameBox(placeholder, value, okLabel, onOk) {
  const input = h("input", { class: "lb-input", type: "text", maxlength: "60", placeholder, value: value || "", autocomplete: "off", enterkeyhint: "done" });
  const go = () => { const v = input.value.trim(); if (v) onOk(v); };
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
  return { input, row: h("div", { class: "lb-name" }, input, h("button", { class: "lb-ok", type: "button", onclick: go }, okLabel)) };
}

export function confirmSheet(title, text, okLabel, onOk) {
  sheet(h("h3", { class: "lb-title" }, title), (el, close) => {
    el.append(h("p", { class: "lb-note" }, text),
      h("button", { class: "lb-ok wide", type: "button", onclick: () => { close(); onOk(); } }, okLabel),
      h("button", { class: "lb-cancel", type: "button", onclick: close }, "Cancel"));
  });
}

export function playlistPicker(s) {
  sheet(h("h3", { class: "lb-title" }, "Add to playlist"), (el, close) => {
    const list = h("div", { class: "lb-pl" });
    const paint = () => {
      list.replaceChildren(...L.playlists.map((p) => h("button", { class: "lb-act", type: "button", onclick: async () => {
        try {
          const r = await api.lib("POST", `/playlists/${p.id}/songs`, { song: strip(s) });
          say(r.duplicate ? "Already in " + p.name : "Added to " + p.name); close(); loadLibrary(true).catch(() => {});
        } catch (e) { say(nameOf(e)); }
      } }, plCover(p, "xs"), h("span", {}, p.name), h("small", {}, p.count + (p.count === 1 ? " song" : " songs")))));
    };
    const nb = nameBox("New playlist name", "", "Create", async (name) => {
      try { const r = await api.lib("POST", "/playlists", { name, song: strip(s) }); say("Added to " + r.name); close(); loadLibrary(true).catch(() => {}); }
      catch (e) { say(nameOf(e)); }
    });
    el.append(nb.row, list);
    loadLibrary().then(paint).catch(() => {}); paint();
  });
}

function plCover(p, size = "md") {
  const imgs = (p.covers || []).slice(0, 4);
  const box = h("div", { class: "lb-cover " + size + (imgs.length < 4 ? " one" : "") });
  if (!imgs.length) { box.append(h("span", { class: "lb-ph" }, icon("queue"))); return box; }
  for (const src of (imgs.length < 4 ? imgs.slice(0, 1) : imgs)) box.append(D.art(src, ""));
  return box;
}

// ------------------------------------------------------------------ the Library page
const row = (ic, cls, label, sub, fn) => h("button", { class: "lb-row", type: "button", onclick: () => { tg.haptic("light"); fn(); } },
  h("span", { class: "lb-ic " + cls }, icon(ic)), h("span", { class: "m-meta" }, h("b", {}, label), h("small", {}, sub)), h("span", { class: "lb-go" }, "›"));

export function renderLibrary(ctx) {
  const root = h("div", { class: "lb-page" });
  const paint = () => {
    const likes = L.likes.length, recent = L.recent.length;
    root.replaceChildren(...[
      h("div", { class: "lb-top" },
        h("button", { class: "lb-new", type: "button", onclick: () => newPlaylist() }, icon("close", "plus"), "New playlist"),
        h("button", { class: "lb-new ghost", type: "button", onclick: () => backupSheet() }, icon("refresh"), "Backup")),
      row("heart", "pink", "Liked Songs", likes + (likes === 1 ? " song" : " songs"), openLiked),
      row("clock", "red", "Recently Played", recent ? recent + " songs" : "Nothing yet", openRecent),
      h("div", { class: "sec-head" }, h("h2", {}, "Playlists")),
      L.playlists.length
        ? h("div", { class: "lb-grid" }, L.playlists.map((p) => h("button", { class: "lb-pcard", type: "button", onclick: () => { tg.haptic("light"); openPlaylist(p.id, p.name); } },
            plCover(p, "lg"), h("b", {}, p.name), h("small", {}, p.count + (p.count === 1 ? " song" : " songs")))))
        : h("div", { class: "lb-empty" }, icon("queue"), h("b", {}, "Make your first playlist"), h("small", {}, "Tap New playlist, or use ⋯ on any song to add it to one.")),
      recent ? h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Recently played")),
        h("div", { class: "m-rail" }, L.recent.slice(0, 12).map((s, i) => D.songCard(s, L.recent, i)))) : null].filter(Boolean));
  };
  const off = onLibrary(() => { if (!root.isConnected) { off(); return; } paint(); });
  paint();
  loadLibrary(true).catch((e) => say(nameOf(e)));
  return root;
}

function newPlaylist() {
  sheet(h("h3", { class: "lb-title" }, "New playlist"), (el, close) => {
    const nb = nameBox("Playlist name", "", "Create", async (name) => {
      try { const r = await api.lib("POST", "/playlists", { name }); close(); await loadLibrary(true); openPlaylist(r.id, r.name); }
      catch (e) { say(nameOf(e)); }
    });
    el.append(nb.row); setTimeout(() => nb.input.focus(), 260);
  });
}

function songsPage(title, getSongs, { empty, removable, onRemove, tone = "violet", kind = "Playlist" } = {}) {
  let repaint = () => {};
  const cur = { title };
  const ov = D.overlay(title, (body) => {
    const paint = () => {
      const songs = getSongs();
      if (!songs.length) { body.replaceChildren(h("div", { class: "lb-hero " + tone }, h("small", {}, kind), h("h1", {}, cur.title), h("p", {}, "No songs yet")), h("div", { class: "state" }, h("h3", {}, "Nothing here yet"), h("p", {}, empty || ""))); return; }
      const list = h("div", { class: "m-list" }, songs.map((s, i) => {
        const r = D.songRow(s, songs, i);
        if (removable) r.append(h("button", { class: "m-plus", type: "button", "aria-label": "Remove", onclick: async () => { await onRemove(s); paint(); } }, icon("close")));
        return r;
      }));
      body.replaceChildren(h("div", { class: "lb-hero " + tone }, h("small", {}, kind), h("h1", {}, cur.title),
        h("p", {}, songs.length + (songs.length === 1 ? " song" : " songs")), D.playBar(() => getSongs())), list);
    };
    paint(); repaint = paint;
    const off = onLibrary(() => { if (!body.isConnected) { off(); return; } paint(); });
  });
  ov.repaint = () => repaint();
  ov.setTitle = (t) => { cur.title = t; ov.el.querySelector(".p-title").textContent = t; repaint(); };
  ov.el.classList.add("collapse-title");
  return ov;
}
const openLiked = () => songsPage("Liked Songs", () => L.likes, { empty: "Tap the heart on a song to keep it here.", tone: "pink", kind: "Your collection" });
const openRecent = () => songsPage("Recently Played", () => L.recent, { empty: "Songs you play show up here.", tone: "red", kind: "Your history" });

async function openPlaylist(id, name) {
  let songs = [], title = name;
  const ov = songsPage(title, () => songs, {
    empty: "Use ⋯ on any song and choose Add to playlist.", removable: true,
    onRemove: async (s) => { try { await api.lib("DELETE", `/playlists/${id}/songs`, { id: s.id }); songs = songs.filter((x) => x.id !== s.id); loadLibrary(true).catch(() => {}); } catch (e) { say(nameOf(e)); } },
  });
  const bar = ov.el.querySelector(".p-bar");
  const more = h("button", { class: "ib", type: "button", "aria-label": "Playlist options", onclick: () => manage() }, "⋯");
  bar.append(more);
  try { const d = await api.lib("GET", `/playlists/${id}`); songs = d.songs || []; title = d.name; ov.setTitle(title); } catch (e) { say(nameOf(e)); }
  function manage() {
    sheet(h("h3", { class: "lb-title" }, title), (el, close) => {
      const nb = nameBox("Rename playlist", title, "Save", async (n) => {
        try { await api.lib("PATCH", `/playlists/${id}`, { name: n }); title = n; ov.setTitle(n); close(); loadLibrary(true).catch(() => {}); }
        catch (e) { say(nameOf(e)); }
      });
      el.append(nb.row, action("close", "Delete playlist", async () => {
        try { await api.lib("DELETE", `/playlists/${id}`); close(); ov.close(); loadLibrary(true).catch(() => {}); say("Playlist deleted"); } catch (e) { say(nameOf(e)); }
      }));
    });
  }
}

function backupSheet() {
  sheet(h("h3", { class: "lb-title" }, "Backup"), (el, close) => {
    const file = h("input", { type: "file", accept: "application/json,.json", hidden: true });
    file.addEventListener("change", async () => {
      const f = file.files && file.files[0]; if (!f) return;
      try {
        const r = await api.lib("POST", "/restore", JSON.parse(await f.text()));
        say(`Restored ${r.likes} liked, ${r.playlists} playlists`); close(); loadLibrary(true).catch(() => {});
      } catch (e) { say(e instanceof SyntaxError ? "That is not a backup file." : nameOf(e)); }
    });
    el.append(
      h("p", { class: "lb-note" }, "Your liked songs and playlists are saved on Ella's server. Download a copy any time, or load one back (it is merged, nothing is deleted)."),
      action("share", "Download backup", async () => {
        try {
          const d = await api.lib("GET", "/backup");
          const a = h("a", { href: URL.createObjectURL(new Blob([JSON.stringify(d)], { type: "application/json" })), download: "ella-music-backup.json" });
          document.body.append(a); a.click(); setTimeout(() => { URL.revokeObjectURL(a.href); a.remove(); }, 500); say("Backup downloaded");
        } catch (e) { say(nameOf(e)); }
      }),
      action("refresh", "Restore from a backup file", () => file.click()),
      action("queue", "Import a list of songs", () => { close(); setTimeout(importSheet, 240); }), file);
  });
}

// "Title - Artist" per line (up to 30): every line is searched and the best match goes into a new playlist
function importSheet() {
  sheet(h("h3", { class: "lb-title" }, "Import songs"), (el, close) => {
    const name = h("input", { class: "lb-input", type: "text", maxlength: "60", placeholder: "Playlist name", autocomplete: "off" });
    const box = h("textarea", { class: "lb-input lb-area", rows: "7", placeholder: "Kesariya - Arijit Singh\nApna Bana Le\nTum Hi Ho", "aria-label": "Songs, one per line" });
    const go = h("button", { class: "lb-ok wide", type: "button" }, "Import");
    go.addEventListener("click", async () => {
      const lines = box.value.split("\n").map((x) => x.trim()).filter(Boolean);
      if (!lines.length) { say("Write one song per line."); return; }
      go.disabled = true; go.textContent = "Searching…";
      try {
        const r = await api.lib("POST", "/playlists/import", { name: name.value.trim(), lines });
        say(`Added ${r.added} songs` + (r.missed ? `, ${r.missed} not found` : "")); close(); await loadLibrary(true); openPlaylist(r.id, r.name);
      } catch (e) { say(nameOf(e)); go.disabled = false; go.textContent = "Import"; }
    });
    el.append(h("p", { class: "lb-note" }, "One song per line, like Title - Artist. Up to 30 songs."), name, box, go);
  });
}
