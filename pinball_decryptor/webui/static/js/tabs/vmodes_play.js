// The video mode player (PAD-1659): "sample it on the computer". The machine's own engine (PAD-1657), built for the
// browser (core/video_mode/engine/vm_engine.wasm, loaded through its vm_engine.js), plays the mode 60 steps a
// second, and this file is its WebGL backend: it draws the engine's draw list the way the plan's section 4 says
// every backend must (list order, premultiplied pictures, normal and add blending, shake, flash), on the 1360x768
// stage fitted crisply to the pane. Nothing here decides anything about the game: what plays is the engine's.
//
// Buttons: Left Shift / Right Shift are the flipper buttons, Space is Action, Enter is Start (a gamepad's shoulder
// buttons, A and Start do the same; the on-screen buttons take the mouse). The play bar: pause, step one frame,
// restart, slow motion, the machine's frame rate (60, or the about 29 a real Spike 2 draws), recording the buttons
// and replaying them (the replay must end on the recorded draw list hash, the same hash the native build gives),
// hit boxes, and what a step and a frame cost against the machine's budgets. Sounds play through Web Audio,
// on from the start (PAD-1761; Play is the click that lets the page sound). Python half: webui/tabs/vmodes.py play_open / play_save / play_recording.

import { html, useEffect, useRef, useState, Button, Seg, Chip, Check, Note, Icon, Spinner, Modal, tip, call, cx,
         mediaUrl } from "../core/ui.js";

const IN = { LEFT: 1, RIGHT: 2, ACTION: 4, CLIP_DONE: 8 };
const STEP_MS = 1000 / 60;
const MAX_STEPS_A_FRAME = 4;          // the plan's cadence rule: beyond this the game slows rather than skips
const MACHINE_FPS = 29;               // what a real Spike 2 draws, about (video_mode_spike2_drawing.md)
const NO_FILE_CLIP_STEPS = 120;       // a clip with no file yet stands as a card this long, then ends
const K_RHYTHM = 7;                   // vm_engine.h VM_K_RHYTHM
const CALIB_KEY = "pad.vmode.audio_offset_ms";   // the player's sound calibration (PAD-1663)
const SYNC_MAX = 8;                   // a rhythm phase catches up on its music by up to this many steps a frame
export function readCalib() { const v = Number(localStorage.getItem(CALIB_KEY)); return Number.isFinite(v) ? Math.max(-500, Math.min(500, Math.round(v))) : 0; }
export function writeCalib(ms) { localStorage.setItem(CALIB_KEY, String(Math.round(ms))); }
const FX = 65536;
const EV = ["", "clip_start", "clip_stop", "phase_start", "phase_won", "phase_lost", "score", "kill", "pickup", "hurt",
            "fire", "hit", "finished", "prompt_good", "prompt_perfect", "prompt_miss"];
// a team's hue on the hit box overlay (plan section 6): player, enemy, enemy shot, player shot, pickup, health, scenery
const TEAM_VAR = ["--info", "--err", "--warn", "--warn", "--ok", "--ok", "--ink-3"];
export const TEAM_HEX = { player: "#5b9bd5", enemy: "#d9534f", enemy_shot: "#e0a030", player_shot: "#e0a030",
                   pickup: "#4caf50", health: "#4caf50", scenery: "#888888" };

// ---- the engine module, loaded once ---------------------------------------------------------------------------
let engineLoad = null;
export async function newEngine(jsPath, wasmPath) {
  if (!engineLoad) {
    engineLoad = (async () => {
      const mod = await import(mediaUrl(jsPath));
      const r = await fetch(mediaUrl(wasmPath));
      if (!r.ok) throw new Error("the engine file did not load (" + r.status + ")");
      return { mod, bytes: await r.arrayBuffer() };
    })();
    engineLoad.catch(() => { engineLoad = null; });
  }
  const { mod, bytes } = await engineLoad;
  return mod.VideoModeEngine.create(bytes);
}

// ---- the WebGL backend ----------------------------------------------------------------------------------------
const VS = `attribute vec2 a_pos; attribute vec2 a_uv; attribute vec4 a_col;
uniform vec2 u_stage; uniform vec4 u_view; varying vec2 v_uv; varying vec4 v_col;
void main() { vec2 p = (a_pos * u_view.xy + u_view.zw) / u_stage * 2.0 - 1.0; gl_Position = vec4(p.x, -p.y, 0.0, 1.0); v_uv = a_uv; v_col = a_col; }`;
const FS = `precision mediump float; uniform sampler2D u_tex; varying vec2 v_uv; varying vec4 v_col;
void main() { gl_FragColor = texture2D(u_tex, v_uv) * v_col; }`;
const FLOATS = 8;                     // x, y, u, v, r, g, b, a
const MAX_ENTRIES = 3072 + 2;

function rgba(c) {                    // 0xRRGGBBAA, straight alpha -> premultiplied floats
  const a = (c & 255) / 255;
  return [((c >>> 24) & 255) / 255 * a, ((c >>> 16) & 255) / 255 * a, ((c >>> 8) & 255) / 255 * a, a];
}

export class GLStage {
  constructor(canvas, W, H) {
    const opts = { alpha: false, premultipliedAlpha: true, antialias: false, preserveDrawingBuffer: true };
    const gl = canvas.getContext("webgl2", opts) || canvas.getContext("webgl", opts);
    if (!gl) throw new Error("this browser has no WebGL");
    this.gl = gl; this.W = W; this.H = H; this.canvas = canvas;
    const sh = (type, src) => {
      const s = gl.createShader(type);
      gl.shaderSource(s, src); gl.compileShader(s);
      if (!gl.getShaderParameter(s, gl.COMPILE_STATUS)) throw new Error(gl.getShaderInfoLog(s));
      return s;
    };
    const p = gl.createProgram();
    gl.attachShader(p, sh(gl.VERTEX_SHADER, VS)); gl.attachShader(p, sh(gl.FRAGMENT_SHADER, FS));
    gl.linkProgram(p);
    if (!gl.getProgramParameter(p, gl.LINK_STATUS)) throw new Error(gl.getProgramInfoLog(p));
    gl.useProgram(p);
    this.verts = new Float32Array(MAX_ENTRIES * 6 * FLOATS);
    this.buf = gl.createBuffer();
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buf);
    gl.bufferData(gl.ARRAY_BUFFER, this.verts.byteLength, gl.DYNAMIC_DRAW);
    const at = (name, n, off) => {
      const l = gl.getAttribLocation(p, name);
      gl.enableVertexAttribArray(l);
      gl.vertexAttribPointer(l, n, gl.FLOAT, false, FLOATS * 4, off * 4);
    };
    at("a_pos", 2, 0); at("a_uv", 2, 2); at("a_col", 4, 4);
    this.uStage = gl.getUniformLocation(p, "u_stage"); this.uView = gl.getUniformLocation(p, "u_view");
    gl.uniform2f(this.uStage, W, H);
    gl.uniform4f(this.uView, 1, 1, 0, 0);
    this.view = null;                 // the editor's zoom and pan (PAD-1661): null = the stage fills the canvas
    gl.uniform1i(gl.getUniformLocation(p, "u_tex"), 0);
    gl.enable(gl.BLEND);
    gl.pixelStorei(gl.UNPACK_PREMULTIPLY_ALPHA_WEBGL, true);      // atlases are premultiplied (plan rule 3)
    this.tex = new Map();
    this.sheets = new Map();          // atlas -> {fw, fh, cols}: a quad's frame, from its source box
    this.machine = null;              // atlas -> [the machine's atlas per frame] (PAD-1658's pack), when known
    this.white = this.upload(Object.assign(document.createElement("canvas"), { width: 1, height: 1 }), true);
    this.runs = [];
  }

  upload(src, white = false) {
    const gl = this.gl, t = gl.createTexture();
    if (white) { const g = src.getContext("2d"); g.fillStyle = "#fff"; g.fillRect(0, 0, 1, 1); }
    gl.bindTexture(gl.TEXTURE_2D, t);
    gl.texImage2D(gl.TEXTURE_2D, 0, gl.RGBA, gl.RGBA, gl.UNSIGNED_BYTE, src);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MIN_FILTER, gl.LINEAR);     // bilinear, clamped (plan rule 5)
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_MAG_FILTER, gl.LINEAR);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE);
    gl.texParameteri(gl.TEXTURE_2D, gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE);
    return { t, w: src.width || src.naturalWidth || 1, h: src.height || src.naturalHeight || 1 };
  }
  setSheet(atlas, fw, fh, cols) { this.sheets.set(atlas, { fw: Math.max(1, fw), fh: Math.max(1, fh), cols: Math.max(1, cols) }); }
  setMachine(map) { this.machine = map || null; }
  setTexture(atlas, src) {
    const old = this.tex.get(atlas);
    if (old) this.gl.deleteTexture(old.t);
    this.tex.set(atlas, this.upload(src));
  }
  // PAD-1661: stage px -> canvas px as k * p + (ox, oy), on a canvas of cw x ch; outside: the colour around the stage
  setView(k, ox, oy, cw, ch, outside) {
    this.view = { k, ox, oy, cw, ch, outside: outside || [0, 0, 0] };
    this.gl.uniform2f(this.uStage, cw, ch);
    this.gl.uniform4f(this.uView, k, k, ox, oy);
  }
  resize(w, h) {
    if (this.canvas.width !== w || this.canvas.height !== h) { this.canvas.width = w; this.canvas.height = h; }
    this.gl.viewport(0, 0, w, h);
  }
  dispose() {
    const gl = this.gl;
    for (const v of this.tex.values()) gl.deleteTexture(v.t);
    gl.deleteTexture(this.white.t);
    gl.deleteBuffer(this.buf);
    this.tex.clear();
  }

  // draw one list of canonical words (vm_engine.c list_words): header 8, quad 12, box 6. Returns what it drew.
  draw(w) {
    const gl = this.gl, V = this.verts;
    const n = w[2], shx = w[3] / FX, shy = w[4] / FX, flash = w[5] >>> 0, clear = w[6] >>> 0;
    const runs = this.runs; runs.length = 0;
    let v = 0, i = 8, quads = 0, boxes = 0, cur = null, curBlend = -1, mcalls = 0, mkey = null, mblend = -1;
    const M = this.machine;
    const mrun = (key, blend) => { if (key !== mkey || blend !== mblend) { mcalls++; mkey = key; mblend = blend; } };
    const put = (x, y, u, vv, c) => {
      V[v++] = x; V[v++] = y; V[v++] = u; V[v++] = vv; V[v++] = c[0]; V[v++] = c[1]; V[v++] = c[2]; V[v++] = c[3];
    };
    const run = (tex, blend) => {
      if (tex !== cur || blend !== curBlend) { runs.push({ tex, blend, first: v / FLOATS, count: 0 }); cur = tex; curBlend = blend; }
      runs[runs.length - 1].count += 6;
    };
    const rect = (x0, y0, x1, y1, c, tex, blend) => {
      run(tex, blend);
      put(x0, y0, 0.5, 0.5, c); put(x1, y0, 0.5, 0.5, c); put(x0, y1, 0.5, 0.5, c);
      put(x1, y0, 0.5, 0.5, c); put(x1, y1, 0.5, 0.5, c); put(x0, y1, 0.5, 0.5, c);
    };
    for (let k = 0; k < n && v < V.length - 6 * FLOATS * 2; k++) {
      const t = w[i], tag = t & 255, blend = (t >>> 8) & 255;
      if (tag === 1) {
        const alpha = (t >>> 16) & 255, atlas = w[i + 1] & 0xffff;
        const sx = w[i + 2] & 0xffff, sy = w[i + 2] >>> 16, sw = w[i + 3] & 0xffff, sh = w[i + 3] >>> 16;
        const x = w[i + 4] / FX + shx, y = w[i + 5] / FX + shy, ax = w[i + 6] / FX, ay = w[i + 7] / FX;
        const kx = w[i + 8] / FX, ky = w[i + 9] / FX, turn = w[i + 10] / FX, tint = w[i + 11] >>> 0;
        i += 12;
        const tex = this.tex.get(atlas) || this.white;
        const a = ((tint & 255) / 255) * (alpha / 255);
        const c = [((tint >>> 24) & 255) / 255 * a, ((tint >>> 16) & 255) / 255 * a, ((tint >>> 8) & 255) / 255 * a, a];
        const x0 = -ax * sw * kx, x1 = (1 - ax) * sw * kx, y0 = -ay * sh * ky, y1 = (1 - ay) * sh * ky;
        const u0 = sx / tex.w, u1 = (sx + sw) / tex.w, v0 = sy / tex.h, v1 = (sy + sh) / tex.h;
        let p;
        if (turn) {
          const r = turn * Math.PI / 180, cs = Math.cos(r), sn = Math.sin(r);
          p = (lx, ly) => [x + lx * cs - ly * sn, y + lx * sn + ly * cs];
        } else p = (lx, ly) => [x + lx, y + ly];
        const A = p(x0, y0), B = p(x1, y0), C = p(x0, y1), D = p(x1, y1);
        run(tex, blend);
        if (M) {                       // the draw call the machine makes for it: its frame's atlas there
          const f = M[atlas], fs = this.sheets.get(atlas);
          const fi = fs ? Math.floor(sy / fs.fh) * fs.cols + Math.floor(sx / fs.fw) : 0;
          mrun(f ? "m" + (f[fi] != null ? f[fi] : f[0]) : "a" + atlas, blend);
        }
        put(A[0], A[1], u0, v0, c); put(B[0], B[1], u1, v0, c); put(C[0], C[1], u0, v1, c);
        put(B[0], B[1], u1, v0, c); put(D[0], D[1], u1, v1, c); put(C[0], C[1], u0, v1, c);
        quads++;
      } else if (tag === 2) {
        const x = w[i + 1] / FX + shx, y = w[i + 2] / FX + shy, bw = w[i + 3] / FX, bh = w[i + 4] / FX;
        const col = w[i + 5] >>> 0;
        i += 6;
        rect(x, y, x + bw, y + bh, rgba(col), this.white, blend);
        if (M) mrun("box", blend);
        boxes++;
      } else break;                                  // a word this backend does not know: stop, never guess
    }
    if (flash & 255) rect(0, 0, this.W, this.H, rgba(flash), this.white, 0);       // flash last (rule 6)
    const cc = rgba(clear | 255), vw = this.view;
    if (vw) {                                        // the editor: its backdrop, then the stage's own rectangle
      gl.disable(gl.SCISSOR_TEST);
      gl.clearColor(vw.outside[0], vw.outside[1], vw.outside[2], 1);
      gl.clear(gl.COLOR_BUFFER_BIT);
      const x0 = Math.round(vw.ox), y1 = Math.round(vw.ch - vw.oy - this.H * vw.k);
      gl.enable(gl.SCISSOR_TEST);
      gl.scissor(x0, y1, Math.round(this.W * vw.k), Math.round(this.H * vw.k));
    }
    gl.clearColor(cc[0], cc[1], cc[2], 1);
    gl.clear(gl.COLOR_BUFFER_BIT);
    gl.bindBuffer(gl.ARRAY_BUFFER, this.buf);
    gl.bufferSubData(gl.ARRAY_BUFFER, 0, V.subarray(0, v));
    for (const r of runs) {
      gl.bindTexture(gl.TEXTURE_2D, r.tex.t);
      if (r.blend === 1) gl.blendFunc(gl.ONE, gl.ONE); else gl.blendFunc(gl.ONE, gl.ONE_MINUS_SRC_ALPHA);
      gl.drawArrays(gl.TRIANGLES, r.first, r.count);
    }
    return { quads, boxes, calls: M ? mcalls : runs.length, appCalls: runs.length, machineCalls: !!M, shx, shy };
  }
}

