// The pinball game in the gear menu (PAD-2541): the made-up table with the user at the flippers. The page keeps the
// words and the keys; the table is played and drawn by the worker (field.js).
import { html, render, useState, useEffect, useRef } from "../vendor/preact-htm.js";
import { Button, isTopScrim } from "../core/ui.js";
import { openField, KEYS, PLUNGE, look, nextLook } from "./field.js";
import { styles } from "./styles.js";
import { TABLES } from "./table.js";

const BEST = "pad.arcade.best";
const best = () => { try { return Number(localStorage.getItem(BEST)) || 0; } catch (e) { return 0; } };
const STYLES = { "": "By table", city: "Neon city", space: "Deep space", sea: "Open sea", desert: "Desert", peaks: "Mountains", circuit: "Circuit board" };
// both are off until they are switched on, and stay the way they were left
const ON = { fx: "pad.arcade.sound", music: "pad.arcade.music" };
const isOn = (k) => { try { return localStorage.getItem(ON[k]) === "1"; } catch (e) { return false; } };
const num = (n) => Number(n || 0).toLocaleString("en-US");

// What the game's page plays (sound.js). Nothing is loaded and no sound device is opened while both switches are off
function listener(on) {
  let ctx = null, sound = null, timer = 0, now = "", still = false, closed = false, mood = "play";
  const me = {
    on,
    async set(next) {
      me.on = next;
      if (!next.fx && !next.music) { if (sound) sound.stop(); clearInterval(timer); timer = 0; if (ctx) ctx.close(); ctx = sound = null; return; }
      if (!ctx) {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        if (!Ctx) return;
        const mine = ctx = new Ctx();
        const { Sound } = await import("./sound.js");
        if (closed || ctx !== mine) return;
        sound = new Sound(ctx); sound.mood = mood;
        timer = setInterval(() => { if (sound && !still) sound.write(ctx.currentTime + 0.3); }, 60);
      }
      if (sound) me.tune();
      if (!still) ctx.resume();
    },
    tune() { if (!sound) return; if (!me.on.music) sound.stop(); else if (now && !sound.song) sound.start(now.split(" ")[0], Number(now.split(" ")[1])); },
    table(theme, seed) { const key = theme + " " + seed; if (key === now) return; now = key; if (sound) { sound.stop(); me.tune(); } },
    cues(m) { mood = m.mood; if (!sound || still) return; sound.mood = mood; if (me.on.fx) for (const [name, v] of m.list) sound.play(name, v); },
    pause(p) { still = p; if (ctx) { if (p) ctx.suspend(); else ctx.resume(); } },
    close() { closed = true; clearInterval(timer); if (ctx) ctx.close(); ctx = sound = null; },
  };
  if (on.fx || on.music) me.set(on);
  return me;
}

