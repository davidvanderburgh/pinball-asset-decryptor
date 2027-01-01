// Project > Apron cards (service ns "shellx", key "apron"; webui/shellx_apron.py): the two printed cards beside the flippers.
import { html, cx, useEffect, useRef, useState, Button, Check, Field, Note, Seg, Select, Spinner, tip, mediaUrl, thumbUrl } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { FloatWin, useSingleton } from "./shellx_dialogs.js";
import { MakePicture } from "./tabs/make_picture.js";

const T = {
  title: "The card's top line.",
  detail: "Start only: each mode's name and how to start it. Start and stages: what to shoot in each stage too.",
  before: "Your own lines above the modes. A line like \"Skill shot: hit the lit lane\" gets its name in bold.",
  after: "Your own lines below the modes. A line like \"Skill shot: hit the lit lane\" gets its name in bold.",
  lines: "Your own lines at the bottom of the card, such as your name or a house rule.",
  price: "Free play: prints a free play line. Price: prints the price you type. None: prints neither.",
  scores: "The scores players try to beat. Leave a row empty to drop it.",
  fill: "Fills in the scores the game starts with, read from its card image or game file.",
  scoresHead: "The line above the scores.",
  same: "Puts one background behind both cards. On by default.",
  project: "Shows the pictures in this project. Your replacements come first.",
  browse: "Picks a picture file on this PC. The project keeps its own copy.",
  make: "Paints pictures from your description, on this PC.",
  clear: "Takes the picture away and prints a plain color.",
  shift: "Slides the picture under the card, when it is wider or taller than the card.",
  dark: "Darkens the picture so the text is easier to read.",
  color: "The color behind the text.",
  ink: "The text color. Automatic picks white on a picture, and black or white on a plain color.",
  size: "The size of the card holder's card. Measure a card from your machine if you are not sure.",
  maker: "Goes back to the size for this maker's machines.",
  paper: "The paper in your printer.",
  save: "Saves a PDF of both cards at their real size, with cut marks.",
  print: "Opens the PDF in your PDF viewer. Print it from there at 100% (actual size).",
};

// Several lines of text: sent a moment after the typing stops, and when the box is left.
export function Lines({ value, onSend, label, title, placeholder, rows = 3 }) {
  const [local, setLocal] = useState(value || "");
  const busy = useRef(false), timer = useRef(0), sent = useRef(value || ""), send = useRef(onSend);
  send.current = onSend;
  useEffect(() => { if (!busy.current) { setLocal(value || ""); sent.current = value || ""; } }, [value]);
  const go = (v) => { clearTimeout(timer.current); timer.current = 0; if (v !== sent.current) { sent.current = v; send.current(v); } };
  const last = useRef(local);
  last.current = local;
  useEffect(() => () => { if (timer.current) go(last.current); }, []);
  return html`<textarea class="area" rows=${rows} value=${local} aria-label=${label} placeholder=${placeholder} ...${tip(title)}
    onFocus=${() => { busy.current = true; }} onBlur=${() => { busy.current = false; go(local); }}
    onInput=${(e) => { const v = e.target.value; setLocal(v); clearTimeout(timer.current); timer.current = setTimeout(() => go(v), 400); }}></textarea>`;
}

// One line of text, sent the same way.
export function Line({ value, onSend, ...more }) {
  const timer = useRef(0), next = useRef(null);
  const go = () => { clearTimeout(timer.current); if (next.current !== null) { const v = next.current; next.current = null; if (v !== (value || "")) onSend(v); } };
  const fn = useRef(go);
  fn.current = go;
  useEffect(() => () => fn.current(), []);
  return html`<${Field} value=${value} ...${more} onCommit=${() => fn.current()}
    onChange=${(v) => { next.current = v; clearTimeout(timer.current); timer.current = setTimeout(() => fn.current(), 400); }} />`;
}

export function Slide({ label, title, value, min = "0", max, onSend }) {
  const [at, setAt] = useState(null);
  return html`<span class="lbl nw" ...${tip(title)}>${label}</span>
    <input type="range" min=${min} max=${max} value=${at === null ? value : at} aria-label=${label}
      onInput=${(e) => setAt(+e.target.value)} onChange=${(e) => { onSend(+e.target.value); setAt(null); }} />`;
}

