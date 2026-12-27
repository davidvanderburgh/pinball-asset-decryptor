// The one loading picture (PAD-2300): grey bones in the shape of the tab that is on its way.
//
// A tab waits twice.  First for its code: the shell draws TabSkeleton, the tab's whole page.  Then for its data (a
// scan, a card being read): the tab draws its real page, with bones only where the data goes - skelRows() in a Table's
// `empty`, SkelBody for the page under the heading, SkelKv for a report.  Both come from the same shapes, so the page
// does not jump from one to the next.
//
// Every tab in webui/tabs/__init__.py has an entry in SHAPES (tests/test_pad2300_skeleton.py).  Shapes use app.css
// classes only: a tab's own stylesheet is not loaded yet when its skeleton shows.
//
// A tab must have a flag that says "reading" before it draws bones: "nothing here" keeps its words.

import { html, cx } from "./ui.js";

const px = (v) => (typeof v === "number" ? v + "px" : v);
const some = (n) => Array.from({ length: n }, (_, i) => i);
// uneven like words are, the same on every draw
const vary = (i, j = 0) => 46 + ((i * 29 + j * 17) % 41);

export function Bone({ w = "60%", h = 11, cls, ...rest }) {
  return html`<i class=${cx("bone", cls)} aria-hidden="true" style=${`width:${px(w)};height:${px(h)}`} ...${rest}></i>`;
}
const Line = ({ w }) => html`<div class="skel-line"><${Bone} w=${w} /></div>`;
const Btn = ({ w = 92 }) => html`<${Bone} w=${w} h=${32} cls="skel-btn" />`;
const Box = ({ w = "100%" }) => html`<${Bone} w=${w} h=${32} cls="skel-btn" />`;
const Pic = ({ h = 180 }) => html`<${Bone} w="100%" h=${h} cls="skel-pic" />`;
const Btns = ({ ws }) => html`<div class="skel-btns">${ws.map((w) => html`<${Btn} w=${w} />`)}</div>`;

// under: the buttons have a row of their own ("end": at its right); lines: how many of words there are
// sub: the words under the title, when they are always the same
function Head({ title, sub, actions = [], under, lines = 1 }) {
  return html`<div class="pagehead skel-sweep skel-bare">
    <div class="grow">${title ? html`<h1 class="h1">${title}</h1>` : html`<${Bone} w=${180} h=${24} />`}${sub ? html`<p>${sub}</p>` : some(lines).map((i) => html`<${Line} key=${i} w=${`min(100%, ${i ? 400 : 560}px)`} />`)}</div>
    ${actions.length ? html`<div class=${cx("actions", under && "skel-under", under === "end" && "skel-end")}>${actions.map((w) => html`<${Btn} w=${w} />`)}</div>` : null}
  </div>`;
}

// title: a bone's width, or the card's real heading
function SkCard({ title, extra, flush, foot, fill, wide, children }) {
  return html`<section class=${cx("card skel-sweep", fill && "skel-fill", wide && "skel-wide")}>
    ${title ? html`<div class="hd">${typeof title === "string" ? html`<span class="h2">${title}</span>` : html`<${Bone} w=${title} h=${14} />`}<span class="sp"></span>${extra ? html`<${Btn} w=${extra} />` : null}</div>` : null}
    <div class=${cx("bd", flush && "flush", fill && "skel-fill")}>${children}</div>
    ${foot ? html`<div class="ft">${foot}</div>` : null}
  </section>`;
}

// label and field, n times
const Form = ({ n = 3 }) => some(n).map((i) => html`<div class="skel-field" key=${i}><${Bone} w=${vary(i) + "%"} /><${Box} w=${(i % 3 === 1 ? 60 : 100) + "%"} /></div>`);
const Lines = ({ n = 3, from = 0 }) => some(n).map((i) => html`<${Line} key=${i} w=${vary(i + from, 1) + "%"} />`);
// one line each: a small mark and a name
const List = ({ n = 6 }) => some(n).map((i) => html`<div class="skel-item" key=${i}><${Bone} w=${16} h=${16} /><${Bone} w=${vary(i) + "%"} /></div>`);
const Cards = ({ n = 6, cols = 3, lines = 2 }) => html`<div class="skel-grid" style=${`--skel-cols:${cols}`}>${some(n).map((i) =>
  html`<${SkCard} key=${i}><${Bone} w=${vary(i) + "%"} h=${14} /><${Lines} n=${lines} from=${i} /><//>`)}</div>`;