// PAD-1668: what the play pays into the pinball game, worked out by the machine's own calculator (vm_pays.h) from
// every step: the points the player is given, the add-a-balls and extra balls, jackpots lit, saved values, and what
// the pinball side reads back (phases won and lost). A multiplier earned before it can be tried when the mode takes one.
const fmtN = (n) => (n || 0).toLocaleString();
export function PaysPanel({ ui, info, status, cur, mult, setMult }) {
  const p = ui.pays || {}, pinf = (info && info.pays) || {}, lines = pinf.lines || [];
  const nph = ((info && info.phases) || []).length;
  const saved = Object.entries(p.saved || {});
  const row = (label, v, title, dim) => html`<span ...${tip(title)}>${label}</span><b class=${cx("mono", dim && "vmp-dim")}>${v}</b>`;
  return html`<div class="vmp-group vmp-paysgroup"><span class="lab" ...${tip(lines.length ? { head: "What it pays", lines } : "It pays nothing into the pinball game but its score")}>Pays into the game</span>
    <div class="vmp-kv vmp-pays">
      ${row("Points", fmtN(p.points), "The points the player is given, as the machine adds them: the score scaled, every award, the multiplier passed in" + (p.finished ? "" : "; the floor is topped up when it ends"))}
      ${row("Add-a-balls", p.add_a_balls || 0, "Balls the next multiball adds: the mode that started this one starts it with them", !p.add_a_balls)}
      ${row("Extra balls", p.extra_balls || 0, "Extra balls given to the player", !p.extra_balls)}
      ${row("Jackpots", p.jackpots || 0, "Jackpots lit for the mode that started it", !p.jackpots)}
      ${p.multiplier ? row("Multiplier", "+" + p.multiplier, "Steps added to the mode's multiplier") : null}
      ${saved.map(([k, v]) => row(k, fmtN(v), "A saved value it sets (kept between games): " + k))}
      ${row("Phases", html`${p.phases_won || 0} won · ${p.phases_lost || 0} lost${nph ? html` <span class="vmp-dim">of ${nph}</span>` : null}`, "Phases won and lost for good: the mode that started it reads these (a multiball of one ball a phase won)")}
    </div>
    <div class="vmp-kv vmp-sub">
      ${row("Score", fmtN(ui.score), "The video mode's own score")}
      ${row("Hits", ui.kills || 0, "Things shot down")}${row("Pickups", ui.pickups || 0, "Things collected")}
      ${row("Now", html`${status}${cur.label && ui.alive ? " · " + cur.label : ""}`, "Where the play is")}
    </div>
    ${pinf.multiplier_in ? html`<div class="vmp-mult" ...${tip("A multiplier earned in the pinball game before it starts: it multiplies everything it pays. Picking one plays it again.")}>
      <span class="small muted">Multiplier in</span>
      <${Seg} value=${mult} onChange=${setMult} options=${[1, 2, 3, 5].map((m) => ({ value: m, label: m + "×" }))} /></div>` : null}
  </div>`;
}

// ---- pictures and glyphs as the engine names them -------------------------------------------------------------
export function loadImage(src) {
  return new Promise((res, rej) => { const im = new Image(); im.onload = () => res(im); im.onerror = rej; im.src = src; });
}
// a picture with no file yet: its frames as team-coloured boxes (the compiler's placeholder size), so play goes on
export function placeholderSheet(p) {
  const c = document.createElement("canvas");
  c.width = Math.max(1, p.w); c.height = Math.max(1, p.h);
  const g = c.getContext("2d"), col = TEAM_HEX[p.team] || TEAM_HEX.scenery;
  const fh = p.fh || p.h, n = p.frames || 1;
  for (let k = 0; k < n; k++) {
    g.globalAlpha = 0.55; g.fillStyle = col; g.fillRect(1, k * fh + 1, c.width - 2, fh - 2);
    g.globalAlpha = 1; g.strokeStyle = col; g.lineWidth = 2; g.strokeRect(1, k * fh + 1, c.width - 2, fh - 2);
    g.fillStyle = "#fff"; g.font = "600 " + Math.max(9, Math.min(16, fh / 4)) + "px sans-serif";
    g.textAlign = "center"; g.textBaseline = "middle"; g.fillText(p.id, c.width / 2, k * fh + fh / 2, c.width - 4);
  }
  return c;
}
// the compiler's placeholder font (compiler.py placeholder_font): glyph i of ' '..'~' in a 16-wide grid of
// cell_w x size cells, white, so the quad's tint colours it
export function glyphSheet(f) {
  const c = document.createElement("canvas");
  c.width = 16 * f.cell_w; c.height = 6 * f.size;
  const g = c.getContext("2d");
  g.fillStyle = "#fff"; g.textAlign = "center"; g.textBaseline = "middle";
  g.font = "700 " + Math.round(f.size * 0.92) + "px 'IBM Plex Mono', ui-monospace, Consolas, monospace";
  for (let i = 1; i < 95; i++) {
    g.fillText(String.fromCharCode(32 + i), (i % 16) * f.cell_w + f.cell_w / 2, Math.floor(i / 16) * f.size + f.size * 0.55, f.cell_w);
  }
  return c;
}

// PAD-1666: a font as baked by core/video_mode/fonts.py (the card's own face, or the file it names): its sheet of
// fill, outline and gradient glyphs, placed where the compiled metrics say; the stand-in grid only when there is none
export async function fontTexture(f) {
  if (f.path) {
    try { return await loadImage(mediaUrl(f.path) + "&v=" + (f.v || 0)); } catch (e) { /* the stand-in grid */ }
  }
  try { await document.fonts.load("700 32px 'IBM Plex Mono'"); } catch (e) { /* the fallback face draws */ }
  return glyphSheet(f);
}

// ---- sound: Web Audio, on unless turned off ------------------------------------------------------------------------
// PAD-1667: played by the machine's own rules (core/video_mode/sound.py), so what plays here is what the machine plays:
// ONE music voice - a change fades the bed playing out over the new one's fade, then the new one in over the same; a
// stop fades it out; from quiet a bed fades in; a looping bed goes back to its loop point. A ducking sound (a callout,
// or one a cue says duck_music for) takes the music 28 steps of 1/3 dB down (150 ms) while it plays, back over 400 ms.
// Effects and callouts share ONE voice, as a mode's calls share the voice bus: a new one fades the one still sounding
// (30 ms) and starts once it is gone (167 ms, as measured in the emulator); an effect whose previous play still
// sounds is skipped; a callout starts over.
const SND = { DUCK: Math.pow(10, -28 / 3 / 20), DUCK_DOWN: 0.15, DUCK_UP: 0.4, VOICE_FADE: 0.03, VOICE_WAIT: 0.167,
  QUIET: 0.0316, START_GAP: 0.06 };
