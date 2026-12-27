// The pinball game's sound effects and music (PAD-2541). All of it is made up as it plays: plain waves and noise, no
// sound files, and no tune taken from anywhere. A table's tune comes from its number and its look, so the same table
// always has the same one. The page makes the sound, not the table's worker, which has no way to; sound.js is loaded the
// first time either switch is on.

import { rng } from "./table.js";

// each look's key note, scale, speed and lead voice
export const TUNES = {
  city: { root: 45, scale: [0, 2, 3, 5, 7, 8, 10], bpm: 116, lead: "sawtooth", chords: [[0, 5, 2, 6], [0, 3, 5, 6]] },
  space: { root: 41, scale: [0, 2, 4, 6, 7, 9, 11], bpm: 96, lead: "triangle", chords: [[0, 1, 4, 0], [0, 4, 1, 5]] },
  sea: { root: 43, scale: [0, 2, 3, 5, 7, 9, 10], bpm: 104, lead: "square", chords: [[0, 3, 0, 6], [0, 6, 3, 4]] },
  desert: { root: 40, scale: [0, 1, 4, 5, 7, 8, 10], bpm: 108, lead: "square", chords: [[0, 1, 0, 6], [0, 3, 1, 0]] },
  peaks: { root: 43, scale: [0, 2, 4, 5, 7, 9, 11], bpm: 112, lead: "triangle", chords: [[0, 4, 5, 3], [0, 3, 0, 4]] },
  circuit: { root: 38, scale: [0, 2, 3, 5, 7, 8, 10], bpm: 128, lead: "square", chords: [[0, 0, 5, 6], [0, 6, 5, 4]] },
};
const hz = (note) => 440 * 2 ** ((note - 69) / 12);

// The tune as notes, 16 steps to a bar: a lead made of three short phrases, a bass and a run of chord notes. 16 bars,
// the second eight a little higher
export function tune(theme, seed) {
  const t = TUNES[theme], r = rng(seed ^ 0x1f83d9ab), pick = (l) => l[Math.floor(r() * l.length)];
  const deg = (d) => t.root + 12 * Math.floor(d / 7) + t.scale[((d % 7) + 7) % 7];
  const chords = pick(t.chords), rhythm = () => { const on = []; for (let s = 0; s < 16;) { const n = pick([2, 2, 3, 4, 4]); if (r() < 0.86) on.push([s, Math.min(n, 16 - s)]); s += n; } return on; };
  const phrases = [0, 1, 2].map(() => rhythm().map(([s, n]) => [s, n, Math.floor(r() * 3) * 2, Math.floor(r() * 3) - 1]));
  const order = [0, 1, 0, 2, 0, 1, 2, 1], bassline = pick([[0, 0, 7, 0, 0, 7, 0, 4], [0, 7, 0, 7, 4, 7, 0, 7], [0, 0, 0, 7, 0, 0, 4, 7]]), run = pick([[0, 2, 4, 7], [4, 2, 0, 2], [0, 4, 2, 7]]);
  const steps = [];
  for (let bar = 0; bar < 16; bar++) {
    const c = chords[bar % 4], up = bar >= 8 ? 2 : 0, lead = phrases[order[bar % 8]];
    for (let s = 0; s < 16; s++) {
      const l = lead.find((n) => n[0] === s);
      steps.push({
        lead: l ? [deg(c + 14 + l[2] + up + (s % 8 ? l[3] : 0)), l[1]] : null,
        bass: s % 2 ? null : deg(c + bassline[s / 2] - 0),
        run: s % 2 && bar % 8 < 4 ? null : deg(c + 14 + run[s % 4]),
        drum: s % 8 === 0 ? "kick" : s % 8 === 4 ? "snare" : s % 2 === 0 ? "hat" : null,
      });
    }
  }
  return { steps, bpm: t.bpm, lead: t.lead };
}