const Tools = ({ fields = [240, 200], more }) => html`<div class="toolbar skel-tools">${fields.map((w) => html`<${Btn} w=${w} />`)}${more ? html`<div class="skel-more"><${Bone} w=${more} /></div>` : null}</div>`;

// A report being read: headings over name and value (Card details, Image Info, Project Info).
export function SkelKv({ groups = [5, 3], text }) {
  return html`<div class="skel-kv skel-sweep" role="status">
    ${text ? html`<div class="skel-text">${text}</div>` : null}
    ${groups.map((n, g) => html`<div class="skel-kv-g" key=${g} aria-hidden="true">
      <${Bone} w="26%" h=${13} />
      ${some(n).map((i) => html`<div class="skel-kv-r" key=${i}><${Bone} w=${vary(i, g) - 20 + "%"} /><${Bone} w=${vary(i, g + 2) - 12 + "%"} /></div>`)}
    </div>`)}
  </div>`;
}

// ---------------------------------------------------------------- tables
// Rows for a Table that is still being read, in the Table's own columns.  A column with no name of its own holds a
// thumbnail (key "th") or a small button; the filler column stays bare.
function Rows({ columns, template, rowHeight = 34, text, n = 9 }) {
  return html`<div class="skel-rows skel-sweep" role="status">
    ${text ? html`<div class="skel-text" style=${`height:${rowHeight}px`}>${text}</div>` : null}
    ${some(n).map((i) => html`<div class="tr" key=${i} aria-hidden="true" style=${`grid-template-columns:${template};height:${rowHeight}px`}>
      ${columns.map((c, j) => html`<span class=${cx("c", c.num && "num")} key=${j}>${c.key === "_fill" ? null
        : c.key === "th" ? html`<${Bone} w=${30} h=${Math.min(22, rowHeight - 10)} />`
        : !c.label ? html`<${Bone} w=${12} h=${12} />`
        : html`<${Bone} w=${vary(i, j) + "%"} />`}</span>`)}
    </div>`)}
  </div>`;
}
// for a Table's `empty`: skelRows("Scanning for audio files…")
export const skelRows = (text, n) => (t) => html`<${Rows} ...${t} text=${text} n=${n} />`;

const T = (w, label = true, key) => ({ width: w, label, key });
const THUMB = T("40px", false, "th"), PLAY = T("22px", false);
function SkTable({ cols, n = 12, rowHeight }) {
  const template = cols.map((c) => c.width).join(" ");
  return html`<div class="tbl skel-fill"><div class="scroller">
    <div class="tr th" style=${`grid-template-columns:${template}`}>${cols.map((c, i) => html`<span class="c" key=${i}>${c.label ? html`<${Bone} w="50%" h=${9} />` : null}</span>`)}</div>
    <${Rows} columns=${cols} template=${template} n=${n} rowHeight=${rowHeight} />
  </div></div>`;
}

// ---------------------------------------------------------------- the tabs' shapes
// two pictures side by side under a list: the original and the replacement
const Panes = ({ h = 90 }) => html`<div class="skel-panes" style="--skel-cols:2"><div><${Bone} w="40%" /><${Pic} h=${h} /></div><div><${Bone} w="34%" /><${Pic} h=${h} /></div></div>`;
const EMU = { head: [120, 110, 120], body: () => html`<div class="cols c75">
  <div class="stack skel-stack"><${SkCard} title=${150}><${Form} n=${4} /><${Lines} n=${3} /><${Btns} ws=${[130, 110]} /><//><${SkCard} title=${120}><${Form} n=${3} /><//></div>
  <div class="stack skel-stack"><${SkCard} title=${70}><${Form} n=${5} /><//><${SkCard} title=${200}><${Lines} n=${7} /><//></div></div>` };
