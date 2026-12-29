// PAD-2616: what the lights of the drawn room show, by the same rules and times as the machine's own runtime tells the real
// ones (tools/spike2_emu/modes/sdk/room_lights.h rl_wanted, core/room_lights.py). It draws nothing and imports nothing.

export const FLASH_MS = 700, HOLD_MS = 2500, PULSE_MS = 1500, LATE_MS = 1500;
export const NORMAL = { level: 60, color: "#ffc58f" };              // how the room is when no game is played
const FADE = { dim: 1000, color: 500, pulse: 500, flash: 0, over: 1500 };
const APART_MS = 500;                                               // two bright moments never come closer than this
const SHOTS = ["jackpot", "tilt"];

export const rgbOf = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255);
const does = (looks, key) => !!(looks[key] && looks[key].known !== false && looks[key].look !== "nothing");
const mix = (a, b, t) => a.map((v, i) => v + (b[i] - v) * t);

// The state a moment picked on the page stands for, *t* ms after it was picked: a jackpot or a tilt comes out of a game.
export function shown(key, t) {
  if (key === "over") return { playing: false, multiball: false, shots: 0 };
  const shot = SHOTS.includes(key) && t >= 1500;
  return { playing: true, multiball: key === "multiball", shot: shot ? key : "", shots: shot ? 1 : 0, shotAge: t - 1500 };
}

export class RoomLight {
  constructor({ still = false } = {}) {
    this.still = still;
    this.key = "";                      // the moment that shows: over, playing, multiball, jackpot, tilt
    this.sig = "";
    this.since = 0;
    this.from = this.now = [...rgbOf(NORMAL.color), NORMAL.level];
    this.seq = 0;
    this.until = this.lastShot = -1e9;
  }

  // Which moment shows for state *s* = {playing, multiball, shot, shots, shotAge, hold} at *now*
  wanted(looks, s, now) {
    if (s.hold) return does(looks, s.hold) ? s.hold : "over";
    if (s.shots < this.seq) this.seq = 0;                           // another run counts from nothing
    const running = SHOTS.includes(this.key) && now < this.until && does(looks, this.key);
    if (s.playing && s.shot && s.shots > this.seq && does(looks, s.shot)) {
      if (running && (this.key === s.shot || now - this.lastShot < APART_MS)) this.seq = s.shots;       // one flash
      else if ((s.shotAge || 0) < LATE_MS && now - this.lastShot >= APART_MS) {
        this.seq = s.shots;
        this.lastShot = now;
        this.until = now + (looks[s.shot].look === "flash" ? FLASH_MS : HOLD_MS);
        return s.shot;
      }
    }
    if (s.playing && running) return this.key;
    if (s.playing && s.multiball && does(looks, "multiball")) return "multiball";
    if (s.playing && does(looks, "playing")) return "playing";
    return "over";
  }

  // {rgb, level, key, moving}: the light at *now*, and whether it changes by itself from here
  at(looks, s, now) {
    const key = this.wanted(looks, s, now);
    const l = key === "over" ? { look: "over", ...NORMAL } : looks[key];
    const color = l.look === "dim" ? NORMAL.color : l.color;        // a dimmed light keeps the color it has
    const sig = `${key}|${l.look}|${l.level}|${color}|${s.hold || ""}`;
    if (sig !== this.sig) {
      if (key !== this.key || l.look !== this.look) { this.from = this.now; this.since = now; }
      else if (now - this.since >= FADE[l.look]) this.from = null;  // the slider or the color box: at once
      Object.assign(this, { sig, key, look: l.look });
    }
    const fade = this.still ? 0 : FADE[l.look];
    const t = !this.from || !fade ? 1 : Math.min(1, (now - this.since) / fade);
    let level = l.level;
    const pulses = l.look === "pulse" && !this.still && !s.hold;
    if (pulses) level *= 0.625 + 0.375 * Math.cos(Math.PI * Math.max(0, now - this.since - fade) / PULSE_MS);
    this.now = t < 1 ? mix(this.from, [...rgbOf(color), level], t) : [...rgbOf(color), level];
    return { rgb: this.now.slice(0, 3), level: this.now[3], key, look: l.look,
      moving: t < 1 || pulses || (SHOTS.includes(key) && !s.hold) };
  }
}
