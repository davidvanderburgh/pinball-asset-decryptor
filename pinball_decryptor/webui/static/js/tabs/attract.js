// Attract tab (PAD-782): the attract mode editor of a Stern Spike 2 game - the game's own attract screens in order,
// with the owner's photos, clips and text cards between them, each for as long as it is set; drag (or the arrows) to
// move one, the menu on a game screen to add after or before it. The modes' challenge champions and the attract
// flipper sounds (kept by the Audio tab) are set here too. Python half: webui/tabs/attract.py.

import { html, Roll, useState, useEffect, useRef, PageHead, Card, Button, Field, Check, Chip, Note, Icon, Empty, tip, call, cx,
         openMenu, Modal, Seg, mediaUrl } from "../core/ui.js";
import { SkelBody } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { useItemIds, useReorder } from "../core/reorder.js";
import { useStill, beside, advance, STILL_WORDS } from "../core/playline.js";
import { still } from "../core/motion.js";
import { FilePlay, FileEq } from "./audio.js";

export const css = true;

const T = {
  sometimes: "The game shows this screen only at times (after a game, or with one of its settings on). Your items "
    + "next to it show every time round.",
  drag: "Drag to move it between the game's screens, or use the arrows.",
  dragSet: "Drag to change the order, or use the arrows.",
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
  look: "Change how it looks: the font and colors, a background, and pictures you can turn, crop and put "
    + "several of on one slide.",
  font: "The font the words are drawn in. Pick any TTF or OTF font on this PC.",
  size: "How big the words are. Large fills the width.",
  place: "Where the words go. With pictures on the card, Top and Bottom put the words beside them and Middle puts "
    + "them over the pictures.",
  bgFile: "A picture that fills the whole background, its edges cut to fit.",
  turn: "Turn the picture a quarter turn.",
  crop: "How much to cut off each side, in percent of the picture: left, top, right, bottom.",
  fill: "On: the picture fills its space and its edges are cut. Off: the whole picture shows, with bars of the "
    + "background color.",
  addPics: "Put more pictures on this slide. They are laid out side by side, or two by two for four.",
  reset: "Go back to the plain look: white words on black, or the photo alone.",
};

// PAD-1747: the item's sound: silent, a clip's own, or a sound file
function SoundButton({ it, running, rpc, words = T.sound, gone = "not on this PC" }) {
  const pick = (choice) => () => call(rpc, it.i, choice);
  const menu = (e) => openMenu(e.currentTarget, [
    { label: "Silent", checked: !it.sound, onClick: pick("off") },
    ...(it.kind === "clip" ? [{ label: "Its own sound", checked: it.sound === "own", onClick: pick("own") }] : []),
    { label: it.sound && it.sound !== "own" ? `${it.sound_label} (choose another…)` : "A sound file…",
      checked: !!it.sound && it.sound !== "own", onClick: pick("file") },
  ], { align: "right" });
  return html`<${Button} drop size="sm" kind="ghost" icon="audio" disabled=${running} title=${words}
    cls=${cx("at-sound", !it.sound && "muted", it.sound_missing && "bad")} onClick=${menu}>${it.sound_busy ? "Making the sound…" :
      it.sound === "own" ? "Its own sound" : it.sound ? it.sound_label : "Silent"}${it.sound_missing ? ` (${gone})` : ""}<//>`;
}


const SIZES = [{ value: "large", label: "Large" }, { value: "medium", label: "Medium" }, { value: "small", label: "Small" }];
const PLACES = [{ value: "top", label: "Top" }, { value: "middle", label: "Middle" }, { value: "bottom", label: "Bottom" }];

// PAD-1843: a colour box that sends its colour once the picker closes
function Colour({ value, title, disabled, onPick }) {
  return html`<label class="at-swatch" ...${tip(title)}>
    <input type="color" value=${value} disabled=${disabled} aria-label=${title}
      onChange=${(e) => onPick(e.target.value)} />
    <span class="chip-c" style=${`background:${value}`}></span>
  </label>`;
}