class Sounds {
  constructor(list) {
    this.list = list || []; this.on = false; this.ctx = null; this.bufs = new Map();
    this.music = -1; this.cur = null; this.voice = null; this.until = new Map(); this.ducking = 0;
    this.played = 0; this.musicPlayed = 0; this.skipped = 0; this.log = [];
  }
  buffer(i) {
    const s = this.list[i];
    if (!s || !s.path || !this.ctx) return Promise.resolve(null);
    if (!this.bufs.has(i)) {
      this.bufs.set(i, fetch(mediaUrl(s.path)).then((r) => r.arrayBuffer()).then((b) => this.ctx.decodeAudioData(b))
        .catch(() => null));
    }
    return this.bufs.get(i);
  }
  vol(i) { const s = this.list[i] || {}; return s.volume == null ? 1 : s.volume; }
  setOn(on) {
    this.on = on;
    if (on && !this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      this.ctx = new AC();
      this.master = this.ctx.createGain(); this.master.connect(this.ctx.destination);
      this.musicGain = this.ctx.createGain(); this.musicGain.connect(this.master);
      this.list.forEach((s, i) => this.buffer(i));          // decoded ahead, so a cue plays on its step
    }
    if (!this.ctx) return;
    if (on) { this.ctx.resume(); if (this.music >= 0 && !this.cur) this.startBed(this.music, 0, 0); }
    else { this.dropBed(); this.ctx.suspend(); }
  }
  dropBed() { if (this.cur) { try { this.cur.src.stop(); } catch (e) { /* already stopped */ } this.cur = null; } }
  fadeBed(sec) {                                       // the bed playing fades out over sec, then stops
    const c = this.cur; this.cur = null;
    if (!c || !this.ctx) return;
    const t = this.ctx.currentTime, g = c.gain.gain, end = t + Math.max(0.005, sec);
    g.cancelScheduledValues(t); g.setValueAtTime(g.value, t); g.linearRampToValueAtTime(0, end);
    try { c.src.stop(end + 0.02); } catch (e) { /* already stopped */ }
  }
  // seconds of the bed now playing, by the audio clock, from where it starts (negative: it starts that much later);
  // null while none plays. A rhythm phase steps by it (PAD-1663).
  musicPos() { return this.cur && this.ctx && this.cur.i === this.music ? this.ctx.currentTime - this.cur.t0 : null; }
  loading() { return this.on && this.music >= 0 && !(this.cur && this.cur.i === this.music); }   // cued, not yet started
  latencyMs() { return this.ctx ? Math.round(((this.ctx.outputLatency || 0) + (this.ctx.baseLatency || 0)) * 1000) : 0; }
  async startBed(i, at, fadeIn) {                      // bed i starts `at` s from now, fading in over fadeIn s
    const s = this.list[i] || {}, b = await this.buffer(i);
    if (!b || !this.on || this.music !== i || (this.cur && this.cur.i === i)) return;
    const src = this.ctx.createBufferSource(), g = this.ctx.createGain(), t = this.ctx.currentTime + at;
    src.buffer = b; src.loop = s.loop !== false;
    if (s.loop_start_s && s.loop_start_s < b.duration) { src.loopStart = s.loop_start_s; src.loopEnd = b.duration; }
    const v = this.vol(i);
    if (fadeIn > 0) { g.gain.setValueAtTime(v * SND.QUIET, t); g.gain.exponentialRampToValueAtTime(Math.max(1e-4, v), t + fadeIn); }
    else g.gain.setValueAtTime(v, t);
    src.connect(g); g.connect(this.musicGain);
    src.start(t);
    this.cur = { i, src, gain: g, t0: t }; this.musicPlayed++;
  }
  note(step, c, did) { if (this.log.length < 4000) this.log.push({ step, sound: c.sound, op: c.op, duck: c.duck, fade: c.fade, did }); }
  cue(c, step) {
    const sec = (c.fade || 0) / 60;
    if (c.op === 1) {                                   // the music is this bed from now
      const was = this.music; this.music = c.sound;
      this.note(step, c, was >= 0 ? "changes" : "starts");
      if (!this.on || !this.ctx) return;
      if (this.cur) { this.fadeBed(sec); this.startBed(c.sound, sec + SND.START_GAP, sec); }
      else this.startBed(c.sound, 0, sec);
      return;
    }
    if (c.op === 2) { this.music = -1; this.note(step, c, "stops"); if (this.on && this.ctx) this.fadeBed(sec); return; }
    this.play(c, step);
  }
  async play(c, step) {
    const s = this.list[c.sound] || {}, now = step / 60;   // a step's own time: the same skips on every replay
    if (s.role !== "callout" && (this.until.get(c.sound) || -1) > now) { this.skipped++; this.note(step, c, "skipped"); return; }
    this.until.set(c.sound, now + (s.seconds || 0));
    this.note(step, c, "played");
    if (!this.on || !this.ctx) return;
    const t0 = this.ctx.currentTime;
    let wait = 0;
    if (this.voice && this.voice.end > t0) {           // the newest event speaks: the one sounding fades first
      const v = this.voice, g = v.gain.gain;
      g.cancelScheduledValues(t0); g.setValueAtTime(g.value, t0); g.linearRampToValueAtTime(0, t0 + SND.VOICE_FADE);
      try { v.src.stop(t0 + SND.VOICE_FADE + 0.01); } catch (e) { /* already stopped */ }
      wait = SND.VOICE_WAIT;
    }
    const b = await this.buffer(c.sound);
    if (!b || !this.on) return;
    const t = this.ctx.currentTime + wait, src = this.ctx.createBufferSource(), g = this.ctx.createGain();
    src.buffer = b; g.gain.value = this.vol(c.sound);
    src.connect(g); g.connect(this.master); src.start(t); this.played++;
    const v = { src, gain: g, end: t + b.duration, duck: !!c.duck };
    this.voice = v;
    if (v.duck) this.duck(+1);
    src.onended = () => { if (v.duck) this.duck(-1); if (this.voice === v) this.voice = null; };
  }
  duck(d) {                                            // the music down while a ducking sound plays
    const was = this.ducking; this.ducking = Math.max(0, this.ducking + d);
    if (!this.ctx || (was > 0) === (this.ducking > 0)) return;
    const t = this.ctx.currentTime, mg = this.musicGain.gain, down = this.ducking > 0;
    mg.cancelScheduledValues(t); mg.setValueAtTime(mg.value, t);
    mg.linearRampToValueAtTime(down ? SND.DUCK : 1, t + (down ? SND.DUCK_DOWN : SND.DUCK_UP));
  }
  reset() {
    this.music = -1; this.dropBed(); this.until.clear(); this.log = []; this.skipped = 0;
    if (this.voice) { try { this.voice.src.stop(); } catch (e) { /* already stopped */ } this.voice = null; }
    this.ducking = 0; if (this.musicGain) this.musicGain.gain.value = 1;
  }
  close() { this.reset(); if (this.ctx) this.ctx.close(); this.ctx = null; }
}

// ---- the run: engine, clock, buttons, clips, recording --------------------------------------------------------------
export function b64bytes(s) { const b = atob(s); const u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return u; }
function bytesB64(u) { let s = ""; for (let i = 0; i < u.length; i += 0x8000) s += String.fromCharCode.apply(null, u.subarray(i, i + 0x8000)); return btoa(s); }

