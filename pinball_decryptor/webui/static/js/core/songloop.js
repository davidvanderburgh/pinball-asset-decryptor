// PAD-2728: a part of a song played round and round, without a gap at the join, while the part is being changed. An <audio>
// cannot do it: a seek is heard. The song is a 16-bit WAV (webui/song_cut.py); the seconds of it that are needed next are
// fetched, and handed to the audio clock back to back, to the sample. What plays is what core/song_cut.py save() writes,
// its 4 ms fades at the ends as well.

const FADE = 0.004;          // seconds (song_cut._FADE)
const AHEAD = 2.5;           // seconds handed over ahead: a window behind another one runs its timers once a second
const SOON = 0.03;           // seconds from now a change is heard
const JUMP = 0.15;           // seconds between two jumps to a new start, or a drag would be a buzz
const KEEP = 16;             // seconds of the song kept in memory

// Python's round(): a half goes to the even one
const round = (x) => { const r = Math.round(x); return Math.abs(x % 1) === 0.5 && r % 2 ? r - 1 : r; };

// the samples of a part in seconds, as save() takes them: {a, b, fadeIn, fadeOut}
export function frames(part, rate, total) {
  const a = Math.max(0, Math.min(total, round(part.start * rate)));
  const b = Math.max(a + 1, Math.min(total, round(part.end * rate)));
  const fade = Math.min(Math.floor(FADE * rate), (b - a) >> 1);
  return { a, b, fadeIn: a > 0 ? fade : 0, fadeOut: b < total ? fade : 0 };
}

// the next samples to play from *at*: no further than the part's end or the second of the song they are in
export function piece(p, at, rate) {
  const from = at >= p.a && at < p.b ? at : p.a;
  const chunk = Math.floor(from / rate);
  return { from, n: Math.min(p.b, (chunk + 1) * rate) - from, chunk };
}

// a sample as save() leaves it
export function faded(v, frame, p) {
  if (frame - p.a < p.fadeIn) return Math.trunc((v * (frame - p.a)) / p.fadeIn);
  if (p.b - 1 - frame < p.fadeOut) return Math.trunc((v * (p.b - 1 - frame)) / p.fadeOut);
  return v;
}

// where the sound of a WAV is: {rate, channels, from, total} from its first bytes, or null
export function wavHead(buf) {
  const d = new DataView(buf), id = (o) => String.fromCharCode(d.getUint8(o), d.getUint8(o + 1), d.getUint8(o + 2), d.getUint8(o + 3));
  if (d.byteLength < 12 || id(0) !== "RIFF" || id(8) !== "WAVE") return null;
  let rate = 0, channels = 0;
  for (let o = 12; o + 8 <= d.byteLength;) {
    const size = d.getUint32(o + 4, true);
    if (id(o) === "fmt ") { channels = d.getUint16(o + 10, true); rate = d.getUint32(o + 12, true); }
    if (id(o) === "data") return rate && channels ? { rate, channels, from: o + 8, total: Math.floor(size / (2 * channels)) } : null;
    o += 8 + size + (size & 1);
  }
  return null;
}