function LeftFields({ st, c }) {
  const set = (k) => (v) => call("shellx.apron_set", "left", k, v);
  const off = new Set(c.off), on = st.rows.filter((r) => !off.has(r.slug)).length;
  return html`<div class="sxa-form">
      <span class="lbl nw" ...${tip(T.title)}>Title</span>
      <${Line} value=${c.title} placeholder=${st.titles.left} onSend=${set("title")} title=${T.title} />
      ${st.rows.length ? html`<span class="lbl nw" ...${tip(T.detail)}>Modes say</span>
        <${Seg} value=${c.detail} onChange=${set("detail")}
          options=${[{ value: "short", label: "Start only" }, { value: "full", label: "Start and stages" }]} />` : null}
    </div>
    <${Lines} value=${c.before} label="Lines above the modes" title=${T.before} onSend=${set("before")}
      placeholder=${st.rows.length ? "Your own lines above the modes" : "The rules, one per line. For example: Skill shot: hit the lit lane"} rows=${st.rows.length ? 2 : 7} />
    ${st.reading ? html`<div class="row muted small sxa-wait"><${Spinner} /> Reading this project's custom modes…</div>` : null}
    ${st.note ? html`<${Note} kind="warn">${st.note}<//>` : null}
    ${st.rows.length ? html`<div class="sxa-modes" role="group" aria-label="Custom modes on the card">
        <div class="small muted">${`Custom modes on the card: ${on} of ${st.rows.length}`}</div>
        ${st.rows.map((r) => html`<${Check} key=${r.slug} checked=${!off.has(r.slug)} onChange=${(v) => call("shellx.apron_mode", r.slug, v)}
          label=${r.name} title=${r.start} />`)}</div>
      <${Lines} value=${c.after} label="Lines below the modes" title=${T.after} onSend=${set("after")} placeholder="Your own lines below the modes" rows=${2} />`
      : st.reading ? null : html`<p class="muted small sxa-p">This project has no custom modes, so the card holds only your own lines.</p>`}`;
}

function RightFields({ st, c, job }) {
  const set = (k) => (v) => call("shellx.apron_set", "right", k, v);
  const scores = c.scores.length < 5 ? [...c.scores, ...Array(5 - c.scores.length).fill({ name: "", score: "" })] : c.scores;
  const row = (i, k) => (v) => set("scores")(scores.map((s, n) => (n === i ? { ...s, [k]: v } : s)));
  return html`<div class="sxa-form">
      <span class="lbl nw" ...${tip(T.title)}>Title</span>
      <${Line} value=${c.title} placeholder=${st.titles.right} onSend=${set("title")} title=${T.title} />
      <span class="lbl nw" ...${tip(T.price)}>Price</span>
      <${Seg} value=${c.price} onChange=${set("price")}
        options=${[{ value: "free", label: "Free play" }, { value: "price", label: "Price" }, { value: "none", label: "None" }]} />
      ${c.price === "none" ? null : html`<span class="lbl nw">Line</span>
        <${Line} value=${c.price_text} onSend=${set("price_text")} placeholder=${c.price === "free" ? "Free play" : "For example: 1 play $1, 3 plays $2"} />`}
      <span class="lbl nw" ...${tip(T.scoresHead)}>Heading</span>
      <${Line} value=${c.scores_title} onSend=${set("scores_title")} title=${T.scoresHead} />
    </div>
    <div class="sxa-scores" role="group" aria-label="Scores to beat">
      <div class="row"><span class="small muted grow" ...${tip(T.scores)}>Scores</span>
        <${Button} size="sm" title=${T.fill} disabled=${job} onClick=${() => call("shellx.apron_scores")}>Fill in starting scores<//></div>
      ${scores.map((s, i) => html`<div class="sxa-score" key=${i}>
        <${Line} value=${s.name} onSend=${row(i, "name")} placeholder=${i ? "Name" : "Grand Champion"} label="Name" />
        <${Line} value=${s.score} onSend=${row(i, "score")} placeholder="Score" label="Score" /></div>`)}</div>
    <${Lines} value=${c.lines} label="Your own lines" title=${T.lines} onSend=${set("lines")} placeholder="Your own lines" rows=${2} />`;
}

function Look({ st, side }) {
  const cards = st.cards, back = cards[cards.same ? "left" : side].back;
  const send = (k) => (v) => call("shellx.apron_back", side, k, v);
  const ink = cards[side].ink;
  return html`<div class="sxa-look"><div class="h3">Background</div>
    <${Check} checked=${cards.same} label="Same on both cards" title=${T.same} onChange=${(v) => call("shellx.apron_same", v, side)} />
    <div class="row sxa-btns">
      <${Button} title=${T.project} onClick=${() => call("shellx.apron_pictures", "")}>Project pictures…<//>
      <${Button} title=${T.browse} onClick=${() => call("shellx.apron_browse", side)}>Browse…<//>
      ${st.can_make ? html`<${Button} icon="image" title=${T.make} disabled=${!cards.size && !st.known} onClick=${() => call("shellx.apron_make", side)}>Make a picture…<//>` : null}
      ${back.file ? html`<${Button} kind="ghost" title=${T.clear} onClick=${() => send("file")("")}>Remove<//>` : null}</div>
    <div class="sxa-form">
      ${back.file ? html`<${Slide} label="Position" title=${T.shift} value=${back.shift} max="100" onSend=${send("shift")} />
        <${Slide} label="Darken" title=${T.dark} value=${back.dark} max="80" onSend=${send("dark")} />`
        : html`<span class="lbl nw" ...${tip(T.color)}>Color</span>
        <input type="color" class="sxa-color" value=${back.color} aria-label="Background color" onChange=${(e) => send("color")(e.target.value)} />`}
      <span class="lbl nw" ...${tip(T.ink)}>Text color</span>
      <span class="row sxa-btns"><${Seg} value=${ink ? "own" : ""} options=${[{ value: "", label: "Automatic" }, { value: "own", label: "Pick" }]}
          onChange=${(v) => call("shellx.apron_set", side, "ink", v ? "#ffffff" : "")} />
        ${ink ? html`<input type="color" class="sxa-color" value=${ink} aria-label="Text color"
          onChange=${(e) => call("shellx.apron_set", side, "ink", e.target.value)} />` : null}</span>
    </div></div>`;
}

export const shown = (mm, unit) => String(+(unit === "in" ? mm / 25.4 : mm).toFixed(unit === "in" ? 3 : 1));

function Size({ st }) {
  const { size, unit, paper } = st.cards;
  const known = st.known, now = size || (known ? [known.w, known.h] : null);
  const [w, setW] = useState(null), [h, setH] = useState(null);
  const vw = w === null ? (now ? shown(now[0], unit) : "") : w, vh = h === null ? (now ? shown(now[1], unit) : "") : h;
  const send = () => { if ((w !== null || h !== null) && vw.trim() && vh.trim()) call("shellx.apron_size", vw, vh, unit).then((ok) => { if (ok) { setW(null); setH(null); } }); };
  const toUnit = (u) => { setW(null); setH(null); call("shellx.apron_set", "", "unit", u); };
  return html`<div class="sxa-look"><div class="h3">Card size</div>
    <div class="row sxa-btns"><${Field} value=${vw} onChange=${setW} onCommit=${send} width=${84} title=${T.size} placeholder="Width" label="Width" />
      <span class="muted">×</span><${Field} value=${vh} onChange=${setH} onCommit=${send} width=${84} title=${T.size} placeholder="Height" label="Height" />
      <${Seg} value=${unit} options=${[{ value: "mm", label: "mm" }, { value: "in", label: "in" }]} onChange=${toUnit} />
      ${size && known ? html`<${Button} kind="ghost" title=${T.maker} onClick=${() => { setW(null); setH(null); call("shellx.apron_size", "", "", unit); }}>Use ${st.maker} size<//>` : null}</div>
    ${st.sized ? html`<${Note} kind="err">${st.sized}<//>` : null}
    ${size ? null : known ? html`<p class="muted small sxa-p">${`${st.maker}: ${known.words}, ${known.source}.`}</p>`
      : html`<p class="muted small sxa-p">${`There is no known card size for ${st.maker}. Measure a card from your machine and type its width and height.`}</p>`}
    <div class="row sxa-btns"><span class="lbl" ...${tip(T.paper)}>Paper</span>
      <${Seg} value=${paper} options=${[{ value: "letter", label: "Letter" }, { value: "a4", label: "A4" }]} onChange=${(v) => call("shellx.apron_set", "", "paper", v)} /></div>
  </div>`;
}

const names = (list) => (list.length > 4 ? `${list.slice(0, 4).join(", ")} and ${list.length - 4} more` : list.join(", "));

function Preview({ st, side, on, onPick }) {
  const info = st.info[side], size = st.cards.size || (st.known ? [st.known.w, st.known.h] : null);
  return html`<div class="sxa-card">
    <button type="button" class=${cx("sxa-pic", on && "on")} aria-label=${side === "left" ? "Edit the left card" : "Edit the right card"} onClick=${onPick}
      style=${`--ratio:${size ? size[0] / size[1] : 11 / 6}`}>
      ${st.pics[side] ? html`<img src=${mediaUrl(st.pics[side])} alt="" draggable="false" />`
        : html`<span class="muted small">${size ? html`<${Spinner} />` : "Type the card's size to see it."}</span>`}</button>
    <div class="small muted sxa-cap"><span>${side === "left" ? "Left card: rules" : "Right card: price and scores"}</span>
      ${info && !info.empty ? html`<span>${`Text ${+info.pt.toFixed(2)} pt`}</span>` : null}</div>
    ${info && info.out.length ? html`<${Note} kind="warn">${`Not on the card, there is no room: ${names(info.out)}. Shorten the text or take a mode off.`}<//>`
      : info && info.small ? html`<p class="small sxa-p">The text was made smaller so it all fits.</p>` : null}
    ${info && info.lost.length ? html`<${Note} kind="warn">${`Some letters can't be printed: ${names(info.lost)}`}<//>` : null}
  </div>`;
}

// The project's pictures to pick from: ``p`` is the service's picker.
export function PictureGrid({ p, onFind, onPick, onBack }) {
  return html`<div class="sxa-picker">
    <div class="row sxa-btns"><${Line} value=${p.query} placeholder="Find a picture by name" onSend=${onFind} autoFocus />
      <${Button} onClick=${onBack}>Back<//></div>
    ${p.finding ? html`<div class="row muted small sxa-wait"><${Spinner} /> Looking for this project's pictures…</div>`
      : p.pics.length ? html`<div class="sxa-grid">${p.pics.map((x) => html`<button type="button" key=${x.path} aria-label=${x.rel} ...${tip(x.rel)}
          onClick=${() => onPick(x.path)}><img loading="lazy" src=${thumbUrl(x.path, 150, 90)} alt="" draggable="false" /></button>`)}</div>
        ${p.more ? html`<p class="muted small sxa-p">${`${p.more} more. Type a name to narrow the list.`}</p>` : null}`
      : html`<p class="muted small sxa-p">No pictures found. Go back and use Browse… for a picture on this PC.</p>`}
  </div>`;
}

function ApronDialog({ close }) {
  const dup = useSingleton("apron_cards", close);
  const sx = useNs("shellx"), images = useNs("images");
  const [side, setSide] = useState("left");
  const st = sx.apron;
  useEffect(() => {
    if (dup) return undefined;
    call("shellx.apron_open").then((r) => { if (!r) close(); });
    return () => { call("shellx.apron_close"); };
  }, []);
  if (dup || !st) return null;
  const sized = st.cards.size || st.known, ready = sized && !st.reading && !st.saving && !st.error;
  const mk = images.mkpic;
  return html`<${FloatWin} title="Apron cards" icon="file" onClose=${close} cls="sx-apron"
    footer=${html`<span class="small muted grow">${st.saving ? "Making the PDF…" : "Saved with the project."}</span>
      <${Button} icon="print" disabled=${!ready} title=${T.print} onClick=${() => call("shellx.apron_print")}>Print…<//>
      <${Button} kind="primary" icon="download" disabled=${!ready} title=${T.save} onClick=${() => call("shellx.apron_save")}>Save as PDF…<//>
      <${Button} onClick=${close}>Close<//>`}>
    <div class="sxa-body">
      <div class="sxa-side">
        ${st.picker ? html`<${PictureGrid} p=${st.picker} onFind=${(v) => call("shellx.apron_pictures", v)}
          onPick=${(path) => call("shellx.apron_pick", side, path)} onBack=${() => call("shellx.apron_pictures_close")} />` : html`
        <${Seg} value=${side} onChange=${setSide} options=${[{ value: "left", label: "Left card" }, { value: "right", label: "Right card" }]} />
        ${side === "left" ? html`<${LeftFields} key="left" st=${st} c=${st.cards.left} />` : html`<${RightFields} key="right" st=${st} c=${st.cards.right} job=${!!sx.job} />`}
        <${Look} key=${"look-" + side} st=${st} side=${side} />
        <${Size} st=${st} />`}
      </div>
      <div class="sxa-view" aria-busy=${st.drawing ? "true" : undefined}>
        ${st.error ? html`<${Note} kind="err">${st.error}<//>` : null}
        ${["left", "right"].map((s) => html`<${Preview} key=${s} st=${st} side=${s} on=${side === s} onPick=${() => setSide(s)} />`)}
      </div>
    </div>
  <//>
  ${mk && mk.open && mk.target === "apron" ? html`<${MakePicture} d=${mk} />` : null}`;
}

registerDialog("apron_cards", ApronDialog);