class Run {
  constructor(info, eng, stage, overlay, clipEl, onTick) {
    this.info = info; this.e = eng; this.stage = stage; this.overlay = overlay; this.clipEl = clipEl; this.onTick = onTick;
    this.sounds = new Sounds(info.sounds);
    this.latch = 0; this.keys = 0; this.mouse = 0; this.pad = 0; this.padStart = false; this.padName = "";
    this.paused = false; this.speed = 1; this.fps = 60; this.hits = false;
    this.acc = 0; this.last = 0; this.lastDraw = 0; this.nextDraw = 0; this.raf = 0;
    this.calib = readCalib(); this.offset = 0; this.wait = 0; this.drift = null;
    this.perfReset();
    this.restart(null);
  }
  // the buttons from the keyboard, the on-screen pads and a gamepad. A press is latched until a step has seen it:
  // a tap that comes and goes between two steps (a frame that runs none) still reaches the engine (PAD-1663)
  get keys() { return this._keys; }
  set keys(v) { this.latch |= v & ~(this._keys || 0); this._keys = v; }
  get mouse() { return this._mouse; }
  set mouse(v) { this.latch |= v & ~(this._mouse || 0); this._mouse = v; }
  get pad() { return this._pad; }
  set pad(v) { this.latch |= v & ~(this._pad || 0); this._pad = v; }
  cardIndex(id) { return this.info.cards.findIndex((c) => c.id === id); }
  // a new play: from the flow's start (card null) or from a card; replay: a recording to feed instead of the buttons
  restart(card, replay = null) {
    const seed = replay ? (replay.seed || this.info.seed) : this.info.seed;
    const c = replay ? (replay.card == null || replay.card < 0 ? null : replay.card) : card;
    // the sound calibration the play runs with: this computer's output latency and the player's own (Calibrate);
    // a replay runs with the one it was recorded with, so it ends on the same hash
    this.offset = replay ? (replay.audio_offset || 0) : (this.sounds.on ? this.sounds.latencyMs() : 0) + this.calib;
    this.e.audioOffset(this.offset); this.wait = 0; this.drift = null; this.latch = 0;
    this.e.paysMult(this.mult || 1);   // PAD-1668: the multiplier the pinball game passes in
    if (c == null) this.e.start(seed, 0); else this.e.startAt(seed, 0, c);
    this.seed = seed; this.card = c; this.replay = replay; this.rec = new Uint8Array(1 << 14); this.nrec = 0;
    this.alive = true; this.done = null; this.log = []; this.score = 0; this.kills = 0; this.pickups = 0;
    this.clip = null; this.clipDone = false; this.verdict = null; this.lastList = null; this.lastDrawn = null;
    this.sounds.reset(); this.showClip(null);
    this.step(true);
  }
  input() {
    let v = this.keys | this.mouse | this.pad | this.latch;
    this.latch = 0;
    if (this.clipDone) { v |= IN.CLIP_DONE; this.clipDone = false; }
    return v & 15;
  }
  // one engine step (60 a second). first: the step a play opens with (vm_start's own events come out with it)
  step() {
    if (!this.alive) return false;
    let input;
    if (this.replay) {
      if (this.nrec >= this.replay.data.length) { this.endReplay(); return false; }
      input = this.replay.data[this.nrec];
    } else input = this.input();
    if (this.nrec >= this.rec.length) { const r = new Uint8Array(this.rec.length * 2); r.set(this.rec); this.rec = r; }
    this.rec[this.nrec++] = input;
    const t0 = performance.now();
    const more = this.e.step(input);
    const words = this.e.drawWords();
    this.pf.stepMs += performance.now() - t0; this.pf.steps++;
    this.lastList = words;
    for (const ev of this.e.events()) this.event(ev);
    for (const c of this.e.cues()) this.sounds.cue(c, this.e.stepNo() - 1);   // the step it came out of, as vmrun numbers it
    if (this.clip && !this.clip.file && !this.replay && this.e.stepNo() - this.clip.at >= NO_FILE_CLIP_STEPS) this.clipDone = true;
    if (!more) {
      this.alive = false;
      this.done = { outcome: this.e.outcome(), score: this.e.score(), hash: this.e.hash(), steps: this.nrec };
      this.showClip(null);
      if (this.replay) this.endReplay();
    }
    return more;
  }
  endReplay() {
    if (!this.replay || this.verdict) return;
    const r = this.replay, hash = this.e.hash();
    this.alive = false;
    this.verdict = { hash, want: r.hash, steps: this.nrec, wantSteps: r.steps, same: hash === r.hash && this.nrec === r.steps };
  }
  word(kind, i) { const t = this.info[kind] || []; return t[i] != null ? (t[i].id || t[i]) : "#" + i; }
  event(ev) {
    const s = this.e.stepNo(), name = EV[ev.type] || "event " + ev.type;
    let say = name;
    if (ev.type === 1) { say = "clip " + this.word("clips", ev.a) + (ev.b ? " (can be skipped)" : ""); this.showClip(ev.a, !!ev.b); }
    else if (ev.type === 2) { say = "clip " + this.word("clips", ev.a) + (ev.b ? " skipped" : " ended"); this.showClip(null); }
    else if (ev.type === 3) { say = "phase " + this.word("phases", ev.a) + " starts" + (ev.b ? " (try " + (ev.b + 1) + ")" : ""); this.showClip(null); }
    else if (ev.type === 4) say = "phase " + this.word("phases", ev.a) + " won";
    else if (ev.type === 5) say = "phase " + this.word("phases", ev.a) + " lost · " + ev.b + " tries left";
    else if (ev.type === 6) { this.score = ev.b; if (this.log.length && this.log[0].kind === "score" && this.log[0].s === s) return; say = "+" + ev.a.toLocaleString() + " · " + ev.b.toLocaleString(); }
    else if (ev.type === 7) { this.kills++; say = "hit " + this.word("things", ev.a) + (ev.b ? " +" + ev.b : ""); }
    else if (ev.type === 8) { this.pickups++; say = "pickup " + this.word("things", ev.a) + " · " + ev.b; }
    else if (ev.type === 9) say = "hurt · health " + ev.a;
    else if (ev.type === 10) return;                 // fire: too many to list
    else if (ev.type === 11) say = "weak point " + ev.a + " hit · " + ev.b + " left";
    else if (ev.type >= 13 && ev.type <= 15) {       // the button kinds' prompts (PAD-1663)
      const btn = ["left", "right", this.third || "Action"][ev.a] || "";
      say = ev.type === 15 ? "miss · " + btn : ev.type === 14 ? "perfect · " + btn : (ev.c === 1 ? "early · " : ev.c === 2 ? "late · " : "good · ") + btn;
    }
    else if (ev.type === 12) say = (ev.a ? "WON" : "LOST") + " · " + ev.b.toLocaleString() + (ev.c ? " · no hit taken" : "");
    this.log.unshift({ s, say, kind: name });
    if (this.log.length > 80) this.log.length = 80;
  }
  showClip(i, skippable = false) {
    const el = this.clipEl;
    if (i == null) {
      this.clip = null;
      if (el) { const v = el.querySelector("video"); if (v) { v.pause(); v.removeAttribute("src"); v.load(); } el.hidden = true; }
      return;
    }
    const c = (this.info.clips || [])[i] || {};
    this.clip = { i, file: !!c.path, at: this.e.stepNo(), skippable, id: c.id || "#" + i };
    if (!el) return;
    el.hidden = false;
    const v = el.querySelector("video"), w = el.querySelector(".vmp-clip-card");
    if (c.path) {
      w.hidden = true; v.hidden = false;
      v.muted = !this.sounds.on; v.src = mediaUrl(c.path);
      v.onended = () => { if (!this.replay && this.clip && this.clip.i === i) this.clipDone = true; };
      v.play().catch(() => {});
    } else {
      v.hidden = true; w.hidden = false;
      w.querySelector("b").textContent = c.id || "clip";
      w.querySelector("span").textContent = c.file ? "No file at " + c.file + " yet: it stands here 2 s, as the clip would play." : "No file for this clip yet.";
    }
  }
  startPressed() {                    // Enter / the pad's Start: begin again when it is over, or end a clip that plays
    if (!this.alive && !this.replay) { this.restart(this.card); return; }
    if (this.clip && !this.replay) this.clipDone = true;
  }
  pollPad() {
    const pads = navigator.getGamepads ? navigator.getGamepads() : [];
    let v = 0, start = false, name = "";
    for (const p of pads) {
      if (!p || !p.connected) continue;
      name = name || p.id;
      const b = (k) => p.buttons[k] && (p.buttons[k].pressed || p.buttons[k].value > 0.5);
      if (b(4) || b(6)) v |= IN.LEFT;            // LB (or the left trigger)
      if (b(5) || b(7)) v |= IN.RIGHT;           // RB
      if (b(0)) v |= IN.ACTION;                  // A
      if (b(9)) start = true;                    // Start
    }
    if (start && !this.padStart) this.startPressed();
    this.padStart = start; this.pad = v; this.padName = name;
  }
  // the frame: run as many steps as wall time has passed (at most 4), draw the newest list
  frame(now) {
    this.pollPad();
    const dt = this.last ? Math.min(250, now - this.last) : 0;
    this.last = now;
    if (this.fps !== 60) {          // the machine's rate: draw on a running schedule, steps keep wall time between
      const period = 1000 / this.fps;
      if (now < this.nextDraw - 8) { this.acc += this.paused ? 0 : dt * this.speed; return; }
      this.nextDraw = this.nextDraw + period < now - period ? now + period : this.nextDraw + period;
    }
    if (!this.paused && this.alive) {
      this.acc += dt * this.speed;
      let n = Math.floor(this.acc / STEP_MS);
      if (n > MAX_STEPS_A_FRAME) { n = MAX_STEPS_A_FRAME; this.acc = 0; } else this.acc -= n * STEP_MS;
      const sync = this.musicSync();
      if (sync != null) { n = sync; this.acc = 0; }
      for (let k = 0; k < n && this.step(); k++);
      if (sync != null) {                     // how far the engine is from its music once this frame's steps are run
        const pos = this.sounds.musicPos();
        if (pos != null) this.drift = { lag: Math.floor(pos * 60) - this.e.songSteps(), ms: Math.round(pos * 1000 - this.e.songSteps() * STEP_MS), pos };
      }
    } else this.acc = 0;
    this.draw(now);
  }
  draw(now) {
    if (!this.lastList) return;
    const t0 = performance.now();
    const d = this.stage.draw(this.lastList);
    this.drawOverlay(d);
    if (this.dots) this.drawDots();
    const ms = performance.now() - t0;
    const pf = this.pf;
    if (this.lastDraw && now) { const gap = now - this.lastDraw; pf.gaps.push(gap); if (pf.gaps.length > 600) pf.gaps.shift(); }
    this.lastDraw = now || performance.now();
    pf.drawMs += ms; pf.draws++; pf.quads = d.quads; pf.calls = d.calls; pf.appCalls = d.appCalls; pf.machineCalls = d.machineCalls; pf.boxes = d.boxes;
    pf.things = this.e.things(); pf.maxThings = Math.max(pf.maxThings, pf.things); pf.maxQuads = Math.max(pf.maxQuads, d.quads);
    this.lastDrawn = d;
  }
  // PAD-1676: the dot-matrix panel, 128 x 32 dots from the machines' own renderer (vm_dots.c in the WebAssembly),
  // round dots on black as the remake's LCD shows them
  drawDots() {
    const cv = this.dots.canvas;
    if (!cv || !cv.clientWidth) return;
    const dpr = window.devicePixelRatio || 1, w = Math.round(cv.clientWidth * dpr), h = Math.round(w / 4);
    if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h; }
    const px = this.e.dots(), g = cv.getContext("2d"), p = w / 128, rad = p * 0.436;
    g.fillStyle = "#000"; g.fillRect(0, 0, w, h);
    for (let y = 0; y < 32; y++)
      for (let x = 0; x < 128; x++) {
        const o = (y * 128 + x) * 3;
        if (!(px[o] | px[o + 1] | px[o + 2])) continue;
        g.fillStyle = "rgb(" + px[o] + "," + px[o + 1] + "," + px[o + 2] + ")";
        g.beginPath(); g.arc((x + 0.5) * p, (y + 0.5) * p, rad, 0, 6.2832); g.fill();
      }
    this.dotsDrawn = px;
  }
  drawOverlay(d) {
    const cv = this.overlay;
    if (!cv) return;
    const g = cv.getContext("2d");
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, cv.width, cv.height);
    if (this.dots) {                 // PAD-1676: the 4:1 band of the stage the dot-matrix panel shows
      const kb = cv.width / this.info.stage[0], top = this.e.dotsBand() * kb, dpr = Math.max(1, window.devicePixelRatio || 1);
      g.fillStyle = "rgba(0,0,0,0.45)";
      g.fillRect(0, 0, cv.width, top); g.fillRect(0, top + 340 * kb, cv.width, cv.height - top - 340 * kb);
      g.strokeStyle = getComputedStyle(cv).getPropertyValue("--accent").trim() || "#f5a623";
      g.lineWidth = dpr; g.setLineDash([6 * dpr, 4 * dpr]);
      g.strokeRect(dpr / 2, top + dpr / 2, cv.width - dpr, 340 * kb - dpr);
      g.setLineDash([]);
    }
    if (!this.hits) return;
    const k = cv.width / this.info.stage[0];
    g.setTransform(k, 0, 0, k, d.shx * k, d.shy * k);
    const cs = getComputedStyle(cv);
    const col = TEAM_VAR.map((v) => cs.getPropertyValue(v).trim() || "#888");
    const h = this.e.hitBoxes();
    g.lineWidth = 1 / k * Math.max(1, window.devicePixelRatio || 1);
    for (let i = 0; i < h.length; i += 6) {
      const c = col[h[i]] || col[6], x = h[i + 2] / FX, y = h[i + 3] / FX, w = h[i + 4] / FX, hh = h[i + 5] / FX;
      g.beginPath();
      if (h[i + 1] === 1) g.arc(x, y, w, 0, Math.PI * 2); else g.rect(x, y, w, hh);
      g.globalAlpha = 0.2; g.fillStyle = c; g.fill();
      g.globalAlpha = 1; g.strokeStyle = c; g.stroke();
    }
  }
  perfReset() { this.pf = { stepMs: 0, steps: 0, drawMs: 0, draws: 0, gaps: [], quads: 0, calls: 0, boxes: 0, things: 0, maxThings: 0, maxQuads: 0, t0: performance.now() }; }
  perf() {
    const pf = this.pf, g = pf.gaps.slice().sort((a, b) => a - b);
    const secs = (performance.now() - pf.t0) / 1000;
    return { seconds: +secs.toFixed(2), frames: pf.draws, fps: +(pf.draws / Math.max(0.001, secs)).toFixed(1),
             steps_per_s: +(pf.steps / Math.max(0.001, secs)).toFixed(1),
             frame_gap_ms_mean: g.length ? +(g.reduce((a, b) => a + b, 0) / g.length).toFixed(2) : 0,
             frame_gap_ms_p95: g.length ? +g[Math.floor(g.length * 0.95)].toFixed(2) : 0,
             frame_gap_ms_max: g.length ? +g[g.length - 1].toFixed(2) : 0,
             step_ms: pf.steps ? +(pf.stepMs / pf.steps).toFixed(4) : 0, draw_ms: pf.draws ? +(pf.drawMs / pf.draws).toFixed(4) : 0,
             things: pf.things, max_things: pf.maxThings, quads: pf.quads, max_quads: pf.maxQuads, draw_calls: pf.calls,
             app_draw_calls: pf.appCalls || 0, draw_calls_as_machine: !!pf.machineCalls };
  }
  recording() {
    return { data: this.rec.slice(0, this.nrec), seed: this.seed, level: 0, card: this.card == null ? -1 : this.card,
             card_id: this.card == null ? this.info.start : (this.info.cards[this.card] || {}).id,
             steps: this.nrec, hash: this.e.hash(), outcome: this.done ? this.done.outcome : -1, score: this.e.score(),
             audio_offset: this.offset };
  }
  // a rhythm phase with its music playing steps by the music's clock, not the wall's, so the notes stay on the
  // beat however the frames fall (60 fps or the machine's 29): the steps due are the music's position in steps
  // less the steps the engine has run since it cued the music. Null: step by the wall as every other phase.
  musicSync() {
    if (this.replay || this.speed !== 1 || !this.sounds.on || this.e.kind() !== K_RHYTHM) return null;
    const st = this.e.state();
    if (st !== 2 && st !== 3) return null;                     // the title card and the play
    if (this.sounds.loading()) { this.wait++; return this.wait < 90 ? 0 : null; }   // hold for the decode, at most 1.5 s
    const pos = this.sounds.musicPos();
    if (pos == null) return null;
    this.wait = 0;
    const lag = Math.floor(pos * 60) - this.e.songSteps();
    this.drift = { lag, ms: Math.round(pos * 1000 - this.e.songSteps() * STEP_MS), pos };
    return Math.max(0, Math.min(SYNC_MAX, lag));
  }
  setCalib(ms) { this.calib = Math.max(-500, Math.min(500, Math.round(ms))); writeCalib(this.calib); }
  setSound(on) {
    this.sounds.setOn(on);
    const v = this.clipEl && this.clipEl.querySelector("video");
    if (v) v.muted = !on;
  }
  setPaused(p) {
    this.paused = p;
    const v = this.clipEl && this.clipEl.querySelector("video");
    if (v && !v.hidden && v.getAttribute("src")) { if (p) v.pause(); else v.play().catch(() => {}); }
  }
  close() { cancelAnimationFrame(this.raf); this.sounds.close(); this.showClip(null); }
}

