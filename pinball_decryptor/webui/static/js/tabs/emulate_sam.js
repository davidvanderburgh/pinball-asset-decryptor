// Emulate (Stern SAM and Whitestar, Sega, Data East): play a game in PinMAME, with the display on the tab.
// Python half: webui/tabs/emulate_sam.py.  The keyboard is the machine's
// buttons while the display card has the focus.

import { html, useEffect, useRef, useState, PageHead, Card, Button, PathField, Chip, Note, cx, tip, call } from "../core/ui.js";
import { GamepadCard } from "../core/gamepad_card.js";
import { useNs } from "../core/store.js";
import { raw } from "../core/rpc.js";
import { VolumeControl, StateChip, introLines, LogCard } from "./emulate_jjp_shared.js";

export const css = true;
const NS = "emulate_sam";
const c = (m, ...a) => call(NS + "." + m, ...a);

const NAMED = { ArrowLeft: "Left", ArrowRight: "Right", ArrowUp: "Up", Enter: "Return",
  Backspace: "BackSpace", "=": "equal", "+": "equal", "-": "minus" };
const PLAIN = new Set(["1", "5", "t", "f", "c", "b"]);
function keysymOf(e) {
  if (e.ctrlKey || e.metaKey || e.altKey) return null;
  if (e.code === "NumpadEnter") return "KP_Enter";
  if (NAMED[e.key]) return NAMED[e.key];
  const k = (e.key || "").toLowerCase();
  if (PLAIN.has(k)) return k;
  // PAD-1693: AZERTY's digit row types other signs; its position still names the digit
  const d = /^Digit(\d)$/.exec(e.code || "");
  return d && !/^[a-z]$/.test(k) && PLAIN.has(d[1]) ? d[1] : null;
}

// Enter on a button of the card presses that button, as anywhere else
const onButton = (e) => e.key === "Enter" && e.target.closest && e.target.closest("button");
function keyDown(e) {
  const k = keysymOf(e);
  if (!k || onButton(e)) return;
  e.preventDefault();
  if (!e.repeat) c("key_down", k);
}
function keyUp(e) {
  const k = keysymOf(e);
  if (!k || onButton(e)) return;
  e.preventDefault();
  c("key_up", k);
}

// The display and the switches, 25 times a second while a game runs.
function useView(active) {
  const [view, setView] = useState(null);
  useEffect(() => {
    if (!active) { setView(null); return undefined; }
    let alive = true, timer = null, sig = 0, last = null, seen = "";
    const tick = async () => {
      let j = null;
      try { j = await raw(NS + ".view_frame", [sig]); } catch (err) { j = null; }
      if (!alive) return;
      if (j && j.ok && j.r) {
        const r = j.r;
        const now = JSON.stringify([r.closed, r.balls]);
        if (r.png || now !== seen) {
          seen = now;
          if (r.png) { sig = r.sig; last = { png: r.png, w: r.w, h: r.h }; }
          setView({ ...last, closed: r.closed, balls: r.balls });
        }
      }
      timer = setTimeout(tick, 40);
    };
    tick();
    return () => { alive = false; clearTimeout(timer); };
  }, [active]);
  return view;
}

// Held for as long as the mouse is down on it.
function hold(press, letGo) {
  return {
    onPointerDown: (e) => {
      if (e.button) return;
      try { e.currentTarget.setPointerCapture(e.pointerId); } catch (err) { /* gone already */ }
      press();
    },
    onPointerUp: letGo, onPointerCancel: letGo,
    onMouseDown: (e) => e.preventDefault(),      // the keys stay with the display
  };
}

function Key({ k, sym, children, title, kind, once, on }) {
  const act = once ? { onClick: () => c(once), onMouseDown: (e) => e.preventDefault() }
    : hold(() => c("key_down", sym), () => c("key_up", sym));
  return html`<button type="button" class=${cx("btn", "sam-key", kind, on && "on")} ...${act} ...${tip(title)}>
    ${children}<kbd>${k}</kbd></button>`;
}

function Row({ r, on, latched, setLatched }) {
  if (r.ball) {
    return html`<div class=${cx("sam-sw", "ball", on && "on")}><span class="n">${r.n}</span><span class="nm">${r.name}</span></div>`;
  }
  const press = () => { if (!latched) c("switch", r.n, true); };
  const letGo = () => { if (!latched) c("switch", r.n, false); };
  return html`<button type="button" class=${cx("sam-sw", on && "on", latched && "latched")} ...${hold(press, letGo)}
    onContextMenu=${(e) => { e.preventDefault(); c("switch", r.n, !latched); setLatched(r.n, !latched); }}>
    <span class="n">${r.n}</span><span class="nm">${r.name}</span></button>`;
}

function ballText(b) {
  if (!b || b.home === undefined) return "";
  const parts = [`${b.home} in the trough`];
  if (b.lane) parts.push("1 in the shooter lane");
  if (b.play) parts.push(`${b.play} in play`);
  if (b.held) parts.push(`${b.held} in the Ark`);
  return parts.join(", ");
}

