// Project > Translite (service ns "shellx", key "translite"; webui/shellx_translite.py): the backbox art at the glass's size.
import { html, useEffect, useState, Button, Check, Field, Note, Seg, Select, Spinner, tip, mediaUrl } from "./core/ui.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog } from "./core/dialogs.js";
import { FloatWin, useSingleton } from "./shellx_dialogs.js";
import { Line, Lines, PictureGrid, Slide, shown } from "./shellx_apron.js";
import { MakePicture } from "./tabs/make_picture.js";

const T = {
  cabinet: "Sets the size of the glass in the backbox.",
  size: "The width and height of the glass itself, not of the part you can see.",
  opening: "Leaves the part over the screen without any print. On by default for Jersey Jack.",
  openW: "The width of the part the screen shows through.",
  openH: "The height of the part the screen shows through.",
  openLeft: "How far the opening is from the left edge of the glass.",
  openBottom: "How far the opening is from the bottom edge of the glass.",
  project: "Shows the pictures in this project. Your replacements come first.",
  browse: "Picks a picture file on this PC. The project keeps its own copy.",
  make: "Paints pictures from your description, on this PC.",
  clear: "Takes the picture away and prints a plain color.",
  noLogo: "Takes the logo away.",
  zoom: "Makes the picture larger, so less of it shows.",
  across: "Moves it left or right.",
  down: "Moves it up or down.",
  dark: "Darkens the picture so the title is easier to read.",
  color: "The color of the translite when it has no picture.",
  logo: "Shows the pictures in this project. A picture with a see-through background works best.",
  logoSize: "How wide the logo is.",
  title: "The words on the translite. Leave it empty when your picture or logo has them already.",
  font: "Any font installed on this PC.",
  titleSize: "How tall the letters are.",
  ink: "The color of the letters.",
  edge: "The color of the line around the letters.",
  outline: "How thick the line around the letters is. All the way left is none.",
  marks: "Adds the marks the print shop cuts along, and picture past the cut line. Off: the page is exactly the glass, with nothing around it. On by default.",
  bleed: "How far the picture goes past the cut line, so no white edge shows. Print shops often ask for 1/8 or 1/4 in.",
  sharpen: "Makes the picture 4 times as wide and high on this PC's graphics card, and fills in fine detail.",
  unsharpen: "Goes back to the picture as it was before sharpening.",
  save: "Saves a PDF at the real size of the glass, to send to a print shop.",
};

const set = (part, key) => (v) => call("shellx.translite_set", part, key, v);

function Color({ part, k, value, title, label }) {
  return html`<input type="color" class="sxa-color" value=${value} aria-label=${label} ...${tip(title)} onChange=${(e) => set(part, k)(e.target.value)} />`;
}

function Place({ part, d }) {
  return html`<${Slide} label="Left to right" title=${T.across} value=${d.x} max="100" onSend=${set(part, "x")} />
    <${Slide} label="Top to bottom" title=${T.down} value=${d.y} max="100" onSend=${set(part, "y")} />`;
}

