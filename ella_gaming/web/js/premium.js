// Premium Games (UNO + LUDO) for Ella Gaming. Self-contained: only uses the existing login/api helpers.
import { h, icon } from "./dom.js";
import { tg } from "./tg.js";
import { call } from "./api.js";
import { prefs, sfx, buzz, notify, themeAttrs, settingsSheet } from "./pg_fx.js";

const NS = "http://www.w3.org/2000/svg";
const S = (t, a = {}, ...k) => { const e = document.createElementNS(NS, t); for (const [n, v] of Object.entries(a)) e.setAttribute(n, v); k.flat().forEach((x) => x && e.append(x)); return e; };
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const UNO_COLORS = { r: ["#ff6b6b", "#c4161f", "#ffd23f"], y: ["#ffe066", "#e0a400", "#fff"], g: ["#46dd86", "#0f8a47", "#fff"], b: ["#5b98ff", "#1743b8", "#fff"], w: ["#ff4b55", "#ffd23f", "#2fbf71", "#5b98ff"] };
const animOn = () => prefs.anim !== "off";
const rectCenter = (el) => { const r = el.getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; };
const fxHost = () => document.querySelector(".pg") || document.querySelector("#overlay-root") || document.body;
function burst(x, y, colors = UNO_COLORS.w, n = 18) {
  if (!animOn()) return;
  const host = fxHost();
  for (let i = 0; i < n; i++) {
    const a = (Math.PI * 2 * i) / n + Math.random() * 0.5, d = 24 + Math.random() * 52;
    const dot = document.createElement("i");
    dot.className = "fxdot";
    dot.style.left = x + "px"; dot.style.top = y + "px";
    dot.style.color = colors[i % colors.length]; dot.style.background = colors[i % colors.length];
    dot.style.setProperty("--dx", Math.cos(a) * d + "px");
    dot.style.setProperty("--dy", Math.sin(a) * d + "px");
    dot.style.animationDuration = 0.55 + Math.random() * 0.3 + "s";
    host.append(dot); setTimeout(() => dot.remove(), 1000);
  }
}
function confetti(n = 90) {
  if (!animOn()) return;
  const host = document.createElement("div"); host.className = "confetti";
  const colors = ["#ffd23f", "#ff4b55", "#2fbf71", "#5b98ff", "#c77dff", "#fff"];
  for (let i = 0; i < n; i++) {
    const p = document.createElement("i");
    p.style.left = Math.random() * 100 + "%";
    p.style.background = colors[i % colors.length];
    p.style.height = 8 + Math.random() * 10 + "px";
    p.style.setProperty("--dx", Math.random() * 180 - 90 + "px");
    p.style.setProperty("--d", 1.8 + Math.random() * 1.6 + "s");
    p.style.setProperty("--dl", Math.random() * 0.5 + "s");
    host.append(p);
  }
  fxHost().append(host);
  setTimeout(() => host.remove(), 4300);
}
function flyCard(fromEl, toEl, card, back = false) {
  if (!animOn() || !fromEl || !toEl) return;
  const a = fromEl.getBoundingClientRect(), b = toEl.getBoundingClientRect();
  if (!a.width || !b.width) return;
  const ghost = (back ? cardBack() : unoCard(card || "w")).cloneNode(true);
  ghost.classList.add("flying");
  ghost.style.left = a.left + "px"; ghost.style.top = a.top + "px";
  ghost.style.width = a.width + "px"; ghost.style.height = a.height + "px";
  fxHost().append(ghost);
  requestAnimationFrame(() => {
    ghost.style.transform = `translate(${b.left - a.left}px,${b.top - a.top}px) rotate(-8deg) scale(.9)`;
    ghost.style.opacity = ".1";
  });
  setTimeout(() => ghost.remove(), 420);
}
function shake(el) {
  if (!el || !animOn()) return;
  el.classList.remove("shake"); void el.offsetWidth; el.classList.add("shake");
  setTimeout(() => el.classList.remove("shake"), 460);
}
const NAMES = { uno: "UNO", ludo: "LUDO", chess: "CHESS" };
const CAP = { p: "♟", n: "♞", b: "♝", r: "♜", q: "♛" };
const VAL = { p: 1, n: 3, b: 3, r: 5, q: 9 };
const PIECE = { k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟" };
const GLYPH = { s: "⊘", r: "⇄", d: "+2", "4": "+4", "": "" };
const TOKEN_COLORS = [["red", "#ff6b6b", "#c4161f"], ["green", "#46dd86", "#0f8a47"], ["yellow", "#ffe066", "#e0a400"], ["blue", "#5b98ff", "#1743b8"]];

// Remember the table you are in (survives refresh) and the tables you left on purpose (so an old invite link never drags you back in).
const LS = { get(k) { try { return JSON.parse(localStorage.getItem(k) || "null"); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, JSON.stringify(v)); } catch {} } };
const lastRoom = { get: () => { const l = LS.get("ella.pg.last"); return l && Date.now() - l.t < 3 * 3600e3 ? l.code : null; }, set: (code) => LS.set("ella.pg.last", { code, t: Date.now() }), clear: () => LS.set("ella.pg.last", null) };
const left = { has: (c) => (LS.get("ella.pg.left") || []).includes(c), add: (c) => LS.set("ella.pg.left", [...(LS.get("ella.pg.left") || []).filter((x) => x !== c), c].slice(-20)) };
export function resumeParam() { const c = lastRoom.get(); return c ? { code: c, quiet: true } : null; }

export function startParam() {
  const w = window.Telegram && window.Telegram.WebApp;
  const sp = (w && w.initDataUnsafe && w.initDataUnsafe.start_param) || new URLSearchParams(location.search).get("pg") || "";
  if (/^pg_[A-Z0-9]{5}$/.test(sp)) return { code: sp.slice(3), invite: true };
  return sp === "uno" || sp === "ludo" || sp === "chess" ? { game: sp } : null;
}

export function premiumEntry(ctx) {
  return h("button", { class: "pentry", onclick: () => openPremium(ctx) },
    h("span", { class: "crown" }, "♛"),
    h("span", { class: "pass-copy" }, h("span", { class: "pass-kicker" }, "The lounge"), h("b", {}, "Premium Games"), h("small", {}, "UNO, Ludo & Chess with friends")),
    h("span", { class: "pass-cta" }, "Enter", icon("sparkle")));
}

// ------------------------------------------------------------------ cards
function unoCard(c, extra = "") {
  const wild = c[0] === "w", col = wild ? "w" : c[0], g = GLYPH[wild ? c.slice(1) === "4" ? "4" : "" : c.slice(1)] ?? c.slice(1);
  return h("div", { class: `uc ${col} ${extra}`, dataset: { c } }, h("i", { class: "tl" }, g), h("span", { class: "ov" }, h("b", {}, g)), h("i", { class: "br" }, g));
}
const cardBack = (extra = "") => h("div", { class: "uc k " + extra }, h("span", { class: "ov" }, h("b", {}, "UNO")));

