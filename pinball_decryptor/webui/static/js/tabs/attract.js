// Attract tab (PAD-782): the attract mode editor of a Stern Spike 2 game - the game's own attract screens in order,
// with the owner's photos, clips and text cards between them, each for as long as it is set; drag (or the arrows) to
// move one, the menu on a game screen to add after or before it. The modes' challenge champions and the attract
// flipper sounds (kept by the Audio tab) are set here too. Python half: webui/tabs/attract.py.

import { html, useState, PageHead, Card, Button, Field, Check, Chip, Note, Icon, Empty, Spinner, tip, call, cx,
         openMenu } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { FilePlay, FileEq } from "./audio.js";

export const css = true;

const T = {
  sometimes: "The game shows this screen only at times (after a game, or with one of its settings on). Your items "
    + "next to it show every time round.",
  drag: "Drag to move it between the game's screens, or use the arrows.",
  seconds: "How long it stays on the screen, in seconds. A clip at 0 plays to its end.",
  tryit: "Start the emulator with this project's changes, your attract items among them.",
  hide: "Take this screen of the game's off the attract mode. Your items next to it still show.",
  show: "Show this screen of the game's in the attract mode again.",
  replace: "For a whole new game of your own: every screen of the game's attract is taken off but its high score and "
    + "champion screens, and your own title card, photos and clips show in their place.",
  flipper: "Sounds the machine plays when a flipper button is pressed in attract mode. Kept with the project's "
    + "other sounds.",
  code: "A secret for the attract mode: press the flipper buttons in this order and the machine plays your own set "
    + "of clips, photos and text cards. The right flipper skips to the next, the left goes back, and Action (or a "
    + "game start) returns to the game's attract.",
  loop: "Off, or on a machine with no Action button: the set ends after its last item.",
  codeSeconds: "How long it stays on the screen, in seconds. A clip at 0 plays to its end (at most 20 minutes).",
  sound: "What the machine plays while this is on the screen: nothing, a clip's own sound, or a sound file of "
    + "yours (music under a photo or a text card). It stops when the item ends.",
};

// PAD-1747: the item's sound: silent, a clip's own, or a sound file
function SoundButton({ it, running, rpc }) {
  const pick = (choice) => () => call(rpc, it.i, choice);
  const menu = (e) => openMenu(e.currentTarget, [
    { label: "Silent", checked: !it.sound, onClick: pick("off") },
    ...(it.kind === "clip" ? [{ label: "Its own sound", checked: it.sound === "own", onClick: pick("own") }] : []),
    { label: it.sound && it.sound !== "own" ? `${it.sound_label} (choose another…)` : "A sound file…",
      checked: !!it.sound && it.sound !== "own", onClick: pick("file") },
  ], { align: "right" });
  return html`<${Button} drop size="sm" kind="ghost" icon="audio" disabled=${running} title=${T.sound}
    cls=${cx("at-sound", !it.sound && "muted", it.sound_missing && "bad")} onClick=${menu}>${
      it.sound === "own" ? "Its own sound" : it.sound ? it.sound_label : "Silent"}${it.sound_missing ? " (not on this PC)" : ""}<//>`;
}