function Glass({ st }) {
  const { size, unit, cabinet } = st.data;
  const cab = st.cabinets.find((c) => c.key === (cabinet || st.known)), now = size || (cab ? [cab.w, cab.h] : null);
  const [own, setOwn] = useState(false), [w, setW] = useState(null), [h, setH] = useState(null);
  const typed = !!size || own || !cab;
  const vw = w === null ? (now ? shown(now[0], unit) : "") : w, vh = h === null ? (now ? shown(now[1], unit) : "") : h;
  const forget = () => { setW(null); setH(null); };
  const send = () => { if ((w !== null || h !== null) && vw.trim() && vh.trim()) call("shellx.translite_size", vw, vh, unit).then((ok) => { if (ok) forget(); }); };
  const pick = (k) => { forget(); setOwn(k === "own"); call("shellx.translite_cabinet", k); };
  return html`<div class="sxa-look sxt-first"><div class="h3">Glass size</div>
    <${Select} value=${typed ? "own" : cab.key} label="Cabinet" title=${T.cabinet} onChange=${pick}
      options=${[...st.cabinets.map((c) => ({ value: c.key, label: c.label })), { value: "own", label: "My own size" }]} />
    <div class="row sxa-btns">
      ${typed ? html`<${Field} value=${vw} onChange=${setW} onCommit=${send} width=${84} title=${T.size} placeholder="Width" label="Width" />
        <span class="muted">×</span><${Field} value=${vh} onChange=${setH} onCommit=${send} width=${84} title=${T.size} placeholder="Height" label="Height" />` : null}
      <${Seg} value=${unit} options=${[{ value: "in", label: "in" }, { value: "mm", label: "mm" }]} onChange=${(u) => { forget(); set("", "unit")(u); }} /></div>
    ${st.sized ? html`<${Note} kind="err">${st.sized}<//>` : null}
    ${typed ? html`<p class="muted small sxa-p">${st.known ? "Measure the glass from your machine and type its width and height."
        : `There is no known glass size for ${st.maker}. Measure the glass from your machine and type its width and height.`}</p>`
      : html`<p class="muted small sxa-p">${`${cab.words}, ${cab.source}. Measure your own glass before you pay for a print.`}${cab.note ? html` <span>${cab.note}</span>` : null}</p>`}
  </div>`;
}

function Opening({ st }) {
  const o = st.opening, { unit } = st.data;
  const [typed, setTyped] = useState({});
  const cab = st.cabinets.find((c) => c.key === (st.data.cabinet || st.known));
  const own = !!st.data.opening, at = (k) => (k in typed ? typed[k] : o ? shown(o[k], unit) : "");
  useEffect(() => setTyped({}), [unit, st.data.cabinet, !!o]);
  const send = () => { if (Object.keys(typed).length) call("shellx.translite_opening_size", at("w"), at("h"), at("left"), at("bottom"), unit).then((ok) => { if (ok) setTyped({}); }); };
  const box = (k, label, title) => html`<span class="lbl nw" ...${tip(title)}>${label}</span>
    <${Field} value=${at(k)} onChange=${(v) => setTyped((t) => ({ ...t, [k]: v }))} onCommit=${send} width=${84} suffix=${unit} title=${title} label=${label} />`;
  return html`<div class="sxa-look"><div class="h3">Screen opening</div>
    <${Check} checked=${!!o} label="Leave an opening for the screen" title=${T.opening} onChange=${(v) => call("shellx.translite_opening", v)} />
    ${o ? html`<div class="sxa-form">${box("w", "Opening width", T.openW)}${box("h", "Opening height", T.openH)}
        ${box("left", "From the left", T.openLeft)}${box("bottom", "From the bottom", T.openBottom)}</div>` : null}
    ${st.holed ? html`<${Note} kind="err">${st.holed}<//>` : o && !o.fits ? html`<${Note} kind="warn">The opening goes past the edge of this glass, so it is left out. Type its size again.<//>` : null}
    ${o ? html`<p class="muted small sxa-p">${!own && cab && cab.opening ? "Measured from a photo of The Hobbit's backglass. Other games can differ, so measure yours before you pay for a print."
      : "Measure the opening on your machine's glass."}</p>` : null}
    ${o && st.info && st.info.covered ? html`<${Note} kind="warn">The opening leaves no room for a title or a logo.<//>` : null}</div>`;
}

function Picture({ st }) {
  const p = st.data.picture, info = st.info || {}, busy = !!st.sharp;
  return html`<div class="sxa-look"><div class="h3">Picture</div>
    <div class="row sxa-btns">
      <${Button} title=${T.project} disabled=${busy} onClick=${() => call("shellx.translite_pictures", "picture", "")}>Project pictures…<//>
      <${Button} title=${T.browse} disabled=${busy} onClick=${() => call("shellx.translite_browse", "picture")}>Browse…<//>
      ${st.can_make ? html`<${Button} icon="image" title=${T.make} disabled=${busy || !st.info} onClick=${() => call("shellx.translite_make")}>Make a picture…<//>` : null}
      ${p.file ? html`<${Button} kind="ghost" title=${T.clear} disabled=${busy} onClick=${() => call("shellx.translite_remove", "picture")}>Remove<//>` : null}</div>
    ${(info.gone || []).includes("picture") ? html`<${Note} kind="warn">The picture is no longer in the project. Pick it again.<//>` : null}
    ${p.file && info.low ? html`<${Note} kind="warn">${`Too small to print sharp: ${info.dpi} dots per inch at this size. Print shops ask for 150 or more. That takes a picture of ${info.need} pixels.`}<//>` : null}
    ${busy ? html`<div class="row small sxa-wait"><${Spinner} /><span class="grow">${st.sharp.text}</span>
        <${Button} size="sm" onClick=${() => call("shellx.translite_sharpen_stop")}>Stop<//></div>`
      : info.sharpens && st.can_sharpen ? html`<div class="row sxa-btns"><${Button} title=${T.sharpen} onClick=${() => call("shellx.translite_sharpen")}>Sharpen the picture<//></div>`
      : p.original ? html`<div class="row sxa-btns small"><span class="muted">The picture was sharpened.</span>
        <${Button} size="sm" kind="ghost" title=${T.unsharpen} onClick=${() => call("shellx.translite_unsharpen")}>Undo<//></div>` : null}
    <div class="sxa-form">
      ${p.file ? html`<${Slide} label="Zoom" title=${T.zoom} value=${p.zoom} min="100" max="400" onSend=${set("picture", "zoom")} />
        <${Place} part="picture" d=${p} />
        <${Slide} label="Darken" title=${T.dark} value=${p.dark} max="80" onSend=${set("picture", "dark")} />`
      : html`<span class="lbl nw" ...${tip(T.color)}>Color</span><${Color} part="picture" k="color" value=${p.color} label="Background color" />`}
    </div></div>`;
}

function Logo({ st }) {
  const l = st.data.logo, info = st.info || {};
  return html`<div class="sxa-look"><div class="h3">Logo</div>
    <div class="row sxa-btns">
      <${Button} title=${T.logo} onClick=${() => call("shellx.translite_pictures", "logo", "")}>Project pictures…<//>
      <${Button} title=${T.browse} onClick=${() => call("shellx.translite_browse", "logo")}>Browse…<//>
      ${l.file ? html`<${Button} kind="ghost" title=${T.noLogo} onClick=${() => call("shellx.translite_remove", "logo")}>Remove<//>` : null}</div>
    ${(info.gone || []).includes("logo") ? html`<${Note} kind="warn">The logo is no longer in the project. Pick it again.<//>` : null}
    ${l.file && info.logo_low ? html`<${Note} kind="warn">${`The logo is too small to print sharp: ${info.logo_dpi} dots per inch. Print shops ask for 150 or more. Make it smaller, or use a larger file.`}<//>` : null}
    ${l.file ? html`<div class="sxa-form"><${Slide} label="Size" title=${T.logoSize} value=${l.size} min="5" max="100" onSend=${set("logo", "size")} />
      <${Place} part="logo" d=${l} /></div>` : null}</div>`;
}

function Title({ st }) {
  const t = st.data.title, info = st.info || {};
  const fonts = t.font && !st.fonts.includes(t.font) ? [t.font, ...st.fonts] : st.fonts;
  return html`<div class="sxa-look"><div class="h3">Title</div>
    <${Lines} value=${t.text} label="Title" title=${T.title} onSend=${set("title", "text")} placeholder="For example, the name of your retheme" rows=${2} />
    ${t.text ? html`<div class="sxa-form">
      <span class="lbl nw" ...${tip(T.font)}>Font</span>
      <${Select} value=${t.font} label="Font" title=${T.font} onChange=${set("title", "font")} options=${[{ value: "", label: "Plain" }, ...fonts]} />
      <${Slide} label="Size" title=${T.titleSize} value=${t.size} min="3" max="60" onSend=${set("title", "size")} />
      <${Place} part="title" d=${t} />
      <${Slide} label="Outline" title=${T.outline} value=${t.outline} max="15" onSend=${set("title", "outline")} />
      <span class="lbl nw">Colors</span>
      <span class="row sxa-btns"><${Color} part="title" k="color" value=${t.color} title=${T.ink} label="Letter color" />
        ${t.outline ? html`<${Color} part="title" k="edge" value=${t.edge} title=${T.edge} label="Outline color" />` : null}</span></div>` : null}
    ${info.smaller ? html`<p class="small sxa-p">The title was made smaller so it fits.</p>` : null}
    ${info.font_gone ? html`<${Note} kind="warn">${`The font ${t.font} is not on this PC, so a plain one is used.`}<//>` : null}
    ${info.lost ? html`<${Note} kind="warn">${`Some letters can't be printed in this font: ${info.lost}`}<//>` : null}</div>`;
}

function Print({ st }) {
  const { marks, bleed, unit } = st.data;
  const [b, setB] = useState(null);
  const send = () => { if (b !== null && b.trim()) call("shellx.translite_bleed", b, unit).then((ok) => { if (ok) setB(null); }); };
  return html`<div class="sxa-look"><div class="h3">For the print shop</div>
    <${Check} checked=${marks} label="Cut marks and bleed" title=${T.marks} onChange=${set("", "marks")} />
    ${marks ? html`<div class="row sxa-btns"><span class="lbl" ...${tip(T.bleed)}>Bleed</span>
      <${Field} value=${b === null ? shown(bleed, unit) : b} onChange=${setB} onCommit=${send} width=${84} suffix=${unit} title=${T.bleed} label="Bleed" /></div>` : null}
    ${st.bled ? html`<${Note} kind="err">${st.bled}<//>` : null}
    ${st.info ? html`<p class="muted small sxa-p">${`The PDF page is ${st.info.page}.`}</p>` : null}</div>`;
}

function TransliteDialog({ close }) {
  const dup = useSingleton("translite", close);
  const sx = useNs("shellx"), images = useNs("images");
  const st = sx.translite;
  useEffect(() => {
    if (dup) return undefined;
    call("shellx.translite_open").then((r) => { if (!r) close(); });
    return () => { call("shellx.translite_close"); };
  }, []);
  if (dup || !st) return null;
  const d = st.data, cab = st.cabinets.find((c) => c.key === (d.cabinet || st.known));
  const size = d.size || (cab ? [cab.w, cab.h] : null), mk = images.mkpic, hole = st.opening;
  const said = st.saving ? "Making the PDF…" : st.saved ? `Saved as ${st.saved}` : "Saved with the project.";
  return html`<${FloatWin} title="Translite" icon="image" onClose=${close} cls="sx-apron"
    footer=${html`<span class="small muted grow" role="status">${said}</span>
      <${Button} kind="primary" icon="download" disabled=${!size || st.saving || !!st.sharp || !!st.error} title=${T.save} onClick=${() => call("shellx.translite_save")}>Save as PDF…<//>
      <${Button} onClick=${close}>Close<//>`}>
    <div class="sxa-body sxt-body">
      <div class="sxa-side">
        ${st.picker ? html`<${PictureGrid} p=${st.picker} onFind=${(v) => call("shellx.translite_pictures", st.picker.part, v)}
            onPick=${(path) => call("shellx.translite_pick", st.picker.part, path)} onBack=${() => call("shellx.translite_pictures_close")} />`
          : html`<${Glass} st=${st} />${size ? html`<${Opening} st=${st} />` : null}<${Picture} st=${st} /><${Logo} st=${st} /><${Title} st=${st} /><${Print} st=${st} />`}
      </div>
      <div class="sxa-view" aria-busy=${st.drawing ? "true" : undefined}>
        ${st.error ? html`<${Note} kind="err">${st.error}<//>` : null}
        <div class="sxt-glass" style=${`--ratio:${size ? size[0] / size[1] : 1.5}`}>
          ${st.pic ? html`<img src=${mediaUrl(st.pic)} alt="The translite" draggable="false" />
              ${hole && hole.fits ? html`<span class="sxt-open" style=${`left:${(100 * hole.left) / size[0]}%;bottom:${(100 * hole.bottom) / size[1]}%;width:${(100 * hole.w) / size[0]}%;height:${(100 * hole.h) / size[1]}%`}>The screen shows here</span>` : null}`
            : html`<span class="muted small">${size ? html`<${Spinner} />` : "Type the size of the glass to see it."}</span>`}</div>
        ${st.info ? html`<div class="small muted sxa-cap"><span>${`Glass ${st.info.glass}`}</span>
          ${st.info.dpi ? html`<span>${`Picture ${st.info.dpi} dots per inch`}</span>` : null}</div>` : null}
      </div>
    </div>
  <//>
  ${mk && mk.open && mk.target === "translite" ? html`<${MakePicture} d=${mk} />` : null}`;
}

registerDialog("translite", TransliteDialog);
