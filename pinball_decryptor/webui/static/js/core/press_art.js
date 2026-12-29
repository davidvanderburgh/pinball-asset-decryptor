// The drawn controller and the drawn cabinet (PAD-2617): line drawings whose buttons light as they are pressed. What is
// pressed comes from webui/gamepad_card.py (`pad.rows`) and webui/tabs/network.py (`buttons_press`).
import { html, useEffect, useRef, useState, tip, cx } from "./ui.js";

// True for ms after count goes up. A down and an up can arrive in one redraw, so a quick tap is seen by its count and not
// by "held". Not on the first draw, and not when the count starts over.
export const TAP_MS = 160;
export const ANSWER_MS = 700;

export function flashNext(was, count, now, ms) {
  if (!was) return { count, until: 0 };
  return { count, until: count > was.count ? now + ms : was.until };
}

export function useFlash(count, ms) {
  const f = useRef(null);
  const [, again] = useState(0);
  f.current = flashNext(f.current, count, performance.now(), ms);
  const until = f.current.until;
  useEffect(() => {
    const left = until - performance.now();
    if (left <= 0) return undefined;
    const id = setTimeout(() => again((n) => n + 1), left + 1);
    return () => clearTimeout(id);
  }, [until]);
  return until > performance.now();
}

// ------------------------------------------------------------------ the controller
const FACE = { y: [236, 61], b: [255, 80], a: [236, 99], x: [217, 80] };
const SONY = /playstation|dualshock|dualsense|sony|\bps[345]\b/i;
const NINTENDO = /nintendo|switch|joy-?con/i;

// the sign on a face button, drawn as lines round 0,0
const LETTERS = { a: "M-4 4.5 L0 -4.5 L4 4.5 M-2.6 1.5 H2.6", b: "M-2.8 -4.5 V4.5 H.6 A2.4 2.4 0 0 0 .6 -.2 H-2.8 M.2 -.2 A2.1 2.1 0 0 0 .2 -4.5 H-2.8",
  x: "M-3.6 -4.5 L3.6 4.5 M3.6 -4.5 L-3.6 4.5", y: "M-3.8 -4.5 L0 .2 L3.8 -4.5 M0 .2 V4.5" };
const SIGNS = { a: "M-4 -4 L4 4 M4 -4 L-4 4", b: "M-4.6 0 A4.6 4.6 0 1 0 4.6 0 A4.6 4.6 0 1 0 -4.6 0", x: "M-4 -4 H4 V4 H-4 Z", y: "M0 -4.8 L4.8 3.6 H-4.8 Z" };

// Which signs a controller has. A Switch controller's letters sit the other way round, so its buttons are left plain.
export const signsOf = (name) => (SONY.test(name || "") ? SIGNS : NINTENDO.test(name || "") ? null : LETTERS);

function padShapes(name) {
  const sony = SONY.test(name || "");
  const [dx, dy] = sony ? [84, 80] : [122, 118];       // the D-pad and the left stick change places
  const [sx, sy] = sony ? [122, 118] : [84, 80];
  const signs = signsOf(name);
  const stick = (x, y) => html`<circle class="pa-key" cx=${x} cy=${y} r="17" /><circle class="pa-line" cx=${x} cy=${y} r="10.5" />`;
  const face = (k) => html`<circle class="pa-key" cx=${FACE[k][0]} cy=${FACE[k][1]} r="10" />
    ${signs ? html`<path class="pa-sign" transform=${`translate(${FACE[k][0]} ${FACE[k][1]})`} d=${signs[k]} />` : null}`;
  const arm = (x, y, w, h) => html`<rect class="pa-key" x=${dx + x} y=${dy + y} width=${w} height=${h} rx="2.5" />`;
  return {
    lt: html`<path class="pa-key" d="M58 24 V16 Q58 4 72 4 H92 Q102 4 102 14 V24 Z" />`,
    rt: html`<path class="pa-key" d="M262 24 V16 Q262 4 248 4 H228 Q218 4 218 14 V24 Z" />`,
    lb: html`<rect class="pa-key" x="50" y="28" width="62" height="12" rx="6" />`,
    rb: html`<rect class="pa-key" x="208" y="28" width="62" height="12" rx="6" />`,
    a: face("a"), b: face("b"), x: face("x"), y: face("y"),
    back: html`<rect class="pa-key" x="130" y="74" width="17" height="10" rx="5" />`,
    start: html`<rect class="pa-key" x="173" y="74" width="17" height="10" rx="5" />`,
    up: arm(-6, -18, 12, 12), down: arm(-6, 6, 12, 12), left: arm(-18, -6, 12, 12), right: arm(6, -6, 12, 12),
    ls: stick(sx, sy), rs: stick(198, 118),
  };
}