function CodeRow({ it, n, last, running }) {
  return html`<div class=${cx("at-row at-item", it.missing && "bad")}>
    <span class="muted small">${n + 1}.</span>
    <span class="at-ic"><${Icon} name=${KIND_ICON[it.kind] || "image"} /></span>
    ${it.kind === "text"
      ? html`<textarea class="at-text" rows=${Math.max(1, (it.text || "").split("\n").length)} disabled=${running}
          onChange=${(e) => call("attract.code_text", it.i, e.target.value)}>${it.text}</textarea>`
      : html`<span class="at-name">${it.file}${it.missing ? html` <span class="bad small">(not on this PC)</span>` : null}</span>`}
    <span class="sp"></span>
    <span class="small muted">seconds</span>
    <${Field} sm type="number" width="72px" min=${it.kind === "clip" ? 0 : 1} max=${1200} value=${String(it.seconds)}
      title=${T.codeSeconds} disabled=${running} onCommit=${(v) => call("attract.code_seconds", it.i, v)} />
    <${SoundButton} it=${it} running=${running} rpc="attract.code_sound" />
    <${Button} size="sm" kind="ghost" icon="up" title="Earlier" disabled=${running || n === 0} onClick=${() => call("attract.code_move", it.i, -1)} />
    <${Button} size="sm" kind="ghost" icon="down" title="Later" disabled=${running || last} onClick=${() => call("attract.code_move", it.i, 1)} />
    <${Button} size="sm" kind="ghost" icon="x" title="Take it off" disabled=${running} onClick=${() => call("attract.code_remove", it.i)} />
  </div>`;
}

