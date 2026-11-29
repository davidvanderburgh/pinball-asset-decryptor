// vm_engine.js - the video mode engine in WebAssembly (PAD-1657), for the app's player
// (PAD-1659) and for tests under Node. The same C as the machine runs.
//
//   const vm = await VideoModeEngine.create(wasmBytes);
//   vm.load(packBytes); vm.start(seed, level);
//   while (vm.step(buttons)) { vm.drawWords(); vm.events(); vm.cues(); }
//
// buttons: 1 left, 2 right, 4 action, 8 the clip the engine asked for has ended.
export const IN = { LEFT: 1, RIGHT: 2, ACTION: 4, CLIP_DONE: 8 };
const NONE = -0x7fffffff - 1;     // vm_engine.h NONE: a place's depth left to its thing

export class VideoModeEngine {
  static async create(wasmBytes) {
    const { instance } = await WebAssembly.instantiate(wasmBytes, {});
    return new VideoModeEngine(instance.exports);
  }
  constructor(x) { this.x = x; }
  mem() { return this.x.memory.buffer; }
  load(bytes) {
    if (bytes.length > this.x.vmw_pack_max()) return 3;
    new Uint8Array(this.mem(), this.x.vmw_pack_buf(), bytes.length).set(bytes);
    return this.x.vmw_load(bytes.length);
  }
  errAt() { return this.x.vmw_err_at(); }
  // PAD-1676: the dots renderer (vm_dots.c), the same C as the dot-matrix machines'. set: the bytes of a dots picture
  // set (core/video_mode/dots.py set_blob); bands: [[phase, top], ...]; panel 0 colour, 1 mono
  dotsLoad(set) {
    this.x.vmw_dots_clear();
    if (!set || set.length < 8) return 0;
    const dv = new DataView(set.buffer, set.byteOffset, set.byteLength), n = dv.getUint16(6, true), base = 8 + 12 * n;
    const max = this.x.vmw_dots_mem_max(), mem = new Uint8Array(this.mem(), this.x.vmw_dots_mem(), max);
    let used = 0;
    for (let k = 0; k < n; k++) {
      const r = 8 + 12 * k, atlas = dv.getUint16(r, true), w = dv.getUint16(r + 2, true), h = dv.getUint16(r + 4, true);
      const off = dv.getUint32(r + 8, true), len = w * h * 4;
      if (off + len > max || base + off + len > set.length) continue;
      mem.set(set.subarray(base + off, base + off + len), off);
      if (this.x.vmw_dots_pic(atlas, off, w, h)) used++;
    }
    return used;
  }
  dotsPanel(bandTop, panel = 0, mono = 0xFF8C1A, bands = []) {
    this.x.vmw_dots_panel(bandTop | 0, panel | 0, mono >>> 0);
    for (const [ph, top] of bands) this.x.vmw_dots_phase_band(ph | 0, top | 0);
  }
  dotsBand() { return this.x.vmw_dots_band(); }
  dots() { return new Uint8Array(this.mem(), this.x.vmw_dots(), 128 * 32 * 3).slice(); }
  start(seed, level = 0) { this.x.vmw_start(seed >>> 0, level | 0); }
  // PAD-1659: start at another card (the player's "Start here"); false when there is no such card
  startAt(seed, level, card) { return this.x.vmw_start_at(seed >>> 0, level | 0, card | 0) !== 0; }
  // the sound calibration (PAD-1663): ms this place's sound is heard after the step that cued it. Kept across start.
  audioOffset(ms) { this.x.vmw_audio_offset(ms | 0); }
  // ms of the phase's music played so far by the engine's clock, and the phase's kind (7: rhythm)
  songMs() { return this.x.vmw_song_ms(); }
  songSteps() { return this.x.vmw_song_steps(); }
  kind() { return this.x.vmw_kind(); }
  card() { return this.x.vmw_card(); }
  phase() { return this.x.vmw_phase(); }
  phaseT() { return this.x.vmw_phase_t(); }
  phaseLen() { return this.x.vmw_phase_len(); }
  stepNo() { return this.x.vmw_step_no() >>> 0; }
  dropped() { return this.x.vmw_dropped() >>> 0; }
  health() { return this.x.vmw_health(); }
  things() { return this.x.vmw_things(); }
  // every live thing's hit box: [team, shape (0 box, 1 circle), x, y, w, h] * n, stage px 16.16 (a copy)
  hitBoxes() {
    const n = this.x.vmw_hits();
    return new Int32Array(this.mem(), this.x.vmw_hits_buf(), n * 6).slice();
  }
  step(input) { return this.x.vmw_step(input >>> 0) !== 0; }
  // the draw list's canonical words (header 8, quad 12, box 6): a copy
  drawWords() {
    const n = this.x.vmw_words();
    return new Int32Array(this.mem(), this.x.vmw_words_buf(), n).slice();
  }
  events() {
    const n = this.x.vmw_nevents(), v = new Int32Array(this.mem(), this.x.vmw_events(), n * 4), out = [];
    for (let i = 0; i < n; i++) out.push({ type: v[i * 4], a: v[i * 4 + 1], b: v[i * 4 + 2], c: v[i * 4 + 3] });
    return out;
  }
  cues() {
    const n = this.x.vmw_ncues(), v = new Int32Array(this.mem(), this.x.vmw_cues(), n * 4), out = [];
    for (let i = 0; i < n; i++) out.push({ sound: v[i * 4], op: v[i * 4 + 1], duck: v[i * 4 + 2], fade: v[i * 4 + 3] });
    return out;
  }
  hash() {
    return (this.x.vmw_hash_hi() >>> 0).toString(16).padStart(8, "0") + (this.x.vmw_hash_lo() >>> 0).toString(16).padStart(8, "0");
  }
  state() { return this.x.vmw_state(); }
  outcome() { return this.x.vmw_outcome(); }
  score() { return this.x.vmw_score(); }
  check() { return this.x.vmw_check(); }
  // PAD-1668: what the play pays into the pinball game (vm_pays.h, the machine's calculator). Load the pays table
  // (Int32Array of pays.py's words; empty = pays nothing) and the multiplier passed in before start(); pays() any time.
  paysLoad(words) {
    const w = words || [];
    if (w.length > this.x.vmw_pays_max()) return false;
    new Int32Array(this.mem(), this.x.vmw_pays_buf(), w.length).set(w);
    return this.x.vmw_pays_load(w.length) !== 0;
  }
  paysMult(m) { this.x.vmw_pays_mult(m | 0); }
  lengthPct(pct) { this.x.vmw_length_pct(pct | 0); }   // the operator's length setting, from the next start
  pays(names = []) {
    const o = new Int32Array(this.mem(), this.x.vmw_pays_out(), 20).slice();
    const saved = {};
    names.forEach((n, i) => { if ((o[6] >>> i) & 1) saved[n] = this.x.vmw_pays_saved(i); });
    return { points: (o[1] >>> 0) * 4294967296 + (o[0] >>> 0), add_a_balls: o[2], extra_balls: o[3], jackpots: o[4],
      multiplier: o[5], saved_set: o[6] >>> 0, saved, outcome: o[7], finished: o[8], flawless: o[9], video_score: o[10],
      kills: o[11], pickups: o[12], best_combo: o[13], phases_won: o[14], phases_lost: o[15], won_mask: o[16] >>> 0,
      lost_mask: o[17] >>> 0, mult: o[18], level: o[19] };
  }
  botInit(clipSteps) { this.x.vmw_bot_init(clipSteps); }
  botInput() { return this.x.vmw_bot_input() >>> 0; }
  // PAD-1661, the editor: a phase's still (its first step, past the opening transition; flags 1 = the title card
  // too), a place rewritten in the loaded tables (i over every phase in order; x, y, turn in px / degrees), and
  // each placed thing of the still as drawn: {alive, hidden, x, y, turn, x0, y0, x1, y1} (stage px)
  editStill(phase, flags = 0) { return this.x.vmw_edit_still(phase | 0, flags | 0) !== 0; }
  placeCount() { return this.x.vmw_place_count(); }
  // PAD-1664, the timeline: the phase at a play step with nothing pressed, its draw list built (flags 2: the phase
  // never ends, so all of its timeline can be seen); snapshots a second apart make it instant. seekDirty(from) says
  // every play step from `from` on may have changed; keySet rewrites key i (over every track in order) in the tables.
  seek(phase, step, flags = 0) { return this.x.vmw_seek(phase | 0, step | 0, flags | 0); }
  seekDirty(from = 0) { this.x.vmw_seek_dirty(from | 0); }
  seekSnaps() { return this.x.vmw_seek_snaps(); }
  keyCount() { return this.x.vmw_key_count(); }
  keySet(i, a, b = 0, ox = 0, oy = 0, ix = 0, iy = 0, raw = false) {
    const f = (v) => Math.round(v * 65536) | 0;
    return this.x.vmw_key_set(i | 0, raw ? a | 0 : f(a), f(b), f(ox), f(oy), f(ix), f(iy)) !== 0;
  }
  keyAt(i, step) { return this.x.vmw_key_at(i | 0, step | 0) !== 0; }
  keyInsert(track, pos, step, a, b = 0, ease = 0, raw = false) {
    const f = (v) => Math.round(v * 65536) | 0;
    return this.x.vmw_key_insert(track | 0, pos | 0, step | 0, raw ? a | 0 : f(a), f(b), ease | 0) !== 0;
  }
  placeSet(i, x, y, scale, turn, depth, hidden) {
    const f = (v) => Math.round(v * 65536) | 0;
    return this.x.vmw_place_set(i | 0, f(x), f(y), f(scale), f(turn), depth == null ? NONE : depth | 0, hidden ? 1 : 0) !== 0;
  }
  placeBoxes() {
    const n = this.x.vmw_place_boxes(), v = new Int32Array(this.mem(), this.x.vmw_place_boxes_buf(), n * 9), out = [];
    for (let i = 0; i < n; i++) {
      const o = i * 9;
      out.push(v[o] ? { alive: true, hidden: !!v[o + 1], x: v[o + 2] / 65536, y: v[o + 3] / 65536, turn: v[o + 4] / 65536,
        x0: v[o + 5] / 65536, y0: v[o + 6] / 65536, x1: v[o + 7] / 65536, y1: v[o + 8] / 65536 } : { alive: false });
    }
    return out;
  }
  // PAD-1666: a HUD part's place and size rewritten in the loaded tables (stage px), and after editStill(phase, 2)
  // each part's box as drawn: {drawn, x0, y0, x1, y1} (stage px)
  hudSet(i, x, y, w, h) {
    const f = (v) => Math.round(v * 65536) | 0;
    return this.x.vmw_hud_set(i | 0, f(x), f(y), f(Math.max(0, w || 0)), f(Math.max(0, h || 0))) !== 0;
  }
  // PAD-1666: the particle preview: emitter em (the document's particles first, in order) bursting at (x, y),
  // `steps` steps on, drawn over the still just taken
  editBurst(em, x, y, steps) { return this.x.vmw_edit_burst(em | 0, Math.round(x * 65536) | 0, Math.round(y * 65536) | 0, steps | 0) !== 0; }
  hudCount() { return this.x.vmw_hud_count(); }
  hudBoxes() {
    const n = this.x.vmw_hud_count(), v = new Int32Array(this.mem(), this.x.vmw_hud_boxes_buf(), n * 5), out = [];
    for (let i = 0; i < n; i++) {
      const o = i * 5;
      out.push(v[o] ? { drawn: true, x0: v[o + 1] / 65536, y0: v[o + 2] / 65536, x1: v[o + 3] / 65536, y1: v[o + 4] / 65536 }
        : { drawn: false });
    }
    return out;
  }
}