function Pinball({ onClose }) {
  const scrim = useRef(null), stage = useRef(null), field = useRef(null), live = useRef({});
  const [g, setG] = useState({ seed: 0, score: 0, ball: 1, over: false, wait: true });
  const [paused, setPaused] = useState(false);
  const [top, setTop] = useState(best());
  const [record, setRecord] = useState(false);
  const [style, setStyle] = useState(look());
  live.current = g;
  const [on, setOn] = useState({ fx: isOn("fx"), music: isOn("music") });
  const hear = useRef(null);
  const toggle = (k) => {
    const now = { ...hear.current.on, [k]: !hear.current.on[k] };
    try { localStorage.setItem(ON[k], now[k] ? "1" : "0"); } catch (e) { /* this time only */ }
    hear.current.set(now); setOn(now); scrim.current.focus();
  };
  const deal = (seed) => { setRecord(false); if (field.current) field.current.send({ type: "deal", seed }); scrim.current.focus(); };

  // another look for the table as it stands: the game goes on
  const restyle = () => { const k = nextLook(live.current.made); setStyle(k); field.current.send({ type: "look", look: k }); scrim.current.focus(); };

  useEffect(() => {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const ears = hear.current = listener(on);
    const f = field.current = openField(stage.current, { mode: "game", calm, anyway: true, on: (m) => {
      if (m.type === "failed") onClose();
      if (m.type === "cues") ears.cues(m);
      if (m.type !== "game") return;
      setG(m);
      ears.table(m.theme, m.seed);
      if (m.over && m.score > best()) { try { localStorage.setItem(BEST, String(m.score)); } catch (e) { /* private mode */ } setTop(m.score); setRecord(true); }
    } });
    const before = document.activeElement;
    scrim.current.focus();
    const held = new Set();
    const key = (e) => {
      if (!isTopScrim(scrim.current)) return;
      const down = e.type === "keydown", typing = e.target.tagName === "INPUT", button = e.target.tagName === "BUTTON";
      if (down && e.key === "Escape") { e.preventDefault(); e.stopPropagation(); onClose(); return; }
      if (e.ctrlKey || e.metaKey || e.altKey) return;
      if (down && e.key === "Tab") {                       // Tab stays inside
        const all = [...scrim.current.querySelectorAll("button, input")], i = all.indexOf(document.activeElement);
        e.preventDefault(); all[(i + (e.shiftKey ? -1 : 1) + all.length) % all.length].focus();
        return;
      }
      if (typing || (button && (e.code === "Space" || e.key === "Enter"))) return;
      const side = KEYS[e.code], pull = PLUNGE.includes(e.code);
      if (side === undefined && !pull && !["KeyN", "KeyS", "KeyE", "KeyM"].includes(e.code)) return;
      e.preventDefault(); e.stopPropagation();
      if (down === held.has(e.code)) return;               // a held key repeats
      if (down) held.add(e.code); else held.delete(e.code);
      if (side !== undefined) f.send({ type: "flip", side, on: down });
      else if (e.code === "KeyS") { if (down) restyle(); }
      else if (e.code === "KeyE" || e.code === "KeyM") { if (down) toggle(e.code === "KeyE" ? "fx" : "music"); }
      else if (!pull) { if (down) deal(0); } else if (live.current.over) { if (down) deal(live.current.seed); } else f.send({ type: "plunger", on: down });
    };
    const away = () => { held.clear(); setPaused(true); ears.pause(true); f.send({ type: "pause", on: true }); };
    const back = () => { setPaused(false); ears.pause(false); f.send({ type: "pause", on: false }); };
    window.addEventListener("keydown", key, true); window.addEventListener("keyup", key, true);
    window.addEventListener("blur", away); window.addEventListener("focus", back);
    return () => {
      window.removeEventListener("keydown", key, true); window.removeEventListener("keyup", key, true);
      window.removeEventListener("blur", away); window.removeEventListener("focus", back);
      f.close(); ears.close();
      if (before && before.isConnected && before.focus) before.focus();
    };
  }, []);

  const enter = (e) => { const n = Math.floor(Number(e.target.value)); if (n >= 1 && n <= TABLES) { if (n !== g.seed) deal(n); } else e.target.value = g.seed; };
  return html`<div class="scrim arc-game" ref=${scrim} tabindex="-1" role="dialog" aria-modal="true" aria-label="Pinball">
    <div class="arc-stage">
      <div class="arc-field" ref=${stage}></div>
      ${paused ? html`<div class="arc-say"><b>Paused</b><span>Click here to play on.</span></div>`
        : g.over ? html`<div class="arc-say"><b>Game over</b><span class="arc-score notr">${num(g.score)}</span>
            ${record ? html`<span>Your best score so far.</span>` : null}
            <${Button} kind="primary" onClick=${() => deal(g.seed)}>Play again<//></div>`
        : g.wait && g.score === 0 && g.ball === 1 ? html`<div class="arc-tip">Hold Space for half a second, then let go: the ball lands in the top lanes.</div>` : null}
    </div>
    <div class="arc-bar">
      <label class="arc-no"><span>Table</span><input class="input notr" inputmode="numeric" maxlength="6" value=${g.seed || ""} aria-label="Table number"
        onKeyDown=${(e) => { if (e.key === "Enter") enter(e); }} onBlur=${enter} /></label>
      <${Button} size="sm" onClick=${() => deal(0)}><span>New table</span><kbd>N</kbd><//>
      <${Button} size="sm" title="Changes the colors and the picture. The game goes on. The loading screen and the screensaver use it too." onClick=${restyle}><span>Style</span><span class="arc-style">${STYLES[style]}</span><kbd>S</kbd><//>
      <${Button} size="sm" title="Plays the bumpers, targets and flippers. Off by default." onClick=${() => toggle("fx")}><span>Sound</span><span class="arc-style">${on.fx ? "On" : "Off"}</span><kbd>E</kbd><//>
      <${Button} size="sm" title="Plays a tune while you play. Every table has its own. Off by default." onClick=${() => toggle("music")}><span>Music</span><span class="arc-style">${on.music ? "On" : "Off"}</span><kbd>M</kbd><//>
      <span class="arc-keys"><kbd>←</kbd><kbd>→</kbd><span>Flippers</span><kbd class="arc-wide">Space</kbd><span>Plunger</span><kbd>Esc</kbd><span>Close</span></span>
      <span class="arc-best"><span>Best score</span><b class="notr">${num(top)}</b></span>
      <${Button} kind="ghost" size="sm" icon="x" title="Close" onClick=${onClose} />
    </div>
  </div>`;
}

let host = null;
export async function openPinball() {
  if (host) return;
  host = document.createElement("div");
  await styles();
  document.body.appendChild(host);
  render(html`<${Pinball} onClose=${closePinball} />`, host);
}
export function closePinball() {
  if (!host) return;
  render(null, host);
  host.remove();
  host = null;
}