function PicRow({ p, n, count, L, running }) {
  const pic = (a, v) => call("attract.look_pic", n, a, v);
  const crop = (k) => (v) => {
    const c = [...p.crop];
    c[k] = Math.max(0, Math.min(L.crop_max, parseInt(v, 10) || 0));
    pic("crop", c);
  };
  const sides = ["Left", "Top", "Right", "Bottom"];
  return html`<div class=${cx("at-pic", p.missing && "bad")}>
    <div class="row">
      <span class="muted small">${n + 1}.</span>
      <span class="at-name">${p.name}${p.missing ? html` <span class="bad small">(not on this PC)</span>` : null}</span>
      <span class="sp"></span>
      <${Button} size="sm" kind="ghost" icon="undo" title=${T.turn + " (to the left)"} disabled=${running} onClick=${() => pic("turn", -90)} />
      <${Button} size="sm" kind="ghost" icon="redo" title=${T.turn + " (to the right)"} disabled=${running} onClick=${() => pic("turn", 90)} />
      <${Button} size="sm" kind="ghost" icon="up" title="Earlier on the slide" disabled=${running || n === 0} onClick=${() => pic("up")} />
      <${Button} size="sm" kind="ghost" icon="down" title="Later on the slide" disabled=${running || n === count - 1} onClick=${() => pic("down")} />
      <${Button} size="sm" kind="ghost" icon="x" title="Take this picture off the slide"
        disabled=${running || (L.kind === "photo" && count === 1)} onClick=${() => pic("remove")} />
    </div>
    <div class="row small">
      <span class="muted" ...${tip(T.crop)}>Crop %</span>
      ${sides.map((side, k) => html`<${Field} sm type="number" width="62px" min=${0} max=${L.crop_max}
        value=${String(p.crop[k])} title=${`${side}: ${T.crop}`} disabled=${running} onCommit=${crop(k)} />`)}
      <span class="sp"></span>
      ${p.turn ? html`<${Chip} sm>turned ${p.turn}°<//>` : null}
      <${Check} checked=${p.fill} disabled=${running} title=${T.fill} label="Fill its space"
        onChange=${(v) => pic("fill", v)} />
    </div>
  </div>`;
}

function LookEditor({ s }) {
  const L = s.look;
  const running = s.running;
  const set = (k) => (v) => call("attract.look_set", k, v);
  const close = () => call("attract.look_close");
  const isText = L.kind === "text";
  const pics = L.pics || [];
  const footer = html`<${Button} kind="ghost" icon="undo" title=${T.reset} disabled=${running}
      onClick=${() => call("attract.look_reset")}>Plain look<//>
    <span class="sp"></span>
    <${Button} kind="primary" onClick=${close}>Done<//>`;
  return html`<${Modal} title=${isText ? "Text card look" : "Photo slide look"} icon="brush" wide cls="at-look-modal"
      onClose=${close} footer=${footer}>
    <div class="at-look">
      <div class="at-look-prev">
        ${L.preview ? html`<img src=${mediaUrl(L.preview)} width=${L.pw} height=${L.ph} alt="The slide as it shows" />` : null}
        <span class="small muted">How it shows on the machine's screen (${L.screen}).</span>
        ${L.missing && L.missing.length ? html`<${Note} kind="warn">Not on this PC, so left off: ${L.missing.join(", ")}<//>` : null}
      </div>
      <div class="at-look-side">
        ${isText ? html`<section class="stack">
          <span class="h3">Words</span>
          <textarea class="at-text" rows="3" disabled=${running}
            onChange=${(e) => set("text")(e.target.value)}>${L.text}</textarea>
          <div class="row">
            <span class="small muted at-lbl">Font</span>
            <span class=${cx("at-name", L.font_missing && "bad")}>${L.font || "The app's own"}${L.font_missing ? " (not on this PC)" : ""}</span>
            <span class="sp"></span>
            <${Button} size="sm" icon="text" title=${T.font} disabled=${running} onClick=${() => call("attract.look_file", "font", "pick")}>Choose font…<//>
            ${L.font ? html`<${Button} size="sm" kind="ghost" icon="x" title="Use the app's own font" disabled=${running}
              onClick=${() => call("attract.look_file", "font", "clear")} />` : null}
          </div>
          <div class="row">
            <span class="small muted at-lbl">Color</span>
            <${Colour} value=${L.color} title="The color of the words" disabled=${running} onPick=${set("color")} />
            <span class="small muted at-lbl" ...${tip(T.size)}>Size</span>
            <${Seg} value=${L.size} options=${SIZES} disabled=${running} onChange=${set("size")} />
          </div>
          <div class="row">
            <span class="small muted at-lbl" ...${tip(T.place)}>Place</span>
            <${Seg} value=${L.place} options=${PLACES} disabled=${running} onChange=${set("place")} />
          </div>
        </section>` : null}
        <section class="stack">
          <span class="h3">Background</span>
          <div class="row">
            <span class="small muted at-lbl">Color</span>
            <${Colour} value=${L.bg} title="The background color" disabled=${running} onPick=${set("bg")} />
            <span class="small muted at-lbl" ...${tip(T.bgFile)}>Picture</span>
            <span class=${cx("at-name", L.bg_missing && "bad")}>${L.bg_file || "None"}</span>
            <span class="sp"></span>
            <${Button} size="sm" icon="image" title=${T.bgFile} disabled=${running} onClick=${() => call("attract.look_file", "bg_file", "pick")}>Choose…<//>
            ${L.bg_file ? html`<${Button} size="sm" kind="ghost" icon="x" title="No background picture" disabled=${running}
              onClick=${() => call("attract.look_file", "bg_file", "clear")} />` : null}
          </div>
        </section>
        <section class="stack">
          <span class="h3">Pictures <span class="muted small">${pics.length} of ${L.max_pics}</span></span>
          ${pics.map((p, n) => html`<${PicRow} p=${p} n=${n} count=${pics.length} L=${L} running=${running} />`)}
          <div class="row">
            <${Button} size="sm" icon="plus" title=${T.addPics} disabled=${running || pics.length >= L.max_pics}
              onClick=${() => call("attract.look_pic", 0, "add")}>Add pictures…<//>
          </div>
        </section>
      </div>
    </div>
  <//>`;
}