export class SongLoop {
  // context(rate): another audio context than the computer's (the proof script draws to a file)
  constructor(url, { onFail = () => {}, context, ahead = AHEAD } = {}) {
    this.url = url; this.onFail = onFail; this.context = context; this.ahead = ahead;
    this.ctx = null; this.head = null; this.chunks = new Map();
    this.part = null; this.p = null; this.run = 0; this.on = false; this.closed = false;
    this.opening = this.open().catch(() => null);
  }
  async bytes(from, n) {
    const r = await fetch(this.url, { headers: { Range: `bytes=${from}-${from + n - 1}` } });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    const b = await r.arrayBuffer();
    return r.status === 206 ? b : b.slice(from, from + n);
  }
  async open() { this.head = wavHead(await this.bytes(0, 65536)); return this.head; }
  chunk(i) {                                            // one second of the song
    let c = this.chunks.get(i);
    if (c) this.chunks.delete(i);
    else {
      const h = this.head, size = 2 * h.channels, n = Math.min(h.rate, h.total - i * h.rate);
      c = this.bytes(h.from + i * h.rate * size, n * size).then((b) => new Int16Array(b, 0, b.byteLength >> 1));
      c.catch(() => this.chunks.delete(i));
    }
    this.chunks.set(i, c);                              // the last one used is last
    if (this.chunks.size > KEEP) this.chunks.delete(this.chunks.keys().next().value);
    return c;
  }
  makeContext(rate) {
    if (this.context) return this.context(rate);
    const AC = window.AudioContext || window.webkitAudioContext;
    try { return new AC({ sampleRate: rate }); } catch (e) { return new AC(); }   // a rate it cannot do: it resamples
  }
  // -> whether it plays
  async play(part) {
    this.on = true; this.part = part;
    try {
      // made in the click itself when the song's rate is known by now: a browser can refuse one made later
      if (this.head && !this.ctx) this.ctx = this.makeContext(this.head.rate);
      if (!this.head) { await this.opening; if (!this.head) await this.open(); }
      if (!this.head) throw new Error("not a WAV");
      if (!this.on || this.closed) return false;
      if (!this.ctx) this.ctx = this.makeContext(this.head.rate);
      if (this.ctx.state === "suspended" && this.ctx.resume) await this.ctx.resume();
    } catch (e) { this.on = false; return false; }
    if (!this.on || this.closed) return false;
    this.cut(0);
    this.p = frames(this.part, this.head.rate, this.head.total);
    this.begin(this.p.a);
    return true;
  }
  // from sample *at* of the song, as soon as it can be heard
  begin(at) {
    const ctx = this.ctx, out = ctx.createGain();
    out.connect(ctx.destination);
    // on a whole sample: between two, the browser blends them and the song loses its top
    const t0 = Math.ceil((ctx.currentTime + SOON) * ctx.sampleRate) / ctx.sampleRate;
    this.line = { out, t0, done: 0, at, srcs: [], spans: [], round: 0 };
    this.jumped = ctx.currentTime;
    this.pump();
  }
  // nothing handed over is heard from *when* on (0: now). *smooth*: it fades, as the sound does not go on from there
  cut(when, smooth = true) {
    const line = this.line, ctx = this.ctx;
    this.run++; clearTimeout(this.timer); clearTimeout(this.later);
    this.later = 0;
    if (!line || !ctx) return;
    const t = when || ctx.currentTime + 0.01;
    if (smooth) { line.out.gain.setValueAtTime(1, Math.max(ctx.currentTime, t - 0.006)); line.out.gain.linearRampToValueAtTime(0, t); }
    for (const s of line.srcs) {
      if (s.end <= t) continue;
      try { s.src.stop(Math.max(t, ctx.currentTime)); } catch (e) { /* it is over */ }
      s.end = t;                                        // a later change must not stop it later: it would sound twice
    }
    this.line = null;
  }
  setPart(part) {
    this.part = part;
    if (!this.on || !this.line || !this.head) return;
    const rate = this.head.rate, p = frames(part, rate, this.head.total);
    if (p.a === this.p.a && p.b === this.p.b) return;
    const line = this.line, ctx = this.ctx;
    // the sample the change is made at: a whole one, or the join of old and new is a click
    const n = Math.ceil((ctx.currentTime + SOON - line.t0) * rate), span = line.spans.find((s) => n >= s.k && n < s.k + s.n);
    const at = span ? span.from + n - span.k : -1;
    if (at >= p.a && at < p.b) {                         // inside the new part: it plays on
      const next = { out: line.out, t0: line.t0, done: n, at, srcs: line.srcs, round: line.round,
        spans: line.spans.filter((s) => s.k < n).map((s) => ({ ...s, n: Math.min(s.n, n - s.k) })) };
      this.cut(line.t0 + n / rate, false);
      next.round = next.spans.length ? next.spans[next.spans.length - 1].round : 0;
      this.p = p; this.line = next;
      this.pump();
      return;
    }
    clearTimeout(this.later);                            // outside: from the new start, but not with every step of a drag
    const wait = JUMP - (ctx.currentTime - this.jumped);
    if (wait > 0) { this.later = setTimeout(() => { this.later = 0; if (this.on) this.setPart(this.part); }, wait * 1000); return; }
    this.cut(0);
    this.p = p;
    this.begin(p.a);
  }
  async pump() {
    const run = this.run, line = this.line, ctx = this.ctx, p = this.p, { rate, channels } = this.head;
    try {
      while (run === this.run && line.t0 + line.done / rate < ctx.currentTime + this.ahead) {
        const next = piece(p, line.at, rate);
        const data = await this.chunk(next.chunk);
        if (run !== this.run) return;
        const n = Math.min(next.n, Math.floor(data.length / channels) - (next.from - next.chunk * rate));
        if (n <= 0) throw new Error("the song is shorter than it says");
        const buf = ctx.createBuffer(channels, n, rate);
        for (let c = 0; c < channels; c++) {
          const out = buf.getChannelData(c);
          for (let i = 0, k = (next.from - next.chunk * rate) * channels + c; i < n; i++, k += channels) out[i] = faded(data[k], next.from + i, p) / 32768;
        }
        // read too slowly: it goes on a little later, where it was
        if (line.t0 + line.done / rate < ctx.currentTime + 0.005) line.done = Math.ceil((ctx.currentTime + SOON - line.t0) * rate);
        if (line.spans.length && next.from === p.a) line.round++;
        const src = ctx.createBufferSource(), when = line.t0 + line.done / rate;
        src.buffer = buf; src.connect(line.out); src.start(when);
        line.srcs.push({ src, end: when + n / rate });
        line.spans.push({ k: line.done, from: next.from, n, round: line.round });
        line.done += n; line.at = next.from + n;
        line.srcs = line.srcs.filter((s) => s.end > ctx.currentTime - 1);
        while (line.spans.length > 2 && line.t0 + (line.spans[1].k / rate) < ctx.currentTime - 1) line.spans.shift();
      }
    } catch (e) {
      if (run === this.run) { this.stop(); this.onFail(); }
      return;
    }
    if (run === this.run) this.timer = setTimeout(() => this.pump(), 250);
  }
  // what is heard now: {t, round}, seconds of the song and how many times it went over the join; null before the first
  now() {
    const line = this.line;
    if (!line || !line.spans.length) return null;
    const rate = this.head.rate, k = (this.ctx.currentTime - (this.ctx.outputLatency || 0) - line.t0) * rate;
    let s = line.spans[0];
    for (const next of line.spans) if (next.k <= k) s = next;
    return { t: (s.from + Math.max(0, Math.min(s.n, k - s.k))) / rate, round: s.round };
  }
  stop() { this.on = false; this.cut(0); }
  close() {
    this.closed = true; this.stop();
    if (this.ctx && this.ctx.close) { const c = this.ctx; setTimeout(() => c.close().catch(() => {}), 50); }
    this.ctx = null; this.chunks.clear();
  }
}