// ------------------------------------------------------------------ ludo geometry (15x15 grid, 10 units per cell => crisp vector)
const T = []; { const a = (c, r) => T.push([c, r]);
  for (let c = 1; c <= 5; c++) a(c, 6); for (let r = 5; r >= 0; r--) a(6, r); a(7, 0); a(8, 0);
  for (let r = 1; r <= 5; r++) a(8, r); for (let c = 9; c <= 14; c++) a(c, 6); a(14, 7); a(14, 8);
  for (let c = 13; c >= 9; c--) a(c, 8); for (let r = 9; r <= 14; r++) a(8, r); a(7, 14); a(6, 14);
  for (let r = 13; r >= 9; r--) a(6, r); for (let c = 5; c >= 0; c--) a(c, 8); a(0, 7); a(0, 6); }
const HOME = [[1, 2, 3, 4, 5].map((c) => [c, 7]), [1, 2, 3, 4, 5].map((r) => [7, r]), [13, 12, 11, 10, 9].map((c) => [c, 7]), [13, 12, 11, 10, 9].map((r) => [7, r])];
const OFF = [0, 13, 26, 39], SAFE = [0, 8, 13, 21, 26, 34, 39, 47], CORNER = [[0, 0], [9, 0], [9, 9], [0, 9]];
const cell = ([c, r]) => [c * 10 + 5, r * 10 + 5];
function tokenXY(seat, p, i) {
  if (p < 0) { const [bx, by] = CORNER[seat]; return [(bx + 2 + (i % 2) * 2) * 10 + 5, (by + 2 + (i >> 1) * 2) * 10 + 5]; }
  if (p <= 50) return cell(T[(OFF[seat] + p) % 52]);
  if (p <= 55) return cell(HOME[seat][p - 51]);
  const d = [[-9, 0], [0, -9], [9, 0], [0, 9]][seat];
  return [75 + d[0] + ((i % 2) - .5) * 4, 75 + d[1] + ((i >> 1) - .5) * 4];
}
function buildBoard() {
  const defs = S("defs");
  TOKEN_COLORS.forEach(([n, a, b]) => defs.append(S("radialGradient", { id: "t" + n, cx: ".35", cy: ".3", r: ".8" }, S("stop", { offset: "0", "stop-color": "#fff" }), S("stop", { offset: ".25", "stop-color": a }), S("stop", { offset: "1", "stop-color": b })),
    S("linearGradient", { id: "y" + n, x1: "0", y1: "0", x2: "1", y2: "1" }, S("stop", { offset: "0", "stop-color": a }), S("stop", { offset: "1", "stop-color": b }))));
  const svg = S("svg", { viewBox: "0 0 150 150", class: "board", role: "img", "aria-label": "Ludo board" }, defs,
    S("rect", { width: 150, height: 150, rx: 9, class: "ludo-base" }));
  TOKEN_COLORS.forEach(([n], s) => {
    const [bx, by] = CORNER[s];
    svg.append(S("rect", { x: bx * 10, y: by * 10, width: 60, height: 60, fill: `url(#y${n})`, rx: s === 0 ? 9 : 0 }), S("rect", { x: bx * 10 + 10, y: by * 10 + 10, width: 40, height: 40, rx: 8, class: "ludo-yard" }));
    [0, 1, 2, 3].forEach((i) => { const [x, y] = tokenXY(s, -1, i); svg.append(S("circle", { cx: x, cy: y, r: 5.4, fill: `url(#y${n})`, opacity: ".35" })); });
  });
  T.forEach(([c, r], i) => {
    const st = OFF.indexOf(i);
    if (st >= 0) svg.append(S("rect", { x: c * 10 + .4, y: r * 10 + .4, width: 9.2, height: 9.2, rx: 1.6, fill: `url(#y${TOKEN_COLORS[st][0]})`, class: "ludo-start" }));
    else svg.append(S("rect", { x: c * 10 + .4, y: r * 10 + .4, width: 9.2, height: 9.2, rx: 1.6, class: "ludo-cell" }));
    if (SAFE.includes(i) && st < 0) svg.append(S("text", { x: c * 10 + 5, y: r * 10 + 7.3, "text-anchor": "middle", "font-size": 7, class: "ludo-star" }, "★"));
  });
  HOME.forEach((col, s) => col.forEach(([c, r]) => svg.append(S("rect", { x: c * 10 + .4, y: r * 10 + .4, width: 9.2, height: 9.2, rx: 1.6, fill: `url(#y${TOKEN_COLORS[s][0]})`, class: "ludo-home" }))));
  [[[60, 60], [75, 75], [60, 90]], [[60, 60], [90, 60], [75, 75]], [[90, 60], [90, 90], [75, 75]], [[60, 90], [90, 90], [75, 75]]].forEach((pts, s) => svg.append(S("polygon", { points: pts.map((p) => p.join(",")).join(" "), fill: `url(#y${TOKEN_COLORS[s][0]})`, class: "ludo-center" })));
  svg.append(S("text", { x: 75, y: 79, "text-anchor": "middle", "font-size": 11, class: "ludo-crown" }, "★"));
  return svg;
}