function LookButton({ it, where, running }) {
  if (it.kind === "clip") return null;
  return html`<${Button} size="sm" kind="ghost" icon="brush" cls=${cx("at-look", it.styled && "on")} title=${T.look}
    disabled=${running} onClick=${() => call("attract.look_open", where, it.i)}>Look…<//>`;
}

const Grip = ({ words }) => html`<span class="at-grip ro-grip" ...${tip(words)}><${Icon} name="grip" /></span>`;

function CodeRow({ it, n, last, running, more }) {
  return html`<div class=${cx("at-row at-item", it.missing && "bad")} ...${more}>
    <${Grip} words=${T.dragSet} />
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
    <${LookButton} it=${it} where="set" running=${running} />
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
  const ids = useItemIds(set);
  const ro = useReorder({ order: ids, canDrag: () => !s.running && set.length > 1,
    onDrop: (id, to) => call("attract.code_move_by", set[ids.indexOf(id)].i, to.steps) });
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
    ${set.length ? html`<div class="at-set" ...${ro.list}>${set.map((it, n) => html`<${CodeRow} key=${ids[n]} it=${it} n=${n}
      last=${n === set.length - 1} running=${s.running} more=${ro.row(ids[n])} />`)}</div>` : null}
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

function GameRow({ g, running, lit, more, at }) {
  const span = g.n > 1 ? `screens ${g.first + 1}–${g.last + 1}` : `screen ${g.first + 1}`;
  return html`<div data-ak=${at} class=${cx("at-row at-game", g.hidden && "off", lit && "lit")} ...${more}>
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

function ItemRow({ it, running, lit, more, at }) {
  return html`<div data-ak=${at} class=${cx("at-row at-item", it.missing && "bad", lit && "lit")} ...${more}>
    <${Grip} words=${T.drag} />
    <span class="at-ic"><${Icon} name=${KIND_ICON[it.kind] || "image"} /></span>
    ${it.kind === "text"
      ? html`<textarea class="at-text" rows=${Math.max(1, (it.text || "").split("\n").length)} disabled=${running}
          onChange=${(e) => call("attract.set_text", it.i, e.target.value)}>${it.text}</textarea>`
      : html`<span class="at-name">${it.file}${it.missing ? html` <span class="bad small">(not on this PC)</span>` : null}</span>`}
    <span class="sp"></span>
    <span class="small muted">seconds</span>
    <${Field} sm type="number" width="64px" min=${it.kind === "clip" ? 0 : 1} max=${120} value=${String(it.seconds)}
      title=${T.seconds} disabled=${running} onCommit=${(v) => call("attract.set_seconds", it.i, v)} />
    <${LookButton} it=${it} where="round" running=${running} />
    <${SoundButton} it=${it} running=${running} rpc="attract.set_sound" />
    <${Button} size="sm" kind="ghost" icon="up" title="Earlier" disabled=${running} onClick=${() => call("attract.move", it.i, -1)} />
    <${Button} size="sm" kind="ghost" icon="down" title="Later" disabled=${running} onClick=${() => call("attract.move", it.i, 1)} />
    <${Button} size="sm" kind="ghost" icon="x" title="Take it off" disabled=${running} onClick=${() => call("attract.remove", it.i)} />
  </div>`;
}

// PAD-2350: what is up in the preview, in words
const lasts = (sec) => `${Math.round(sec * 10) / 10} s`;
const sourceOf = (st) => (st.kind === "film" ? "clip:" + st.film : st.kind === "own" ? (st.file ? "file:" + st.file : "")
  : st.back ? "clip:" + st.back : "");

// The attract mode played through: each screen for its own time, the game's moving background or film behind it.
function Preview({ s, onAt }) {
  const [plan, setPlan] = useState(undefined);        // undefined: being made; null: nothing to play
  const [at, setAt] = useState({ r: 0, n: 0 });
  const [on, setOn] = useState(false);
  const [wait, setWait] = useState(false);            // Play pressed, the first pictures still being drawn
  const [, bump] = useState(0);
  const calm = useStill();
  const got = useRef({});                             // "pic:<key>" / "clip:<name>" / "file:<path>" -> url, "" = none
  const live = useRef({}), bar = useRef(null), stage = useRef(null);
  const items = s.mk ? s.mk.items : (s.seq || []).filter((x) => x.t === "item" || x.hidden);
  const mark = JSON.stringify(s.mk ? [s.mk.maker, s.mk.label, s.mk.every, items] : [s.project, s.pages, items]);

  useEffect(() => {
    let here = true;
    setOn(false);
    setWait(false);
    setPlan(undefined);
    call("attract.play_plan").then((p) => {
      if (!here) return;
      got.current = {};
      setAt({ r: 0, n: 0 });
      setPlan(p && p.rounds && p.rounds.length ? p : null);
    });
    return () => { here = false; };
  }, [mark]);

  const rounds = plan ? plan.rounds : null;
  const step = rounds ? rounds[at.r][at.n] : null;

  // one picture or clip made ready: asked for once
  const need = (id) => {
    const have = got.current;
    if (!id || id in have) return Promise.resolve();
    if (id.startsWith("file:")) { have[id] = mediaUrl(id.slice(5)); return Promise.resolve(); }
    have[id] = null;
    const pic = id.startsWith("pic:");
    return call(pic ? "attract.play_picture" : "attract.play_clip", id.slice(id.indexOf(":") + 1)).then(async (path) => {
      const url = path ? mediaUrl(path) : "";
      if (url && pic) { const im = new Image(); im.src = url; try { await im.decode(); } catch (_e) { /* shown by its name */ } }
      have[id] = url;
      bump((v) => v + 1);
    });
  };
  const needsOf = (st) => [sourceOf(st), st.kind === "slide" || (st.kind === "own" && !st.file) ? "pic:" + st.key : ""];
  const ahead = (from, count) => {
    const all = [];
    for (let k = 0, p = from; k < count; k += 1, p = beside(rounds, p, 1)) all.push(...needsOf(rounds[p.r][p.n]).map(need));
    return Promise.all(all);
  };
  useEffect(() => { if (rounds) ahead(at, on ? 5 : 2); }, [rounds, at.r, at.n, on]);

  // the clock
  live.current = { rounds, at };
  useEffect(() => {
    if (!on || !rounds) return undefined;
    let due = performance.now() + step.seconds * 1000, id = 0, pos = at;
    const tick = () => {
      const now = performance.now();
      if (still() || document.hidden) { setOn(false); return; }
      const next = advance(rounds, pos, due, now);
      due = next.due;
      if (next.at !== pos) { pos = next.at; setAt(pos); }
      if (bar.current) {
        const sec = rounds[pos.r][pos.n].seconds;
        bar.current.style.transform = `scaleX(${Math.min(1, Math.max(0, 1 - (due - now) / 1000 / sec))})`;
      }
      id = requestAnimationFrame(tick);
    };
    id = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(id);
  }, [on, rounds]);
  useEffect(() => { if (calm) { setOn(false); setWait(false); } }, [calm]);

  // the row of what is up, lit and brought into view while the preview itself is in view
  useEffect(() => { onAt(step && (on || wait || at.r || at.n) ? step : null); }, [step, on, wait]);
  useEffect(() => {
    if (!on || !stage.current) return;
    const seen = stage.current.getBoundingClientRect(), row = document.querySelector(".at-seq .lit");
    const side = row && row.getBoundingClientRect().left > seen.right - 4;
    if (side && seen.top >= 0 && seen.bottom <= innerHeight) row.scrollIntoView({ block: "nearest" });
  }, [step, on]);

  // the films: this step's plays, the next one's waits at its first frame
  const next = rounds ? beside(rounds, at, 1) : null;
  const now_ = step ? sourceOf(step) : "";
  const films = step ? [...new Set([now_, sourceOf(rounds[next.r][next.n])])].filter((x) => x && got.current[x]) : [];
  const was = useRef("");
  useEffect(() => {
    if (!stage.current) return;
    for (const v of stage.current.querySelectorAll("video")) {
      const mine = v.dataset.id === now_;
      if (mine && was.current !== now_ && v.currentTime) v.currentTime = 0;
      if (mine && on) { const p = v.play(); if (p) p.catch(() => {}); } else v.pause();
    }
    was.current = now_;
  });

  // PAD-2836: the item's sound, heard while it plays
  const heard = useRef(null), sound = (on && step && step.sound) || "";
  useEffect(() => {
    const a = heard.current;
    if (!a || !sound) return undefined;
    a.currentTime = 0;
    const p = a.play();
    if (p) p.catch(() => {});
    return () => a.pause();
  }, [sound, sound ? step : null]);

  const go = (d) => { setOn(false); setWait(false); setAt(beside(rounds, at, d)); };
  const press = () => {
    if (on || wait) { setOn(false); setWait(false); return; }
    setWait(true);
    ahead(at, 3).then(() => setWait((w) => { if (w && !still()) setOn(true); return false; }));
  };
  if (plan === null) return null;
  const pic = step && step.kind !== "film" && !(step.kind === "own" && step.file) ? got.current["pic:" + step.key] : "";
  const bare = step && (step.kind === "slide" || !step.file) && (step.kind === "film" ? got.current[now_] === "" : pic === "");
  return html`<div class="at-play">
    <div class="at-stage" ref=${stage} data-key=${step ? step.key : ""} data-round=${at.r} data-playing=${on ? "1" : ""}>
      ${films.map((id) => html`<video key=${id} data-id=${id} class=${id === now_ ? "" : "next"} src=${got.current[id]}
        muted playsinline preload="auto" loop=${!!step && step.kind === "slide"} />`)}
      ${pic ? html`<img src=${pic} alt="" draggable=${false} />` : null}
      ${sound ? html`<audio key=${sound} ref=${heard} src=${mediaUrl(sound)} preload="auto" />` : null}
      ${!step ? html`<span class="at-stage-word muted">Drawing the game's screens…</span>`
        : bare ? html`<span class="at-stage-word">${step.name}</span>` : null}
    </div>
    ${calm ? null : html`<div class="at-time"><i ref=${bar}></i></div>`}
    <div class="row at-play-row">
      <${Button} size="sm" kind="ghost" icon="left" title="The screen before" disabled=${!step} onClick=${() => go(-1)} />
      <${Button} size="sm" kind="primary" icon=${on || wait ? "stop" : "play"} disabled=${!step || calm} onClick=${press}
        title="Plays the attract mode: every screen in order, for as long as the machine shows it.">${on || wait ? "Stop" : "Play"}<//>
      <${Button} size="sm" kind="ghost" icon="right" title="The next screen" disabled=${!step} onClick=${() => go(1)} />
      ${step ? html`<span class="at-name">${step.name}</span><span class="sp"></span>
        <span class="muted small at-lasts">${lasts(step.real || step.seconds)}</span>` : null}
    </div>
    ${calm ? html`<span class="muted small">${STILL_WORDS}</span>` : null}
    ${plan && plan.guess ? html`<span class="muted small">Nobody has timed this game yet, so some times and the order
      are a guess.</span>` : null}
  </div>`;
}

function Sequence({ s, up }) {
  const seq = s.seq || [];
  const items = seq.filter((row) => row.t === "item"), itemIds = useItemIds(items);
  let k = 0;
  const ids = seq.map((row) => (row.t === "game" ? "game" + row.first : itemIds[k++]));
  const ro = useReorder({ order: ids, canDrag: (id) => !s.running && !id.startsWith("game"),
    onDrop: (id, to) => call("attract.move_by", items[itemIds.indexOf(id)].i, to.steps) });
  return html`<div class="at-seq" ...${ro.list}>
    ${seq.map((row, n) => row.t === "game"
      ? html`<${GameRow} key=${ids[n]} at=${n} g=${row} running=${s.running} more=${ro.row(ids[n])}
          lit=${!!up && up.kind !== "own" && up.entry >= row.first && up.entry <= row.last} />`
      : html`<${ItemRow} key=${ids[n]} at=${n} it=${row} running=${s.running} more=${ro.row(ids[n])}
          lit=${!!up && up.kind === "own" && up.item === row.i} />`)}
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

// PAD-2136: a Jersey Jack Pinball, Spooky or Pinball Brothers game: a round of the owner's items, kept with its modes
const MK = {
  every: "How long the game shows its own attract between rounds of your items, in seconds.",
  seconds: "How long it stays on the screen, in seconds.",
  clipSeconds: "How long it stays on the screen, in seconds. At 0 the clip plays to its end.",
  sound: "What the machine plays while this is on the screen. The game's own music and speech are quiet until it is over. "
    + "Silent by default.",
  champions: "Shows the champion of each mode's challenge game in attract. On by default.",
  add: "Pick photos and clips on this PC. Each is copied into the game's mode folder, made into a format the game "
    + "plays if it is not one.",
  text: "Add a card of your own words. Up to 6 lines.",
  folder: "Open the game's mode folder, where your photos and clips are kept with its modes.",
};

function MkRow({ it, n, last, L, more, lit, sounds }) {
  return html`<div class=${cx("at-row at-item", (it.missing || it.problem) && "bad", lit && "lit")} ...${more}>
    <${Grip} words=${T.dragSet} />
    <span class="muted small">${n + 1}.</span>
    <span class="at-ic"><${Icon} name=${KIND_ICON[it.kind === "picture" ? "photo" : it.kind] || "image"} /></span>
    ${it.kind === "text"
      ? html`<textarea class="at-text" rows=${Math.max(1, (it.text || "").split("\n").length)} disabled=${!!it.sound_busy}
          onChange=${(e) => call("attract.mk_text", it.i, e.target.value)}>${it.text}</textarea>`
      : html`<span class="at-name">${it.file}${it.missing ? html` <span class="bad small">(not in the mode folder)</span>` : null}</span>`}
    ${it.problem ? html`<span class="bad small">${it.problem}</span>` : null}
    <span class="sp"></span>
    ${sounds ? html`<${SoundButton} it=${it} running=${!!it.sound_busy || !!it.problem} rpc="attract.mk_sound" words=${MK.sound}
      gone="not in the mode folder" />` : null}
    <span class="small muted">seconds</span>
    <${Field} sm type="number" width="72px" min=${it.kind === "clip" ? 0 : 1} max=${L.seconds_max} value=${String(it.seconds)}
      disabled=${!!it.sound_busy}
      title=${it.kind === "clip" ? MK.clipSeconds : MK.seconds} onCommit=${(v) => call("attract.mk_seconds", it.i, v)} />
    <${Button} size="sm" kind="ghost" icon="up" title="Earlier" disabled=${n === 0} onClick=${() => call("attract.mk_move", it.i, -1)} />
    <${Button} size="sm" kind="ghost" icon="down" title="Later" disabled=${last} onClick=${() => call("attract.mk_move", it.i, 1)} />
    <${Button} size="sm" kind="ghost" icon="x" title="Take it off" onClick=${() => call("attract.mk_remove", it.i)} />
  </div>`;
}

function MakerPage({ s }) {
  const [up, setUp] = useState(null);                 // PAD-2371: the step the preview shows
  const m = s.mk;
  const L = m.limits || {};
  const items = m.items || [];
  const full = items.length >= (L.max || 16);
  const ids = useItemIds(items);
  const ro = useReorder({ order: ids, canDrag: () => items.length > 1,
    onDrop: (id, to) => call("attract.mk_move_by", items[ids.indexOf(id)].i, to.steps) });
  const head = html`<${PageHead} title="Attract" sub=${s.intro}>
    ${items.length ? html`<${Chip} kind="acc"><${Roll}>${items.length} of ${L.max} items<//><//>` : null}
    <${Button} icon="refresh" onClick=${() => call("attract.refresh")}>Read again<//>
  <//>`;
  if (!m.label || m.why) {
    return html`<div class="page at-page">${head}<${Empty} title="Nothing to edit here" icon="info">${m.why}<//></div>`;
  }
  return html`<div class="page at-page">
    ${head}
    ${m.error ? html`<${Note} kind="warn">${m.error}<//>` : null}
    <${Card} title=${`${m.title}: your attract items`}
      sub="Shown full screen in this order. A flipper press or a game start takes them off.">
      ${items.length
        ? html`<div class="at-both">
          <${Preview} s=${s} onAt=${setUp} />
          <div class="at-seq" ...${ro.list}>${items.map((it, n) => html`<${MkRow} key=${ids[n]} more=${ro.row(ids[n])} it=${it} n=${n} last=${n === items.length - 1} L=${L} sounds=${!!m.sounds}
            lit=${!!up && up.item === it.i} />`)}</div>
        </div>`
        : html`<span class="muted small">No items yet. Add photos, clips or a text card.</span>`}
      <div class="row">
        <${Button} kind="primary" icon="plus" disabled=${full} title=${MK.add}
          onClick=${() => call("attract.mk_add_files")}>Add photos or clips…<//>
        <${Button} icon="text" disabled=${full} title=${MK.text} onClick=${() => call("attract.mk_add_text")}>Add a text card<//>
        <span class="sp"></span>
        <${Button} kind="ghost" icon="folder" title=${MK.folder} onClick=${() => call("attract.mk_open_folder")}>Open the mode folder<//>
      </div>
      ${m.accept ? html`<div class="small muted">This game plays ${m.accept}. Other pictures and clips are made into one of those when you add them.</div>` : null}
    <//>
    <${Card} title="How often">
      <div class="row">
        <span>Show your items every</span>
        <${Field} sm type="number" width="80px" min=${L.every_min} max=${L.every_max} value=${String(m.every)}
          title=${MK.every} onCommit=${(v) => call("attract.mk_set_every", v)} />
        <span>seconds of the game's own attract.</span>
      </div>
    <//>
    ${m.champions_shown ? html`<${Card} title="Champions">
      <${Check} checked=${m.champions} title=${MK.champions}
        onChange=${(v) => call("attract.mk_champions", v)} label="Show the champion of each mode's challenge game" />
    <//>` : null}
  </div>`;
}

export default function AttractTab() {
  const s = useNs("attract");
  const [up, setUp] = useState(null);                 // PAD-2350: the step the preview shows
  if (s.mk) return html`<${MakerPage} s=${s} />`;
  const head = html`<${PageHead} title="Attract" sub=${s.intro}>
    ${s.count ? html`<${Chip} kind="acc"><${Roll}>${s.count} of ${s.max} items<//><//>` : null}
    <${Button} icon="refresh" disabled=${s.reading} onClick=${() => call("attract.refresh")}>Read again<//>
    <${Button} kind="primary" icon="play" disabled=${!s.available || s.running} title=${T.tryit}
      onClick=${() => call("attract.try_it")}>Run in emulator<//>
  <//>`;
  if (s.reading && !s.pages) {
    return html`<div class="page at-page">${head}<${SkelBody} ns="attract" text="Reading the game's attract screens…" /></div>`;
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
        ${s.hidden ? html`<${Chip} kind="warn"><${Roll}>${s.hidden} of ${s.pages} game screens taken off<//><//>` : null}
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
      <div class="at-both">
        <${Preview} s=${s} onAt=${setUp} />
        <${Sequence} s=${s} up=${up} />
      </div>
    <//>
    ${s.champions_shown ? html`<${Card} title="Champions">
      <${Check} checked=${s.champions} disabled=${s.running} title=${s.champions_tip}
        onChange=${(v) => call("attract.set_champions", v)} label="Show the champion of each mode's challenge game" />
    <//>` : null}
    <${Card} title="Flipper sounds" sub=${T.flipper}>
      <${FlipperSounds} />
    <//>
    ${s.look ? html`<${LookEditor} s=${s} />` : null}
  </div>`;
}
