// Bedroom: listen together. One WebSocket per room; the server owns the queue / play state / position and every phone follows it.
// Uses the shared <audio> element from music.js (music.js stops its own queue logic while a room is open).
import { h, icon } from "./dom.js";
import { tg } from "./tg.js";
import { call, getToken, login, ApiError } from "./api.js";
import { API_BASE } from "./config.js";
import { audio, hooks, art, fmt, srcOf } from "./music.js?v=10";

const W = () => window.Telegram && window.Telegram.WebApp;
const errText = (e) => (e instanceof ApiError ? (e.code === "network" ? "No connection. Check your internet." : e.message) : "Something went wrong.");

export function bedroomParam() {
  const sp = (W() && W().initDataUnsafe && W().initDataUnsafe.start_param) || new URLSearchParams(location.search).get("br") || "";
  const m = /^br_([A-Z2-9]{6}|G\d{5,16})$/.exec(sp);
  if (!m) return null;
  return m[1].startsWith("G") ? { group: m[1].slice(1) } : { code: m[1] };
}

function overlay(ctx, titleText, build) {
  let closed = false, onClose = null;
  const body = h("div", { class: "m-ov-body" });
  const el = h("div", { class: "player m-ov", role: "dialog", "aria-modal": "true", "aria-label": titleText },
    h("div", { class: "p-bar" }, h("button", { class: "back", onclick: () => close() }, icon("back"), "Back"), h("div", { class: "p-title" }, titleText)), body);
  function close() { if (closed) return; closed = true; el.remove(); ctx.popLayer(close); if (onClose) onClose(); }
  document.querySelector("#overlay-root").append(el); ctx.pushLayer(close);
  build(body, close, (f) => { onClose = f; });
  return { el, body, close };
}

// ------------------------------------------------------------------ Listen tab: the Bedroom button + live rooms screen
export function bedroomSection(ctx) {
  const count = h("small", {}, "See who is listening live");
  const btn = h("button", { class: "br-entry", onclick: () => { tg.haptic("light"); openLive(ctx); } },
    h("span", { class: "br-ico" }, "🛏"), h("span", { class: "m-meta" }, h("b", {}, "Bedroom"), count), h("span", { class: "br-go" }, "›"));
  call("GET", "/api/bedroom/rooms").then((d) => {
    const n = (d.rooms || []).length;
    count.textContent = n ? `${n} room${n > 1 ? "s" : ""} live now` : "Listen together with friends";
    btn.classList.toggle("live", n > 0);
  }).catch(() => {});
  return h("div", { class: "br-wrap" }, btn);
}

function openLive(ctx) {
  overlay(ctx, "🛏 Bedroom", (body, close, setOnClose) => {
    let timer = null, gone = false;
    const list = h("div", { class: "br-list" });
    const create = async () => {
      try { const r = await call("POST", "/api/bedroom/rooms", {}); close(); openBedroom(ctx, { code: r.code, link: r.link, fresh: true }); }
      catch (e) { ctx.toast(errText(e)); }
    };
    body.append(
      h("div", { class: "m-hero br-hero" }, h("div", { class: "br-ico big" }, "🛏"), h("div", {}, h("h2", {}, "Listen together"), h("p", {}, "Everybody hears the same song at the same time. Add songs, pause, skip together."))),
      h("div", { class: "m-actions" }, h("button", { class: "m-play", onclick: create }, "＋ Create room")),
      h("section", { class: "section" }, h("div", { class: "sec-head" }, h("h2", {}, "Live now")), list));
    async function refresh() {
      if (gone) return;
      try {
        const d = await call("GET", "/api/bedroom/rooms");
        if (gone) return;
        const rooms = d.rooms || [];
        list.replaceChildren(...(rooms.length ? rooms.map((r) => roomCard(ctx, r, (c) => { close(); openBedroom(ctx, { code: c }); })) :
          [h("div", { class: "state" }, h("h3", {}, "No room is live"), h("p", {}, "Create one and share the invite link with your friends."))]));
      } catch (e) { if (!list.children.length) list.replaceChildren(h("div", { class: "state" }, h("p", {}, errText(e)))); }
    }
    refresh(); timer = setInterval(refresh, 8000);
    setOnClose(() => { gone = true; clearInterval(timer); });
  });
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
    h("div", { class: "br-now" }, r.song ? [art(r.song.image, "xs"), h("span", { class: "m-meta" }, h("b", {}, (r.playing ? "▶ " : "⏸ ") + r.song.title), h("small", {}, r.song.artist))] : h("small", {}, "Queue is empty")),
    h("div", { class: "br-who" }, faces(r.members), h("small", {}, names + (r.host_name ? " · host " + r.host_name : ""))),
    h("button", { class: "m-play br-join", onclick: () => { tg.haptic("light"); join(r.code); } }, "Join"));
}

