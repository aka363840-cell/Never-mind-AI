// Bedroom: listen together. One WebSocket per room; the server owns the queue / play state / position and every phone follows it.
// Uses the shared <audio> element from music.js (music.js stops its own queue logic while a room is open).
import { h, icon } from "./dom.js?v=5";
import { tg } from "./tg.js";
import { call, getToken, login, ApiError } from "./api.js";
import { API_BASE } from "./config.js";
import { audio, hooks, art, fmt, srcOf, sourceOf, spawnBurst } from "./music.js?v=60";

const W = () => window.Telegram && window.Telegram.WebApp;
const errText = (e) => (e instanceof ApiError ? (e.code === "network" ? "No connection. Check your internet." : e.message) : "Something went wrong.");

export function bedroomParam() {
  const sp = (W() && W().initDataUnsafe && W().initDataUnsafe.start_param) || new URLSearchParams(location.search).get("br") || "";
  const m = /^br_([A-Z2-9]{6}|G\d{5,16})$/.exec(sp);
  if (!m) return null;
  return m[1].startsWith("G") ? { group: m[1].slice(1) } : { code: m[1] };
}

function overlay(ctx, titleText, build, keep = false) {
  // keep: Back / the app's back button / switching tab only MINIMIZE this page (it keeps running); `close` really closes it
  let closed = false, onClose = null, min = false;
  const body = h("div", { class: "m-ov-body" });
  const layer = () => (keep ? minimize() : close());
  const el = h("div", { class: "player m-ov", role: "dialog", "aria-modal": "true", "aria-label": titleText },
    h("div", { class: "p-bar" }, h("button", { class: "back", onclick: layer }, icon("back"), keep ? "Minimize" : "Back"), h("div", { class: "p-title" }, titleText)), body);
  function close() { if (closed) return; closed = true; ctx.popLayer(layer); el.classList.add("is-closing"); setTimeout(() => { el.remove(); if (onClose) onClose(); }, 210); }
  function minimize() { if (closed || min) return; min = true; ctx.popLayer(layer); el.classList.add("is-min"); if (keep) keep.onMin && keep.onMin(true); }
  function restore() { if (closed || !min) return; min = false; el.classList.remove("is-min"); ctx.pushLayer(layer); if (keep) keep.onMin && keep.onMin(false); }
  document.querySelector("#overlay-root").append(el); ctx.pushLayer(layer);
  build(body, close, (f) => { onClose = f; }, { minimize, restore, isMin: () => min });
  return { el, body, close, minimize, restore };
}

let activeRoom = null;                                                // the music room this phone is in (it keeps running while minimized)
function inRoomAlready(ctx, code) {
  if (!activeRoom) return false;
  activeRoom.restore();
  if (!code || code !== activeRoom.code) ctx.toast("You are in a music room already. Leave it first.");
  return true;
}