// ------------------------------------------------------------------ overlay + flow
export function openPremium(ctx, start) {
  const ov = h("div", { class: "pg" }), inner = h("div", { class: "pg-in" });
  ov.append(inner);
  themeAttrs(ov);
  document.querySelector("#overlay-root").append(ov);
  let room = null, gen = 0, ctl = null, timer = 0, board = null, cSel = null, hold = false, pend = null, rolling = false, recvAt = 0;
  let unoSort = false, handKey = "", chessFx = null, clkMax = {}, flipManual = false, clkWarn = {}, autoTimer = 0;
  const ticks = [], put = (...k) => inner.replaceChildren(...k.filter(Boolean));
  const toast = ctx.toast, errText = (e) => (e && e.message) || "Something went wrong.";
  const back = () => { if (room) leaveView(); else close(); };
  function close() { gen++; ctl && ctl.abort(); clearInterval(timer); clearTimeout(autoTimer); document.removeEventListener("visibilitychange", wake); window.removeEventListener("online", wake); ov.remove(); ctx.popLayer(back); tg.playing(false); }
  ctx.pushLayer(back);
  const wake = async () => { if (document.hidden || !room) return; const code = room.code; try { const d = await call("GET", `/api/premium/rooms/${code}`); if (room && room.code === code) { apply(d); watch(); } } catch (e) { if (e.status === 404) { lastRoom.clear(); toast("This table was closed."); leaveView(); } } };
  document.addEventListener("visibilitychange", wake); window.addEventListener("online", wake);
  const hdr = (title, sub, onBack) => h("div", { class: "pg-top" }, h("button", { class: "ibtn", "aria-label": "Back", onclick: onBack || back }, icon("back")), h("h1", {}, title, sub ? h("small", {}, sub) : null),
    h("button", { class: "ibtn", "aria-label": "Look and sound settings", onclick: () => settingsSheet(ov, () => themeAttrs(ov), room && room.game) }, "⚙\uFE0E"));

  function leaveView() { gen++; ctl && ctl.abort(); clearInterval(timer); clearTimeout(autoTimer); lastRoom.clear(); room = null; board = null; tg.playing(false); hub(); }

  async function hub() {
    put(hdr("Premium", "Play live with friends", close), h("div", { id: "mine" }),
      h("div", { class: "tiles" }, tile("uno", "House rules, UNO call, jump-in. Play friends or the computer.", fanArt()), tile("ludo", "Race four tokens home. Solo, teams or vs computer.", ludoArt()), tile("chess", "Full rules, clocks, takebacks. Duel a friend or the computer.", chessArt())),
      h("h3", { class: "sub" }, "Have an invite code?"),
      (() => { const inp = h("input", { maxlength: "5", placeholder: "CODE", "aria-label": "Table code", autocapitalize: "characters" });
        return h("div", { class: "joinrow" }, inp, h("button", { class: "pbtn", onclick: () => enter(inp.value.trim().toUpperCase()) }, "Join")); })());
    try {
      const { rooms } = await call("GET", "/api/premium/mine"); if (room) return;
      const box = inner.querySelector("#mine"); if (!box || !rooms.length) return;
      box.append(h("h3", { class: "sub first" }, "Continue playing"), ...rooms.map((r) => h("button", { class: "resume " + r.game, onclick: () => enter(r.code) },
        h("span", { class: "dot " + (r.status === "playing" ? "on" : "") }), h("span", { class: "rt" }, h("b", {}, NAMES[r.game], r.group ? " · " + r.group : ""), h("small", {}, r.status === "playing" ? "Game in progress" : `Waiting for players (${r.players})`)), h("span", { class: "go2" }, "Resume"))));
    } catch {}
  }
  function tile(game, text, art) {
    return h("div", { class: "tile " + game }, art, h("h2", {}, NAMES[game]), h("p", {}, text),
      h("button", { class: "pbtn go", onclick: async (e) => { e.currentTarget.disabled = true; try { apply(await call("POST", "/api/premium/rooms", { game })); watch(); } catch (x) { toast(errText(x)); e.target.disabled = false; } } }, "Create table"));
  }
  function fanArt() { const f = h("div", { class: "fan" }); ["r5", "yd", "gs", "w4"].forEach((c, i) => { const el = unoCard(c); el.style.transform = `rotate(${(i - 1.5) * 16}deg) translateX(${(i - 1.5) * 14}px)`; f.append(el); }); return f; }
  function chessArt() { const s = S("svg", { viewBox: "0 0 40 40", class: "art" }); for (let i = 0; i < 16; i++) s.append(S("rect", { x: (i % 4) * 10, y: (i >> 2) * 10, width: 10, height: 10, fill: (i + (i >> 2)) % 2 ? "#5a3d2e" : "#ecdcb8" }));
    s.append(S("text", { x: 15, y: 26, "font-size": 20, class: "gl wp" }, "♞\uFE0E"), S("text", { x: 25, y: 16, "font-size": 12, class: "gl bp" }, "♛\uFE0E")); return s; }
  function ludoArt() { const s = buildBoard(); s.setAttribute("class", "art"); return s; }

  async function enter(code, o = {}) {
    if (!/^[A-Z0-9]{5}$/.test(code)) return toast("Enter the 5-character table code.");
    try {
      let d = await call("GET", `/api/premium/rooms/${code}`), mineNow = d.players.some((p) => p.id === d.me);
      if (o.quiet && (d.status === "done" || !mineNow)) { lastRoom.clear(); return room ? null : o.fromBoot ? close() : hub(); }          // refresh: only resume a live table you are in
      if (!mineNow && d.status === "lobby") { if (o.invite && left.has(code)) return hub(); d = await call("POST", `/api/premium/rooms/${code}/act`, { a: "join" }); }
      apply(d); watch();
    } catch (e) { if (o.quiet) { lastRoom.clear(); return room ? null : o.fromBoot ? close() : hub(); } toast(errText(e)); if (!room) hub(); }
  }
  async function act(a, extra = {}) { try { const code = room.code; if (a === "leave") { left.add(code); lastRoom.clear(); } const d = await call("POST", `/api/premium/rooms/${code}/act`, { a, ...extra }); if (d && d.left) return; apply(d); } catch (e) { toast(errText(e)); } }
  async function watch() {
    const my = ++gen; ctl && ctl.abort(); ctl = new AbortController(); const code = room.code;
    let fails = 0;
    while (gen === my) {
      try { const d = await call("GET", `/api/premium/rooms/${code}?v=${room.v}&wait=1`, undefined, { signal: ctl.signal }); if (gen !== my) return; fails = 0; if (!d.same) apply(d); }
      catch (e) { if (gen !== my || e.name === "AbortError") return; if (e.status === 404) { lastRoom.clear(); toast("This table was closed."); return leaveView(); } if (++fails === 3) toast("Reconnecting…"); await sleep(Math.min(1500 * fails, 5000)); }
    }
  }
  function apply(d) {
    if (hold) { if (!pend || d.v > pend.v) pend = d; return; }
    if (room && d.v <= room.v && d.code === room.code) return;
    const prev = room, first = !room || room.code !== d.code; cSel = null; room = d; recvAt = Date.now();
    if (d.players.some((p) => p.id === d.me)) lastRoom.set(d.code);
    if (first) { board = null; handKey = ""; unoSort = false; clkMax = {}; flipManual = false; clkWarn = {}; }
    chessFx = null;
    if (prev && prev.g && d.g && d.game === "chess" && (d.g.mv || []).length > (prev.g.mv || []).length && d.g.last) {
      const [fr, fc, tr, tc] = d.g.last;
      const dest = prev.g.b && prev.g.b[tr] ? prev.g.b[tr][tc] : ".";
      chessFx = { last: d.g.last, captured: !!dest && dest !== "." };
    }
    render(); if (!first) fx(prev, d);
  }
  function fx(p, d) {
    if (!p || !p.g || !d.g) return;
    if (d.status === "done" && p.status !== "done") { const w = won(d); w ? sfx.win() : sfx.lose(); notify(w ? "success" : "error"); return; }
    if (d.game === "chess") {
      if ((d.g.mv || []).length > (p.g.mv || []).length) {
        const cap = (d.g.lost.w + d.g.lost.b).length > (p.g.lost.w + p.g.lost.b).length;
        cap ? sfx.capture() : sfx.move(); buzz(cap ? "medium" : "light");
        if (d.g.check && !p.g.check) { sfx.check(); buzz("heavy"); }
      }
    } else if (d.game === "uno") {
      if (d.g.top !== p.g.top) {
        sfx.flip();
        const disc = ov.querySelector(".disc");
        if (disc) { disc.classList.add("pop"); const [x, y] = rectCenter(disc); burst(x, y, UNO_COLORS[d.g.color] || UNO_COLORS.w, 16); setTimeout(() => disc.classList.remove("pop"), 440); }
      }
      if (d.g.vuln && d.g.vuln !== p.g.vuln && d.g.vuln !== d.me) { sfx.alert(); buzz("heavy"); }
      if ((d.g.pend || 0) > (p.g.pend || 0)) { shake(ov.querySelector(".turnbar")); sfx.draw(); }
    } else if (d.game === "ludo") {
      const svg = board && board.svg;
      let moved = false;
      if (svg) {
        const r = svg.getBoundingClientRect();
        const at = (x, y) => [r.left + (x / 150) * r.width, r.top + (y / 150) * r.height];
        d.players.forEach((pl) => {
          const was = p.g.tok[pl.id] || [], now = d.g.tok[pl.id] || [];
          now.forEach((pos, i) => {
            if (was[i] === pos) return;
            moved = true;
            const t = board.toks.get(pl.id + ":" + i);
            const inner = t && t.querySelector(".tk-in");
            if (inner) { inner.classList.remove("hop"); void inner.offsetWidth; inner.classList.add("hop"); setTimeout(() => inner.classList.remove("hop"), 480); }
            if (pos === -1 && was[i] >= 0) {
              const [x, y] = tokenXY(d.g.seat[pl.id], was[i], i), [px, py] = at(x, y);
              burst(px, py, ["#ff4b55", "#fff", "#ffd23f"], 22); sfx.capture(); buzz("medium");
            } else if (pos === 56 && was[i] < 56) {
              const [x, y] = tokenXY(d.g.seat[pl.id], 56, i), [px, py] = at(x, y);
              burst(px, py, ["#ffd23f", "#fff", "#46dd86"], 26); sfx.home(); buzz("heavy");
            }
          });
        });
      }
      if (moved) sfx.move();
      if (d.g.extra && d.g.extra !== p.g.extra) {
        const dice = ov.querySelector(".dice");
        if (dice) { const [x, y] = rectCenter(dice); burst(x, y, ["#ffd23f", "#fff", "#ff4b55"], 18); }
        if (d.g.extra === "six") sfx.six();
      }
    }
    if (d.status === "playing" && d.g.turn === d.me && p.g.turn !== d.me) { sfx.turn(); notify("warning"); }
  }
  const won = (d) => d.winner === d.me || (d.game === "ludo" && d.g && d.g.team && d.g.wt != null && d.g.wt === d.g.seat[d.me] % 2);
  // ---- screens
  function render() {
    const d = room, me = d.me, inRoom = d.players.some((p) => p.id === me);
    tg.playing(d.status === "playing");
    clearInterval(timer); ticks.length = 0;
    ov.querySelectorAll(".sheet.end").forEach((e) => e.remove());
    if (d.status === "lobby" || !d.g) return lobbyView(d, inRoom);
    const animated = !!chessFx;
    ({ uno: unoView, ludo: ludoView, chess: chessView })[d.game](d);
    timer = setInterval(() => ticks.forEach((f) => f()), 500);
    if (d.status === "done" || (d.game === "uno" && d.g.rdone)) {
      if (animated) setTimeout(() => { if (room && room.code === d.code) winnerView(d); }, 380);
      else winnerView(d);
    }
  }
  function invite(d) {
    const url = d.link || "", text = `Join my ${NAMES[d.game]} table on Ella! Code ${d.code}`, w = window.Telegram && window.Telegram.WebApp;
    if (url && w && w.openTelegramLink) return w.openTelegramLink("https://t.me/share/url?" + new URLSearchParams({ url, text }));
    (navigator.clipboard ? navigator.clipboard.writeText(url || d.code) : Promise.reject()).then(() => toast("Invite link copied"), () => toast("Code: " + d.code));
  }
  function lobbyView(d, inRoom) {
    const isHost = d.host === d.me, seats = [], bots = d.players.filter((p) => p.bot).length;
    for (let i = 0; i < d.max; i++) { const p = d.players[i]; seats.push(p ? h("div", { class: "seat" }, p.bot ? h("div", { class: "avatar bot" }, "🤖") : ctx.avatar({ display_name: p.name, photo_url: p.photo }), h("span", {}, h("b", {}, p.name), p.id === d.host ? h("small", {}, "👑 Host") : p.bot ? h("small", {}, "Computer") : h("small", {}, "Ready ✓"))) : h("div", { class: "seat empty" }, "Waiting for player…")); }
    put(hdr(NAMES[d.game], d.group ? "Group table · " + d.group : "Private table"),
      h("div", {}, h("span", { class: "code" }, d.code)),
      h("div", { class: "seats" }, seats),
      isHost ? h("div", { class: "acts two botrow" },
        h("button", { class: "pbtn ghost", disabled: d.players.length >= d.max, onclick: () => act("addbot") }, "🤖 Add computer"),
        h("button", { class: "pbtn ghost", disabled: !bots, onclick: () => act("rmbot") }, "Remove computer")) : null,
      rules(d, isHost, bots),
      inRoom ? h("div", { class: "acts" },
        h("button", { class: "pbtn full", onclick: () => invite(d) }, "📤 Invite friends"),
        isHost ? h("button", { class: "pbtn full", disabled: d.players.length < d.min, onclick: () => act("start") }, d.players.length < d.min ? `Need ${d.min - d.players.length} more to start` : "Start game") : h("p", { class: "hint" }, "Waiting for the host to start…"),
        h("button", { class: "pbtn ghost full", onclick: async () => { await act("leave"); leaveView(); } }, "Leave table"))
        : h("button", { class: "pbtn full", onclick: () => act("join") }, "Join table"));
  }
  const PTS = [[0, "Single round"], [100, "To 100"], [200, "To 200"], [500, "To 500"]], TCS = [["off", "No clock"], ["1+0", "1 min"], ["3+2", "3+2"], ["5+0", "5 min"], ["10+0", "10 min"]];
  function rules(d, isHost, bots) {
    const tog = (k, label) => h("button", { class: "rule", role: "switch", "aria-checked": String(!!d.opts[k]), disabled: !isHost, onclick: () => act("opt", { k, v: !d.opts[k] }) }, h("span", {}, label), h("i", {}));
    const seg = (k, label, list) => h("div", { class: "rule col" }, h("span", {}, label), h("div", { class: "seg" }, list.map(([v, t]) => h("button", { "aria-pressed": String(d.opts[k] === v), disabled: !isHost, onclick: () => act("opt", { k, v }) }, t))));
    const R = d.game === "uno" ? [tog("stack", "Stack +2 / +4"), tog("callout", "UNO call (get caught = +2)"), tog("seven", "7-0: swap & rotate hands"), tog("jump", "Jump-in (same card, any turn)"), seg("pts", "Match", PTS)]
      : d.game === "ludo" ? [tog("block", "Blockade (2 tokens = wall)"), tog("team", "Team mode (4 players: 1+3 vs 2+4)")]
      : [seg("tc", "Clock", TCS), bots ? seg("lvl", "Computer level", [["easy", "Easy"], ["normal", "Normal"]]) : null];
    return h("div", { class: "rules" }, R);
  }
  function turnBar(d, name, mine) {
    const left = h("small", {}), prog = h("i", { class: "tprog" });
    const bar = h("div", { class: "turnbar" + (mine ? " me" : "") }, mine ? "Your turn " : name + "'s turn ", left, prog);
    const total = d.game === "chess" ? Math.max(1, (d.g.clk && d.g.clk[d.g.turn]) || 1) : d.g.rdone ? 20 : 60;
    const t = () => {
      const s = Math.max(0, d.deadline - Math.floor(Date.now() / 1000));
      left.textContent = d.status === "playing" && !(d.game === "chess" && d.g.tc) && !(by(d, d.g.turn).bot) ? `· ${s}s` : "";
      prog.style.width = Math.max(0, Math.min(100, (s / total) * 100)) + "%";
    };
    t(); ticks.push(t); return bar;
  }
  const by = (d, id) => d.players.find((p) => p.id === id) || { name: "Player" };

  function unoView(d) {
    const g = d.g, mine = g.turn === d.me && d.status === "playing" && !g.rdone, can = new Set(g.rdone ? [] : g.playable), vuln = g.vuln;
    const fan = (n) => { const k = Math.min(5, n); return h("div", { class: "ofan" }, Array.from({ length: k }, (_, i) => { const el = h("i", {}); el.style.transform = `translateX(-50%) rotate(${(i - (k - 1) / 2) * 11}deg)`; return el; })); };
    const opps = d.players.filter((p) => p.id !== d.me).map((p) => h("div", { class: "opp" + (g.turn === p.id && d.status === "playing" ? " on-turn" : "") }, p.bot ? h("div", { class: "avatar bot" }, "🤖") : ctx.avatar({ display_name: p.name, photo_url: p.photo }), h("span", {}, p.name), fan(g.counts[p.id] || 0), h("span", { class: "cnt" + (g.counts[p.id] === 1 ? " one" : "") }, g.counts[p.id] === 1 ? "UNO!" : g.counts[p.id] + " cards")));
    const others = d.players.filter((p) => p.id !== d.me);
    const pick = (c, el) => {
      if (!can.has(c)) return buzz("light");
      const disc = ov.querySelector(".disc");
      if (disc) flyCard(el, disc, c);
      const seven = d.opts.seven && c.slice(1) === "7" && g.hand.length > 1, go = (extra) => act("play", { card: c, ...extra });
      if (c[0] === "w") return colorSheet((color) => go({ color }));
      if (seven) return playerSheet(others, (to) => go({ to }));
      go({});
    };
    const cards = unoSort ? [...g.hand].sort((a, b) => (a[0] + a.slice(1)).localeCompare(b[0] + b.slice(1))) : g.hand;
    const key = cards.join(","), deal = key !== handKey; handKey = key;
    const hand = h("div", { class: "hand" }, cards.map((c, i) => {
      const el = unoCard(c, can.has(c) ? "can" : "dim");
      el.style.setProperty("--i", i);
      if (deal && animOn()) el.classList.add("deal");
      el.addEventListener("click", () => pick(c, el));
      return el;
    }));
    const draw = cardBack("pile" + (mine && !g.drawn ? " tap" : "")); draw.classList.add("pile");
    draw.addEventListener("click", () => {
      if (!mine || g.drawn) return;
      const handEl = ov.querySelector(".hand");
      if (handEl) flyCard(draw, handEl, null, true);
      sfx.draw(); buzz("light"); act("draw");
    });
    const disc = unoCard(g.top, "disc");
    const score = g.target ? h("div", { class: "plrs score" }, d.players.map((p) => h("div", { class: "me-chip" }, p.name, h("b", {}, " " + (g.score[p.id] || 0)), h("small", {}, " /" + g.target)))) : null;
    const callBtn = vuln === d.me ? h("button", { class: "pbtn uno-call", onclick: (e) => { const [x, y] = rectCenter(e.currentTarget); burst(x, y, ["#ff4b55", "#ffd23f", "#fff"], 28); sfx.uno(); buzz("heavy"); act("uno"); } }, "UNO!")
      : vuln && d.status === "playing" ? h("button", { class: "pbtn catch", onclick: (e) => { sfx.catch(); buzz("heavy"); shake(e.currentTarget); act("catch"); } }, "🚨 Catch " + by(d, vuln).name + "!") : null;
    const sortBtn = h("button", { class: "sortbtn", "aria-label": "Sort hand", "aria-pressed": String(unoSort), onclick: () => { unoSort = !unoSort; render(); } }, "⇅");
    put(hdr("UNO", "Table " + d.code + (g.target ? " · Round " + g.round : "")),
      score,
      h("div", { class: "felt" }, h("div", { class: "opps" }, opps), h("div", { class: "mid" }, h("span", { class: "ring " + g.color }), h("span", { class: "dirbadge" }, g.dir === -1 ? "↺" : "↻"), draw, disc), turnBar(d, by(d, g.turn).name, mine),
        g.last ? h("div", { class: "hint tight" }, g.last) : null,
        g.pend ? h("div", { class: "turnbar" }, mine ? `Stack a draw card, or take ${g.pend}` : `+${g.pend} pending`) : null,
        callBtn,
        !mine && can.size && d.status === "playing" ? h("div", { class: "hint tight" }, "⚡ Jump in with your matching card!") : null,
        g.drawn && mine ? h("div", { class: "acts two" }, h("button", { class: "pbtn", onclick: () => pick(g.drawn) }, "Play drawn card"), h("button", { class: "pbtn ghost", onclick: () => act("pass") }, "Keep & pass")) : null,
        h("div", { class: "unoinfo" }, h("span", {}, `🃏 ${g.deck} in deck`), h("span", {}, `Round ${g.round}`), g.target ? h("span", {}, `🎯 ${g.target} pts`) : null),
        h("div", { class: "uno-tools" }, sortBtn), hand));
  }
  function playerSheet(list, done) {
    const sh = h("div", { class: "sheet", onclick: (e) => e.target === sh && sh.remove() }, h("div", { class: "box" }, h("h3", {}, "Swap hands with…"),
      h("div", { class: "acts" }, list.map((p) => h("button", { class: "pbtn ghost full", onclick: () => { sh.remove(); done(p.id); } }, p.name + " · " + (room.g.counts[p.id]) + " cards")))));
    ov.append(sh);
  }
  function colorSheet(done) {
    const sh = h("div", { class: "sheet", onclick: (e) => e.target === sh && sh.remove() }, h("div", { class: "box" }, h("h3", {}, "Choose a colour"),
      h("div", { class: "cols" }, ["r", "y", "g", "b"].map((c) => h("button", { class: c, "aria-label": c, onclick: () => { sh.remove(); done(c); } })))));
    ov.append(sh);
  }

  const FACES = [[], [4], [0, 8], [0, 4, 8], [0, 2, 6, 8], [0, 2, 4, 6, 8], [0, 2, 3, 5, 6, 8]];
  const setFace = (dice, n) => [...dice.children].forEach((b, i) => b.classList.toggle("on", FACES[n].includes(i)));
  async function rollDice(dice) {
    if (rolling) return; rolling = hold = true; pend = null; dice.classList.remove("can"); dice.classList.add("rolling"); sfx.dice(); buzz("medium");
    const iv = setInterval(() => setFace(dice, 1 + Math.floor(Math.random() * 6)), 90), t0 = Date.now(); let res = null;
    try { res = await call("POST", `/api/premium/rooms/${room.code}/act`, { a: "roll" }); } catch (e) { toast(errText(e)); }
    await sleep(Math.max(0, 700 - (Date.now() - t0))); clearInterval(iv); hold = rolling = false;
    const d = [pend, res].filter(Boolean).sort((a, b) => b.v - a.v)[0]; pend = null; if (d) apply(d); else render();
  }
  function ludoView(d) {
    const g = d.g, mine = g.turn === d.me && d.status === "playing";
    if (!board) { board = { svg: buildBoard(), toks: new Map() }; }
    const layer = board.svg;
    d.players.forEach((p) => { const seat = g.seat[p.id]; (g.tok[p.id] || []).forEach((pos, i) => {
      const key = p.id + ":" + i; let t = board.toks.get(key);
      if (!t) {
        t = S("g", { class: "tk" },
          S("circle", { r: 7.2, fill: "none", class: "ring-p" }),
          S("g", { class: "tk-in" },
            S("circle", { cy: 1.2, r: 5.2, fill: "#000", opacity: ".3" }),
            S("circle", { r: 5, fill: `url(#t${TOKEN_COLORS[seat][0]})`, stroke: "#fff", "stroke-width": 1 }),
            S("circle", { cx: -1.6, cy: -1.8, r: 1.3, fill: "#fff", opacity: ".7" })));
        board.toks.set(key, t); layer.append(t);
      }
      let n = 0; d.players.forEach((q) => (g.tok[q.id] || []).forEach((o, j) => { if (o === pos && pos >= 0 && pos <= 50 && (OFF[g.seat[q.id]] + o) % 52 === (OFF[seat] + pos) % 52 && (q.id < p.id || (q.id === p.id && j < i))) n++; }));
      const [x, y] = tokenXY(seat, pos, i); t.style.transform = `translate(${x + n * 2.2}px,${y - n * 2.2}px)`;
      t.classList.toggle("home", pos === 56);
      const movable = mine && d.status === "playing" && g.movable.includes(i) && p.id === d.me;
      t.classList.toggle("can", movable); t.onclick = movable ? () => { sfx.move(); buzz("light"); act("move", { token: i }); } : null; }); });
    [...board.toks.values()].forEach((t) => layer.append(t));
    const six = g.extra === "six" && d.status === "playing";
    const dice = h("button", { class: "dice" + (six ? " six" : g.roll ? " rolled" : "") + (mine && !g.roll ? " can" : ""), "aria-label": "Dice", title: "Roll the dice", onclick: () => { if (mine && !g.roll) rollDice(dice); } }, Array.from({ length: 9 }, () => h("b", {})));
    setFace(dice, g.roll || g.rv || 0);
    if (mine && !g.roll && prefs.auto && d.status === "playing") {
      clearTimeout(autoTimer);
      autoTimer = setTimeout(() => {
        if (!room || room.code !== d.code || !room.g || room.g.turn !== d.me || room.g.roll) return;
        const el = ov.querySelector(".dice"); if (el) rollDice(el);
      }, 550);
    } else { clearTimeout(autoTimer); autoTimer = 0; }
    const chips = d.players.map((p) => {
      const home = (g.tok[p.id] || []).filter((x) => x === 56).length;
      return h("div", { class: "me-chip" + (g.turn === p.id && d.status === "playing" ? " on-turn" : "") },
        h("i", { class: "dot", "data-c": "" }),
        p.bot ? h("div", { class: "avatar bot" }, "🤖") : ctx.avatar({ display_name: p.name, photo_url: p.photo }),
        h("span", { class: "nm" }, p.name + (g.team ? " · Team " + (g.seat[p.id] % 2 ? "B" : "A") : "")),
        h("small", { class: "homecnt" }, `🏠 ${home}`));
    });
    chips.forEach((c, i) => c.querySelector("i").style.background = TOKEN_COLORS[g.seat[d.players[i].id]][2]);
    const who = g.turn === d.me ? "You get" : by(d, g.turn).name + " gets", EX = { six: "a six - another roll!", capture: "a capture - another roll!", home: "a token home - another roll!" };
    put(hdr("LUDO", "Table " + d.code + (g.team ? " · Teams" : "")), h("div", { class: "plrs" }, chips), board.svg,
      g.extra && d.status === "playing" ? h("div", { class: "bonus" }, "🎉 " + who + " " + EX[g.extra]) : null, dice, turnBar(d, by(d, g.turn).name, mine),
      h("p", { class: "hint" }, mine && g.roll ? "Tap a glowing token to move." : g.last || "Roll a 6 to bring a token out."));
  }

  const mmss = (n) => `${Math.floor(n / 60)}:${String(n % 60).padStart(2, "0")}`;
  function chessView(d) {
    const g = d.g, fxMove = chessFx, flip = (g.w !== d.me) !== flipManual, mine = g.turn === d.me && d.status === "playing", rows = g.b, mySide = g.w === d.me, live = d.status === "playing";
    chessFx = null;
    const dests = (r, c) => g.legal.filter((m) => m[0] === r && m[1] === c).map((m) => [m[2], m[3]]);
    const go = (ar, ac) => {
      if (!mine) return;
      const p = rows[ar][ac];
      if (cSel && dests(...cSel).some((x) => x[0] === ar && x[1] === ac)) {
        const from = cSel, pc = rows[from[0]][from[1]], send = (promo) => { cSel = null; act("move", { m: [...from, ar, ac], promo }); };
        const promo = pc.toLowerCase() === "p" && (ar === 0 || ar === 7);
        if (promo && prefs.autoq) { sfx.promote(); return send("Q"); }
        return promo ? promoSheet(mySide, send) : send("Q");
      }
      cSel = p !== "." && (p === p.toUpperCase()) === mySide && dests(ar, ac).length ? [ar, ac] : null; buzz("light"); render();
    };
    const svg = S("svg", { viewBox: "-4 -4 88 88", class: "board cb", role: "img", "aria-label": "Chess board" },
      S("defs", {}, S("linearGradient", { id: "cf", x1: "0", y1: "0", x2: "1", y2: "1" }, S("stop", { offset: "0", "stop-color": "#ffe3a0" }), S("stop", { offset: "1", "stop-color": "#b98a2e" })),
        S("radialGradient", { id: "ck" }, S("stop", { offset: "0", "stop-color": "#ff3b45", "stop-opacity": ".95" }), S("stop", { offset: "1", "stop-color": "#ff3b45", "stop-opacity": "0" }))),
      S("rect", { x: -4, y: -4, width: 88, height: 88, rx: 5, fill: "url(#cf)" }), S("rect", { x: -1, y: -1, width: 82, height: 82, rx: 2, fill: "#2a1b12" }));
    const to = cSel ? dests(...cSel) : [];
    let destEl = null, li = 0;
    for (let dr = 0; dr < 8; dr++) for (let dc = 0; dc < 8; dc++) {
      const ar = flip ? 7 - dr : dr, ac = flip ? 7 - dc : dc, p = rows[ar][ac], x = dc * 10, y = dr * 10;
      const lastSq = !!g.last && ((g.last[0] === ar && g.last[1] === ac) || (g.last[2] === ar && g.last[3] === ac));
      svg.append(S("rect", { x, y, width: 10, height: 10, class: "sq " + ((dr + dc) % 2 ? "d" : "l") + (lastSq ? " lastmove" : "") }));
      if (lastSq) svg.append(S("rect", { x, y, width: 10, height: 10, fill: "#f4c76b", opacity: ".42" }));
      if (cSel && cSel[0] === ar && cSel[1] === ac) svg.append(S("rect", { x, y, width: 10, height: 10, fill: "#6fe3b0", opacity: ".55" }));
      if (g.check && p.toLowerCase() === "k" && (p === p.toUpperCase()) === (g.turn === g.w)) svg.append(S("circle", { cx: x + 5, cy: y + 5, r: 7, fill: "url(#ck)", class: "checkglow" }));
      if (p !== ".") {
        const pt = S("text", { x: x + 5, y: y + 7.7, "text-anchor": "middle", "font-size": 8.6, class: "gl " + (p === p.toUpperCase() ? "wp" : "bp") + (fxMove && fxMove.last[2] === ar && fxMove.last[3] === ac ? " moving" : "") }, PIECE[p.toLowerCase()] + "\uFE0E");
        if (fxMove && fxMove.last[2] === ar && fxMove.last[3] === ac) destEl = pt;
        svg.append(pt);
      }
      if (to.some((t) => t[0] === ar && t[1] === ac)) {
        const dot = p === "." ? S("circle", { cx: x + 5, cy: y + 5, r: 1.9, fill: "#6fe3b0", opacity: ".9", class: "dot" }) : S("circle", { cx: x + 5, cy: y + 5, r: 4.4, fill: "none", stroke: "#6fe3b0", "stroke-width": 1, opacity: ".95", class: "dot" });
        dot.style.setProperty("--i", li++);
        svg.append(dot);
      }
      if (dc === 0) svg.append(S("text", { x: -2.1, y: y + 6, "text-anchor": "middle", "font-size": 2.8, class: "coord" }, String(8 - ar)));
      if (dr === 7) svg.append(S("text", { x: x + 5, y: 83, "text-anchor": "middle", "font-size": 2.8, class: "coord" }, "abcdefgh"[ac]));
      const hit = S("rect", { x, y, width: 10, height: 10, fill: "transparent", class: "hit" }); hit.addEventListener("click", () => go(ar, ac)); svg.append(hit);
    }
    if (fxMove && animOn()) {
      const [fr, fc, tr, tc] = fxMove.last;
      const scr = (r, c) => [flip ? 7 - c : c, flip ? 7 - r : r];
      const [fcx, fry] = scr(fr, fc), [tcx, tcy] = scr(tr, tc);
      const x1 = fcx * 10 + 5, y1 = fry * 10 + 5, x2 = tcx * 10 + 5, y2 = tcy * 10 + 5;
      const mover = rows[tr][tc];
      if (mover && mover !== ".") {
        const ghost = S("text", { x: x1, y: y1 + 7.7, "text-anchor": "middle", "font-size": 8.6, class: "gl ghost " + (mover === mover.toUpperCase() ? "wp" : "bp") }, PIECE[mover.toLowerCase()] + "\uFE0E");
        ghost.style.transition = `transform ${prefs.anim === "reduced" ? 120 : 300}ms cubic-bezier(.2,.8,.2,1)`;
        ghost.style.transform = "translate(0px,0px)";
        svg.append(S("line", { x1, y1, x2, y2, class: "mvarrow" }));
        svg.append(ghost);
        requestAnimationFrame(() => { ghost.style.transform = `translate(${x2 - x1}px,${y2 - y1}px)`; });
        const ms = prefs.anim === "reduced" ? 140 : 330;
        setTimeout(() => { ghost.remove(); destEl && destEl.classList.remove("moving"); }, ms);
        if (fxMove.captured) {
          setTimeout(() => {
            const r = svg.getBoundingClientRect();
            const px = r.left + ((x2 + 4) / 88) * r.width, py = r.top + ((y2 + 4) / 88) * r.height;
            burst(px, py, ["#ff4b55", "#ffd23f", "#fff"], 24);
          }, ms * 0.55);
        }
      }
    }
    const strip = (p) => {
      const white = g.w === p.id, got = white ? g.lost.b : g.lost.w;                 // what this player has captured
      const adv = (white ? 1 : -1) * ([...g.lost.b].reduce((a, k) => a + (VAL[k] || 0), 0) - [...g.lost.w].reduce((a, k) => a + (VAL[k] || 0), 0));
      const clock = h("span", { class: "clk" });
      const upd = () => {
        let n = g.clk[p.id] ?? 0;
        if (g.turn === p.id && live) n = Math.max(0, g.rem - Math.floor((Date.now() - recvAt) / 1000));
        const total = clkMax[p.id] = Math.max(clkMax[p.id] || 0, n);
        clock.textContent = g.tc ? mmss(n) : "";
        clock.classList.toggle("low", g.tc && live && n <= 10);
        clock.style.setProperty("--p", total ? (n / total) * 100 : 0);
        if (g.tc && live && n <= 10 && n > 0 && !clkWarn[p.id]) { clkWarn[p.id] = true; sfx.alert(); buzz("heavy"); }
        if (n > 10) clkWarn[p.id] = false;
      };
      upd(); ticks.push(upd);
      return h("div", { class: "pstrip" + (g.turn === p.id && live ? " on-turn" : "") }, p.bot ? h("div", { class: "avatar bot" }, "🤖") : ctx.avatar({ display_name: p.name, photo_url: p.photo }),
        h("span", { class: "pn" }, h("b", {}, p.name, adv ? h("small", { class: "mat" }, (adv > 0 ? "+" : "") + adv) : null), h("small", { class: white ? "capw" : "capb" }, [...got].map((k) => CAP[k]).join(""))), clock);
    };
    const opp = d.players.find((p) => p.id !== d.me) || d.players[0], me = d.players.find((p) => p.id === d.me) || d.players[0];
    const mv = h("div", { class: "moves", "aria-label": "Move history" }, g.mv.map((m, i) => h("span", { class: i % 2 ? "bk" : "wh" }, i % 2 ? m : `${i / 2 + 1}. ${m}`)));
    setTimeout(() => { mv.scrollLeft = mv.scrollWidth; }, 0);
    const oppId = opp.id, oppBot = !!opp.bot;
    const offer = g.draw && g.draw !== d.me ? h("div", { class: "offer" }, h("span", {}, "🤝 Opponent offers a draw"), h("button", { class: "pbtn", onclick: () => act("draw") }, "Accept"), h("button", { class: "pbtn ghost", onclick: () => act("draw_no") }, "Decline"))
      : g.undo && g.undo !== d.me ? h("div", { class: "offer" }, h("span", {}, "↩️ Opponent asks to take back a move"), h("button", { class: "pbtn", onclick: () => act("undo") }, "Allow"), h("button", { class: "pbtn ghost", onclick: () => act("undo_no") }, "No")) : null;
    const tools = live ? h("div", { class: "acts three" },
      g.draw === d.me ? h("button", { class: "pbtn ghost", onclick: () => act("draw_no") }, "Cancel draw offer") : h("button", { class: "pbtn ghost", onclick: () => act("draw") }, "🤝 Draw"),
      g.undo === d.me ? h("button", { class: "pbtn ghost", onclick: () => act("undo_no") }, "Cancel undo") : h("button", { class: "pbtn ghost", disabled: !g.can_undo, onclick: () => act("undo") }, "↩️ Undo"),
      h("button", { class: "pbtn ghost", onclick: () => confirmSheet("Resign this game?", "Resign", () => act("resign")) }, "🏳 Resign")) : null;
    const flipBtn = h("button", { class: "pbtn ghost mini", onclick: () => { flipManual = !flipManual; render(); } }, "⇅ Flip board");
    const pgnBtn = h("button", { class: "pbtn ghost mini", onclick: () => {
      const moves = g.mv.map((m, i) => (i % 2 ? m : `${i / 2 + 1}. ${m}`)).join(" ");
      const black = d.players.find((p) => p.id !== g.w);
      const text = `[Event "Ella Chess"]\n[White "${by(d, g.w).name}"]\n[Black "${black ? black.name : "?"}"]\n[Result "${g.res || "*"}"]\n\n${moves}`;
      (navigator.clipboard ? navigator.clipboard.writeText(text) : Promise.reject()).then(() => toast("PGN copied"), () => toast("Could not copy"));
    } }, "📋 PGN");
    const checkbar = g.check && live ? h("div", { class: "checkbar" }, "⚠ Check!") : null;
    put(hdr("CHESS", "Table " + d.code + (oppBot ? " · vs computer" : "")), strip(opp), svg, strip(me), h("div", { class: "chess-tools" }, flipBtn, pgnBtn), mv, offer, checkbar,
      h("p", { class: "hint tight" }, mine ? `${g.legal.length} legal move${g.legal.length === 1 ? "" : "s"} · Tap a piece, then a highlighted square.` : live ? "Waiting for your opponent…" : ""), tools);
  }
  function promoSheet(white, done) {
    const sh = h("div", { class: "sheet", onclick: (e) => e.target === sh && sh.remove() }, h("div", { class: "box" }, h("h3", {}, "Promote to"),
      h("div", { class: "cols" }, ["Q", "R", "B", "N"].map((k) => h("button", { class: "pr", "aria-label": k, onclick: () => { sh.remove(); done(k); } }, h("span", { class: "prg " + (white ? "wp" : "bp") }, PIECE[k.toLowerCase()] + "\uFE0E"))))));
    ov.append(sh);
  }
  function confirmSheet(text, label, yes) {
    const sh = h("div", { class: "sheet" }, h("div", { class: "box" }, h("h3", {}, text), h("div", { class: "acts two", }, h("button", { class: "pbtn ghost", onclick: () => sh.remove() }, "Cancel"), h("button", { class: "pbtn", onclick: () => { sh.remove(); yes(); } }, label))));
    ov.append(sh);
  }

  function winnerView(d) {
    const rd = d.game === "uno" && d.g.rdone && d.status === "playing";
    if (rd) {
      const sh = h("div", { class: "sheet end" }, h("div", { class: "box" }, h("div", { class: "win" }, "🏁"),
        h("div", { class: "win-t" }, (d.g.rdone.w === d.me ? "You" : by(d, d.g.rdone.w).name) + " won the round"), h("p", { class: "hint" }, `+${d.g.rdone.pts} points`),
        h("div", { class: "tbl" }, d.players.map((p) => h("div", {}, h("span", {}, p.name), h("b", {}, `${d.g.score[p.id] || 0} / ${d.g.target}`)))),
        h("button", { class: "pbtn full", onclick: () => { sh.remove(); act("next"); } }, "Next round")));
      confetti(80);
      return ov.append(sh);
    }
    const w = won(d), draw = d.winner == null, sh = h("div", { class: "sheet end" }, h("div", { class: "box" }, h("div", { class: "win" }, draw ? "🤝" : w ? "🏆" : "🎉"),
      h("div", { class: "win-t" }, draw ? "Draw" : d.game === "ludo" && d.g.team ? (w ? "Your team won!" : "Other team won") : w ? "You won!" : by(d, d.winner).name + " won"), d.g && d.g.res ? h("p", { class: "hint" }, d.g.res) : null,
      d.game === "uno" && d.g.target ? h("div", { class: "tbl" }, d.players.map((p) => h("div", {}, h("span", {}, p.name), h("b", {}, String(d.g.score[p.id] || 0))))) : null,
      d.host === d.me ? h("button", { class: "pbtn full", onclick: () => { sh.remove(); act("again"); } }, "Play again") : h("p", { class: "hint" }, "Waiting for the host…"),
      h("button", { class: "pbtn ghost full", onclick: async () => { sh.remove(); await act("leave"); leaveView(); } }, "Leave table")));
    if (w && !draw) confetti(120);
    ov.append(sh);
  }

  if (start && start.code) enter(start.code, { quiet: !!start.quiet, invite: !!start.invite, fromBoot: !!start.quiet }); else hub();
}