// ------------------------------------------------------------------ the room
export async function openBedroom(ctx, opt) {
  let code = opt.code, link = opt.link || "";
  if (!getToken()) { try { await login(); } catch {} }
  if (opt.group) {
    try { const r = await call("POST", "/api/bedroom/rooms", { group: opt.group }); code = r.code; link = r.link; } catch (e) { ctx.toast(errText(e)); return; }
  } else if (!link) {
    try { link = (await call("GET", "/api/bedroom/rooms/" + code)).link || ""; } catch (e) { ctx.toast(e instanceof ApiError && e.status === 404 ? "This bedroom is closed." : errText(e)); return; }
  }
  overlay(ctx, "🛏 Bedroom", (body, close, setOnClose) => {
    let ws = null, room = null, off = 0, bestRtt = 1e9, stopped = false, retry = 0, hbt = null, driftT = null, lastSrc = "", lastIdx = -2, me = null, tab = "queue";
    hooks.room = true;
    audio.pause();
    const target = () => room ? room.pos + (room.playing ? (Date.now() + off - room.at) / 1000 : 0) : 0;
    const send = (m) => { if (ws && ws.readyState === 1) ws.send(JSON.stringify(m)); };
    const cur = () => (room && room.idx >= 0 ? room.queue[room.idx] : null);

    // ---- UI skeleton
    const title = h("h2", {}), sub = h("p", {});
    const cover = h("div", { class: "br-cover" });
    const sTitle = h("b", {}), sArtist = h("small", {});
    const seek = h("input", { type: "range", min: "0", max: "1000", value: "0", class: "fp-seek", "aria-label": "Seek" });
    const t0 = h("span", {}, "0:00"), t1 = h("span", {}, "0:00");
    const bPlay = h("button", { class: "fp-btn big", "aria-label": "Play / pause", onclick: () => send({ t: room && room.playing ? "pause" : "play" }) });
    const bPrev = h("button", { class: "fp-btn", "aria-label": "Previous", onclick: () => send({ t: "prev" }) }, "⏮");
    const bNext = h("button", { class: "fp-btn", "aria-label": "Next", onclick: () => send({ t: "next" }) }, "⏭");
    const status = h("div", { class: "br-status", hidden: true });
    const tapBtn = h("button", { class: "m-play br-tap", hidden: true, onclick: () => { tapBtn.hidden = true; applyAudio(true); } }, "🔊 Tap to hear the room");
    const members = h("div", { class: "br-members" });
    const panel = h("div", { class: "br-panel" });
    const tabs = h("div", { class: "m-chips br-tabs" });
    let drag = false;
    seek.addEventListener("pointerdown", () => { drag = true; });
    seek.addEventListener("input", () => { const d = (cur() && cur().duration) || audio.duration || 0; t0.textContent = fmt((seek.value / 1000) * d); });
    seek.addEventListener("change", () => { const d = (cur() && cur().duration) || audio.duration || 0; if (d) send({ t: "seek", pos: (seek.value / 1000) * d }); drag = false; });

    const invite = () => {
      const url = link, text = `Join my bedroom on Ella 🛏🎶 — ${room ? room.title : ""}`;
      if (url && W() && W().openTelegramLink) return W().openTelegramLink("https://t.me/share/url?" + new URLSearchParams({ url, text }));
      (navigator.clipboard && url ? navigator.clipboard.writeText(url) : Promise.reject()).then(() => ctx.toast("Invite link copied"), () => ctx.toast("Code: " + code));
    };
    const isHost = () => room && me != null && room.host === me;
    const endRoom = async () => {
      if (!isHost()) return;
      if (!window.confirm("Close this bedroom for everybody?")) return;
      try { await call("POST", `/api/bedroom/rooms/${code}/close`, {}); } catch (e) { ctx.toast(errText(e)); }
    };
    const actions = h("div", { class: "br-actions" });

    body.append(h("div", { class: "m-hero br-hero" }, h("div", { class: "br-ico big" }, "🛏"), h("div", {}, title, sub)), status,
      h("div", { class: "br-player" }, cover, h("div", { class: "m-meta br-song" }, sTitle, sArtist),
        h("div", { class: "fp-time" }, t0, seek, t1), h("div", { class: "br-ctl" }, bPrev, bPlay, bNext), tapBtn),
      actions, members, tabs, panel);

    function renderTabs() {
      tabs.replaceChildren(...[["queue", "Queue"], ["add", "＋ Add songs"]].map(([k, l]) => h("button", { class: "m-chip" + (tab === k ? " on" : ""), onclick: () => { tab = k; renderTabs(); renderPanel(); } }, l)));
    }
    function renderActions() {
      actions.replaceChildren(h("button", { class: "m-shuf", onclick: invite }, "📨 Invite"),
        isHost() ? h("button", { class: "m-shuf br-end", onclick: endRoom }, "⛔ Close room") : h("button", { class: "m-shuf", onclick: () => close() }, "🚪 Leave"));
    }
    function renderMembers() {
      members.replaceChildren(...room.members.map((m) => h("div", { class: "br-mem" }, faces([m]), h("small", {}, (m.host ? "👑 " : "") + m.name))));
    }
    function renderQueue() {
      if (!room.queue.length) { panel.replaceChildren(h("div", { class: "state" }, h("h3", {}, "Queue is empty"), h("p", {}, "Tap “Add songs” and pick the first one."))); return; }
      panel.replaceChildren(h("div", { class: "m-list" }, room.queue.map((s, i) => h("div", { class: "m-row" + (i === room.idx ? " on" : "") },
        h("button", { class: "m-row-main", onclick: () => send({ t: "jump", i }) }, art(s.image, "sm"),
          h("span", { class: "m-meta" }, h("b", {}, (i === room.idx ? "▶ " : "") + s.title), h("small", {}, s.artist + (s.by ? " · by " + s.by : ""))), h("span", { class: "m-dur" }, s.duration ? fmt(s.duration) : "")),
        h("button", { class: "m-plus", "aria-label": "Remove", onclick: () => send({ t: "remove", i }) }, "✕")))));
    }
    let addBox = null;
    function renderAdd() {
      if (!addBox) {
        const input = h("input", { type: "search", placeholder: "Search songs to add", enterkeyhint: "search", autocomplete: "off", autocapitalize: "off", spellcheck: "false" });
        const res = h("div", { class: "m-list" });
        let tm = null, seq = 0;
        const run = async (q) => {
          const my = ++seq;
          if (q.length < 2) { res.replaceChildren(); return; }
          try {
            const d = await call("GET", "/api/music/search?type=songs&q=" + encodeURIComponent(q));
            if (my !== seq) return;
            const songs = d.songs || [];
            const rowOf = (s) => h("div", { class: "m-row" },
              h("button", { class: "m-row-main", onclick: () => { send({ t: "add", song: s }); ctx.toast("Added to the room"); } }, art(s.image, "sm"),
                h("span", { class: "m-meta" }, h("b", {}, s.title), h("small", {}, s.artist)), h("span", { class: "m-dur" }, s.duration ? fmt(s.duration) : "")),
              h("button", { class: "m-plus", "aria-label": "Play now", title: "Play now", onclick: () => { send({ t: "add", song: s, now: true }); ctx.toast("Playing now"); } }, "▶"));
            const list = h("div", { class: "m-list" }, songs.map(rowOf));
            const more = d.more ? h("button", { class: "m-more", type: "button", onclick: async (ev) => {      // second catalogue: only on tap (it costs API credits)
              const btn = ev.currentTarget; btn.disabled = true; btn.textContent = "Searching…";
              try {
                const r = await call("GET", "/api/music/search?type=songs&src=extra&q=" + encodeURIComponent(q));
                if (my !== seq) return;
                const add = r.songs || [];
                add.forEach((x) => list.append(rowOf(x)));
                if (add.length) btn.remove(); else { btn.textContent = "No more songs found"; btn.disabled = true; }
              } catch (e) { btn.disabled = false; btn.textContent = "Couldn't load - tap to retry"; }
            } }, "More songs") : null;
            res.replaceChildren(...(songs.length || more ? [list, more] : [h("div", { class: "state" }, h("p", {}, "No results"))]));
          } catch (e) { if (my === seq) res.replaceChildren(h("div", { class: "state" }, h("p", {}, errText(e)))); }
        };
        input.addEventListener("input", () => { clearTimeout(tm); tm = setTimeout(() => run(input.value.trim()), 400); });
        input.addEventListener("keydown", (e) => { if (e.key === "Enter") { clearTimeout(tm); input.blur(); run(input.value.trim()); } });
        addBox = h("div", {}, h("label", { class: "m-search" }, icon("search"), input), res);
      }
      panel.replaceChildren(addBox);
    }
    function renderPanel() { if (!room) return; if (tab === "queue") renderQueue(); else renderAdd(); }

    function render() {
      title.textContent = room.title; sub.textContent = `${room.members.length} listening${room.group ? " · group room" : ""}`;
      const s = cur();
      sTitle.textContent = s ? s.title : "Nothing playing yet"; sArtist.textContent = s ? s.artist + (s.by ? " · added by " + s.by : "") : "Add a song to start";
      cover.replaceChildren(art(s && s.image, "lg"));
      bPlay.replaceChildren(room.playing ? h("span", { class: "pause-ico" }, "❚❚") : icon("play"));
      t1.textContent = fmt(s ? s.duration : 0);
      renderActions(); renderMembers(); renderTabs();
      if (tab === "queue") renderQueue();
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
    const tick = () => {
      const s = cur(), d = (s && s.duration) || audio.duration || 0, t = room ? Math.min(d || 1e9, Math.max(0, target())) : 0;
      if (!drag) { seek.value = d ? String(Math.round((t / d) * 1000)) : "0"; t0.textContent = fmt(t); }
    };
    const onEnded = () => { if (room) send({ t: "ended", i: room.idx }); };
    const onErr = () => { if (cur()) ctx.toast("That song won't play. Skip it?"); };
    audio.addEventListener("ended", onEnded); audio.addEventListener("error", onErr); audio.addEventListener("timeupdate", tick);
    driftT = setInterval(() => { if (room && room.playing && !audio.paused && Math.abs(audio.currentTime - target()) > 1.5) { try { audio.currentTime = target(); } catch {} } tick(); }, 4000);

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
        if (m.t === "state") { room = m.room; render(); applyAudio(false); tick(); }
        else if (m.t === "pong") { const now = Date.now(), rtt = now - m.c; if (rtt < bestRtt + 40) { bestRtt = Math.min(bestRtt, rtt); off = m.s + rtt / 2 - now; } }
        else if (m.t === "closed") { stopped = true; ctx.toast("The host closed this bedroom."); close(); }
        else if (m.t === "error") {
          if (m.code === "no_room") { stopped = true; ctx.toast("This bedroom is closed."); close(); }
          else if (m.code === "full") { stopped = true; ctx.toast("This bedroom is full."); close(); }
          else if (m.code === "unauthorized") { stopped = true; login().then(() => { stopped = false; connect(); }, () => close()); }
          else if (m.code === "queue_full") ctx.toast("The queue is full.");
          else if (m.code === "not_host") ctx.toast("Only the host can do that.");
        }
      };
      ws.onclose = () => { if (my !== ws || stopped) return; clearInterval(hbt); retry++; status.hidden = false; setTimeout(connect, Math.min(8000, 800 * retry)); };
      ws.onerror = () => {};
    }
    const ping = () => send({ t: "ping", c: Date.now() });
    const vis = () => { if (!document.hidden && ws && ws.readyState === 1) send({ t: "sync" }); };
    document.addEventListener("visibilitychange", vis);

    call("GET", "/api/me").then((r) => { me = (r.player && (r.player.id || r.player.user_id)) ?? (r.id || null); if (room) render(); }).catch(() => {});
    renderTabs(); connect();
    if (opt.fresh) setTimeout(() => ctx.toast("Room ready. Tap Invite to share it."), 400);
    setOnClose(() => {
      stopped = true; clearInterval(hbt); clearInterval(driftT);
      document.removeEventListener("visibilitychange", vis);
      audio.removeEventListener("ended", onEnded); audio.removeEventListener("error", onErr); audio.removeEventListener("timeupdate", tick);
      try { if (ws) ws.close(); } catch {}
      audio.pause(); audio.removeAttribute("src"); audio.load();
      hooks.room = false;
    });
  });
}