function PadPart({ row, action, onPick, children }) {
  const lit = useFlash(row.taps || 0, TAP_MS) || row.held;
  return html`<g class=${cx("pa-part", lit && "lit")} data-part=${row.id} onClick=${() => onPick(row.id)}
    ...${tip({ head: row.label, lines: [action] })}>${children}</g>`;
}

export function ControllerArt({ rows, name, options, onPick }) {
  const shapes = padShapes(name);
  const called = (a) => (options.find((o) => o.value === a) || {}).label || "";
  return html`<svg class=${cx("pa-pad", !name && "away")} viewBox="0 0 320 192" role="img" aria-label="The controller, with the buttons you press lit">
    <path class="pa-body" d="M92 44 C70 40 48 46 40 62 C24 96 12 140 16 166 C19 189 44 191 58 173 L84 142 H236 L262 173 C276 191 301 189 304 166 C308 140 296 96 280 62 C272 46 250 40 228 44 Z" />
    ${rows.map((r) => shapes[r.id] ? html`<${PadPart} key=${r.id} row=${r} action=${called(r.action)} onPick=${onPick}>${shapes[r.id]}<//>` : null)}
  </svg>`;
}

// ------------------------------------------------------------------ the cabinet
const DOOR_Y = 155;
const service = (x, d) => html`<circle class="pa-key" cx=${x} cy=${DOOR_Y} r="9.5" /><path class="pa-sign" transform=${`translate(${x} ${DOOR_Y})`} d=${d} />`;
// the wider clear shape behind a side button is there to be clicked
const flipper = (x, hit) => html`<rect class="pa-hit" x=${hit} y="100" width="28" height="38" /><rect class="pa-key" x=${x} y="106" width="13" height="26" rx="5" />`;
const CAB = {
  back: service(77, "M4 0 H-4 M-.8 -3.4 L-4.2 0 L-.8 3.4"),
  minus: service(99, "M-4 0 H4"),
  plus: service(121, "M-4 0 H4 M0 -4 V4"),
  enter: service(143, "M-4 .4 L-1.2 3.4 L4.2 -3.2"),
  start: html`<circle class="pa-key" cx="56" cy="116" r="9.5" /><circle class="pa-line" cx="56" cy="116" r="5.5" />`,
  left: flipper(19, 6), right: flipper(188, 186),
  action: html`<circle class="pa-key" cx="110" cy="91" r="9" />`,
};

// buttons: [[name, label]] this machine takes: no other is drawn. press: the last one, { name, state, seq }: "sent" while the
// machine is asked, then "ok" (it took the press) or "no". off: nothing can be pressed now.
export function CabinetArt({ buttons, press, off, busy, onPress }) {
  const said = press && press.state !== "sent" ? press.seq : 0;
  const fresh = useFlash(said, ANSWER_MS);
  const look = (k) => (!press || press.name !== k ? "" : press.state === "sent" ? "sent" : !fresh ? "" : press.state === "ok" ? "lit" : "no");
  const go = (k) => { if (!off && !busy) onPress(k); };
  return html`<svg class=${cx("pa-cab", off && "away")} viewBox="0 0 220 234" role="group" aria-label="The machine's buttons">
    <rect class="pa-body" x="50" y="3" width="120" height="74" rx="6" /><rect class="pa-line" x="62" y="14" width="96" height="42" rx="3" />
    <path class="pa-body" d="M86 77 H134 V86 H86 Z M38 214 H48 V231 H38 Z M172 214 H182 V231 H172 Z" />
    <rect class="pa-body" x="32" y="95" width="156" height="119" rx="4" /><rect class="pa-body" x="26" y="86" width="168" height="10" rx="4" />
    <circle class="pa-line" cx="166" cy="116" r="6" /><circle class="pa-line" cx="166" cy="116" r="2" />
    <rect class="pa-body" x="60" y="137" width="100" height="68" rx="4" />
    <path class="pa-line" d="M82 175 H98 V195 H82 Z M122 175 H138 V195 H122 Z M90 179 V187 M130 179 V187" />
    ${buttons.map(([k, label]) => CAB[k] ? html`<g key=${k} class=${cx("pa-part", look(k))} data-part=${k} role="button" tabindex=${off ? -1 : 0}
      aria-label=${label} aria-disabled=${off || busy ? "true" : "false"} ...${tip(label)} onClick=${() => go(k)}
      onKeyDown=${(e) => { if ((e.key === "Enter" || e.key === " ") && !e.repeat) { e.preventDefault(); go(k); } }}>${CAB[k]}</g>` : null)}
  </svg>`;
}
