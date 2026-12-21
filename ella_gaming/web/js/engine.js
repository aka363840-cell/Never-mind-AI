// ONE audio facade for the whole app. It behaves like an <audio> element (src, play, pause, currentTime, duration, paused, events),
// but a src of "yt:<videoId>" is played by YouTube's embedded player instead (in the phone, from its own IP: no server, no bot check).
// Everything else (JioSaavn urls) goes to a real <audio> element exactly as before.
import { getToken } from "./api.js";
const real = new Audio();
real.preload = "auto";
const EV = ["play", "pause", "playing", "ended", "error", "timeupdate", "loadedmetadata", "durationchange"];

class Facade extends EventTarget {
  constructor() {
    super();
    this.mode = "real";                 // "real" | "yt"
    this.vid = "";
    this.P = null; this.apiP = null; this.state = -1; this.tickT = null; this.metaSent = false; this.wantPlay = false;
    this.ytId = "";                     // set while a YouTube song is being played as a real audio file from our server
    for (const e of EV) real.addEventListener(e, () => {
      if (this.mode !== "real") return;
      if (e === "error" && this.ytId) { this._fallback(); return; }   // server could not fetch it: use YouTube's own player instead
      this.dispatchEvent(new Event(e));
    });
  }
  set preload(v) { real.preload = v; }
  get preload() { return real.preload; }
  get src() { return this.ytId ? "yt:" + this.ytId : this.mode === "yt" ? "yt:" + this.vid : real.src; }
  set src(v) {
    this._stopYt(); this.ytId = ""; this.wantPlay = false;
    if (typeof v === "string" && v.startsWith("yt:")) {
      // 1st choice: a real audio file from our server (keeps playing with the screen off / app minimised)
      this.mode = "real"; this.vid = v.slice(3); this.ytId = this.vid;
      real.src = "/api/yt/audio/" + this.vid + "?t=" + encodeURIComponent(getToken() || "");
    } else {
      this.mode = "real"; real.src = v;
    }
  }
  _fallback() {                         // 2nd choice: YouTube's embedded player (stops when the screen is locked)
    if (!this.ytId) return;
    const want = this.wantPlay || !real.paused, at = real.currentTime || 0;
    this.ytId = ""; real.pause(); real.removeAttribute("src"); real.load();
    this.mode = "yt"; this.metaSent = false; this.state = -1; this.wantPlay = want;
    this._player().then((P) => { if (this.mode !== "yt") return; P.cueVideoById({ videoId: this.vid, startSeconds: at }); if (want) P.playVideo(); });
  }
  removeAttribute(n) { if (n === "src") { this._stopYt(); this.ytId = ""; this.mode = "real"; real.removeAttribute("src"); } }
  load() { if (this.mode === "real") real.load(); }
  get paused() { return this.mode === "yt" ? !(this.state === 1 || this.state === 3) : real.paused; }
  get currentTime() { return this.mode === "yt" ? this._time() : real.currentTime; }
  set currentTime(t) { if (this.mode === "yt") { if (this.P && this.P.seekTo) this.P.seekTo(Math.max(0, t), true); } else real.currentTime = t; }
  get duration() { return this.mode === "yt" ? this._dur() : real.duration; }
  play() {
    this.wantPlay = true;
    if (this.mode !== "yt") {
      const pr = real.play();
      if (!this.ytId) return pr;
      return pr.catch((e) => { if (e && e.name === "NotAllowedError") throw e; this._fallback(); return this.mode === "yt" ? this.play() : Promise.reject(e); });
    }
    return this._player().then((P) => new Promise((res, rej) => {
      P.playVideo();
      // autoplay can be blocked when there was no tap: report that like <audio>.play() does, so the "tap to hear" button shows
      setTimeout(() => (this.state === 1 || this.state === 3 ? res() : rej(new Error("blocked"))), 1800);
    }));
  }
  pause() {
    this.wantPlay = false;
    if (this.mode !== "yt") { real.pause(); return; }
    if (this.P && this.P.pauseVideo) this.P.pauseVideo();
  }
  // ---- YouTube
  _time() { try { return this.P && this.P.getCurrentTime ? this.P.getCurrentTime() || 0 : 0; } catch { return 0; } }
  _dur() { try { return this.P && this.P.getDuration ? this.P.getDuration() || NaN : NaN; } catch { return NaN; } }
  _stopYt() {
    clearInterval(this.tickT); this.tickT = null; this.wantPlay = false; this.state = -1;
    try { if (this.P && this.P.stopVideo) this.P.stopVideo(); } catch {}
  }
  _api() {
    if (this.apiP) return this.apiP;
    this.apiP = new Promise((resolve, reject) => {
      if (window.YT && window.YT.Player) return resolve();
      const prev = window.onYouTubeIframeAPIReady;
      window.onYouTubeIframeAPIReady = () => { try { if (prev) prev(); } catch {} resolve(); };
      const s = document.createElement("script");
      s.src = "https://www.youtube.com/iframe_api"; s.async = true;
      s.onerror = () => { this.apiP = null; reject(new Error("youtube blocked")); };
      document.head.append(s);
    });
    return this.apiP;
  }
  _player() {
    if (this.P) return Promise.resolve(this.P);
    if (this.pp) return this.pp;
    this.pp = this._api().then(() => new Promise((resolve) => {
      let box = document.getElementById("yt-box");
      if (!box) {   // tiny, see-through and out of the way (YouTube needs it to be in the page to play); the app only shows the cover art
        box = document.createElement("div"); box.id = "yt-box";
        box.style.cssText = "position:fixed;right:0;bottom:0;width:200px;height:113px;opacity:.01;pointer-events:none;z-index:-1;overflow:hidden";
        const inner = document.createElement("div"); inner.id = "yt-inner"; box.append(inner); document.body.append(box);
      }
      const P = new window.YT.Player("yt-inner", {
        width: 200, height: 113, playerVars: { playsinline: 1, controls: 0, disablekb: 1, fs: 0, rel: 0, modestbranding: 1, origin: location.origin },
        events: {
          onReady: () => { this.P = P; resolve(P); },
          onStateChange: (e) => this._onState(e.data),
          onError: () => { this.dispatchEvent(new Event("error")); },
        },
      });
    })).catch((e) => { this.pp = null; this.dispatchEvent(new Event("error")); throw e; });
    return this.pp;
  }
  _onState(st) {
    if (this.mode !== "yt") return;
    const was = this.state; this.state = st;
    if (!this.metaSent && (st === 5 || st === 1) && this._dur() > 0) { this.metaSent = true; this.dispatchEvent(new Event("loadedmetadata")); this.dispatchEvent(new Event("durationchange")); }
    if (st === 1) {
      this.dispatchEvent(new Event("play")); this.dispatchEvent(new Event("playing"));
      clearInterval(this.tickT); this.tickT = setInterval(() => this.dispatchEvent(new Event("timeupdate")), 500);
    } else if (st === 2) {
      clearInterval(this.tickT); this.tickT = null; this.dispatchEvent(new Event("pause"));
    } else if (st === 0) {
      clearInterval(this.tickT); this.tickT = null; this.dispatchEvent(new Event("ended"));
    } else if (st === 5 && this.wantPlay && was !== 1) {
      try { this.P.playVideo(); } catch {}
    }
  }
}

export const audio = new Facade();
