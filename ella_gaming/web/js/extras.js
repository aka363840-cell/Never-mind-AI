// "New Games" (itch.io) and "Tools" (omnitools.app): two extra entries, opened inside the app in a full-screen frame.
// If a site refuses to be framed, the frame stays blank, so the top bar always has "Open in browser".
import { h, icon } from "./dom.js";
import { tg } from "./tg.js";

const SITES = {
  games: { title: "New Games", url: "https://itch.io/games/html5/newest", emoji: "🆕", sub: "Fresh browser games from itch.io", sandbox: "allow-scripts allow-same-origin allow-pointer-lock allow-forms allow-popups allow-popups-to-escape-sandbox" },
  tools: { title: "Tools", url: "https://omnitools.app/", emoji: "🧰", sub: "Handy tools: convert, edit, calculate", sandbox: "allow-scripts allow-same-origin allow-forms allow-downloads allow-modals" },
};

export function openSite(ctx, key) {
  const s = SITES[key];
  let closed = false, timer = null;
  const root = document.querySelector("#overlay-root"), nav = document.querySelector("#nav");
  const hint = h("div", { class: "xhint", hidden: true }, "Blank screen? This site may not open inside apps. Tap ↗ to open it in your browser.");
  const frame = h("iframe", { title: s.title, src: s.url, sandbox: s.sandbox, allow: "fullscreen; autoplay; gamepad", referrerpolicy: "strict-origin-when-cross-origin" });
  const stage = h("div", { class: "p-stage" }, frame, hint);
  const arm = () => { clearTimeout(timer); timer = setTimeout(() => { hint.hidden = false; }, 6000); };
  const bar = h("div", { class: "p-bar" },
    h("button", { class: "back", onclick: close }, icon("back"), "Home"),
    h("div", { class: "p-title" }, s.title),
    h("button", { class: "ib", "aria-label": "Open in browser", onclick: () => openOut(s.url) }, "↗"),
    h("button", { class: "ib", "aria-label": "Reload", onclick: () => { hint.hidden = true; frame.src = s.url; arm(); } }, icon("refresh")));
  const el = h("div", { class: "player", role: "dialog", "aria-modal": "true", "aria-label": s.title }, bar, stage);
  function close() {
    if (closed) return; closed = true; clearTimeout(timer);
    frame.src = "about:blank"; el.remove(); nav.hidden = false; ctx.popLayer(close);
  }
  root.append(el); nav.hidden = true; ctx.pushLayer(close); arm(); tg.haptic("light");
}

function openOut(url) {
  const W = window.Telegram && window.Telegram.WebApp;
  try { if (W && W.openLink) { W.openLink(url); return; } } catch {}
  window.open(url, "_blank", "noopener");
}

export function extrasEntry(ctx) {
  const card = (key) => h("button", { class: "xcard", onclick: () => openSite(ctx, key) },
    h("span", { class: "xemo" }, SITES[key].emoji), h("b", {}, SITES[key].title), h("small", {}, SITES[key].sub));
  return h("div", { class: "xrow" }, card("games"), card("tools"));
}