export class Sound {
  constructor(ctx) {
    this.ctx = ctx;
    const out = ctx.createDynamicsCompressor();             // many hits at once must not crackle
    out.threshold.value = -14; out.ratio.value = 8;
    const half = ctx.createGain(), soft = ctx.createWaveShaper(); half.gain.value = 0.5;
    soft.curve = Float32Array.from({ length: 1025 }, (_, i) => Math.tanh((i - 512) / 256));
    out.connect(half); half.connect(soft); soft.connect(ctx.destination);
    const bus = (v) => { const g = ctx.createGain(); g.gain.value = v; g.connect(out); return g; };
    this.fx = bus(1.1); this.band = bus(0.15);
    const n = Math.floor(ctx.sampleRate * 0.5), buf = ctx.createBuffer(1, n, ctx.sampleRate), d = buf.getChannelData(0), r = rng(7);
    for (let i = 0; i < n; i++) d[i] = r() * 2 - 1;
    this.hiss = buf; this.mood = "play"; this.at = 0; this.step = 0; this.song = null;
  }
  // sung: the note holds before it lets go, as a tune's notes do; otherwise it is struck and dies away
  tone(bus, type, from, to, at, dur, v, sung = false) {
    const o = this.ctx.createOscillator(), g = this.ctx.createGain();
    o.type = type; o.frequency.setValueAtTime(from, at);
    if (to !== from) o.frequency.exponentialRampToValueAtTime(Math.max(20, to), at + dur);
    g.gain.setValueAtTime(0, at); g.gain.linearRampToValueAtTime(v, at + 0.004);
    if (sung) { g.gain.linearRampToValueAtTime(v * 0.55, at + dur * 0.7); g.gain.linearRampToValueAtTime(0, at + dur); } else g.gain.exponentialRampToValueAtTime(0.0008, at + dur);
    o.connect(g); g.connect(bus); o.start(at); o.stop(at + dur + 0.02);
  }
  noise(bus, type, freq, at, dur, v) {
    const s = this.ctx.createBufferSource(), f = this.ctx.createBiquadFilter(), g = this.ctx.createGain();
    s.buffer = this.hiss; f.type = type; f.frequency.value = freq;
    g.gain.setValueAtTime(v, at); g.gain.exponentialRampToValueAtTime(0.0008, at + dur);
    s.connect(f); f.connect(g); g.connect(bus); s.start(at); s.stop(at + dur + 0.02);
  }
  notes(list, gap, at, type = "square", v = 0.22) { list.forEach((n, i) => this.tone(this.fx, type, hz(n), hz(n), at + i * gap, gap * 1.5, v, true)); }