function FlipperCode({ s }) {
  const set = s.code_set || [];
  const keys = (s.code || "").split("");
  const full = set.length >= s.code_items_max;
  return html`<div class="stack" style="gap:8px">
    <div class="row">
      <span class="small muted">Code</span>
      ${keys.length
        ? keys.map((k) => html`<${Chip} kind="acc">${k === "L" ? "Left" : "Right"}<//>`)
        : html`<span class="muted small">No code yet: press Left and Right below.</span>`}
      <span class="sp"></span>
      <${Button} size="sm" icon="left" disabled=${s.running || keys.length >= s.code_max}
        onClick=${() => call("attract.code_press", "L")}>Left<//>
      <${Button} size="sm" icon="right" disabled=${s.running || keys.length >= s.code_max}
        onClick=${() => call("attract.code_press", "R")}>Right<//>
      <${Button} size="sm" kind="ghost" icon="undo" title="Take the last press off" disabled=${s.running || !keys.length}
        onClick=${() => call("attract.code_press", "back")} />
    </div>
    ${s.code_why ? html`<${Note} kind="warn">${s.code_why}<//>` : null}
    ${set.map((it, n) => html`<${CodeRow} it=${it} n=${n} last=${n === set.length - 1} running=${s.running} />`)}
    <div class="row">
      <${Button} size="sm" icon="film" disabled=${s.running || full} onClick=${() => call("attract.code_add", "clip")}>Add clips…<//>
      <${Button} size="sm" icon="image" disabled=${s.running || full} onClick=${() => call("attract.code_add", "photo")}>Add photos…<//>
      <${Button} size="sm" icon="edit" disabled=${s.running || full} onClick=${() => call("attract.code_add", "text")}>Add a text card<//>
      <span class="sp"></span>
      <${Check} checked=${s.code_loop} disabled=${s.running} title=${T.loop}
        onChange=${(v) => call("attract.code_set_loop", v)} label="Play the set round until Action is pressed" />
    </div>
  </div>`;
}

const KIND_ICON = { photo: "image", clip: "film", text: "edit" };

function addMenu(e, g, running) {
  const add = (kind, where) => () => call("attract.add", kind, g.first, g.last, where);
  openMenu(e.currentTarget, [
    { label: "Add photos after it…", icon: "image", disabled: running, onClick: add("photo", "after") },
    { label: "Add a clip after it…", icon: "film", disabled: running, onClick: add("clip", "after") },
    { label: "Add a text card after it", icon: "edit", disabled: running, onClick: add("text", "after") },
    { sep: true },
    { label: "Add photos before it…", icon: "image", disabled: running, onClick: add("photo", "before") },
    { label: "Add a clip before it…", icon: "film", disabled: running, onClick: add("clip", "before") },
    { label: "Add a text card before it", icon: "edit", disabled: running, onClick: add("text", "before") },
  ], { align: "right" });
}

function GameRow({ g, running }) {
  const span = g.n > 1 ? `screens ${g.first + 1}–${g.last + 1}` : `screen ${g.first + 1}`;
  return html`<div class=${cx("at-row at-game", g.hidden && "off")}>
    <span class="at-ic"><${Icon} name="sd" /></span>
    <span class="at-name">${g.name}${g.n > 1 ? html` <span class="muted">×${g.n}</span>` : null}</span>
    <span class="muted small">${span}</span>
    ${g.sometimes ? html`<span ...${tip(T.sometimes)}><${Chip}>at times<//></span>` : null}
    ${g.hidden ? html`<${Chip} kind="warn">taken off<//>` : null}
    <span class="sp"></span>
    <${Button} size="sm" kind="ghost" icon=${g.hidden ? "eye" : "eye-off"} disabled=${running}
      title=${g.hidden ? T.show : T.hide}
      onClick=${() => call("attract.set_hidden", g.first, g.last, !g.hidden)}>${g.hidden ? "Show" : "Hide"}<//>
    <${Button} size="sm" kind="ghost" icon="plus" disabled=${running} title="Add your own here"
      onClick=${(e) => addMenu(e, g, running)}>Add<//>
  </div>`;
}

function ItemRow({ it, running, onDragStart, onDrop, dragging }) {
  return html`<div class=${cx("at-row at-item", it.missing && "bad", dragging && "dragging")} draggable=${!running}
      onDragStart=${(e) => { e.dataTransfer.effectAllowed = "move"; onDragStart(); }}
      onDragOver=${(e) => e.preventDefault()} onDrop=${(e) => { e.preventDefault(); onDrop(); }}>
    <span class="at-grip" ...${tip(T.drag)}><${Icon} name="grip" /></span>
    <span class="at-ic"><${Icon} name=${KIND_ICON[it.kind] || "image"} /></span>
    ${it.kind === "text"
      ? html`<textarea class="at-text" rows=${Math.max(1, (it.text || "").split("\n").length)} disabled=${running}
          onChange=${(e) => call("attract.set_text", it.i, e.target.value)}>${it.text}</textarea>`
      : html`<span class="at-name">${it.file}${it.missing ? html` <span class="bad small">(not on this PC)</span>` : null}</span>`}
    <span class="sp"></span>
    <span class="small muted">seconds</span>
    <${Field} sm type="number" width="64px" min=${it.kind === "clip" ? 0 : 1} max=${120} value=${String(it.seconds)}
      title=${T.seconds} disabled=${running} onCommit=${(v) => call("attract.set_seconds", it.i, v)} />
    <${SoundButton} it=${it} running=${running} rpc="attract.set_sound" />
    <${Button} size="sm" kind="ghost" icon="up" title="Earlier" disabled=${running} onClick=${() => call("attract.move", it.i, -1)} />
    <${Button} size="sm" kind="ghost" icon="down" title="Later" disabled=${running} onClick=${() => call("attract.move", it.i, 1)} />
    <${Button} size="sm" kind="ghost" icon="x" title="Take it off" disabled=${running} onClick=${() => call("attract.remove", it.i)} />
  </div>`;
}

function Sequence({ s }) {
  const [drag, setDrag] = useState(null);           // the sequence index of the item being dragged
  const seq = s.seq || [];
  const drop = (to) => {
    if (drag === null || drag === to) { setDrag(null); return; }
    call("attract.move_by", seq[drag].i, to - drag);
    setDrag(null);
  };
  return html`<div class="at-seq" onDragEnd=${() => setDrag(null)}>
    ${seq.map((row, n) => row.t === "game"
      ? html`<div onDragOver=${(e) => e.preventDefault()} onDrop=${(e) => { e.preventDefault(); drop(n); }}>
          <${GameRow} g=${row} running=${s.running} /></div>`
      : html`<${ItemRow} it=${row} running=${s.running} dragging=${drag === n}
          onDragStart=${() => setDrag(n)} onDrop=${() => drop(n)} />`)}
  </div>`;
}

function FlipperSounds() {
  const a = useNs("audio");
  const at = a && a.attract;
  if (!at) return html`<span class="muted small">Reading the project's sounds…</span>`;
  if (at.why) return html`<${Note}>${at.why}<//>`;
  const files = at.files || [];
  return html`<div class="stack" style="gap:6px">
    ${files.map((f, i) => html`<div class="at-row at-item">
      <span class="at-ic"><${Icon} name="audio" /></span><span class="at-name">${i + 1}. ${f}</span><span class="sp"></span>
      <${FilePlay} path=${(at.paths || [])[i]} title="Play it" />
      <${FileEq} target=${`@attract:${i + 1}`} on=${(at.eqs || [])[i]} own />
      <${Button} size="sm" kind="ghost" icon="x" title="Take it off" onClick=${() => call("audio.attract_action", `off:${i + 1}`)} />
    </div>`)}
    <div class="row">
      <${Button} drop size="sm" icon="plus" disabled=${files.length >= at.max} onClick=${() => call("audio.attract_action", "add")}>Add a sound…<//>
      ${files.length ? html`<${Button} size="sm" kind="ghost" onClick=${(e) => openMenu(e.currentTarget,
        (at.gaps || []).map((g) => ({ label: g.label, checked: g.s === at.gap,
          onClick: () => call("audio.attract_action", `gap:${g.s}`) })))}>Time between sounds<//>` : null}
    </div>
  </div>`;
}

export default function AttractTab() {
  const s = useNs("attract");
  const head = html`<${PageHead} title="Attract" sub=${s.intro}>
    ${s.count ? html`<${Chip} kind="acc">${s.count} of ${s.max} items<//>` : null}
    <${Button} icon="refresh" disabled=${s.reading} onClick=${() => call("attract.refresh")}>Read again<//>
    <${Button} kind="primary" icon="play" disabled=${!s.available || s.running} title=${T.tryit}
      onClick=${() => call("attract.try_it")}>Run in emulator<//>
  <//>`;
  if (s.reading && !s.pages) {
    return html`<div class="page at-page">${head}<div class="row"><${Spinner} /><span class="muted">Reading the game's attract screens…</span></div></div>`;
  }
  if (!s.available) {
    return html`<div class="page at-page">${head}<${Empty} title="Nothing to edit here" icon="info">${s.why}<//></div>`;
  }
  return html`<div class="page at-page">
    ${head}
    <${Note} kind=${s.insider_kind || "warn"}>${s.insider}<//>
    <${Card} title="Your own game's attract" sub=${T.replace}>
      <div class="row">
        ${s.replaced
          ? html`<${Button} icon="refresh" disabled=${s.running} onClick=${() => call("attract.replace_all", false)}>Show the game's own screens again<//>`
          : html`<${Button} kind="primary" icon="star" disabled=${s.running} onClick=${() => call("attract.replace_all", true)}>Replace the game's attract<//>`}
        ${s.hidden ? html`<${Chip} kind="warn">${s.hidden} of ${s.pages} game screens taken off<//>` : null}
      </div>
      <div class="row small muted">
        <span>The high score screens keep the game's own words (GRAND CHAMPION, HIGH SCORE #1…). Rename them to your
          game's on the Text page.</span>
        <${Button} size="sm" kind="ghost" icon="text" onClick=${() => call("ui.select_tab", "text")}>Go to Text<//>
      </div>
    <//>
    <${Card} title="Flipper code" sub=${T.code}>
      <${FlipperCode} s=${s} />
    <//>
    <${Card} title="Attract, in order" sub="The game's own screens, and yours between them">
      <${Sequence} s=${s} />
    <//>
    ${s.champions_shown ? html`<${Card} title="Champions">
      <${Check} checked=${s.champions} disabled=${s.running} title=${s.champions_tip}
        onChange=${(v) => call("attract.set_champions", v)} label="Show the champion of each mode's challenge game" />
    <//>` : null}
    <${Card} title="Flipper sounds" sub=${T.flipper}>
      <${FlipperSounds} />
    <//>
  </div>`;
}