// ------------------------------------------------------------------ Listen tab -> "Together": create / join / live rooms
export function togetherHub(ctx) {
  const list = h("div", { class: "br-list" });
  const codeIn = h("input", { type: "text", placeholder: "Room code", maxlength: "6", autocomplete: "off", autocapitalize: "characters", spellcheck: "false", "aria-label": "Room code" });
  const create = async () => {
    if (inRoomAlready(ctx)) return;
    try { const r = await call("POST", "/api/bedroom/rooms", {}); openBedroom(ctx, { code: r.code, link: r.link, fresh: true }); }
    catch (e) { ctx.toast(errText(e)); }
  };
  const join = () => { const c = codeIn.value.trim().toUpperCase(); if (!/^[A-Z2-9]{6}$/.test(c)) { ctx.toast("Room codes have 6 letters or numbers."); return; } openBedroom(ctx, { code: c }); };
  codeIn.addEventListener("keydown", (e) => { if (e.key === "Enter") join(); });
  const el = h("div", { class: "br-hub" },
    h("div", { class: "m-hero br-hero" }, h("div", { class: "br-ico big" }, icon("listen")), h("div", {}, h("h2", {}, "Listen together"), h("p", {}, "Same song, same second, with live chat and reactions. Share the invite link."))),
    h("div", { class: "m-actions" }, h("button", { class: "m-play", onclick: () => { tg.haptic("light"); create(); } }, "＋ Create room")),
    h("div", { class: "br-joinrow" }, h("label", { class: "m-search" }, codeIn), h("button", { class: "m-shuf", onclick: join }, "Join")),
    h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Live now")), list));
  let timer = null;
  async function refresh() {
    if (!el.isConnected && timer) { clearInterval(timer); return; }
    try {
      const d = await call("GET", "/api/bedroom/rooms");
      const rooms = d.rooms || [];
      list.replaceChildren(...(rooms.length ? rooms.map((r, i) => { const c = roomCard(ctx, r, (code) => openBedroom(ctx, { code })); c.style.setProperty("--st", String(Math.min(i, 8))); return c; }) :
        [h("div", { class: "state" }, h("h3", {}, "No room is live"), h("p", {}, "Create one and share the invite link with your friends."))]));
    } catch (e) { if (!list.children.length) list.replaceChildren(h("div", { class: "state" }, h("p", {}, errText(e)))); }
  }
  refresh(); timer = setInterval(refresh, 5000);
  const again = () => { if (el.isConnected) refresh(); else window.removeEventListener("ella:room-left", again); };
  window.addEventListener("ella:room-left", again);                      // a room was just closed / left: the list updates at once
  return el;
}

function faces(members) {
  return h("div", { class: "br-faces" }, members.slice(0, 5).map((m) => {
    const box = h("span", { class: "br-face", title: m.name }, (m.name || "?").charAt(0).toUpperCase());
    if (m.photo) { const img = h("img", { src: m.photo, alt: "", referrerpolicy: "no-referrer", decoding: "async" }); img.addEventListener("error", () => img.remove()); box.append(img); }
    return box;
  }));
}

function roomCard(ctx, r, join) {
  const names = r.members.map((m) => m.name).slice(0, 4).join(", ") + (r.online > 4 ? ` +${r.online - 4}` : "");
  return h("div", { class: "br-card" },
    h("div", { class: "br-top" }, h("b", {}, (r.group ? "👥 " : "") + r.title), h("span", { class: "br-live" }, h("i", {}), `${r.online} listening`)),
    h("div", { class: "br-now" }, r.song ? [art(r.song.image, "xs", r.song.title, r.song.imageFallback), h("span", { class: "m-meta" }, h("b", {}, r.song.title), h("small", {}, r.song.artist)), r.playing ? h("span", { class: "br-eq", "aria-label": "Playing" }, h("i"), h("i"), h("i"), h("i")) : h("small", {}, "⏸")] : h("small", {}, "Queue is empty")),
    h("div", { class: "br-who" }, faces(r.members), h("small", {}, names + (r.host_name ? " · host " + r.host_name : ""))),
    h("button", { class: "m-play br-join", onclick: () => { tg.haptic("light"); join(r.code); } }, "Join"));
}

// ------------------------------------------------------------------ the room
const EMOJI = ["💎", "👑", "❤️", "🔥", "😂", "😮", "🎶", "😍"];
// Solo player -> "Listen together": create a room that starts with the songs of the queue
hooks.startRoom = async (ctx, songs) => {
  if (inRoomAlready(ctx)) return;
  try { const r = await call("POST", "/api/bedroom/rooms", {}); openBedroom(ctx, { code: r.code, link: r.link, fresh: true, seed: songs }); }
  catch (e) { ctx.toast(errText(e)); }
};

export async function openBedroom(ctx, opt) {
  let code = opt.code, link = opt.link || "";
  if (!getToken()) { try { await login(); } catch {} }
  if (opt.group) {
    try { const r = await call("POST", "/api/bedroom/rooms", { group: opt.group }); code = r.code; link = r.link; } catch (e) { ctx.toast(errText(e)); return; }
  } else if (!link) {
    try { link = (await call("GET", "/api/bedroom/rooms/" + code)).link || ""; } catch (e) { ctx.toast(e instanceof ApiError && e.status === 404 ? "This music room is closed." : errText(e)); return; }
  }
  if (inRoomAlready(ctx, code)) return;
  const miniKeep = { onMin: (m) => { if (roomMini) { roomMini.hidden = !m; document.body.classList.toggle("has-mini", m); } } };
  let roomMini = null;
  overlay(ctx, "💎 Music room", (body, close, setOnClose, ovApi) => {
    activeRoom = { code, restore: () => ovApi.restore() };
    // the little bar that stays on every tab while the room is minimized
    const miniArt = h("span", { class: "mini-art" }), miniT = h("b", {}), miniS = h("small", {});
    const miniPlay = h("button", { class: "ib", type: "button", "aria-label": "Play / pause", onclick: (e) => { e.stopPropagation(); ctl({ t: room && room.playing ? "pause" : "play" })(); } }, icon("play"));
    roomMini = h("div", { class: "mini room-mini", hidden: true }, h("div", { class: "mini-bar" }),
      h("div", { class: "mini-main", role: "button", tabindex: "0", "aria-label": "Open music room", onclick: () => { tg.haptic("light"); ovApi.restore(); } }, miniArt, h("span", { class: "m-meta" }, miniT, miniS), miniPlay));
    document.body.append(roomMini);
    let miniImg = "";
    const paintMini = () => {
      if (!room) return;
      const c = cur();
      miniT.textContent = c ? c.title : "Music room"; miniS.textContent = `💎 ${room.title || "Music room"} · ${room.members.length} listening`;
      const img = (c && c.image) || "";
      if (img !== miniImg) { miniImg = img; miniArt.replaceChildren(art(img, "xs", (c && c.title) || "")); }
      miniPlay.replaceChildren(room.playing ? icon("pause") : icon("play"));
    };
    let ws = null, room = null, off = 0, bestRtt = 1e9, stopped = false, retry = 0, hbt = null, driftT = null, lastSrc = "", lastIdx = -2, me = null, tab = "queue";
    let qSig = "", mSig = "", unread = 0, feed = [], lyr = null, lyrFor = "", lyrIdx = -2, tickT = null, rafT = 0;
    hooks.room = true;
    audio.pause();
    const target = () => room ? room.pos + (room.playing ? (Date.now() + off - room.at) / 1000 : 0) : 0;
    const send = (m) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); };
    const cur = () => (room && room.idx >= 0 ? room.queue[room.idx] : null);
    const isHost = () => room && me != null && room.host === me;
    const canCtl = () => !!room && (room.control === "all" || isHost());
    const canAdd = () => !!room && (room.adds === "all" || isHost());
    // a control the host has locked: nothing is sent, the person is told why
    const ctl = (m) => () => { if (!canCtl()) { ctx.toast("The host locked the controls."); return; } tg.haptic("light"); send(m); };

    // ---- UI skeleton
    const bg = h("div", { class: "br-bg" });
    const fx = h("div", { class: "br-fx", "aria-hidden": "true" });
    const title = h("h2", {}), sub = h("p", {});
    const cover = h("div", { class: "br-cover" });
    const sTitle = h("b", {}), sArtist = h("small", {});
    const ticker = h("div", { class: "br-ticker", "aria-live": "polite" });
    const seek = h("input", { type: "range", min: "0", max: "1000", value: "0", class: "fp-seek", "aria-label": "Seek" });
    const t0 = h("span", {}, "0:00"), t1 = h("span", {}, "0:00");
    const bPlay = h("button", { class: "fp-btn big", "aria-label": "Play / pause", onclick: () => ctl({ t: room && room.playing ? "pause" : "play" })() });
    const bPrev = h("button", { class: "fp-btn", "aria-label": "Previous", onclick: ctl({ t: "prev" }) }, icon("previous"));
    const bNext = h("button", { class: "fp-btn", "aria-label": "Next", onclick: ctl({ t: "next" }) }, icon("next"));
    const bShuf = h("button", { class: "fp-btn sm", "aria-label": "Shuffle", onclick: ctl({ t: "shuffle" }) }, icon("shuffle"));
    const bRep = h("button", { class: "fp-btn sm", "aria-label": "Repeat", onclick: () => ctl({ t: "repeat", v: { off: "all", all: "one", one: "off" }[room.repeat] })() }, icon("repeat"));
    const status = h("div", { class: "br-status", hidden: true });
    const tapBtn = h("button", { class: "m-play br-tap", hidden: true, onclick: () => { tapBtn.hidden = true; applyAudio(true); } }, "🔊 Tap to hear the room");
    const lock = h("div", { class: "br-lock", hidden: true }, "🔒 Only the host controls playback");
    const reacts = h("div", { class: "br-reacts" }, EMOJI.map((e) => {
      const btn = h("button", { "aria-label": "React " + e, onclick: () => { tg.haptic("light"); send({ t: "react", e }); float(e, "me"); spawnBurst(btn, [e, "✨", e, "✦", e]); } }, e);
      return btn;
    }));
    const members = h("div", { class: "br-members" });
    const panel = h("div", { class: "br-panel" });
    const tabs = h("div", { class: "m-chips br-tabs" });
    const rules = h("div", { class: "br-rules", hidden: true });
    let drag = false;
    seek.addEventListener("pointerdown", () => { drag = true; });
    seek.addEventListener("input", () => { const d = (cur() && cur().duration) || audio.duration || 0; t0.textContent = fmt((seek.value / 1000) * d); seek.style.setProperty("--p", seek.value / 10 + "%"); });
    seek.addEventListener("change", () => {
      const d = (cur() && cur().duration) || audio.duration || 0; drag = false;
      if (!canCtl()) { ctx.toast("The host locked the controls."); tick(); return; }
      if (d) send({ t: "seek", pos: (seek.value / 1000) * d });
    });

    // Invite = copy the room link only (no share picker); whoever opens the link lands straight in this room
    const copyText = async (url) => {
      try { await navigator.clipboard.writeText(url); return true; } catch {}
      try {
        const t = document.createElement("textarea");
        t.value = url; t.setAttribute("readonly", ""); t.style.cssText = "position:fixed;top:0;left:0;opacity:0;font-size:16px";
        document.body.append(t); t.focus(); t.select(); t.setSelectionRange(0, url.length);
        const ok = document.execCommand("copy"); t.remove(); return ok;
      } catch { return false; }
    };
    const invite = async () => {
      const url = link || code;
      tg.haptic("light");
      if (await copyText(url)) { ctx.toast("Invite link copied. Send it to anyone."); return; }
      // the phone refused to copy: show the link so it can be long-pressed and copied by hand
      const input = h("input", { type: "text", value: url, readonly: "", "aria-label": "Invite link" });
      const sheet = h("div", { class: "br-linkbox", onclick: (e) => { if (e.target === sheet) sheet.remove(); } },
        h("div", {}, h("b", {}, "Invite link"), h("p", {}, "Press and hold the link, choose Copy, then send it."), input,
          h("button", { class: "m-play", onclick: () => sheet.remove() }, "Done")));
      body.append(sheet); input.focus(); input.select(); try { input.setSelectionRange(0, url.length); } catch {}
    };
    const endRoom = async () => {
      if (!isHost()) return;
      if (!window.confirm("Close this music room for everybody?")) return;
      try { await call("POST", `/api/bedroom/rooms/${code}/close`, {}); } catch (e) { ctx.toast(errText(e)); }
    };
    const actions = h("div", { class: "br-actions" });
    const autoTxt = h("span", {});
    const autoBtn = h("button", { class: "br-auto", type: "button", onclick: () => ctl({ t: "auto", on: !room.auto })() }, icon("infinity"), autoTxt);

    const headFaces = h("div", { class: "br-hf" });
    const disc = h("div", { class: "br-disc" }, h("i", { class: "br-ring" }), cover);
    body.append(bg, fx, status,
      h("header", { class: "br-top" }, headFaces, h("div", { class: "br-tt" }, title, sub), actions),
      rules,
      h("section", { class: "br-stage" }, disc, h("div", { class: "m-meta br-song" }, sTitle, sArtist), autoBtn, ticker,
        h("div", { class: "fp-time" }, t0, seek, t1), h("div", { class: "br-ctl" }, bShuf, bPrev, bPlay, bNext, bRep), lock, tapBtn, reacts),
      h("section", { class: "br-sheet" }, members, tabs, panel));

    // ---- floating reactions + activity ticker
    function float(e, who) {
      if (fx.children.length > 24) return;
      const n = h("span", { class: "br-float" + (who === "me" ? " me" : "") }, e);
      n.style.setProperty("--x", (8 + Math.random() * 84).toFixed(1) + "%"); n.style.setProperty("--dx", ((Math.random() - 0.5) * 60).toFixed(0) + "px");
      fx.append(n); setTimeout(() => n.remove(), 2400);
    }
    let tickerT = null;
    function say(text) {
      ticker.textContent = text; ticker.classList.add("on");
      clearTimeout(tickerT); tickerT = setTimeout(() => ticker.classList.remove("on"), 4500);
    }
    function addFeed(it) {
      feed.push(it); if (feed.length > 80) feed.shift();
      if (tab === "chat") { appendChat(it); } else if (!it.act) { unread++; renderTabs(); }
    }

    // ---- tabs
    const TABS = [["queue", "Queue"], ["add", "＋ Add"], ["lyrics", "Lyrics"], ["chat", "Chat"]];
    function renderTabs() {
      tabs.replaceChildren(...TABS.map(([k, l]) => h("button", { class: `m-chip br-tab-${k}` + (tab === k ? " on" : ""), onclick: () => { tab = k; if (k === "chat") unread = 0; renderTabs(); renderPanel(); } },
        l, k === "chat" && unread ? h("i", { class: "br-badge" }, String(Math.min(unread, 99))) : null)));
    }
    function renderActions() {
      const ib = (ico, label, fn, cls = "") => h("button", { class: "br-ib " + cls, "aria-label": label, title: label, onclick: fn }, ico);
      actions.replaceChildren(...[ib(icon("share"), "Invite friends", invite, "invite"),
        isHost() ? ib(icon("sliders"), "Room rules", () => { rules.hidden = !rules.hidden; renderRules(); }, "rules") : null,
        isHost() ? ib(icon("power"), "Close room", endRoom, "end") : ib(icon("exit"), "Leave room", () => close(), "leave")].filter(Boolean));
    }
    function renderRules() {
      if (rules.hidden || !room) return;
      const row = (label, key) => h("div", { class: "br-rule" }, h("span", {}, label), h("div", { class: "br-seg" },
        [["all", "Everybody"], ["host", "Host only"]].map(([v, l]) => h("button", { class: room[key] === v ? "on" : "", onclick: () => send({ t: "perm", [key]: v }) }, l))));
      rules.replaceChildren(row("Play, pause, seek, skip", "control"), row("Add or remove songs", "adds"));
    }
    function renderMembers() {
      const sig = room.members.map((m) => m.id + m.name + (m.host ? "h" : "")).join("|");
      if (sig === mSig) return; mSig = sig;
      members.replaceChildren(...room.members.map((m) => h("div", { class: "br-mem" }, faces([m]), h("small", {}, (m.host ? "👑 " : "") + m.name))));
    }
    function renderQueue() {
      const sig = room.queue.map((s) => s.id).join(",") + "|" + room.idx + "|" + room.auto;
      if (sig === qSig && panel.dataset.k === "queue") return; qSig = sig; panel.dataset.k = "queue";
      const head = h("div", { class: "q-head" }, h("small", {}, `${room.queue.length} song${room.queue.length === 1 ? "" : "s"}`),
        h("button", { class: "fp-pill", "aria-pressed": String(!!room.auto), onclick: ctl({ t: "auto", on: !room.auto }) }, "Autoplay " + (room.auto ? "on" : "off")));
      if (!room.queue.length) { panel.replaceChildren(head, h("div", { class: "state" }, h("h3", {}, "Queue is empty"), h("p", {}, "Tap “＋ Add” and pick the first song."))); return; }
      let sep = false;
      const rows = [];
      room.queue.forEach((s, i) => {
        if (s.auto && !sep) { sep = true; rows.push(h("div", { class: "q-sep" }, "Autoplay · similar songs")); }
        rows.push(h("div", { class: "m-row" + (i === room.idx ? " on" : "") },
          h("button", { class: "m-row-main", onclick: ctl({ t: "jump", i }) }, art(s.image, "sm", s.title, s.imageFallback),
            h("span", { class: "m-meta" }, h("b", {}, (i === room.idx ? "▶ " : "") + s.title), h("small", {}, s.artist + (s.by && !s.auto ? " · by " + s.by : ""))), sourceOf(s) ? h("i", { class: "m-via", title: "Source" }, "✦ " + sourceOf(s)) : null, h("span", { class: "m-dur" }, s.duration ? fmt(s.duration) : "")),
          h("button", { class: "m-plus", "aria-label": "Remove", onclick: () => { if (!canAdd()) { ctx.toast("Only the host can change the queue."); return; } send({ t: "remove", i }); } }, "✕")));
      });
      panel.replaceChildren(head, h("div", { class: "m-list" }, rows));
    }
    let addBox = null;
    function renderAdd() {
      panel.dataset.k = "add";
      if (!addBox) {
        const input = h("input", { type: "search", placeholder: "Search songs to add", enterkeyhint: "search", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
        const res = h("div", {});
        let tm = null, seq = 0;
        const adder = (m) => () => { if (!canAdd()) { ctx.toast("Only the host can add songs."); return; } send(m); ctx.toast(m.now ? "Playing now" : "Added to the room"); };
        const TABS = [
          { key: "jio", label: "Saavn" },
          { key: "yt", label: "YouTube" },
          { key: "various", label: "Various Sources" },
        ];
        const labelOf = (k) => (TABS.find((t) => t.key === k) || TABS[0]).label;
        let state = null;
        const run = async (q, first = "jio") => {
          const my = ++seq;
          if (q.length < 2) { state = null; res.replaceChildren(); return; }
          const local = { q, active: TABS.some((t) => t.key === first) ? first : "jio", data: {} };
          for (const t of TABS) local.data[t.key] = { songs: [], page: 0, more: true, loading: false };
          state = local;
          const chips = h("div", { class: "m-chips m-src-tabs", role: "tablist", "aria-label": "Music source" });
          const list = h("div", { class: "m-list" });
          const foot = h("div", { class: "m-more-wrap" });
          res.replaceChildren(chips, list, foot);
          const rowOf = (s) => h("div", { class: "m-row" },
            h("button", { class: "m-row-main", onclick: adder({ t: "add", song: s }) }, art(s.image, "sm", s.title, s.imageFallback),
              h("span", { class: "m-meta" }, h("b", {}, s.title), h("small", {}, s.artist)), sourceOf(s) && sourceOf(s) !== "JioSaavn" ? h("i", { class: "m-via", title: "Source" }, "✦ " + sourceOf(s)) : null, h("span", { class: "m-dur" }, s.duration ? fmt(s.duration) : "")),
            h("button", { class: "m-plus", "aria-label": "Play now", title: "Play now", onclick: adder({ t: "add", song: s, now: true }) }, "▶"));
          const paint = () => {
            if (state !== local || my !== seq) return;
            chips.replaceChildren(...TABS.map((t) => h("button", { class: "m-chip" + (local.active === t.key ? " on" : ""), type: "button", role: "tab", "aria-selected": String(local.active === t.key), onclick: () => setTab(t.key) }, t.label)));
            const d = local.data[local.active];
            if (d.loading && !d.songs.length) list.replaceChildren(h("div", { class: "m-skels" }, [...Array(4)].map(() => h("div", { class: "m-skel" }))));
            else if (!d.songs.length) list.replaceChildren(h("div", { class: "state" }, h("p", {}, "No songs in " + labelOf(local.active))));
            else list.replaceChildren(...d.songs.map(rowOf));
            if (d.more && !d.loading) foot.replaceChildren(h("button", { class: "m-more", type: "button", onclick: () => load(local.active) }, "More songs"));
            else if (d.loading && d.songs.length) foot.replaceChildren(h("button", { class: "m-more", type: "button", disabled: true }, "Loading…"));
            else foot.replaceChildren();
          };
          const load = async (key) => {
            const d = local.data[key];
            if (!d || d.loading || (d.page && !d.more)) return;
            d.loading = true;
            paint();
            const page = d.page + 1;
            try {
              const r = await call("GET", `/api/music/search?type=songs&src=${key}&page=${page}&q=${encodeURIComponent(q)}`);
              if (state !== local || my !== seq) return;
              const have = new Set(d.songs.map((x) => x.id || x.url));
              const add = (r.songs || []).filter((x) => { const k = x.id || x.url; if (have.has(k)) return false; have.add(k); return true; });
              d.songs.push(...add);
              d.page = page;
              d.more = !!r.more && add.length > 0;
            } catch { d.more = false; }
            finally { d.loading = false; if (state === local && my === seq) paint(); }
          };
          const setTab = (key) => {
            if (!local.data[key]) return;
            local.active = key;
            paint();
            if (!local.data[key].songs.length && local.data[key].more) load(key);
          };
          paint();
          if (local.data[local.active].more) load(local.active);
        };
        input.addEventListener("input", () => { clearTimeout(tm); tm = setTimeout(() => run(input.value.trim()), 400); });
        input.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(tm); input.blur(); run(input.value.trim()); } });
        addBox = h("div", {}, h("label", { class: "m-search" }, icon("search"), input), res);
      }
      panel.replaceChildren(addBox);
    }

    // ---- lyrics: follow the ROOM clock; tap a line = seek everybody
    const lyrEl = h("div", { class: "fp-lyrics br-lyrics" });
    async function loadLyrics() {
      const s = cur(); if (!s) { lyrEl.replaceChildren(h("div", { class: "fp-lyr-note" }, "Play a song to see its lyrics.")); lyrFor = ""; return; }
      if (lyrFor === s.id) return;
      lyrFor = s.id; lyr = null; lyrIdx = -2;
      lyrEl.replaceChildren(h("div", { class: "fp-lyr-note" }, "Finding lyrics…"));
      try {
        const d = await call("GET", `/api/music/lyrics?t=${encodeURIComponent(s.title)}&a=${encodeURIComponent(s.artist)}&d=${s.duration || 0}`);
        if (stopped || lyrFor !== s.id) return;
        if (!d.lines || !d.lines.length) { lyrEl.replaceChildren(h("div", { class: "fp-lyr-note" }, "No lyrics found for this song.")); return; }
        lyr = d;
        lyrEl.replaceChildren(h("div", { class: "fp-lyr-pad" }), ...d.lines.map((l, i) => h("button", { class: "fp-line" + (d.synced ? "" : " plain"), "data-i": String(i), onclick: () => { if (d.synced) ctl({ t: "seek", pos: l.t })(); } }, l.x || "♪")), h("div", { class: "fp-lyr-pad" }));
        if (!d.synced) lyrEl.prepend(h("div", { class: "fp-lyr-note" }, "Lyrics aren't timed for this song."));
        lyrSync(true);
      } catch { if (!stopped && lyrFor === s.id) { lyrFor = ""; lyrEl.replaceChildren(h("div", { class: "fp-lyr-note" }, "Can't load lyrics right now.")); } }
    }
    function lyrSync(jump) {
      if (tab !== "lyrics" || !lyr || !lyr.synced) return;
      let i = -1; const t = target() + 0.25;
      for (let k = 0; k < lyr.lines.length; k++) { if (lyr.lines[k].t <= t) i = k; else break; }
      if (i === lyrIdx) return;
      lyrIdx = i;
      const kids = lyrEl.querySelectorAll(".fp-line");
      kids.forEach((n, k) => { n.classList.toggle("now", k === i); n.classList.toggle("past", k < i); });
      const n = kids[i]; if (n) lyrEl.scrollTo({ top: n.offsetTop - lyrEl.clientHeight / 2 + n.clientHeight / 2, behavior: jump ? "auto" : "smooth" });
    }
    function renderLyrics() { panel.dataset.k = "lyrics"; panel.replaceChildren(lyrEl); loadLyrics(); lyrSync(true); }

    // ---- chat (+ the activity lines: who paused, skipped, added...)
    const chatList = h("div", { class: "br-chat-list" });
    const chatIn = h("input", { type: "text", maxlength: "200", placeholder: "Say something…", enterkeyhint: "send", autocomplete: "off", "aria-label": "Message" });
    const sendChat = () => { const x = chatIn.value.trim(); if (!x) return; send({ t: "chat", text: x }); chatIn.value = ""; };
    chatIn.addEventListener("keydown", (e) => { if (e.key === "Enter") sendChat(); });
    const chatBox = h("div", { class: "br-chat" }, chatList, h("div", { class: "br-chat-in" }, chatIn, h("button", { class: "m-play", onclick: sendChat }, "Send")));
    function lineEl(it) {
      if (it.act) return h("div", { class: "br-act" }, h("b", {}, it.n), " " + it.x);
      return h("div", { class: "br-msg" + (it.u === me ? " mine" : "") }, h("small", {}, it.n), h("span", {}, it.x));
    }
    function appendChat(it) {
      const stick = chatList.scrollHeight - chatList.scrollTop - chatList.clientHeight < 60;
      chatList.append(lineEl(it)); while (chatList.children.length > 80) chatList.firstChild.remove();
      if (stick) chatList.scrollTop = chatList.scrollHeight;
    }
    function renderChat() {
      panel.dataset.k = "chat"; panel.replaceChildren(chatBox);
      chatList.replaceChildren(...(feed.length ? feed.map(lineEl) : [h("div", { class: "fp-lyr-note" }, "No messages yet. Say hi 👋")]));
      chatList.scrollTop = chatList.scrollHeight;
    }
    function renderPanel() {
      if (!room) return;
      if (tab === "queue") { qSig = ""; renderQueue(); } else if (tab === "add") renderAdd(); else if (tab === "lyrics") renderLyrics(); else renderChat();
    }

    let lastCover = "";
    function render() {
      title.textContent = "💎 " + room.title; sub.textContent = `${room.members.length} listening${room.group ? " · group room" : ""}`;
      headFaces.replaceChildren(faces(room.members)); disc.classList.toggle("spin", !!room.playing);
      const s = cur();
      sTitle.textContent = s ? s.title : "Nothing playing yet"; sArtist.textContent = s ? s.artist + (s.auto ? " · autoplay" : s.by ? " · added by " + s.by : "") : "Add a song to start";
      const img = (s && s.image) || "";
      if (img !== lastCover) { lastCover = img; const t = (room && room.queue && room.queue[room.idx] && room.queue[room.idx].title) || ""; cover.replaceChildren(art(img, "lg", t)); bg.style.backgroundImage = img ? `url("${img.replace(/"/g, "%22")}")` : ""; }
      bPlay.replaceChildren(room.playing ? icon("pause") : icon("play"));
      paintMini();
      bRep.replaceChildren(icon("repeat"), ...(room.repeat === "one" ? [h("sup", {}, "1")] : [])); bRep.classList.toggle("on", room.repeat !== "off"); bRep.setAttribute("aria-pressed", String(room.repeat !== "off"));
      autoTxt.textContent = room.auto ? "Autoplay on" : "Autoplay off"; autoBtn.classList.toggle("on", !!room.auto); autoBtn.setAttribute("aria-pressed", String(!!room.auto));
      const ok = canCtl();
      for (const b of [bPrev, bNext, bPlay, bShuf, bRep]) b.classList.toggle("locked", !ok);
      seek.disabled = !ok; lock.hidden = ok;
      t1.textContent = fmt(s ? s.duration : 0);
      renderActions(); renderMembers(); renderRules();
      if (tab === "queue") renderQueue(); else if (tab === "lyrics") { loadLyrics(); }
    }

    // ---- audio follows the room
    function applyAudio(forceTap) {
      const s = cur();
      if (!s) { if (lastSrc) { audio.pause(); audio.removeAttribute("src"); audio.load(); lastSrc = ""; lastIdx = -2; } return; }
      if (lastSrc !== s.url || lastIdx !== room.idx) {
        lastSrc = s.url; lastIdx = room.idx; audio.src = srcOf(s);
        const t = target();
        const seekTo = () => { audio.removeEventListener("loadedmetadata", seekTo); if (t > 0.5) try { audio.currentTime = target(); } catch {} };
        audio.addEventListener("loadedmetadata", seekTo);
      } else if (room.playing && Math.abs(audio.currentTime - target()) > 1.5) {
        try { audio.currentTime = target(); } catch {}
      } else if (!room.playing && Math.abs(audio.currentTime - room.pos) > 0.6) {
        try { audio.currentTime = room.pos; } catch {}
      }
      if (room.playing) { if (audio.paused || forceTap) audio.play().then(() => { tapBtn.hidden = true; }, () => { tapBtn.hidden = false; }); }
      else audio.pause();
    }
    function tick() {
      const s = cur(), d = (s && s.duration) || audio.duration || 0, t = room ? Math.min(d || 1e9, Math.max(0, target())) : 0;
      if (!drag) { seek.value = d ? String(Math.round((t / d) * 1000)) : "0"; t0.textContent = fmt(t); }
      seek.style.setProperty("--p", seek.value / 10 + "%");
      lyrSync(false);
    }
    const onEnded = () => { if (room) send({ t: "ended", i: room.idx }); };
    const onErr = () => { if (cur()) ctx.toast("That song won't play. Skip it?"); };
    audio.addEventListener("ended", onEnded); audio.addEventListener("error", onErr);
    // one light 4 Hz timer (not tied to the audio element) keeps seek bar + lyrics in step with the room clock; paused while the app is hidden
    tickT = setInterval(() => { if (!document.hidden) tick(); }, 250);
    driftT = setInterval(() => { if (room && room.playing && !audio.paused && Math.abs(audio.currentTime - target()) > 1.5) { try { audio.currentTime = target(); } catch {} } }, 4000);

    // ---- socket
    function connect() {
      if (stopped) return;
      const base = API_BASE || location.origin;
      const u = new URL(`/ws/bedroom/${code}`, base); u.protocol = u.protocol === "https:" ? "wss:" : "ws:"; u.searchParams.set("t", getToken() || "");
      status.hidden = retry === 0; status.textContent = "Reconnecting…";
      ws = new WebSocket(u.toString());
      const my = ws;
      ws.onopen = () => { retry = 0; status.hidden = true; bestRtt = 1e9; ping(); clearInterval(hbt); hbt = setInterval(ping, 5000); };
      ws.onmessage = (ev) => {
        let m; try { m = JSON.parse(ev.data); } catch { return; }
        if (m.t === "state") { room = m.room; render(); applyAudio(false); tick(); if (opt.seed && opt.seed.length) { const seed = opt.seed; opt.seed = null; seed.slice(0, 20).forEach((song, i) => send({ t: "add", song, ...(i === 0 ? { now: true } : {}) })); } }
        else if (m.t === "pong") { const now = Date.now(), rtt = now - m.c; if (rtt < bestRtt + 40) { bestRtt = Math.min(bestRtt, rtt); off = m.s + rtt / 2 - now; } }
        else if (m.t === "chat_init") { feed = (m.m || []).concat(feed.filter((f) => f.act)); if (tab === "chat") renderChat(); }
        else if (m.t === "chat") { addFeed(m.m); if (m.m.u !== me) tg.haptic("light"); }
        else if (m.t === "react") { if (m.u !== me) float(m.e, m.n); }
        else if (m.t === "act") { addFeed({ act: true, n: m.n, x: m.x }); if (m.n !== (room && room.members.find((x) => x.id === me) || {}).name) say(`${m.n} ${m.x}`); }
        else if (m.t === "closed") { stopped = true; ctx.toast("The host closed this music room."); close(); }
        else if (m.t === "error") {
          if (m.code === "no_room") { stopped = true; ctx.toast("This music room is closed."); close(); }
          else if (m.code === "full") { stopped = true; ctx.toast("This music room is full."); close(); }
          else if (m.code === "unauthorized") { stopped = true; login().then(() => { stopped = false; connect(); }, () => close()); }
          else if (m.code === "queue_full") ctx.toast("The queue is full.");
          else if (m.code === "not_host") ctx.toast("Only the host can do that.");
          else if (m.code === "locked") ctx.toast("The host locked that.");
        }
      };
      ws.onclose = () => { if (my !== ws || stopped) return; clearInterval(hbt); retry++; status.hidden = false; setTimeout(connect, Math.min(8000, 800 * retry)); };
      ws.onerror = () => {};
    }
    const ping = () => send({ t: "ping", c: Date.now() });
    const vis = () => { if (!document.hidden && ws && ws.readyState === 1) send({ t: "sync" }); };
    document.addEventListener("visibilitychange", vis);

    call("GET", "/api/me").then((r) => { me = (r.player && (r.player.id || r.player.user_id)) ?? (r.id || null); if (room) { mSig = ""; render(); } }).catch(() => {});
    renderTabs(); connect();
    if (opt.fresh) setTimeout(() => ctx.toast("Room ready. Tap Invite to share it."), 400);
    setOnClose(() => {
      stopped = true; clearInterval(hbt); clearInterval(driftT); clearInterval(tickT); clearTimeout(tickerT);
      document.removeEventListener("visibilitychange", vis);
      audio.removeEventListener("ended", onEnded); audio.removeEventListener("error", onErr);
      try { if (ws) ws.close(); } catch {}
      audio.pause(); audio.removeAttribute("src"); audio.load();
      hooks.room = false; activeRoom = null;
      if (roomMini) { roomMini.remove(); roomMini = null; document.body.classList.remove("has-mini"); }
      setTimeout(() => window.dispatchEvent(new Event("ella:room-left")), 600);
    });
  }, miniKeep);
}