  play(name, v, at = this.ctx.currentTime) {
    const fx = this.fx, t = (type, a, b, dur, vol, late = 0) => this.tone(fx, type, a, b, at + late, dur, vol), n = (type, f, dur, vol, late = 0) => this.noise(fx, type, f, at + late, dur, vol);
    switch (name) {
      case "flip": n("bandpass", 1500, 0.035, 0.5); t("triangle", 190, 70, 0.06, 0.5); break;
      case "launch": n("lowpass", 700 + 1500 * v, 0.28, 0.5); t("triangle", 120, 420 + 500 * v, 0.25, 0.35); break;
      case "bumper": t("square", 300 + 90 * (v % 5), 140, 0.13, 0.3); t("triangle", 110, 50, 0.1, 0.7); break;
      case "sling": t("sawtooth", 420, 130, 0.07, 0.22); n("bandpass", 2200, 0.04, 0.4); break;
      case "post": t("triangle", 520, 380, 0.04, 0.25); break;
      case "spinner": for (let i = 0; i < Math.min(8, 2 + Math.round(v)); i++) t("square", 1250 + 40 * i, 1100, 0.03, 0.12, i * 0.055); break;
      case "target": t("square", 880, 1320, 0.1, 0.22); t("sine", 1760, 1760, 0.22, 0.2); break;
      case "lane": t("sine", 988, 988, 0.12, 0.3); t("sine", 1319, 1319, 0.2, 0.3, 0.07); break;
      case "in": t("sine", 784, 784, 0.1, 0.25); break;
      case "out": t("sawtooth", 330, 110, 0.4, 0.2); break;
      case "saucer": t("sine", 220, 660, 0.3, 0.4); t("square", 440, 880, 0.3, 0.1); break;
      case "eject": case "fling": t("triangle", 160, 520, 0.09, 0.6); n("bandpass", 1200, 0.06, 0.4); break;
      case "magnet": for (let i = 0; i < 8; i++) t("sawtooth", 62 + i * 6, 58 + i * 6, 0.11, 0.24, i * 0.095); break;
      case "disc": t("triangle", 180, 320, 0.25, 0.25); t("triangle", 320, 180, 0.25, 0.2, 0.2); break;
      case "captive": n("highpass", 3000, 0.03, 0.4); t("sine", 2100, 2050, 0.18, 0.3); t("square", 1047, 1047, 0.12, 0.16, 0.05); break;
      case "ramp": t("sawtooth", 260, 1100, 0.35, 0.16); this.notes([72, 76, 79], 0.07, at + 0.2, "square", 0.16); break;
      case "saved": this.notes([67, 72], 0.09, at); break;
      case "show_bank": this.notes([67, 71, 74, 79], 0.07, at); break;
      case "show_lanes": this.notes([72, 74, 76, 79, 84], 0.06, at); break;
      case "show_pops": this.notes([60, 72, 60, 72], 0.05, at, "sawtooth", 0.14); break;
      case "show_jackpot": n("lowpass", 900, 0.5, 0.5); this.notes([60, 64, 67, 72, 76, 79, 84], 0.075, at, "square", 0.26); this.notes([48, 55, 60], 0.18, at, "sawtooth", 0.18); break;
      case "show_multi": for (let i = 0; i < 6; i++) t("sawtooth", i % 2 ? 740 : 554, i % 2 ? 740 : 554, 0.12, 0.2, i * 0.12); this.notes([72, 79, 84], 0.09, at + 0.72); break;
      case "show_drain": this.notes([67, 63, 60, 55], 0.13, at, "triangle", 0.4); break;
      case "show_over": this.notes([72, 67, 64, 60, 55, 48], 0.17, at, "triangle", 0.4); break;
      default:
    }
  }

  // ---- the music: asked every little while to write the next moment of it
  start(theme, seed) { this.song = tune(theme, seed); this.step = 0; this.at = this.ctx.currentTime + 0.08; }
  stop() { this.song = null; }
  write(until) {
    if (!this.song || this.mood === "over") { this.at = 0; return; }
    if (this.at < this.ctx.currentTime) this.at = this.ctx.currentTime + 0.05;       // it was paused, or the page was busy
    const multi = this.mood === "multi", gap = 15 / (this.song.bpm * (multi ? 1.16 : 1)), b = this.band;
    for (; this.at < until; this.at += gap, this.step++) {
      const s = this.song.steps[this.step % this.song.steps.length], a = this.at;
      if (s.lead) { const f = hz(s.lead[0] + (multi ? 12 : 0)); this.tone(b, this.song.lead, f, f, a, gap * s.lead[1] * 0.95, 0.3, true); }
      if (s.bass) this.tone(b, "triangle", hz(s.bass - 12), hz(s.bass - 12), a, gap * 1.8, 0.85, true);
      if (s.run) this.tone(b, "square", hz(s.run), hz(s.run), a, gap * 0.9, 0.08, true);
      if (s.drum === "kick" || (multi && this.step % 4 === 0)) this.tone(b, "sine", 150, 44, a, 0.13, 1);
      if (s.drum === "snare") this.noise(b, "bandpass", 1900, a, 0.12, 0.6);
      if (s.drum === "hat" || (multi && this.step % 2)) this.noise(b, "highpass", 7000, a, 0.035, 0.22);
    }
  }
}
