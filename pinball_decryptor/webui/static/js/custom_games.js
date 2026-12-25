// Showcase (PAD-2287, webui/shellx_games.py): the games people made.  A
// shelf like a game library's: covers, one picked game large on top with its
// buttons, and the games creators asked to be listed below it.  A listed game
// opens its creator's own web page; PAD downloads no game.
//
// A game with no picture gets a cover in dots: the small dot-matrix picture
// that came inside its image, else its title.

import { html, useEffect, useRef, useState, Icon, Button, Check, Modal, cx, mediaUrl, tip } from "./core/ui.js";
import { MoveList } from "./core/movelist.js";
import { useNs } from "./core/store.js";
import { call } from "./core/rpc.js";
import { registerDialog, openDialog } from "./core/dialogs.js";
import { GLYPHS } from "./core/dmd.js";

const SHADES = ["#2a1405", "#7a3a08", "#cf6a12", "#ffa733"];
const CW = 96, CH = 54;                      // a title cover's dots

// The title in dots: up to four lines, or null when it has a letter the
// display's alphabet has not.
function titleDots(title) {
  const text = title.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toUpperCase().replace(/[’']/g, "");
  const words = text.split(/\s+/).filter(Boolean);
  if (!words.length || [...words.join("")].some((c) => !GLYPHS[c])) return null;
  const lines = [""];
  for (const w of words) {
    const last = lines[lines.length - 1];
    if (last && (last + " " + w).length > 14) lines.push(w.slice(0, 15));
    else lines[lines.length - 1] = (last ? last + " " : "") + w.slice(0, 15);
  }
  const show = lines.slice(0, 4), g = new Uint8Array(CW * CH);
  let y = Math.round((CH - (show.length * 10 - 3)) / 2);
  for (const line of show) {
    let x = Math.round((CW - (line.length * 6 - 1)) / 2);
    for (const c of line) {
      for (let r = 0; r < 7; r++) {
        const row = parseInt(GLYPHS[c].substr(r * 2, 2), 16);
        for (let b = 0; b < 5; b++) if (row & (0x10 >> b)) g[(y + r) * CW + x + b] = 3;
      }
      x += 6;
    }
    y += 10;
  }
  for (let x = 3; x < CW - 3; x++) { g[3 * CW + x] = 1; g[(CH - 4) * CW + x] = 1; }
  return { w: CW, h: CH, at: g };
}

function pictureDots(d) {
  if (!d || !(d.w > 0 && d.w <= 64) || !(d.h > 0 && d.h <= 36) || typeof d.bits !== "string") return null;
  const g = new Uint8Array(d.w * d.h);
  for (let i = 0; i < g.length; i++) g[i] = (parseInt(d.bits.substr((i >> 2) * 2, 2), 16) >> (6 - 2 * (i & 3))) & 3;
  return { w: d.w, h: d.h, at: g };
}

function DotCover({ g }) {
  const ref = useRef(null);
  const dots = pictureDots(g.dots) || titleDots(g.title);
  useEffect(() => {
    const c = ref.current;
    if (!c || !dots) return;
    const s = Math.max(4, Math.floor(768 / dots.w)), x = c.getContext("2d");
    c.width = dots.w * s; c.height = dots.h * s;
    x.fillStyle = "#0b0603";
    x.fillRect(0, 0, c.width, c.height);
    for (let i = 0; i < dots.at.length; i++) {
      x.fillStyle = SHADES[dots.at[i]];
      x.beginPath();
      x.arc((i % dots.w + .5) * s, (Math.floor(i / dots.w) + .5) * s, s * .4, 0, 7);
      x.fill();
    }
  }, [g.id, g.title, g.dots && g.dots.bits]);
  return dots ? html`<canvas ref=${ref} aria-hidden="true"></canvas>`
    : html`<span class="cg-plain notr">${g.title}</span>`;
}

function Cover({ g }) {
  return html`<span class="cg-cover">${g.picture ? html`<img src=${mediaUrl(g.picture)} alt="" />` : html`<${DotCover} g=${g} />`}</span>`;
}

function hostOf(url) {
  try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return ""; }
}

function Tile({ g, on, pick }) {
  return html`<button type="button" class=${cx("cg-tile", on && "on")} aria-pressed=${on ? "true" : "false"} onClick=${() => pick(g.id)}>
    <${Cover} g=${g} />
    <span class="cg-name notr">${g.title}</span>
    <span class="muted small notr cg-by">${g.creator}</span>
  </button>`;
}

function Hero({ g, listed }) {
  const page = g.page ? html`<${Button} icon="external" kind=${listed ? "primary" : undefined} onClick=${() => call("shellx.games_page", g.id)}
      title=${"Opens " + g.page + " in your browser."}>${"Open its page (" + hostOf(g.page) + ")"}<//>` : null;
  return html`<section class="cg-hero" aria-label=${g.title}>
    <${Cover} g=${g} />
    <div class="cg-facts">
      <h2 class="h2 notr">${g.title}</h2>
      <div class="dim"><span class="notr">${g.creator}</span>${g.version ? html` · <span class="notr">${"v" + g.version.replace(/^v/i, "")}</span>` : null}
        ${g.mine ? html` · <span>Made by you</span>` : null}</div>
      ${g.maker || g.base ? html`<div class="small muted notr">${[g.maker, g.base].filter(Boolean).join(" · ")}</div>` : null}
      ${g.about ? html`<p class="cg-about notr">${g.about}</p>` : null}
      <div class="row wrap cg-acts">
        ${g.flash ? html`<${Button} kind="primary" icon="sd" onClick=${() => call("shellx.games_flash", g.id)} title="Opens the window that writes this game's image to an SD card.">Write to SD card<//>` : null}
        ${g.emulate ? html`<${Button} icon="play" onClick=${() => call("shellx.games_emulate", g.id)} title="Opens the Emulate tab with this game picked.">Emulate<//>` : null}
        ${page}
        ${listed ? null : html`
          ${g.here ? html`<${Button} icon="folder" onClick=${() => call("shellx.games_show", g.id)}>Show in folder<//>`
            : html`<${Button} icon="folder" onClick=${() => call("shellx.games_find_image", g.id)} title="Pick this game's image on this PC, so you can write it to a card from here.">Find its image…<//>`}
          ${g.mine ? html`<${Button} icon="edit" onClick=${() => openDialog("game_register", { id: g.id })}>Edit…<//>
            <${Button} icon="discord" onClick=${() => openDialog("game_share", { id: g.id })} title="Gives you a post to paste and a small file to attach.">Share on Discord…<//>` : null}
          <${Button} kind="ghost" icon="trash" onClick=${() => call("shellx.games_remove", g.id)} title="Takes the game off this page. The image stays where it is.">Remove<//>`}
      </div>
      ${listed || g.here ? null : html`<div class="small muted">Its image is not on this PC, or it was moved.</div>`}
    </div>
  </section>`;
}

export function CustomGames({ useSheetClose }) {
  const s = (useNs("shellx").games) || {};
  const rows = s.rows || [], shared = s.shared || [];
  const [pick, setPick] = useState("");
  const close = () => call("shellx.games_close");
  useSheetClose(close);
  const mine = rows.find((g) => g.id === pick), pub = shared.find((g) => g.id === pick);
  const cur = mine || pub || rows[0] || shared[0];
  const listed = !!cur && !rows.includes(cur);
  const choose = (id) => {
    setPick(id);
    const h = document.querySelector(".cg .cg-hero");
    if (h) h.scrollIntoView({ block: "nearest" });
  };
  return html`<div class="picker sx-sheet-wrap cg"><div class="inner sx-sheet" role="region" aria-label="Showcase">
    <div class="row" style="align-items:flex-start;gap:12px">
      <div class="grow"><h1 class="h1">Showcase</h1>
        <p class="dim cg-intro">Games people made with new art, sound and rules. A game someone sends you shows up here when you open its image in PAD.</p></div>
      <${Button} icon="plus" onClick=${() => call("shellx.games_add")} title="Pick an image or a .padgame file someone sent you.">Add a game…<//>
      <${Button} kind="primary" icon="flag" onClick=${() => openDialog("game_register", {})} title="Give your finished game a title, a picture and a page, so people see it here when they get it.">Register your game…<//>
      <button type="button" class="btn ghost icon sx-sheet-x" onClick=${close} ...${tip("Close (Esc)")} aria-label="Close"><${Icon} name="x" /></button>
    </div>
    ${cur ? html`<${Hero} key=${cur.id} g=${cur} listed=${listed} />` : null}
    <section><h2 class="h3">Your games</h2>
      ${rows.length ? html`<${MoveList} class="cg-grid">${rows.map((g) => html`<${Tile} key=${g.id} g=${g} on=${cur === g} pick=${choose} />`)}<//>`
        : html`<p class="muted cg-none">None yet. Open an image someone registered, or add its .padgame file.</p>`}
    </section>
    <section><div class="row" style="gap:10px"><h2 class="h3 grow">Shared by creators</h2>
        <${Button} kind="ghost" size="sm" icon="refresh" disabled=${!!s.reading} onClick=${() => call("shellx.games_refresh")}>${s.reading ? "Reading…" : "Refresh"}<//></div>
      <p class="small muted cg-none">Each one opens its creator's own web page. PAD does not host or download games, and lists one only when its creator asks.</p>
      ${s.note ? html`<p class="note">${s.note}</p>` : null}
      ${shared.length ? html`<${MoveList} class="cg-grid">${shared.map((g) => html`<${Tile} key=${g.id} g=${g} on=${cur === g} pick=${choose} />`)}<//>`
        : html`<div class="row wrap cg-none" style="gap:10px"><span class="muted">No games are listed yet. Made one? Register it, then share it on our Discord.</span>
            <${Button} size="sm" icon="discord" onClick=${() => call("shellx.open_discord_games")}
              title="Opens the custom-code-list channel in the Discord app, or in your browser if the app is not installed.">Open Discord<//></div>`}
    </section>
  </div></div>`;
}

// ------------------------------------------------------------- Register
function Line({ id, label, v, set, k, most, hint, area, holder }) {
  const p = { id: "cg-" + id, class: area ? "area" : undefined, value: v[k] || "", maxlength: most, placeholder: holder || "",
    onInput: (e) => set({ ...v, [k]: e.target.value }) };
  return html`<div class="cg-line"><label class="lbl" for=${"cg-" + id}>${label}</label>
    ${area ? html`<textarea rows="3" ...${p}></textarea>` : html`<div class="field"><input type="text" ...${p} /></div>`}
    ${hint ? html`<div class="small muted">${hint}</div>` : null}</div>`;
}

function RegisterDialog({ close, id }) {
  const [v, setV] = useState(null);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(null);
  useEffect(() => { call("shellx.games_form", id || "").then((r) => r && setV(r)); }, []);
  if (!v) return null;
  const save = async () => {
    setBusy(true); setErr("");
    const r = await call("shellx.games_save", v);
    setBusy(false);
    if (r && r.ok) setDone(r);
    else if (r) setErr(r.error);
  };
  if (done) return html`<${Modal} title="Game registered" onClose=${close}
      footer=${html`<${Button} icon="discord" onClick=${() => { close(); openDialog("game_share", { id: done.id }); }}>Share on Discord…<//><${Button} kind="primary" onClick=${close}>Done<//>`}>
      <p class="sx-p">${done.note}</p><p class="sx-p">Anyone who opens it in PAD sees your game in their Showcase.</p><//>`;
  const pickImage = async () => {
    const r = await call("shellx.games_pick_image");
    if (r) setV({ ...v, image: r.image, maker: r.maker || v.maker, era: r.maker ? r.era : v.era, base: v.base || r.base || "" });
  };
  const pickPicture = async () => {
    const p = await call("shellx.games_pick_picture");
    if (p) setV({ ...v, picture: p });
  };
  const ready = (v.title || "").trim() && (v.creator || "").trim() && (v.image || v.in_project);
  return html`<${Modal} title=${v.id ? "Edit your game" : "Register your game"} wide sticky cls="cg-reg" onClose=${close}
    footer=${html`<${Button} onClick=${close}>Cancel<//><${Button} kind="primary" disabled=${!ready || busy} onClick=${save}>${v.id ? "Save" : "Register"}<//>`}>
    <p class="sx-p">PAD puts these details on your game. Whoever opens it in PAD then sees it in their Showcase. Nothing is uploaded.</p>
    <div class="cg-form">
      <div class="cg-side"><${Cover} g=${{ id: v.id || "new", title: v.title || "Your game", picture: v.picture }} />
        <div class="row wrap" style="gap:6px"><${Button} size="sm" onClick=${pickPicture}>Pick a picture…<//>
          ${v.picture ? html`<${Button} size="sm" kind="ghost" onClick=${() => setV({ ...v, picture: "" })}>No picture<//>` : null}</div></div>
      <div class="cg-lines">
        <div class="cg-two"><${Line} id="title" label="Title" k="title" most="80" v=${v} set=${setV} />
          <${Line} id="version" label="Version" k="version" most="20" v=${v} set=${setV} holder="1.0" /></div>
        <div class="cg-two even"><${Line} id="creator" label="Your name" k="creator" most="60" v=${v} set=${setV} />
          <${Line} id="base" label="Runs on" k="base" most="120" v=${v} set=${setV} holder="Game and model" /></div>
        <${Line} id="about" label="About" k="about" most="600" area v=${v} set=${setV} />
        <${Line} id="page" label="Web page" k="page" most="300" v=${v} set=${setV} holder="https://"
          hint="Optional. Your game's Pinside topic, Discord post or website, not a download link." />
      </div>
    </div>
    <div class="cg-line"><label class="lbl" for="cg-image">Finished image</label>
      <div class="row" style="gap:8px"><div class="field ro mono grow"><input id="cg-image" type="text" readonly value=${v.image || ""} placeholder="None picked" /></div>
        <${Button} onClick=${pickImage}>Browse…<//></div></div>
    ${v.project ? html`<${Check} checked=${v.in_project} onChange=${(x) => setV({ ...v, in_project: x })}
        label=${"Name every build of " + v.project} />` : null}
    <p class="small muted">Before you share an image, build it with "Build for sharing" ticked on the Network tab. It leaves out your Wi-Fi and remote access.</p>
    ${err ? html`<p class="err-ink" role="alert">${err}</p>` : null}
  <//>`;
}
registerDialog("game_register", RegisterDialog);

// ---------------------------------------------------------------- Share
function ShareDialog({ close, id }) {
  const [r, setR] = useState(null);
  const [copied, setCopied] = useState(false);
  useEffect(() => { call("shellx.games_share", id).then((x) => (x ? setR(x) : close())); }, []);
  if (!r) return null;
  return html`<${Modal} title=${"Share " + r.title} wide cls="cg-share" onClose=${close}
    footer=${html`<${Button} kind="primary" onClick=${close}>Done<//>`}>
    <ol class="cg-steps">
      <li><b>Copy this post.</b>
        <textarea class="area" rows="6" value=${r.text} onInput=${(e) => { setR({ ...r, text: e.target.value }); setCopied(false); }} aria-label="Post"></textarea>
        <${Button} size="sm" icon="copy" onClick=${() => { call("shellx.games_copy", r.text); setCopied(true); }}>${copied ? "Copied" : "Copy"}<//></li>
      <li><b>Paste it in the custom-code-list channel of our Discord.</b>
        <${Button} size="sm" icon="discord" onClick=${() => call("shellx.open_discord_games")}
              title="Opens the custom-code-list channel in the Discord app, or in your browser if the app is not installed.">Open Discord<//></li>
      <li><b>Attach this small file to the post.</b> It holds the details and the picture, not the game.
        <div class="mono small cg-file">${r.file}</div>
        <${Button} size="sm" icon="folder" onClick=${() => call("shellx.games_reveal", id)}>Show in folder<//></li>
    </ol>
    <p class="small muted">Want it under "Shared by creators" in everyone's PAD? Say so in the post, and give the game a web page.</p>
  <//>`;
}
registerDialog("game_share", ShareDialog);
