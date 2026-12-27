// Adaptive smoothness. Full effects on strong phones; "lite" (no backdrop blur, light blurs, no decorative loops) on weak ones.
// Lite turns on when the device looks weak, or when a short frame-rate check sees real stutter twice in a row. ?lite=1 / ?lite=0 forces it.
const KEY = "ella.lite", WEEK = 7 * 864e5;
const root = document.documentElement;
const store = { get() { try { return localStorage.getItem(KEY); } catch { return null; } }, set(v) { try { localStorage.setItem(KEY, v); } catch {} }, del() { try { localStorage.removeItem(KEY); } catch {} } };
const force = new URLSearchParams(location.search).get("lite");
const weak = (navigator.deviceMemory && navigator.deviceMemory <= 4) || (navigator.hardwareConcurrency && navigator.hardwareConcurrency <= 4);
const since = Number(store.get()) || 0;
if (since && Date.now() - since > WEEK) store.del();                      // a phone may have got better (or the stutter was a one-off): measure again after a week
const on = () => root.classList.add("lite");
if (force === "1" || weak || (since && Date.now() - since <= WEEK)) on();
if (force === "0") root.classList.remove("lite");

if (force == null && !root.classList.contains("lite") && "requestAnimationFrame" in window) {
  let strikes = 0, windows = 0;
  const run = () => {
    if (root.classList.contains("lite") || windows >= 6) return;
    windows++;
    const dts = []; let last = 0, spoiled = false;
    const f = (t) => {
      if (document.hidden) spoiled = true;
      if (last) dts.push(t - last);
      last = t;
      if (dts.length < 90 && !spoiled) { requestAnimationFrame(f); return; }
      if (spoiled) { setTimeout(run, 15000); return; }
      dts.sort((a, b) => a - b);
      const median = dts[dts.length >> 1];
      strikes = median > 27 ? strikes + 1 : 0;                              // below ~37 fps on the middle frame, not a single hiccup
      if (strikes >= 2) { on(); store.set(String(Date.now())); return; }
      setTimeout(run, 12000);
    };
    requestAnimationFrame(f);
  };
  setTimeout(run, 6000);                                                   // after the app has loaded
}