export default function EmulateSAM() {
  const s = useNs(NS);
  const shell = useNs("shell");
  const up = !!s.up;
  const view = useView(up);
  const play = useRef(null);
  const [latched, setLatchedSet] = useState({});
  const hist = (shell.path_history || {}).sam_emulate_file || [];
  useEffect(() => {
    setLatchedSet({});
    if (up && play.current) play.current.focus();
  }, [up]);
  const closed = new Set((view && view.closed) || []);
  const running = up || !!s.starting;
  const setLatched = (n, v) => setLatchedSet((was) => ({ ...was, [n]: v }));
  const blur = (e) => { if (!e.currentTarget.contains(e.relatedTarget)) { c("keys_release"); setLatchedSet({}); } };

  const footer = html`
    <${Button} kind=${s.go_busy ? "" : running ? "danger" : "primary"} guide="emu-start" size="big" icon=${running ? "stop" : "play"}
      busy=${s.go_busy} disabled=${!s.go_enabled || (!running && !!s.note)} onClick=${() => c("toggle")}>${s.go_label || "Start game"}<//>
    <span class="emu-sp"></span>
    <${VolumeControl} ns=${NS} s=${s} title=${s.sound_tip} />`;

  return html`<div class="page emu-page">
    <${PageHead} title="Emulate" sub=${introLines(s.intro)} />
    <${Card} title="Game" extra=${html`<${StateChip} tone=${s.tone} label=${s.state_label} />`} footer=${footer}>
      <label class="small">${s.file_label || "Code file"}</label>
      <${PathField} guide="emu-card" ns=${NS} k="file" value=${s.file} title=${s.file_tip} history=${hist}
        placeholder=${s.file_hint || ""} onBrowse=${() => c("browse")} />
      ${s.hint ? html`<div class=${cx("emu-hint", s.tone === "warn" && "warn")}>${s.hint}</div>` : null}
    <//>
    ${s.note ? html`<${Note} kind="warn">${s.note}<//>` : null}
    ${up ? html`<div class="sam-play" tabIndex="0" ref=${play} onKeyDown=${keyDown} onKeyUp=${keyUp} onBlur=${blur}
        aria-label="The game: the keyboard is the machine's buttons">
      <${Card} title="Display" extra=${s.game ? html`<${Chip} kind="ok" dot>${s.game}<//>` : null}>
        <div class="sam-screen">
          ${view && view.png
            ? html`<img src=${view.png} alt="Game display" style=${`aspect-ratio:${view.w}/${view.h}`} draggable="false" />`
            : html`<span class="emu-wait">waiting for the game to draw…</span>`}
        </div>
        <div class="sam-keys">
          <${Key} k="5" sym="5">Coin<//>
          <${Key} k="1" sym="1" kind="primary">Start<//>
          <${Key} k="←" sym="Left" on=${closed.has(84)}>Left flipper<//>
          <${Key} k="→" sym="Right" on=${closed.has(82)}>Right flipper<//>
          <${Key} k="F" once="launch" title="Sends the ball from the shooter lane into play.">Launch<//>
          <${Key} k="B" once="drain" title="Sends a ball in play back to the trough.">Drain<//>
          <${Key} k="T" sym="t">Tilt<//>
        </div>
        ${s.board === "whitestar" ? html`<div class="sam-keys">
          <${Key} k="−" sym="minus" title="The red button inside the coin door. It turns the game's volume down. In the service menu it steps back.">Red<//>
          <${Key} k="+" sym="equal" title="The green button inside the coin door. It turns the game's volume up. In the service menu it steps on.">Green<//>
          <${Key} k="⏎" sym="Return" title="The black button inside the coin door. It opens the service menu, and picks a line in it.">Black<//>
        </div>` : s.board === "de" ? html`<div class="sam-keys">
          <${Key} k="+" sym="equal" title="The green button inside the coin door. In the service menu it turns around which way Black moves.">Green<//>
          <${Key} k="⏎" sym="Return" title="The black button inside the coin door. It opens the service menu, then moves one line. Start changes the setting shown.">Black<//>
        </div>` : html`<div class="sam-keys">
          <${Key} k="C" sym="c" on=${s.door} title="Opens or shuts the coin door.">${s.door ? "Shut door" : "Open door"}<//>
          <${Key} k="⌫" sym="BackSpace">Back<//>
          <${Key} k="−" sym="minus">Minus<//>
          <${Key} k="+" sym="equal">Plus<//>
          <${Key} k="⏎" sym="Return" title="Opens the service menu, and picks a line in it.">Select<//>
        </div>`}
        <span class="small muted sam-balls">${ballText(view && view.balls)}</span>
      <//>
      <${Card} title="Switches" sub="Hold one with the mouse. Right-click keeps it closed.">
        <div class="sam-sws">
          ${(s.switches || []).map((r) => html`<${Row} key=${r.n} r=${r} on=${closed.has(r.n)}
            latched=${!!latched[r.n]} setLatched=${setLatched} />`)}
        </div>
      <//>
    </div>` : null}
    <${LogCard} ns=${NS} s=${s} />
    <${GamepadCard} ns=${NS} s=${s} />
  </div>`;
}
