// Cinematic Ella Gaming intro. The soundtrack is synthesised in the browser, so there is no extra asset to download.
import { h } from "./dom.js";
import { tg } from "./tg.js";

const DEFAULT_MS = 3600;
let audio = null;
let audioPlayed = false;
let unlockArmed = false;
let unlockHandler = null;

function soundScore(ac) {
  const t = ac.currentTime + 0.04;
  const master = ac.createGain();
  const comp = ac.createDynamicsCompressor();
  master.gain.setValueAtTime(0.0001, t);
  master.gain.exponentialRampToValueAtTime(0.55, t + 0.35);
  master.gain.setValueAtTime(0.55, t + 2.3);
  master.gain.exponentialRampToValueAtTime(0.0001, t + 3.1);
  master.connect(comp).connect(ac.destination);

  const tone = (freq, start, dur, type = "sine", level = 0.08, slide = 0) => {
    const o = ac.createOscillator(), g = ac.createGain();
    o.type = type;
    o.frequency.setValueAtTime(freq, t + start);
    if (slide) o.frequency.exponentialRampToValueAtTime(Math.max(20, freq + slide), t + start + dur);
    g.gain.setValueAtTime(0.0001, t + start);
    g.gain.exponentialRampToValueAtTime(level, t + start + Math.min(0.12, dur * 0.22));
    g.gain.exponentialRampToValueAtTime(0.0001, t + start + dur);
    o.connect(g).connect(master);
    o.start(t + start); o.stop(t + start + dur + 0.04);
  };

  // A low, warm impact under the logo reveal.
  tone(68, 0, 1.15, "sine", 0.26, -28);
  tone(102, 0.02, 0.85, "triangle", 0.09, -38);

  // A slow, expensive-sounding pad.
  [220, 277.18, 329.63, 440].forEach((f, i) => {
    const o = ac.createOscillator(), g = ac.createGain(), filter = ac.createBiquadFilter();
    o.type = i === 3 ? "sine" : "triangle";
    o.frequency.value = f;
    o.detune.value = i % 2 ? 6 : -5;
    filter.type = "lowpass"; filter.frequency.value = 1450;
    g.gain.setValueAtTime(0.0001, t);
    g.gain.linearRampToValueAtTime(0.035, t + 0.55 + i * 0.08);
    g.gain.exponentialRampToValueAtTime(0.0001, t + 2.8);
    o.connect(filter).connect(g).connect(master);
    o.start(t); o.stop(t + 2.9);
  });

  // The little champagne arpeggio.
  [523.25, 659.25, 783.99, 1046.5].forEach((f, i) => tone(f, 0.46 + i * 0.14, 0.7, "sine", 0.055, 0));

  // A soft bell at the wordmark.
  tone(1046.5, 1.05, 1.5, "sine", 0.05, 0);
  tone(1568, 1.08, 1.25, "sine", 0.025, 0);

  // Airy noise sweep, kept low so phone speakers stay clean.
  const len = Math.floor(ac.sampleRate * 1.1);
  const buf = ac.createBuffer(1, len, ac.sampleRate), data = buf.getChannelData(0);
  for (let i = 0; i < len; i++) data[i] = (Math.random() * 2 - 1) * (1 - i / len);
  const src = ac.createBufferSource(), bp = ac.createBiquadFilter(), ng = ac.createGain();
  bp.type = "bandpass"; bp.Q.value = 0.8;
  bp.frequency.setValueAtTime(700, t + 0.1); bp.frequency.exponentialRampToValueAtTime(5200, t + 1.1);
  ng.gain.setValueAtTime(0.0001, t); ng.gain.exponentialRampToValueAtTime(0.02, t + 0.55);
  ng.gain.exponentialRampToValueAtTime(0.0001, t + 1.25);
  src.buffer = buf; src.connect(bp).connect(ng).connect(master);
  src.start(t + 0.08); src.stop(t + 1.25);
}

function playSound() {
  if (audioPlayed) return true;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return false;
    audio = audio || new AC();
    if (audio.state === "suspended") {
      audio.resume().catch(() => {});
      if (audio.state !== "running") return false;
    }
    audioPlayed = true;
    soundScore(audio);
    return true;
  } catch {
    return false;
  }
}

function disarmSound() {
  if (!unlockHandler) return;
  window.removeEventListener("pointerdown", unlockHandler, true);
  window.removeEventListener("touchstart", unlockHandler, true);
  window.removeEventListener("keydown", unlockHandler, true);
  unlockHandler = null;
  unlockArmed = false;
}

function armSound() {
  if (unlockArmed || audioPlayed) return;
  unlockArmed = true;
  const unlock = () => {
    try {
      if (!audio) {
        const AC = window.AudioContext || window.webkitAudioContext;
        if (AC) audio = new AC();
      }
      if (audio) audio.resume().then(() => { if (!audioPlayed) { audioPlayed = true; soundScore(audio); } }).catch(() => {});
    } catch {}
    const hint = document.querySelector(".intro-sound");
    if (hint) hint.hidden = true;
    disarmSound();
  };
  unlockHandler = unlock;
  window.addEventListener("pointerdown", unlock, true);
  window.addEventListener("touchstart", unlock, true);
  window.addEventListener("keydown", unlock, true);
}

function letters(word) {
  return [...word].map((ch) => h("span", { class: "intro-letter" }, ch));
}

export function playIntro() {
  const ms = Number(globalThis.ELLA_INTRO_MS ?? DEFAULT_MS);
  if (!(ms > 0) || !document.querySelector("#overlay-root")) return;
  const host = document.querySelector("#overlay-root");
  const reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const hold = reduce ? Math.min(ms, 1400) : ms;
  const soundOk = playSound();
  if (!soundOk) armSound();
  tg.haptic("medium");

  const soundHint = h("button", { class: "intro-sound", hidden: soundOk, onclick: () => {
    if (playSound()) soundHint.hidden = true;
  } }, "Tap for sound");
  const skip = () => {
    disarmSound();
    el.classList.add("fade");
    setTimeout(() => el.remove(), 520);
  };
  const el = h("div", { class: "intro", role: "presentation", "aria-label": "Ella Gaming intro" },
    h("div", { class: "intro-veil" }),
    h("div", { class: "intro-stage" },
      h("div", { class: "intro-orbit" }), h("i", { class: "intro-ring r1" }), h("i", { class: "intro-ring r2" }),
      h("div", { class: "intro-mark" }, h("span", { class: "intro-mark-glow" }), h("img", { src: "assets/logo.svg", alt: "" })),
      h("div", { class: "intro-word" }, h("span", { class: "intro-shine" }),
        h("span", { class: "intro-main" }, letters("Ella")),
        h("span", { class: "intro-dot" }),
        h("span", { class: "intro-sub" }, letters("gaming"))),
      h("span", { class: "intro-line" }),
      h("div", { class: "intro-sparks" }, ...Array.from({ length: 8 }, () => h("i", {})))),
    h("button", { class: "intro-skip", onclick: skip }, "Skip"),
    soundHint);
  host.append(el);
  tg.haptic("light");
  setTimeout(() => tg.haptic("heavy"), 950);
  setTimeout(() => {
    if (el.isConnected) {
      disarmSound();
      el.classList.add("fade");
      setTimeout(() => el.remove(), 520);
    }
  }, Math.max(900, hold - (reduce ? 300 : 0)));
  setTimeout(() => { tg.notify("success"); }, Math.min(hold - 150, 1800));
}