const MENU = { head: [110], body: () => html`<div class="skel-split" style="--skel-split:minmax(0, 1fr) 320px">
  <div class="stack skel-stack"><${SkCard} title=${150}><${Pic} h=${190} /><//><${SkCard} title=${120}><${List} n=${7} /><//></div>
  <${SkCard} title=${110}><${Form} n=${4} /><${Lines} n=${4} /><//></div>` };
const STACK = (...ns) => () => ns.map((n, i) => html`<${SkCard} key=${i} title=${150 + i * 30}><${Lines} n=${2} from=${i} /><${Form} n=${n} /><//>`);

export const SHAPES = {
  card: { body: () => html`<div class="cols c75">
    <div class="stack skel-stack"><${SkCard} title=${60} extra=${220}><${Form} n=${2} /><${Pic} h=${320} /><//><${SkCard} title=${110}><${SkelKv} /><//></div>
    <${SkCard} title=${190}><${Lines} n=${3} /><${List} n=${12} /><//></div>` },
  extract: { body: () => html`<div class="cols c75"><${SkCard} title=${70}><${Form} n=${5} /><${Lines} n=${4} /><${Btns} ws=${[130, 110]} /><//>
    <${SkCard} title=${130}><${SkelKv} groups=${[9]} /><${Btns} ws=${[110, 110, 110]} /><//></div>` },
  audio: { under: true, head: [120, 90, 160, 130, 170, 130], body: () => html`<div class="skel-lines skel-sweep skel-bare"><${Line} w="44%" /><div class="skel-btns"><${Btn} w=${250} /><${Btn} w=${90} /></div></div>
    <${SkCard} flush fill><${Tools} fields=${[220, 210, 150]} />
      <${SkTable} n=${7} cols=${[PLAY, T("minmax(0,1.6fr)"), T("80px"), T("80px"), T("160px"), T("90px"), T("minmax(0,1.4fr)")]} /><${Panes} /><//>` },
  video: { under: "end", lines: 2, head: [130, 130, 90, 110, 170, 130], body: () => html`<${SkCard} flush fill><${Tools} fields=${[270, 200, 150]} more="62%" />
      <${SkTable} n=${7} cols=${[PLAY, T("minmax(0,1.5fr)"), T("80px"), T("80px"), T("90px"), T("minmax(0,1fr)"), T("90px"), T("150px")]} /><div class="skel-bar"><${Line} w="12%" /><${Bone} w="100%" h=${62} cls="skel-pic" /></div><${Panes} h=${110} /><//>` },
  images: { under: true, head: [150, 90, 170, 140, 110, 90], body: () => html`<${SkCard} flush fill><${Tools} fields=${[240, 148, 200]} />
      <${SkTable} n=${7} cols=${[THUMB, T("minmax(0,1.2fr)"), T("80px"), T("90px"), T("minmax(0,1fr)"), T("90px"), T("90px"), T("80px"), T("70px")]} /><div class="skel-bar"><${Bone} w="100%" h=${62} cls="skel-pic" /></div><${Panes} h=${110} /><//>` },
  text: { lines: 2, head: [80, 160, 130, 120, 100], body: () => html`<div class="skel-lines skel-sweep skel-bare"><${Line} w="42%" /></div>
    <${SkCard} flush fill foot=${html`<div class="skel-col"><div class="skel-panes" style="--skel-cols:2"><${Box} /><${Box} /></div><${Btns} ws=${[230, 90, 60]} /><${Line} w="70%" /></div>`}><${Tools} fields=${[200, 210, 310]} />
      <${SkTable} cols=${[T("minmax(0,1.5fr)"), T("90px"), T("minmax(0,1.3fr)"), T("60px"), T("minmax(0,1fr)"), T("minmax(0,.8fr)")]} /><//>` },
  scenes: { under: true, head: [150, 170, 160, 130, 160], body: () => html`<${SkCard} fill><div class="skel-split skel-fill" style="--skel-split:minmax(200px, 25%) minmax(0, 1fr) 280px">
    <div class="skel-col"><${Box} /><${List} n=${11} /></div><div class="skel-col"><${Pic} h="55%" /><${Btns} ws=${[110, 130, 90]} /><${Lines} n=${3} /></div>
    <div class="skel-col"><${Bone} w="40%" /><${List} n=${9} /></div></div><//>` },
  color: { head: [90, 90, 180], body: () => html`<div class="skel-btns skel-sweep skel-bare"><${Btn} w=${340} /></div><${SkCard}><${Lines} n=${2} /><//>
    <div class="cols c75"><${SkCard} title=${80} extra=${230}><${Pic} h=${300} /><//>
    <div class="stack skel-stack"><${SkCard} title=${100}><${Btns} ws=${[110, 110, 100]} /><${Line} w="70%" /><//><${SkCard} title=${70}><${Form} n=${6} /><//></div></div>` },
  themes: { body: () => html`<${SkCard} title=${120}><${List} n=${5} /><//><${SkCard} title=${150}><${Form} n=${3} /><//>` },
  playstats: { head: [110], body: () => html`<${SkCard}><${Line} w="60%" /><//><${SkCard} title=${70}><${List} n=${4} /><//><div class="cols"><${SkCard} title=${60}><${List} n=${10} /><//><${SkCard} title=${110}><${Pic} h=${190} /><${Pic} h=${190} /><//></div>` },
  retheme: { head: [120], sub: "How much of the game this project has replaced, and what is left. Click a number to see those rows.",
    body: () => html`<${SkCard}><${Line} w="60%" /><${Line} w="40%" /><//><${SkCard} title="By kind"><${List} n=${6} /><//><${SkCard} title=${80}><${List} n=${8} /><//>` },
  modes: { body: () => html`<div class="skel-split skel-fill" style="--skel-split:236px minmax(0, 1fr)">
    <${SkCard} title=${60} extra=${104}><${List} n=${8} /><//><${ModeBones} /></div>
    <${SkCard}><${Box} /><${Btns} ws=${[80, 260, 130, 100]} /><//>` },
  defaults: { head: [130], body: () => html`<${SkCard}><${Line} w="50%" /><${Box} w="60%" /><//><${SkCard} title=${80} fill><${Form} n=${9} /><//>` },
  vmodes: { head: [150, 120], body: () => html`<div class="cols side"><${SkCard} title=${90}><${List} n=${7} /><//><${SkCard} title=${160}><${Pic} h=${220} /><${Form} n=${4} /><//></div>` },
  playopts: { body: () => html`<${SkCard}><${Lines} n=${2} /><//><${Cards} n=${6} /><${Cards} n=${2} cols=${2} lines=${4} />` },
  network: { body: () => html`<${Cards} n=${2} /><${Cards} n=${3} />` },
  plugins: { body: () => html`<${SkCard} title=${170}><${Lines} n=${3} />
    <div class="cols c75"><div class="skel-col"><${Form} n=${2} /><${Btns} ws=${[130, 130]} /></div><div class="skel-col"><${Lines} n=${5} /></div></div><${Lines} n=${6} from=${3} /><//>` },
  attractmenu: { body: STACK(1, 2, 1, 3) },
  svcmenu: MENU,
  jjpmenu: MENU,
  pagemenu: MENU,
  titlemenu: MENU,
  titleopts: { body: () => html`<${SkCard}><${Lines} n=${2} /><//><${Cards} n=${8} cols=${2} />` },
  attract: { head: [110, 150], body: () => html`<div class="skel-split skel-fill" style="--skel-split:minmax(0, 7fr) minmax(0, 5fr)">
    <${SkCard} title=${140}><${List} n=${10} /><//><${SkCard} title=${120}><${Pic} h=${200} /><${Form} n=${4} /><//></div>` },
  lights: { head: [110, 150], body: () => html`<div class="skel-split skel-fill" style="--skel-split:minmax(180px, 240px) minmax(200px, 300px) minmax(0, 1fr)">
    <${SkCard} title=${70}><${List} n=${7} /><//><${SkCard} title=${90}><${Pic} h=${260} /><${Lines} n=${2} /><//><${SkCard} title=${120}><${Form} n=${7} /><//></div>` },
  write: { head: [190, 90, 160], body: () => html`<div class="skel-split skel-fill" style="--skel-split:minmax(0, 5fr) minmax(0, 7fr)">
    <${SkCard} title=${90} extra=${210}><${Form} n=${5} /><${Lines} n=${4} /><${Btns} ws=${[150, 120]} /><//>
    <${SkCard} title=${110} extra=${90} flush fill><${SkTable} n=${14} cols=${[T("minmax(0,1fr)"), T("80px"), T("180px")]} /><//></div>` },
  multiboot: { head: [90, 80, 120, 130], body: () => html`<div class="skel-split skel-fill" style="--skel-split:minmax(0, 4fr) minmax(0, 5fr)">
    <${SkCard} title=${90}><${Pic} h=${290} /><${Btns} ws=${[220]} /><${Form} n=${4} /><//>
    <div class="stack skel-stack"><${SkCard} title=${140} extra=${130} flush><${SkTable} n=${4} cols=${[THUMB, T("minmax(0,1fr)"), T("80px"), T("80px")]} /><//>
      <${SkCard} title=${50}><${Form} n=${3} /><${Btns} ws=${[150, 130]} /><//></div></div>` },
  testcard: { body: STACK(4, 2) },
  modpack: { body: () => html`<div class="skel-lines skel-sweep skel-bare"><${Line} w="42%" /></div><${Cards} n=${2} cols=${2} lines=${4} /><${SkCard} title=${200}><${Lines} n=${2} /><${Form} n=${2} /><//>` },
  partitions: { body: () => html`<${SkCard}><${Form} n=${2} /><//><div class="skel-split skel-fill" style="--skel-split:minmax(0, 2fr) minmax(0, 1fr)">
    <${SkCard} flush fill foot=${html`<${Btns} ws=${[140, 170, 160]} />`}><${SkTable} cols=${[T("minmax(0,1fr)"), T("70px"), T("150px"), T("90px")]} /><//>
    <${SkCard} title=${70}><${Pic} h=${200} /><//></div>` },
  compare: { body: () => html`<${SkCard} foot=${html`<${Btns} ws=${[100, 110, 110]} />`}><${Form} n=${2} /><//>
    <${SkCard} title=${60} flush fill><${SkTable} cols=${[T("180px"), T("minmax(0,1fr)")]} /><//>` },
  emulate: EMU, emulate_jjp: EMU, emulate_spike1: EMU, emulate_ap: EMU, emulate_bof: EMU, emulate_dp: EMU, emulate_sam: EMU, emulate_spooky: EMU, emulate_pb: EMU, emulate_cgc: EMU, emulate_pedretti: EMU, emulate_pinball2000: EMU,
  key_server: { body: STACK(2, 1, 3) },
  vpx: { head: [130, 120, 120], body: () => html`<${SkCard}><${Lines} n=${2} /><//><${SkCard} title=${70}><${Form} n=${3} /><${List} n=${4} /><//>
    <${SkCard} title=${90} flush><${SkTable} n=${6} cols=${[T("minmax(0,1.6fr)"), T("120px"), T("120px"), T("120px"), T("60px"), T("90px")]} /><//>` },
};

// the Modes tab's own two halves: its real list heading stays up while the card is read
export const ListBones = ({ n = 8 }) => html`<div class="skel-col skel-sweep" aria-hidden="true"><${List} n=${n} /></div>`;
export const ModeBones = () => html`<${SkCard} title=${170} extra=${120} fill wide><${Form} n=${3} /><${Cards} n=${3} lines=${3} /><${Form} n=${3} /><//>`;

// The page while the tab's code loads.
export function TabSkeleton({ ns, title }) {
  const s = SHAPES[ns] || { body: STACK(3, 3) };
  return html`<div class="page skel-page" data-tab-loading data-skel=${ns} role="status" aria-label="Loading">
    <${Head} title=${title} sub=${s.sub} actions=${s.head} under=${s.under} lines=${s.lines} />${s.body()}</div>`;
}

// a form being read, inside its own card
export const SkelForm = ({ text, n = 9 }) => html`<div class="skel-col skel-sweep"><div class="skel-text" role="status">${text}</div><${Form} n=${n} /></div>`;

// The page under the tab's real heading while its data is read; text says what is being read.
export function SkelBody({ ns, text }) {
  return html`<div class="skel-text" role="status">${text}</div>${SHAPES[ns].body()}`;
}