// ---- the page ---------------------------------------------------------------------------------------------------
const KEYS = { ShiftLeft: IN.LEFT, ShiftRight: IN.RIGHT, Space: IN.ACTION };
const fmtTime = (steps) => { const s = Math.max(0, steps) / 60; return String(Math.floor(s / 60)).padStart(2, "0") + ":" + (s % 60).toFixed(2).padStart(5, "0"); };

// PAD-1669: what the machine is doing with this video mode (vmodes_machine.py's vm_machine), one line
export const MACHINE_BUSY = ["building", "booting", "starting", "playing"];
export function MachineLine({ m, compact }) {
  if (!m || !m.state) return null;
  const busy = MACHINE_BUSY.includes(m.state);
  const bad = m.state === "failed" || (m.state === "ended" && m.app_hash && m.same === false);
  return html`<div class=${cx("vm-mline", compact && "compact", bad ? "bad" : m.state === "ended" ? "ok" : "")} role="status">
    ${busy ? html`<${Spinner} />` : html`<${Icon} name=${bad ? "warn" : "check"} />`}
    <span class="grow">${m.text}</span>
    ${busy ? html`<${Button} size="xs" kind="ghost" icon="stop" title="End it on the machine" onClick=${() => call("vmodes.machine_stop")}>Stop<//>` : null}
  </div>`;
}
const waitUntil = (ok, ms = 600000) => new Promise((res) => {
  const t0 = performance.now();
  const go = () => (ok() || performance.now() - t0 > ms ? res() : setTimeout(go, 30));
  go();
});
// The player's frame at the stage's own size (PAD-1669): the canvas is drawn at whatever size the page shows it, and
// a frame taken there (1068 px wide in the proof's window) blurred every thin edge differently from the machine's,
// so the match check marked hearts and letters both drew the same. Drawn at the stage size for the shot, then back.
function stageShot(r) {
  const c = r.stage.canvas, w = c.width, h = c.height, [W, H] = r.info.stage, view = r.stage.view;
  r.stage.view = null;
  r.stage.resize(W, H);
  r.draw(0);
  const url = c.toDataURL("image/png");
  r.stage.view = view;
  r.stage.resize(w, h);
  r.draw(0);
  return url;
}
const frames = (n) => new Promise((res) => { const f = (k) => (k ? requestAnimationFrame(() => f(k - 1)) : res()); f(n); });

// A budget meter. With a measured red line (red: where the machine was seen to start losing frames or quads,
// PAD-1669) the bar runs to it, goes amber past the budget (its tick) and red at the line; without one it is red at
// the budget and amber past three quarters of it.
function Meter({ label, used, budget, red = 0, fmt = (v) => v.toLocaleString(), title }) {
  const top = red > budget ? red : budget;
  const pct = top ? Math.min(100, (100 * used) / top) : 0;
  const amber = red > budget ? budget : 0.75 * budget;
  const tone = !budget ? "var(--ink-3)" : used >= top * 0.999 ? "var(--err)" : used > amber ? "var(--warn)" : "var(--ok)";
  const words = red > budget ? title + ". Amber past " + fmt(budget) + ", red at " + fmt(red) + ": where the machine was measured to start dropping" : title;
  return html`<div class="vmp-bud" ...${tip(words)}><span>${label}</span>
    <span class="bar"><i style=${`width:${pct}%;background:${tone}`}></i>${red > budget ? html`<s style=${`left:${(100 * budget) / red}%`}></s>` : null}</span>
    <b>${fmt(used)}${top ? " / " + fmt(top) : ""}</b></div>`;
}

// ---- sound calibration (PAD-1663): how late this computer's sound is heard, from a tap-along ------------------
// Twelve clicks at 100 a minute; the player presses Action (Space) on the last eight. Each press is timed against
// the click as heard (the audio clock's output timestamp, so the computer's own output latency is already out of
// it): the middle of those differences is the offset a rhythm phase judges with, on top of the measured latency.
const CAL_CLICKS = 12, CAL_COUNT_IN = 4, CAL_BEAT = 0.6;
export function calibOffset(diffsMs) {
  const d = diffsMs.filter((x) => Math.abs(x) <= 250).sort((a, b) => a - b);
  if (d.length < 5) return null;
  return Math.round(d.length % 2 ? d[(d.length - 1) / 2] : (d[d.length / 2 - 1] + d[d.length / 2]) / 2);
}
function CalibPanel({ onDone, onCancel }) {
  const [phase, setPhase] = useState("ready");      // ready -> run -> result
  const [beat, setBeat] = useState(-1);
  const [res, setRes] = useState(null);
  const st = useRef(null);
  const start = () => {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) { setRes({ err: "This computer's browser has no Web Audio." }); setPhase("result"); return; }
    const ctx = new AC(), t0 = ctx.currentTime + 0.5, clicks = [];
    for (let k = 0; k < CAL_CLICKS; k++) {
      const t = t0 + k * CAL_BEAT, o = ctx.createOscillator(), g = ctx.createGain();
      o.frequency.value = k < CAL_COUNT_IN ? 1320 : 880;
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(0.5, t + 0.003); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.06);
      o.connect(g); g.connect(ctx.destination); o.start(t); o.stop(t + 0.08);
      clicks.push(t);
    }
    st.current = { ctx, clicks, taps: [] };
    setPhase("run");
    const tick = () => {
      const c = st.current;
      if (!c) return;
      const heard = c.ctx.getOutputTimestamp ? c.ctx.getOutputTimestamp().contextTime : c.ctx.currentTime;
      setBeat(Math.floor((heard - t0) / CAL_BEAT));
      if (heard > c.clicks[CAL_CLICKS - 1] + 0.5) { finish(); return; }
      c.raf = requestAnimationFrame(tick);
    };
    st.current.raf = requestAnimationFrame(tick);
  };
  const tap = () => {
    const c = st.current;
    if (!c) return;
    let heard;
    if (c.ctx.getOutputTimestamp) {                 // the context time being heard right now
      const ts = c.ctx.getOutputTimestamp();
      heard = ts.contextTime + (performance.now() - ts.performanceTime) / 1000;
    } else heard = c.ctx.currentTime - (c.ctx.outputLatency || 0);
    c.taps.push(heard);
  };
  const finish = () => {
    const c = st.current;
    if (!c) return;
    st.current = null;
    cancelAnimationFrame(c.raf);
    const diffs = [];
    for (const t of c.taps) {
      let best = null;
      c.clicks.forEach((k, i) => { if (i >= CAL_COUNT_IN && (best == null || Math.abs(t - k) < Math.abs(t - best))) best = k; });
      if (best != null) diffs.push((t - best) * 1000);
    }
    c.ctx.close();
    const off = calibOffset(diffs);
    setRes(off == null ? { err: "Too few presses landed near a click (" + diffs.length + "). Try again, pressing on each low click." }
      : { off, n: diffs.filter((x) => Math.abs(x) <= 250).length });
    setPhase("result");
  };
  useEffect(() => {
    const down = (e) => {
      if (e.code === "Escape") { e.preventDefault(); e.stopPropagation(); onCancel(); return; }
      if (e.code !== "Space" && e.code !== "Enter") return;
      e.preventDefault(); e.stopPropagation();
      if (e.repeat) return;
      if (phase === "ready" && e.code === "Enter") start();
      else if (phase === "run") tap();
    };
    window.addEventListener("keydown", down, true);
    return () => window.removeEventListener("keydown", down, true);
  }, [phase]);
  useEffect(() => () => { const c = st.current; if (c) { cancelAnimationFrame(c.raf); c.ctx.close(); } }, []);
  const dots = [];
  for (let k = CAL_COUNT_IN; k < CAL_CLICKS; k++) dots.push(html`<i class=${cx(beat >= k && "on", beat === k && "now")}></i>`);
  return html`<div class="vmp-cal" role="dialog" aria-label="Sound calibration">
    <div class="vmp-cal-t">Sound calibration</div>
    ${phase === "ready" ? html`<div class="small">Four high clicks count you in, then press <span class="kbd">Space</span> on each of the eight low ones.
      This measures how late this computer's sound reaches you, so rhythm phases judge you against the beat you hear.</div>
      <div class="row" style="gap:8px"><${Button} kind="primary" icon="play" title="Start the beeps, then press Action on each one" onClick=${start}>Start<//><${Button} kind="ghost" title="Close without changing the sound offset" onClick=${onCancel}>Cancel<//></div>` : null}
    ${phase === "run" ? html`<div class="vmp-cal-dots">${dots}</div>
      <div class="small">${beat < CAL_COUNT_IN ? "Get ready…" : "Press Space on each click"}</div>
      <${Button} kind="primary" onPointerDown=${tap}>Tap<//>` : null}
    ${phase === "result" ? html`${res.err ? html`<${Note} kind="warn">${res.err}<//>`
      : html`<div>Your presses land <b class="mono">${res.off > 0 ? "+" : ""}${res.off} ms</b> from the clicks you hear (${res.n} of 8 counted).</div>`}
      <div class="row" style="gap:8px">${!res.err ? html`<${Button} kind="primary" icon="check" onClick=${() => onDone(res.off)}>Use ${res.off} ms<//>` : null}
        <${Button} kind="ghost" icon="refresh" onClick=${() => { setRes(null); setBeat(-1); setPhase("ready"); }}>Again<//>
        <${Button} kind="ghost" title="Close without changing the sound offset" onClick=${onCancel}>Cancel<//></div>` : null}
  </div>`;
}

const T = {
  on_machine: "Play this recording on the machine: the emulator, in a real game (Try it builds it in when it is not), the same buttons step for step. It must end where it ended here.",
  match: "The match check: this play's frames taken here at six steps, the same play on the machine held at each for a shot of its screen, and the two compared. Any area that differs is marked.",
  m_list: "The largest draw list the machine's runtime built in its last play, against the quads it draws a frame",
  m_quads: "Quads the machine drew a frame at most (its runtime's budget line, once a minute of play)",
  m_dropped: "Steps the machine's clock skipped because the game stalled it: more than none means the mode fell behind",
  m_fps: "Frames that went to the glass a second on the machine while the mode drew (its runtime's budget line)",
  m_frame: "The mode's own drawing, a frame, on the machine's GL (its runtime's budget line)",
  calib: "Sound offset: how late this computer's sound reaches you, on top of the latency it reports. A rhythm phase judges your presses against the beat as you hear it. Calibrate measures it from a tap-along; a replay keeps the offset it was played with.",
  back: "Back to the pictures and backgrounds. The play stops.",
  pause: "Pause, or carry on (P)",
  step: "One engine step, a sixtieth of a second, while paused (.)",
  restart: "Play again from where this play started (Home)",
  speed: "Slow motion: the engine still takes its 60 steps a second of game time, just fewer of them a second of yours.",
  view: "Dots: the dot-matrix panel under the stage, 128 x 32 dots as Chicago Gaming's remakes show it, from the same renderer the machine runs; the band of the stage it shows is outlined, and words are drawn in its dot font",
  fps: "How often the screen is drawn. The engine always steps 60 times a second; a real Spike 2 draws about 29 frames a second, so the same steps are shown about every other one.",
  rec: "Every play keeps the buttons it was given, step by step. Save keeps this one beside the mode (its replays folder) with the run's draw list hash.",
  replay: "Play the buttons of this play (or the recording picked) again from the same start. It must end on the same draw list hash: the engine is the same code as the machine's, so the native build gives that hash too.",
  hits: "Show what collides: each thing's hit box in its team's color (H)",
  sound: "Sounds play through this computer's speakers. On when the player opens; press to turn them off.",
  step_cost: "What one engine step costs on this computer, and drawing a frame. The machine's own step budget is in the plan's budgets.",
};

export function VideoModePlayer({ s, onClose, startCard }) {
  // PAD-1674: on a JJP title with no Action button its third button is Start (the prompts say START); the player's own
  // play-again button, Start on a Stern cabinet, is then called Again so the two never share a name
  const third = { START: "Start", LAUNCH: "Launch" }[(s.place || {}).button] || "Action";
  const again = third === "Start" ? "Again" : "Start";
  const [info, setInfo] = useState(null);
  const [err, setErr] = useState("");
  const [ui, setUi] = useState({});
  const [mult, setMult] = useState(1);               // PAD-1668: the multiplier passed in, to try what it pays
  const [sound, setSound] = useState(true);       // PAD-1761: on from the start
  const [calib, setCalib] = useState(readCalib());
  const [calOpen, setCalOpen] = useState(false);
  const [paused, setPaused] = useState(false);
  const [speed, setSpeed] = useState(1);
  const [fps, setFps] = useState(60);
  const [hits, setHits] = useState(false);
  const [view, setView] = useState("stage");
  const [dotsNote, setDotsNote] = useState("");
  const [saved, setSaved] = useState("");
  const [recs, setRecs] = useState([]);
  const wrap = useRef(null), canvas = useRef(null), over = useRef(null), clipEl = useRef(null), run = useRef(null);
  const dotsEl = useRef(null), dotsSet = useRef(null);

  // open: compile, load the engine and the pictures, start
  useEffect(() => {
    let live = true, stage = null;
    (async () => {
      try {
        const inf = await call("vmodes.play_open");
        if (!live) return;
        if (!inf || (inf.problems || []).length) { setErr((inf && inf.problems || ["It did not compile."]).join("\n")); return; }
        const eng = await newEngine(inf.engine_js, inf.engine_wasm);
        const verdict = eng.load(b64bytes(inf.pack));
        if (verdict) { setErr("The engine refused the compiled mode (" + verdict + " at word " + eng.errAt() + ")."); return; }
        if (inf.pays) eng.paysLoad(inf.pays.words);   // PAD-1668: the machine's calculator, fed by every step
        stage = new GLStage(canvas.current, inf.stage[0], inf.stage[1]);
        await Promise.all(inf.pictures.map(async (p, i) => {
          let src;
          try { src = p.path ? await loadImage(mediaUrl(p.path) + "&v=" + (p.v || 0)) : placeholderSheet(p); }
          catch (e) { src = placeholderSheet(Object.assign({}, p, { fh: p.h, frames: 1 })); }
          stage.setTexture(i, src);
          stage.setSheet(i, p.fw || p.w, p.fh || p.h, p.cols || 1);
        }));
        await Promise.all(inf.fonts.map(async (f) => stage.setTexture(f.atlas, await fontTexture(f))));
        if (!live) { stage.dispose(); return; }
        setInfo(inf); setRecs(inf.recordings || []);
        const r = new Run(inf, eng, stage, over.current, clipEl.current, null);
        r.third = third;                               // PAD-1674: the cabinet's third button, by its own name
        run.current = r;
        // PAD-1761: sound on from the start. Play was the click, so the page may sound; the first play restarts so its
        // offset counts this computer's output latency, as a play started with the sound turned on does
        r.setSound(true);
        const ci = startCard ? r.cardIndex(startCard) : -1;
        r.restart(ci >= 0 ? ci : null);   // PAD-1661: Play from the editor's phase
        const loop = (t) => { r.frame(t); r.raf = requestAnimationFrame(loop); };
        r.raf = requestAnimationFrame(loop);
        window.__vmPlayer = {
          ready: true, run: r,
          startAt: (id) => { const i = r.cardIndex(id); r.restart(i < 0 ? null : i); },
          perf: () => r.perf(), perfReset: () => r.perfReset(), recording: () => { const x = r.recording(); return Object.assign(x, { data: bytesB64(x.data) }); },
          replay: (rec) => r.restart(null, Object.assign({}, rec, { data: typeof rec.data === "string" ? b64bytes(rec.data) : rec.data })),
          verdict: () => r.verdict, done: () => r.done, hash: () => eng.hash(),
          sync: () => ({ drift: r.drift, offset: r.offset, calib: r.calib, kind: eng.kind(), songSteps: eng.songSteps(), latency: r.sounds.latencyMs() }),
          setCalib: (ms) => r.setCalib(ms),
          sound: () => ({ on: r.sounds.on, state: r.sounds.ctx ? r.sounds.ctx.state : "none", played: r.sounds.played, music: r.sounds.musicPlayed, skipped: r.sounds.skipped, ducking: r.sounds.ducking, log: r.sounds.log.slice() }),
          clip: () => { const v = clipEl.current && clipEl.current.querySelector("video"); return { clip: r.clip, playing: !!(v && !v.hidden && v.currentTime > 0 && !v.paused), t: v ? v.currentTime : 0 }; },
        };
      } catch (e) { if (live) setErr(String(e && e.message || e)); }
    })();
    return () => {
      live = false;
      if (run.current) run.current.close();
      run.current = null;
      if (stage) stage.dispose();
      if (window.__vmPlayer) window.__vmPlayer = null;
    };
  }, [s.slug]);

  // the machine's atlases, once PAD-1658's pack has placed every frame (vmodes.py play_open's thread)
  const atlasMap = s.play_mem && s.play_mem.atlas;
  useEffect(() => { if (run.current) run.current.stage.setMachine(atlasMap || null); }, [atlasMap, info]);

  // the readouts: a few times a second, never per frame
  useEffect(() => {
    const id = setInterval(() => {
      const r = run.current;
      if (!r) return;
      const pf = r.perf();
      setUi({ step: r.e.stepNo(), card: r.e.card(), phase: r.e.phase(), t: r.e.phaseT(), len: r.e.phaseLen(),
              state: r.e.state(), alive: r.alive, done: r.done, verdict: r.verdict, replay: !!r.replay, nrec: r.nrec,
              log: r.log.slice(0, 14), score: r.e.score(), kills: r.kills, pickups: r.pickups, pad: r.padName,
              hash: r.e.hash(), pf, clip: r.clip, sync: { drift: r.drift },
              pays: r.e.pays((r.info.pays || {}).names || []) });
    }, 200);
    return () => clearInterval(id);
  }, []);

  // keys: the flipper buttons, Action and Start while the player is open; the play bar's shortcuts
  useEffect(() => {
    const typing = (e) => /^(INPUT|TEXTAREA|SELECT)$/.test((e.target && e.target.tagName) || "");
    const down = (e) => {
      const r = run.current;
      if (!r || typing(e)) return;
      if (KEYS[e.code]) { r.keys |= KEYS[e.code]; e.preventDefault(); return; }
      if (e.code === "Enter" || e.code === "NumpadEnter") { if (!e.repeat) r.startPressed(); e.preventDefault(); return; }
      if (e.repeat) return;
      if (e.key === "p" || e.key === "P") { setPaused((p) => { r.setPaused(!p); return !p; }); e.preventDefault(); }
      else if (e.key === "." && r.paused) { r.step(); r.draw(performance.now()); e.preventDefault(); }
      else if (e.key === "Home") { r.restart(r.card); e.preventDefault(); }
      else if (e.key === "h" || e.key === "H") { r.hits = !r.hits; setHits(r.hits); e.preventDefault(); }
      else if (e.key === "Escape") { onClose(); e.preventDefault(); }
    };
    const up = (e) => { const r = run.current; if (r && KEYS[e.code]) { r.keys &= ~KEYS[e.code]; e.preventDefault(); } };
    const blur = () => { if (run.current) { run.current.keys = 0; run.current.mouse = 0; } };
    window.addEventListener("keydown", down, true); window.addEventListener("keyup", up, true); window.addEventListener("blur", blur);
    return () => { window.removeEventListener("keydown", down, true); window.removeEventListener("keyup", up, true); window.removeEventListener("blur", blur); };
  }, [onClose]);

  // the stage fitted to the pane, drawn at the screen's own pixels (crisp at any size)
  useEffect(() => {
    if (!info || !wrap.current) return undefined;
    const fit = () => {
      const el = wrap.current, r = run.current;
      if (!el || !r) return;
      const [W, H] = info.stage, bw = el.clientWidth, bh = el.clientHeight;
      const cw = Math.max(64, Math.floor(Math.min(bw, (bh * W) / H))), ch = Math.round((cw * H) / W);
      const dpr = window.devicePixelRatio || 1;
      for (const c of [canvas.current, over.current, clipEl.current]) { c.style.width = cw + "px"; c.style.height = ch + "px"; }
      r.stage.resize(Math.round(cw * dpr), Math.round(ch * dpr));
      over.current.width = Math.round(cw * dpr); over.current.height = Math.round(ch * dpr);
      r.draw(0);
    };
    const ro = new ResizeObserver(fit);
    ro.observe(wrap.current);
    fit();
    return () => ro.disconnect();
  }, [info]);

  const r = run.current;
  const set = {
    paused: (p) => { setPaused(p); if (r) r.setPaused(p); },
    speed: (v) => { setSpeed(v); if (r) r.speed = v; },
    fps: (v) => { setFps(v); if (r) r.fps = v; },
    hits: (v) => { setHits(v); if (r) r.hits = v; },
    // PAD-1676: the dot-matrix panel under the stage, as CGC's remakes (and Spike 1's dot-matrix titles) show it
    view: async (v) => {
      setView(v);
      if (!r) return;
      if (v !== "dots") { r.dots = null; r.draw(0); return; }
      if (!dotsSet.current) {
        setDotsNote("Making the dots…");
        const d = await call("vmodes.play_dots");
        if (!d || (d.problems || []).length) { setDotsNote((d && d.problems || ["The dots could not be made."]).join(" ")); return; }
        r.e.dotsLoad(b64bytes(d.set));
        r.e.dotsPanel(d.band_top, 0, d.mono, d.bands || []);
        dotsSet.current = d;
      }
      setDotsNote("");
      r.dots = { canvas: dotsEl.current };
      r.draw(0);
    },
    sound: (v) => { setSound(v); if (r) r.setSound(v); },
  };
  const save = async () => {
    if (!r || !r.nrec) return;
    const x = r.recording();
    const name = await call("vmodes.play_save", bytesB64(x.data), x);
    if (name) { setSaved(name); setRecs([Object.assign({}, x, { name, data: undefined })].concat(recs.filter((q) => q.name !== name)).slice(0, 20)); }
  };
  const replayThis = () => { if (r && r.nrec) { const x = r.recording(); setSaved(""); r.restart(null, x); } };
  const replaySaved = async (name) => {
    const x = await call("vmodes.play_recording", name);
    if (x && r) r.restart(null, Object.assign({}, x, { data: b64bytes(x.data) }));
  };
  // PAD-1669: this play's recording sent to the machine, and the match check (the player's frames, then the machine's)
  const vm = s.vm_machine || {}, mt = s.vm_match;
  const mBusy = MACHINE_BUSY.includes(vm.state) || !!(mt && (mt.state === "app" || mt.state === "machine"));
  const asSent = (x) => Object.assign({}, x, { data: bytesB64(x.data) });
  const sendRec = () => { if (r && r.nrec) call("vmodes.machine_try", asSent(r.recording())); };
  const matchCheck = async () => {
    if (!r || !r.nrec) return;
    const x = r.recording();
    if (x.card >= 0) { call("vmodes.machine_try", asSent(x)); return; }    // refused there, in words
    await call("vmodes.match_begin");
    // six steps spread over the play, none while a clip (or a clip's card) is up: that frame is the clip's, not
    // the game's, and says nothing of the drawing
    const want = [], n = 12, total = x.steps;
    for (let k = 0; k < n; k++) want.push(Math.round(150 + Math.max(0, total - 210) * (k + 0.5) / n));
    const steps = [], was = r.speed;
    r.speed = 8;
    for (const st of [...new Set(want)]) {
      if (steps.length >= 6) break;
      if (st <= 0 || st >= total) continue;
      r.restart(null, Object.assign({}, x, { data: x.data.slice(0, st), steps: st, hash: undefined }));
      await waitUntil(() => r.verdict);
      if (r.clip) continue;
      await frames(2);
      if (await call("vmodes.match_frame", st, stageShot(r))) steps.push(st);
    }
    r.speed = was;
    r.restart(null, x);
    call("vmodes.machine_match", asSent(x), steps);
  };
  const [pairShown, setPairShown] = useState(null);
  const hold = (bit) => ({
    onPointerDown: (e) => { if (r) r.mouse |= bit; e.currentTarget.setPointerCapture(e.pointerId); },
    onPointerUp: () => { if (r) r.mouse &= ~bit; }, onPointerCancel: () => { if (r) r.mouse &= ~bit; },
  });

  const m = (info && info.machine) || {};
  const pf = ui.pf || {};
  const cards = (info && info.cards) || [];
  const cur = cards[ui.card] || {};
  const top = html`<div class="vmp-top">
    <${Button} kind="ghost" icon="left" title=${T.back} onClick=${onClose}>Back to editing<//>
    <span class="vsep"></span>
    <span class="vmp-name">${(info && info.title) || s.title || s.slug}</span>
    <span class="vmp-crumb">playing in the app · the machine's engine, built for the browser</span>
    <span class="grow"></span>
    <${Chip} sm title="Left Shift, Right Shift, Space and Enter">Keyboard<//>
    ${ui.pad ? html`<${Chip} sm kind="ok" title=${ui.pad}>Gamepad found<//>` : html`<${Chip} sm title="Plug in a gamepad: LB and RB are the flipper buttons, A is Action, Start is Start">No gamepad<//>`}
    <span class="vsep"></span>
    <${Button} kind="ghost" icon=${sound ? "audio" : "ban"} title=${T.sound} onClick=${() => set.sound(!sound)}>${sound ? "Sound on" : "Sound off"}<//>
  </div>`;
  if (err) {
    return html`<div class="vmp">${top}<div class="vmp-err"><${Note} kind="err"><div class="stack" style="gap:4px">
      <b>This video mode can't play yet:</b>${err.split("\n").map((l) => html`<div>${l}</div>`)}</div><//></div></div>`;
  }
  const status = !info ? "Loading…" : ui.verdict ? (ui.verdict.same ? "Replay matched" : "Replay differs")
    : ui.replay ? "Replaying" : ui.done ? (ui.done.outcome === 1 ? "Won" : ui.done.outcome === 0 ? "Lost" : "Over") : paused ? "Paused" : "Playing";
  const memMB = (v) => (v / (1024 * 1024)).toFixed(1);
  return html`<div class="vmp">
    ${top}
    <div class="vmp-main">
      <div class="vmp-col">
        <div class="vmp-stage" ref=${wrap}>
          <canvas ref=${canvas} class="vmp-gl"></canvas>
          <canvas ref=${over} class="vmp-over"></canvas>
          <div ref=${clipEl} class="vmp-clip" hidden>
            <video playsinline muted></video>
            <div class="vmp-clip-card" hidden><${Icon} name="film" /><b></b><span></span></div>
          </div>
          ${!info ? html`<div class="vmp-loading"><${Spinner} /> Building the mode for the browser…</div>` : null}
          ${calOpen ? html`<${CalibPanel} onCancel=${() => { setCalOpen(false); set.paused(false); }}
            onDone=${(ms) => { setCalOpen(false); setCalib(ms); set.paused(false); if (r) { r.setCalib(ms); r.restart(r.card); } else writeCalib(ms); }} />` : null}
          ${ui.done && !ui.replay ? html`<div class="vmp-done">
            <div class="vmp-done-t">${ui.done.outcome === 1 ? "Won" : "Lost"} · ${ui.done.score.toLocaleString()}</div>
            <div class="small">Press Enter (or ${again}) to play again.</div></div>` : null}
        </div>
        <div class="vmp-dotsrow" hidden=${view !== "dots"}>
          <canvas ref=${dotsEl} class="vmp-dots"></canvas>
          <div class="vmp-dots-cap small">${dotsNote || "Dot-matrix panel · 128 × 32 · the outlined band of the stage, words in the panel's dot font"}</div>
        </div>
        <div class="vmp-pads">
          <button type="button" class="vmp-pad" ...${hold(IN.LEFT)} ...${tip("Left flipper button (Left Shift, LB)")}><span class="kbd">L Shift</span>Left flipper</button>
          <button type="button" class="vmp-pad act" ...${hold(IN.ACTION)} ...${tip(third === "Start" ? "Start, this cabinet's third button: it has no Action button (Space, A)" : "Action (Space, A)")}><span class="kbd">Space</span>${third}</button>
          <button type="button" class="vmp-pad" ...${hold(IN.RIGHT)} ...${tip("Right flipper button (Right Shift, RB)")}><span class="kbd">R Shift</span>Right flipper</button>
          <button type="button" class="vmp-pad start" onClick=${() => r && r.startPressed()} ...${tip(again + " (Enter): play again when it is over, or end a clip")}><span class="kbd">Enter</span>${again}</button>
        </div>
      </div>
      <aside class="vmp-dock">
        <div class="vmp-group"><span class="lab">Phases</span>
          <div class="vmp-phases">
            ${cards.filter((c) => c.card !== "end").map((c) => { const i = cards.indexOf(c), on = ui.card === i && ui.alive; return html`<div class=${cx("vmp-ph", on && "on")} key=${c.id}>
              <span class=${cx("chip sm", c.kind !== "clip" && "info")}>${c.kind}</span><span class="ellip">${c.label}</span>
              <span class="st">${on && c.card === "phase" ? html`<span class="mono">${(ui.t / 60).toFixed(1)}${ui.len > 0 ? " / " + (ui.len / 60).toFixed(0) : ""} s</span>`
                : html`<${Button} size="xs" title=${"Play from " + c.label + " (the engine starts at this card)"} onClick=${() => { setSaved(""); r && r.restart(i); }}>Start here<//>`}</span></div>`; })}
          </div>
        </div>
        <${PaysPanel} ui=${ui} info=${info} status=${status} cur=${cur} mult=${mult}
          setMult=${(m) => { setMult(m); if (r) { r.mult = m; setSaved(""); r.restart(r.card); } }} />
        <div class="vmp-group"><span class="lab">Budgets · ${m.label || ""}</span>
          <div class="vmp-budgets">
            <${Meter} label="Quads" used=${pf.quads || 0} budget=${m.quads} red=${m.quads_red || 0} title=${"Quads drawn this frame, against what " + (m.label || "the machine") + " draws a frame"} />
            <${Meter} label="Draws" used=${pf.draw_calls || 0} budget=${m.draw_calls} title=${pf.draw_calls_as_machine
              ? "Draw calls this frame as " + (m.label || "the machine") + " makes them: one per run of the same packed atlas and blend (this computer made " + (pf.app_draw_calls || 0) + ")"
              : "Draw calls this frame on this computer, until the pictures are packed as " + (m.label || "the machine") + " packs them"} />
            <${Meter} label="Things" used=${pf.things || 0} budget=${m.things} title=${"Things alive now, against what " + (m.label || "the machine") + " keeps alive"} />
            <${Meter} label="Pictures" used=${s.play_mem ? s.play_mem.used : 0} budget=${m.memory} fmt=${(v) => memMB(v) + " MB"} title=${s.play_mem ? "The pictures packed as " + (m.label || "the machine") + " holds them in memory" : "Working out what the pictures cost…"} />
          </div>
        </div>
        <div class="vmp-group"><span class="lab">On the machine</span>
          ${vm.state ? html`<${MachineLine} m=${vm} compact />`
            : html`<div class="small muted">Send this play to the emulator, in a real game, or check the machine draws what you see here.</div>`}
          <div class="row vmp-mbtns">
            <${Button} size="sm" icon="emulate" disabled=${mBusy || !(r && r.nrec)} title=${T.on_machine} onClick=${sendRec}>Play it there<//>
            <${Button} size="sm" icon="compare" disabled=${mBusy || !(r && r.nrec)} title=${T.match} onClick=${matchCheck}>Match check<//>
          </div>
          ${vm.stats ? html`<div class="vmp-budgets">
            <${Meter} label="Largest list" used=${vm.stats.largest_list || 0} budget=${m.quads} red=${m.quads_red || 0} title=${T.m_list} />
            ${vm.stats.quads_max != null ? html`<${Meter} label="Quads" used=${vm.stats.quads_max} budget=${m.quads} red=${m.quads_red || 0} title=${T.m_quads} />` : null}
            <div class="vmp-kv vmp-kv-wide">
              <span ...${tip(T.m_dropped)}>Steps dropped</span><b class=${cx("mono", vm.stats.dropped > 0 && "err-t")}>${vm.stats.dropped || 0}</b>
              ${vm.stats.fps != null ? html`<span ...${tip(T.m_fps)}>Frames a second</span><b class="mono">${vm.stats.fps}</b>` : null}
              ${vm.stats.frame_us != null ? html`<span ...${tip(T.m_frame)}>Its part of a frame</span><b class="mono">${(vm.stats.frame_us / 1000).toFixed(2)} ms</b>` : null}
            </div></div>` : null}
          ${mt && mt.state ? html`<div class="vmp-match">
            <div class=${cx("vmp-verdict", mt.state === "done" ? (mt.ok ? "ok" : "bad") : mt.state === "failed" ? "bad" : "")}>
              ${mt.state === "done" || mt.state === "failed" ? html`<${Icon} name=${mt.ok ? "check" : "warn"} />` : html`<${Spinner} />`}
              <span>${mt.text}</span></div>
            ${(mt.steps || []).map((row) => html`<button type="button" class="li vmp-mrow" key=${row.step} disabled=${!row.pair}
                onClick=${() => setPairShown(row)} ...${tip(row.pair ? "The app's frame and the machine's side by side, the areas that differ marked" : row.text)}>
              <span class=${cx("chip sm", row.ok ? "ok" : "err")}>${row.ok ? "Same" : "Differs"}</span>
              <span class="mono">Step ${row.step} · ${fmtTime(row.step)}</span>
              <span class="r mono small">${row.mean != null ? row.mean.toFixed(2) + " / 255" : ""}</span></button>`)}
          </div>` : null}
        </div>
        ${pairShown ? html`<${Modal} title=${"Step " + pairShown.step + ": the app and the machine"} icon="compare" xwide
            onClose=${() => setPairShown(null)}>
          <img class="vmp-pair" alt="" src=${mediaUrl(pairShown.pair)} />
          <p class="small muted">${pairShown.ok ? "The same within the check's tolerance." : "Marked in red: what the machine draws differently. " + (pairShown.areas || []).length + " area(s), mean difference " + pairShown.mean + " of 255."}</p>
        <//>` : null}
        <div class="vmp-group"><span class="lab">What happened</span>
          <div class="vmp-log">${(ui.log || []).map((l, i) => html`<div key=${i}><span class="s">${l.s}</span>${l.say}</div>`)}
            ${!(ui.log || []).length ? html`<div class="muted">Nothing yet.</div>` : null}</div>
        </div>
        <div class="vmp-group"><span class="lab">Recordings</span>
          ${ui.verdict ? html`<div class=${cx("vmp-verdict", ui.verdict.same ? "ok" : "bad")}>
            <${Icon} name=${ui.verdict.same ? "check" : "warn"} />
            <span>${ui.verdict.same ? "Same draw list hash after " + ui.verdict.steps + " steps" : "Different: " + ui.verdict.steps + " steps, hash " + ui.verdict.hash + ", recorded " + ui.verdict.wantSteps + " steps, " + ui.verdict.want}</span></div>` : null}
          <div class="vmp-kv" ...${tip("The run's draw list hash: every step's draw list, events and sounds so far. A replay of the same buttons ends on the same one, here and on the machine.")}>
            <span>Hash</span><b class="mono vmp-hash">${ui.hash || ""}</b></div>
          ${saved ? html`<div class="small muted">Kept as replays/${saved}.inputs</div>` : null}
          <div class="vmp-recs">${recs.length ? recs.slice(0, 6).map((x) => html`<button type="button" class="li" key=${x.name} onClick=${() => replaySaved(x.name)}
              ...${tip("Replay it: " + x.steps + " steps from " + (x.card_id || "the start") + ", hash " + x.hash)}>
              <${Icon} name="play" /><span class="ellip">${x.name}</span><span class="r mono small">${fmtTime(x.steps)}</span></button>`)
            : html`<div class="small muted">None kept yet.</div>`}</div>
        </div>
        ${(info && info.notes || []).length ? html`<div class="vmp-group"><span class="lab">Plays differently for now</span>
          <div class="small muted vmp-notes">${info.notes.slice(0, 6).map((n) => html`<div>${n}</div>`)}</div></div>` : null}
      </aside>
    </div>
    <div class="vmp-bar">
      <${Button} kind="ghost" icon=${paused ? "play" : "pause"} title=${T.pause} onClick=${() => set.paused(!paused)} />
      <${Button} kind="ghost" icon="next" title=${T.step} disabled=${!paused} onClick=${() => { if (r) { r.step(); r.draw(performance.now()); } }} />
      <${Button} kind="ghost" icon="prev" title=${T.restart} onClick=${() => { setSaved(""); r && r.restart(r.card); }} />
      <span class="vmp-time mono">${fmtTime(ui.step || 0)}</span>
      <span class="vsep"></span>
      <span ...${tip(T.speed)}><${Seg} value=${speed} onChange=${set.speed} options=${[{ value: 0.25, label: "¼×" }, { value: 0.5, label: "½×" }, { value: 1, label: "1×" }]} /></span>
      <span ...${tip(T.fps)}><${Seg} value=${fps} onChange=${set.fps} options=${[{ value: 60, label: "60 fps" }, { value: MACHINE_FPS, label: "Machine · " + MACHINE_FPS + " fps" }]} /></span>
      <span ...${tip(T.view)}><${Seg} value=${view} onChange=${set.view} options=${[{ value: "stage", label: "Stage" }, { value: "dots", label: "Dots" }]} /></span>
      <span class="vsep"></span>
      <span class="vmp-meter" ...${tip(T.calib)}><span class="vmp-lbl">Sound offset </span><b class="mono">${calib > 0 ? "+" : ""}${calib} ms</b></span>
      <${Button} kind="ghost" icon="audio" title="Measure this computer's sound offset with a short tap-along" label="Calibrate" onClick=${() => { set.paused(true); setCalOpen(true); }}><span class="vmp-lbl">Calibrate</span><//>
      ${ui.sync && ui.sync.drift ? html`<span class="vmp-meter" ...${tip("A rhythm phase steps by its music's clock: how far the engine is from the music right now")}>Music <b class="mono">${ui.sync.drift.ms > 0 ? "+" : ""}${ui.sync.drift.ms} ms</b></span>` : null}
      <span class="vsep"></span>
      ${ui.verdict ? html`<span class=${cx("vmp-rec", ui.verdict.same ? "ok" : "bad")} ...${tip(ui.verdict.same ? "The replay ended on the recorded draw list hash, " + ui.verdict.hash : "Recorded " + ui.verdict.wantSteps + " steps, hash " + ui.verdict.want + "; the replay " + ui.verdict.steps + " steps, hash " + ui.verdict.hash)}>
          <${Icon} name=${ui.verdict.same ? "check" : "warn"} />${ui.verdict.same ? "Replay matched" : "Replay differs"} · <span class="mono">${ui.verdict.steps}</span> steps</span>`
        : html`<span class="vmp-rec" ...${tip(T.rec)}><span class=${cx("dot", !ui.replay && ui.alive && "on")}></span>${ui.replay ? "Replaying" : "Recording"} · <span class="mono">${ui.nrec || 0}</span> steps</span>`}
      <${Button} kind="ghost" icon="save" title=${T.rec} disabled=${!ui.nrec || ui.replay} label="Save the recording" onClick=${save}><span class="vmp-lbl">Save</span><//>
      <${Button} kind="ghost" icon="refresh" title=${T.replay} disabled=${!ui.nrec || ui.replay} label="Replay the recording" onClick=${replayThis}><span class="vmp-lbl">Replay</span><//>
      <${Check} checked=${hits} onChange=${set.hits} title=${T.hits} label=${html`Hit boxes <span class="kbd">H</span>`} />
      <span class="grow"></span>
      <span class="vmp-meter" ...${tip(T.step_cost)}>Step <b>${(pf.step_ms || 0).toFixed(3)}</b> Draw <b>${(pf.draw_ms || 0).toFixed(2)} ms</b></span>
      <span class="vmp-meter" ...${tip("Frames drawn a second on this screen")}><b>${Math.round(pf.fps || 0)}</b> fps</span>
    </div>
  </div>`;
}
