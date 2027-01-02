// Service menu (PAD-1382): the game's operator menu as this card will show it at the machine, with the app's own rows
// where the Write puts them. David: "how does the user edit the service menu? ... a visual render of the service menu
// in our app". The pages come from webui/tabs/svcmenu.py (plugins/stern/service_menu.py, planned exactly as a Write
// plans); here they are drawn the way the machine draws them (Godzilla 1.16, emulator), a row is picked as the
// operator picks one, and stepping MORE SETTINGS turns the row under it into the setting picked, as on the machine.
import { html, useState, useEffect, useRef, PageHead, Card, Button, Check, Note, Empty, Seg, Spinner, Modal, Icon, call, cx, mediaUrl } from "../core/ui.js";
import { SkelBody } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { goTo } from "../core/goto.js";
import { changedPaths, markChanged } from "../core/undomark.js";
import { useSpan, DayDial, WeekGrid } from "../core/schedule_art.js";

// Simon (2026-12-04): "On each setting we need one of those small shortcut icons. On mouse over - 'Take me to this
// settings tab'. On mouse click - jump to the page and on arrival flash ... a red border around the section" - where
// each setting is made: the tab (and Play options page), the section it lands on, and (also) what to flash when that
// section is not shown yet. Game History is made nowhere else.
const GOTO = {
  difficulty: { tab: "playopts", sub: "handicap", sel: ".goto-difficulty" },
  handicap: { tab: "playopts", sub: "handicap", sel: ".goto-handicap" },
  colour_blind: { tab: "playopts", sub: "", sel: ".goto-colour_blind" },
  spoken_scores: { tab: "playopts", sub: "", sel: ".goto-spoken_scores" },
  captions: { tab: "playopts", sub: "", sel: ".goto-captions" },
  caption_words: { tab: "playopts", sub: "", sel: ".goto-captions" },
  caption_size: { tab: "playopts", sub: "", sel: ".goto-captions" },
  caption_place: { tab: "playopts", sub: "", sel: ".goto-captions" },
  caption_color: { tab: "playopts", sub: "", sel: ".goto-captions" },
  caption_back: { tab: "playopts", sub: "", sel: ".goto-captions" },
  prolonged_comp: { tab: "playopts", sub: "", sel: ".goto-prolonged_comp" },
  timed_game: { tab: "playopts", sub: "", sel: ".goto-timed_game" },
  alt_avail: { tab: "playopts", sub: "coop", sel: ".goto-coop-rows", also: ".goto-coop-play" },
  alt_style: { tab: "playopts", sub: "coop", sel: ".goto-coop-rows", also: ".goto-coop-play" },
  alt_pick: { tab: "playopts", sub: "coop", sel: ".goto-coop-rows", also: ".goto-coop-play" },
  coop_play: { tab: "playopts", sub: "coop", sel: ".goto-coop-play" },     // Spike 3's row
  coop_awards: { tab: "playopts", sub: "coop", sel: ".goto-coop-play" },
  coop_pick_time: { tab: "playopts", sub: "coop", sel: ".goto-coop-play" },
  online_coop: { tab: "playopts", sub: "online", sel: ".goto-online-row" },
  image_set: { tab: "themes", sel: ".themes-body" },
  themes: { tab: "themes", sel: ".themes-body" },          // Simon (2026-12-16): the Themes tab
  music_mode: { tab: "audio", sel: ".aud-card" },
  music_gain_1: { tab: "audio", sel: ".aud-card" },
  music_gain_2: { tab: "audio", sel: ".aud-card" },
  music_gain_3: { tab: "audio", sel: ".aud-card" },
  music_gain_4: { tab: "audio", sel: ".aud-card" },
  music_gain_5: { tab: "audio", sel: ".aud-card" },
  music_gain_6: { tab: "audio", sel: ".aud-card" },
  music_gain_7: { tab: "audio", sel: ".aud-card" },
  music_gain_8: { tab: "audio", sel: ".aud-card" },
  audio_profile: { tab: "audio", sel: ".aud-profiles" },
  edition: { tab: "write", sel: ".goto-editions" },
  brightness: { tab: "write", sel: ".goto-picture" },
  saved_progress: { tab: "modes", sel: ".modes-list" },
  video_modes: { tab: "vmodes", sel: ".vm-page" },
  battle_idle: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_menu: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_rounds: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_trounds: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_combo: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_power: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_allies: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_tourney: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_simple: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  battle_helper: { tab: "playopts", sub: "battle", sel: ".goto-battle" },
  boot_show: { tab: "multiboot", sel: ".mb-menu" },
  boot_timer: { tab: "multiboot", sel: ".mb-menu" },
  boot_flip: { tab: "multiboot", sel: ".mb-menu" },
  menu_countdown: { tab: "attractmenu", sel: ".goto-start-menu" },     // Simon (2026-12-14)
  custom_menus: { tab: "attractmenu", sel: ".goto-start-menus" },      // Simon (2026-12-17)
};

function GoTo({ k }) {
  const where = GOTO[k];
  // not disabled (a disabled button shows no tooltip): greyed with aria-disabled, and a click does nothing
  return html`<button type="button" class=${cx("mm-goto", !where && "off")} aria-disabled=${!where}
      title=${where ? "Take me to this setting's tab" : "Only set here, in the service menu"}
      aria-label=${where ? "Take me to this setting's tab" : "Only set here, in the service menu"}
      draggable=${false} onMouseDown=${(e) => e.stopPropagation()}
      onClick=${(e) => { e.stopPropagation(); goTo(where); }}><${Icon} name="external" /></button>`;
}

export const css = true;

// the rows as shown now: the shared value row follows the MORE SETTINGS pick
function shownRows(page, picks) {
  const more = page.rows.find((r) => r.key === "more_select");
  const pick = more ? (picks.more_select ?? 1) : 1;
  return page.rows.map((r) => {
    // Simon (2026-12-02): MORE SETTINGS' help names the setting its number picks (the runtime rewrites it so)
    if (r.key === "more_select" && r.pick_helps && r.pick_helps[pick - 1]) return { ...r, help: r.pick_helps[pick - 1] };
    if (r.shared_value && more && more.options && more.options[pick - 1]) {
      const o = more.options[pick - 1];
      return valueHelp({ ...o, key: "more_value", shared_value: true }, picks);
    }
    return valueHelp(r, picks);
  });
}

// PAD-2846: a row whose help line names the value it is on (the runtime rewrites it as the value changes)
function valueHelp(r, picks) {
  if (!r.value_helps) return r;
  const v = picks[r.shared_value ? r.setting : r.key];
  const line = r.value_helps[r.values.findIndex((x) => (v === undefined ? x.text === r.value : x.v === v))];
  return line ? { ...r, help_shown: line } : r;
}

function valueText(r, picks) {
  if (r.link) return "›";                     // Simon (2026-12-02): a sub-page of Custom Code
  if (!r.ours || !r.values) return r.value;
  const k = r.shared_value ? r.setting : r.key;
  const v = picks[k];
  if (v === undefined) return r.value;
  const hit = r.values.find((x) => x.v === v);
  return hit ? hit.text : r.value;
}

// Simon (2026-12-10): "Currently we cannot alter the service menu helper text. We need to be able to do this ... A
// great way to implement would simply be to click in the text areas on the red screen and be able to alter. This could
// also apply to all other text which is user modifiable" - the help box on the machine screen edits in place: a dashed
// outline and a pencil on what can be changed, a box in the screen's own font, the room the machine has counted
const SETTING_ROWS = new Set(["more_select", "more_value"]);   // lines PAD writes for whichever setting is picked
function textOf(v) { return String(v || "").replace(/[\r\n\t]+/g, " ").replace(/[^\x20-\x7e]/g, ""); }

function InPlace({ text, shown, owned, max, onSave, lock, what, cls, rows = 2, reset }) {
  const [on, setOn] = useState(false);
  const [v, setV] = useState(text || "");
  const [once] = useState({ done: false });         // Esc or Enter closes it once: the blur as it goes saves nothing
  useEffect(() => { if (!on) setV(text || ""); else once.done = false; }, [text, on]);
  if (lock || !onSave) {
    return html`<div class=${cx(cls, lock && "sm-locked")} title=${lock || ""}>${shown != null ? shown : text}</div>`;
  }
  if (!on) {
    return html`<div class=${cx(cls, "sm-editable")} role="button" tabIndex="0" title=${`Click to change the ${what}`}
        onClick=${(e) => { e.stopPropagation(); setOn(true); }}
        onKeyDown=${(e) => { if (e.key === "Enter") { e.preventDefault(); e.stopPropagation(); setOn(true); } }}>
      ${shown != null ? shown : text}<span class="sm-pencil" aria-hidden="true">✎</span>
      ${owned ? html`<span class="sm-edited" title="Changed by you">edited</span>` : null}</div>`;
  }
  const done = (save) => {
    if (once.done) return;
    once.done = true;
    setOn(false);
    const t = v.replace(/ +/g, " ").trim();
    if (save && t !== (text || "").trim()) onSave(t);
  };
  return html`<div class="sm-editing" onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}>
    <textarea class=${cx(cls, "sm-input")} value=${v} maxLength=${max} rows=${rows} autoFocus=${true}
      aria-label=${`The ${what}`} ref=${(el) => { if (el && document.activeElement !== el) { el.focus(); el.select(); } }}
      onInput=${(e) => setV(textOf(e.target.value).slice(0, max))}
      onKeyDown=${(e) => {
        e.stopPropagation();
        if (e.key === "Enter") { e.preventDefault(); done(true); }
        if (e.key === "Escape") { e.preventDefault(); done(false); }
      }}
      onBlur=${() => done(true)} />
    <div class="sm-edit-meta">
      <span class=${cx("sm-count", v.length >= max && "full")} title=${`The machine has room for ${max} characters here`}>${v.length}/${max}</span>
      ${owned && reset ? html`<button type="button" class="sm-reset" title=${reset}
          onMouseDown=${(e) => { e.preventDefault(); once.done = true; setOn(false); onSave(""); }}>Back to PAD's text</button>` : null}
      <span class="sm-keys">Enter saves · Esc cancels</span>
    </div>
  </div>`;
}

// the map's Undo remembers a change made on the screen too, so Ctrl+Z takes back a help line or a name like a move
const mapUndo = { remember: null };
const saving = (fn) => (t) => { if (mapUndo.remember) mapUndo.remember(); return fn(t); };

// what the help box may change for row *r* of a screen: the owner's name and help line for one of the app's settings,
// a folder's help line (its name is changed on the map), or why not
function editsFor(r, ed) {
  if (!r || !ed) return {};
  const lay = ed.lay || {};
  if (r.link != null) {
    const f = (lay.pages || []).find((p) => p.category === r.link);
    if (!f) return { lock: "This folder's line is written by PAD." };
    return { folder: f, help: { text: r.help, owned: !!f.help, max: lay.folder_help_room || 63,
      save: saving((t) => call("svcmenu.set_folder_help", f.id, t)) } };
  }
  if (!r.ours) return { lock: "The game's own text. PAD does not change it." };
  if (SETTING_ROWS.has(r.key)) return { lock: "PAD writes this line itself: it names the setting each number picks." };
  const it = (lay.info || {})[r.key];
  if (!it) return { lock: "PAD writes this line itself." };
  const name = { text: (lay.labels || {})[r.key] || r.caption, owned: !!(lay.names || {})[r.key],
    max: lay.name_max || 16, save: saving((t) => call("svcmenu.set_name", r.key, t)) };
  if (it.empty || it.standin) {
    return { name, lock: "Nothing is set up for this setting yet, so the machine says it does nothing. "
      + "You can change this line once the setting is set up." };
  }
  return { name, help: { text: r.help, owned: !!(lay.helps || {})[r.key], max: lay.help_room || 63,
    save: saving((t) => call("svcmenu.set_help", r.key, t)) } };
}

// the help box of a screen: the row's name and help line, each changed in place where it may be
function HelpBox({ r, now, ed, extra }) {
  const e = editsFor(r, ed);
  return html`<div class="sm-help">
    ${r ? html`
      <${InPlace} cls="sm-help-cap" what="setting's name in the menu" text=${e.name ? e.name.text : r.caption}
        shown=${r.caption} owned=${e.name && e.name.owned} max=${e.name ? e.name.max : 24} rows=${1}
        onSave=${e.name ? e.name.save : null} reset="Use PAD's name again" />
      <${InPlace} cls="sm-help-text" what=${r.link != null ? "help line the menu shows for this folder" : "help line"}
        text=${r.help} shown=${r.help_shown} owned=${e.help && e.help.owned} max=${e.help ? e.help.max : 63}
        onSave=${e.help ? e.help.save : null} lock=${e.help ? null : e.lock || null}
        reset=${r.link != null ? "Use PAD's line again: it names what is in the folder" : "Use PAD's line again"} />
      ${now !== "" && !r.link ? html`<div class="sm-help-vals">Current Value = ${now}<br />Default Value = ${r.default}</div>` : null}`
      : extra || null}
  </div>`;
}

// round 4: the games without a category table (Aerosmith, Venom, TMNT... 22 of 53) have the older dot-matrix menu,
// one adjustment a screen (Aerosmith LE 1.16 in the emulator): "STANDARD ADJUSTMENT #n", the row's caption, its value
function DmdScreen({ page, sel, setSel, picks }) {
  const rows = shownRows(page, picks);
  const cur = rows[sel] || rows[0];
  const now = cur ? valueText(cur, picks) : "";
  return html`<div class="sm-dmd-wrap">
    <div class="sm-dmd" role="img" aria-label=${page.name}>
      <div>${page.label} #${sel + 1}</div>
      <div class="sm-dmd-cap">${(cur && cur.caption || "").toUpperCase()}</div>
      <div class="sm-dmd-val">${(now === "" ? "·" : now).toUpperCase()}</div>
      <div>${now !== "" && now === (cur && cur.default) ? "(INSTALLED/FACTORY DEFAULT)" : "(INSTALLED)"}</div>
    </div>
    <div class="sm-dmd-list" role="listbox" aria-label=${page.name}>
      ${rows.map((r, i) => html`<button type="button" key=${i} role="option" aria-selected=${i === sel}
          ref=${i === sel ? (el) => { if (el) el.scrollIntoView({ block: "nearest" }); } : null}
          class=${cx("sm-dmd-row", i === sel && "on", r.ours && "ours")} onClick=${() => setSel(i)}>
        <span class="muted">#${i + 1}</span> ${r.caption}<span class="sp"></span>${valueText(r, picks)}</button>`)}
    </div>
  </div>`;
}

function Screen({ page, sel, setSel, picks, onOpen, colourOf, ed }) {
  const rows = shownRows(page, picks);
  const cur = rows[sel] || rows[0];
  const now = cur ? valueText(cur, picks) : "";
  return html`<div class="sm-screen" role="listbox" aria-label=${page.name}>
    <div class="sm-title">${page.name}</div>
    <div class="sm-body">
      <div class="sm-rows">
        ${rows.map((r, i) => {
          const val = valueText(r, picks);
          return html`<button type="button" key=${i} role="option" aria-selected=${i === sel}
              class=${cx("sm-row", i === sel && "on", r.ours && "ours", r.link && "link")}
              style=${r.link && colourOf ? { "--pc": colourOf(r.link) } : null}
              onClick=${() => { if (r.link && i === sel && onOpen) onOpen(r.link); else setSel(i); }}>
            <span class="sm-cap">${r.caption}</span>
            <span class=${cx("sm-val", r.ours && val !== r.default && "changed")}>${val}</span>
          </button>`;
        })}
      </div>
      <${HelpBox} r=${cur} now=${now} ed=${ed} />
    </div>
  </div>`;
}

function Stepper({ row, picks, setPicks, onOpen }) {
  // Simon (2026-12-02): a sub-page of Custom Code opens, as SELECT does at the machine
  if (row && row.link && onOpen) return html`<div class="sm-step">
    <${Button} size="sm" icon="right" onClick=${() => onOpen(row.link)} title="As the machine's SELECT button">Open ${row.caption}<//>
    <span class="small muted">A page of its own under Special Settings.</span></div>`;
  if (!row || !row.ours || !row.values) return null;
  const k = row.shared_value ? row.setting : row.key;
  const vals = row.values;
  const at = Math.max(0, vals.findIndex((x) => x.text === valueText(row, picks)));
  const go = (d) => {
    const n = Math.min(vals.length - 1, Math.max(0, at + d));
    setPicks({ ...picks, [k]: vals[n].v });
  };
  return html`<div class="sm-step">
    <${Button} size="sm" icon="minus" disabled=${at === 0} onClick=${() => go(-1)} title="As the machine's minus button" />
    <span class="sm-step-val">${row.caption}: <b>${vals[at].text}</b></span>
    <${Button} size="sm" icon="plus" disabled=${at === vals.length - 1} onClick=${() => go(1)} title="As the machine's plus button" />
    <span class="small muted">${row.key === "more_select"
      ? "Picks which setting the row under it shows, as at the machine."
      : "Try the values here; the operator sets them at the machine, and the card keeps them."}</span>
  </div>`;
}

// round 5 (David): "we should just be checking off items that exist ... with a 'custom code' tab, we shouldn't have the
// option to add these custom settings to those other ones" - the app's settings, ticked here or on their tabs, in the
// owner's order (their order on the page and their numbers on More Settings)
// PAD-2339: Quiet Hours' two times and its volume, set here and not on the machine: on its tile in the map, and under its
// tick in the plain list (a Spike 3 game has no map, PAD-2415)
function QuietTimes({ quiet: q }) {
  const hold = (e) => e.stopPropagation();
  const put = (part) => call("svcmenu.set_quiet", ...["start", "end", "volume"].map((n) => (n in part ? part[n] : n in at ? at[n] : q[n])));
  const sp = useSpan({ kind: "quiet", from: q.start, to: q.end, put: (start, end) => put({ start, end }) });     // PAD-2615
  const at = { start: sp.from, end: sp.to };
  const time = (n, label) => html`<input class="mm-val" type="time" value=${at[n]} aria-label=${label}
      title=${label} onClick=${hold} onMouseDown=${hold} onChange=${(e) => sp.type({ [n === "start" ? "from" : "to"]: e.target.value })} />`;
  return html`<div class="mm-quiet">
    ${time("start", "When the quiet hours start")} to ${time("end", "When the quiet hours end")}
    <span class="mm-quiet-vol">volume <input class="mm-val" type="number" min="0" max=${q.volume_max} step="1" value=${String(q.volume)} aria-label="Loudest volume in the quiet hours"
      title=${`The loudest the machine plays in the quiet hours, 0 to ${q.volume_max}, as its own volume counts. A lower volume set on the machine stays.`}
      onClick=${hold} onMouseDown=${hold} onChange=${(e) => put({ volume: e.target.value })} /> of ${q.volume_max}</span>
    <${DayDial} sp=${sp} />
  </div>`;
}

// PAD-2470: Play Times' two times, its PIN and its minutes a day, set here and not on the machine: where Quiet Hours' are
function PlayTimes({ play: p }) {
  const hold = (e) => e.stopPropagation();
  const put = (part) => call("svcmenu.set_play_times", ...["open", "close", "pin", "minutes"].map((n) => (n in part ? part[n] : n in at ? at[n] : p[n])));
  const sp = useSpan({ kind: "play", from: p.open, to: p.close, put: (open, close) => put({ open, close }) });     // PAD-2615
  const at = { open: sp.from, close: sp.to };
  const time = (n, label) => html`<input class="mm-val" type="time" value=${at[n]} aria-label=${label}
      title=${label} onClick=${hold} onMouseDown=${hold} onChange=${(e) => sp.type({ [n === "open" ? "from" : "to"]: e.target.value })} />`;
  // a PIN that is not four digits goes back to the kept one
  const pin = (e) => { if (/^[0-9]{4}$/.test(e.target.value)) put({ pin: e.target.value }); else e.target.value = p.pin; };
  return html`<div class="mm-quiet mm-play">
    ${time("open", "When games can start without the PIN")} to ${time("close", "When a game starts to need the PIN")}
    <span class="mm-play-pin">PIN <input class="mm-val" type="text" inputmode="numeric" maxlength="4" autocomplete="off" value=${p.pin} aria-label="PIN to start a game outside the play times"
      title="Four digits, entered on the machine with the flipper buttons and Start. The right PIN starts one game."
      onClick=${hold} onMouseDown=${hold} onChange=${pin} /></span>
    <span class="mm-quiet-vol">up to <input class="mm-val" type="number" min="0" max=${p.minutes_max} step="5" value=${String(p.minutes)} aria-label="Minutes of play a day without the PIN"
      title="Minutes of play a day before a game needs the PIN. 0: no daily limit."
      onClick=${hold} onMouseDown=${hold} onChange=${(e) => put({ minutes: e.target.value })} /> min a day${p.minutes ? "" : " (no limit)"}</span>
    <${WeekGrid} sp=${sp} say=${at.open !== at.close ? "" : p.minutes ? "Same two times: only the daily limit counts" : "Same two times: never asks for the PIN"} />
  </div>`;
}

function Rows({ s, menu }) {
  const where = {};
  for (const p of (menu && menu.pages) || []) {
    for (const r of p.rows) {
      if (r.key === "more_select") for (const o of r.options || []) where[o.setting] = `${p.name}, More Settings`;
      else if (r.ours && !r.shared_value && !r.link) where[r.key] = p.parent ? `${menu.own || "Special Settings"} › ${p.name}` : p.name;
    }
  }
  const refused = (menu && menu.refused) || {};
  const list = s.settings || [];
  const tops = list;
  const lay = s.layout || {};
  return html`<${Card} title="The app's settings" sub="tick to put on the card" cls="sm-ours">
    ${list.map((x) => {
      const placed = where[x.key];
      const why = refused[x.key];
      const i = tops.indexOf(x);
      return html`<div class=${cx("sm-our", "sm-key-" + x.key)} key=${x.key}>
        <div class="sm-our-hd">
          ${/* PAD-1393: every row has its box - ticked when the card gets it, greyed when the project has no such setting yet */
            html`<${Check} checked=${x.on} label=${x.name} disabled=${!x.can}
                title=${x.where || undefined}
                onChange=${(v) => call("svcmenu.set_row", x.key, v)} />`}
          <span class="sp"></span>
          ${html`
          <${Button} size="sm" icon="up" disabled=${i === 0} title="Earlier in the menu"
            onClick=${() => call("svcmenu.move", x.key, -1)} />
          <${Button} size="sm" icon="down" disabled=${i === tops.length - 1} title="Later in the menu"
            onClick=${() => call("svcmenu.move", x.key, 1)} />`}
        </div>
        <span class="small muted">${placed ? `On ${placed}.${x.on && x.note ? " " + x.note : ""}` : why && x.key === "mode_select" ? "On the card, and always on: this game has no room for its menu row." : why ? `Not on the card: ${why}.` : x.note}</span>
        ${x.quiet && x.on ? html`<${QuietTimes} quiet=${x.quiet} />` : null}
        ${x.play && x.on ? html`<${PlayTimes} play=${x.play} />` : null}
      </div>`;
    })}
    ${menu ? html`<p class="small muted sm-count">${menu.sub_pages
      ? `The app's settings go on pages of their own under Special Settings, a page for each kind. This game has room for ${menu.sub_room} of them. Any more are left off the card${menu.sub_room < 8 ? ", unless all of them fit on More Settings (8 at most)" : ""}.`
      : menu.shared && menu.sub_room
      ? `More settings than the ${menu.sub_room} the pages under Special Settings hold, so they share two rows: More Settings picks one and the row under it shows it. The card keeps each one's value.`
      : html`This game has ${menu.spare} spare row${menu.spare === 1 ? "" : "s"} for
      the app's settings.${menu.shared ? " There are more settings than that, so they share two rows. More Settings picks one and the row under it shows it. The card keeps each one's value." : ""}`}</p>` : null}
  <//>`;
}

// Simon (2026-12-02): "choose where things go on the service menu and be able to rename them within the character
// limits you define" - a page picker and a name for each setting, and the pages under Custom Code to rename, reorder
// and remove. Names are kept as typed and sent when the box is left (or Enter).
function NameBox({ value, placeholder, max, onSave, title, focus, onClose }) {
  const [v, setV] = useState(value || "");
  useEffect(() => { setV(value || ""); }, [value]);
  const save = () => { if ((v || "") !== (value || "")) onSave(v); else if (onClose) onClose(); };
  return html`<span class="sm-name">
    <input type="text" value=${v} maxLength=${max} placeholder=${placeholder} title=${title}
      ref=${(el) => {
        // focused once it is on the page (a ref runs before the box is attached), so a click away closes it
        if (focus && el && !el.dataset.focused) {
          el.dataset.focused = "1";
          setTimeout(() => { if (el.isConnected) { el.focus(); el.select(); } }, 0);
        }
      }}
      onInput=${(e) => setV(e.target.value)} onBlur=${save}
      onKeyDown=${(e) => { if (e.key === "Enter") e.target.blur(); }} />
    <span class="small muted">${(v || "").length}/${max}</span></span>`;
}

// Simon (2026-12-02): "We need drag and drop ... anything to anywhere (within the limitations we have) So music mode
// should be placeable under custom code" - the menu as boxes: Custom Code (its pages, then its own settings) and each
// page under it. Drag a setting into any box (onto a setting to go before it), drag a page to reorder, click a name to
// rename it. A box takes up to rows_a_page settings (Edition counts where it has no row of its own).
// PAD-2618: where on the map (selectors) what an undo or redo changed is drawn: *a* the map as it was, *b* as it becomes
export function mapMoved(a, b) {
  const out = new Set(), tile = (k) => out.add(".sm-key-" + CSS.escape(k)), page = (id) => out.add(`[data-pg="${CSS.escape(id)}"]`);
  const lists = (st) => ({ home: st.home, machine: st.machine, off: st.off, ...Object.fromEntries(st.pages.map((p) => ["pg:" + p.id, p.keys])) });
  const A = lists(a), B = lists(b);
  const at = (L) => new Map(Object.entries(L).flatMap(([w, keys]) => keys.map((k) => [k, w])));
  const wa = at(A), wb = at(B);
  new Set([...wa.keys(), ...wb.keys()]).forEach((k) => { if (wa.get(k) !== wb.get(k)) tile(k); });
  // moved within its own box: the ones whose neighbour before them is another
  const turned = (x, y) => { const X = x.filter((k) => y.includes(k)), Y = y.filter((k) => x.includes(k)); return Y.filter((k, i) => k !== X[i]); };
  for (const w of Object.keys(B)) if (A[w]) turned(A[w], B[w]).forEach(tile);
  for (const part of ["values", "names", "helps"]) changedPaths(a[part] || {}, b[part] || {}).forEach(([k]) => tile(k));
  const pa = new Map(a.pages.map((p) => [p.id, p])), about = (p) => JSON.stringify([p.name, p.under, p.in || null, p.help || ""]);
  b.pages.forEach((p) => { if (!pa.has(p.id) || about(pa.get(p.id)) !== about(p)) page(p.id); });
  turned(a.pages.map((p) => p.id), b.pages.map((p) => p.id)).forEach(page);
  a.pages.forEach((p) => {                            // a folder taken away: what it was in
    if (b.pages.some((q) => q.id === p.id)) return;
    if (p.in) page(p.in); else out.add(".mm-r-" + p.under);
  });
  if (JSON.stringify(a.roots) !== JSON.stringify(b.roots)) out.add(".mm-r-machine");
  return [...out];
}

function Tile({ k, lay, drag, setDrag, onDropAt, edit, setEdit }) {
  const name = (lay.labels || {})[k] || k;
  const editing = edit === k;
  return html`<div class=${cx("sm-tile", k === "edition" && "fixed")} draggable=${!editing}
      onDragStart=${(e) => { e.dataTransfer.setData("text/plain", k); setDrag({ kind: "set", key: k }); }}
      onDragEnd=${() => setDrag(null)}
      onDragOver=${(e) => { if (drag && drag.kind === "set") e.preventDefault(); }}
      onDrop=${(e) => { e.preventDefault(); e.stopPropagation(); onDropAt(k); }}>
    <span class="sm-grip" aria-hidden="true">⠿</span>
    ${editing ? html`<${NameBox} value=${(lay.names || {})[k] || ""} placeholder=${name} max=${lay.name_max}
        title=${`Up to ${lay.name_max} characters. Empty: PAD's name.`}
        onSave=${(v) => { call("svcmenu.set_name", k, v); setEdit(null); }} />`
      : html`<span class="sm-tile-name" title="Click to rename" onClick=${() => setEdit(k)}>${name}</span>`}
  </div>`;
}

// Simon (2026-12-02): "a visual parent and child feel - I am thinking something along the lines we have in that node
// graph so the user drags to a parent and it shows him visually what has changed", with colours to help navigate. The
// menu as a map: Custom Code on the left, its pages in the middle, every setting on the right, each wired to its
// parent in that page's colour. Drag a setting onto a parent (Custom Code, a page, New page) or onto another setting
// to go before it; drag a page onto another to reorder. A move shows at once (the save runs behind it) and the moved
// setting and its wire light up. Click any box to open it on the machine screen below; double-click a name to rename.
export const PAGE_COLOURS = ["#e0a030", "#4aa3df", "#5cc08a", "#d46aa4", "#a688e6", "#e2775c", "#3fb8b0", "#c9c04a",
  "#8fa1ff", "#e58fb3", "#7fcf5f", "#f0b070"];
const ROOT_COLOUR = "var(--map-root, #f0f0f0)";   // (dark on the light theme: app.css)
// where each setting with nothing behind it yet is set up (the value box's tooltip)
const SET_UP_WHERE = {
  edition: "name the editions on the Write tab (Name the editions...)",
  music_mode: "give a sound more than one music choice on the Audio tab",
  audio_profile: "add a second audio profile at the top of the Audio tab",
  image_set: "make a theme with pictures of its own on the Themes tab",
  themes: "make themes on the Themes tab",
  online_coop: "set up online co-op on the Network tab",
  saved_progress: "it follows a project that saves progress between games",
  video_modes: "it follows a project with a video mode",
  alt_avail: "switch co-op play on (Play options > Co-op & Teams)",
  alt_style: "switch co-op play on (Play options > Co-op & Teams)",
  alt_pick: "switch co-op play on (Play options > Co-op & Teams)",
  coop_awards: "choose the awards on Play options > Co-op & Teams (Awards...)",
  coop_pick_time: "switch on the character pick on Play options > Co-op & Teams (Characters...)",
  prolonged_comp: "tick Prolonged Competition on the Play options tab",
};
// Simon (2026-12-02): "Settings has ALL unused settings in it. Lets colour them all red with dotted lines but keep the
// flash"
const POOL_COLOUR = "#e05555";
const OFF_COLOUR = "#7a7f88";
// Simon (2026-12-02): "a larger default gap so that it is a little more obvious the user might be able to drop a folder
// on the other folders"
// Simon (2026-12-03): "a little more space between the folders to make it more spaced, cleaner less cluttered (width,
// not height)" - the gaps between the columns about doubled (COL_GAP)
const COL_GAP = 75;
// the hover lines' delays (Simon, 2026-12-03: no flicker as the pointer passes over the map)
const HOVER_IN_MS = 350, HOVER_OUT_MS = 250;
let hoverTimer = null;
const MAP = { rootX: 0, rootW: 190, fX: 300, fW: 230, sX: 300 + 230 + COL_GAP, sW: 210, tW: 240, tileH: 30, row: 38, groupGap: 30,
  pageH: 36, rootGap: 40 };
// Simon (2026-12-02: "Can we put new items ABOVE custom code in the tree? ... In the visual chart include all locations
// an item can go"): the three places a folder can hang, top of the menu first. Proven in the emulator: folders under
// Adjustments and Machine Settings, settings on Machine Settings itself; the game does not show a setting put straight
// on the Adjustments list, so that one takes folders only.
// Simon (2026-12-02): "We need to indent the siblings appropriately > but only a little, colour them differently and have
// a line with a small arrow to show they are joined and the hierarchy of them"
// Simon (2026-12-05): "I don't like the straight line because it isn't in keeping with the rest ... We could do a
// sweeping slightly thicker than normal line from adjustments FRONT to Machine REAR. The shove machine right a bit more"
const ROOT_X = { adjust: 0, machine: 60 };
const ROOTS = [
  { id: "adjust", name: "Adjustments", sets: false, path: "Service menu › Adjustments",
    tip: "The Adjustments list (beside Pricing and Game Play Settings). It takes folders only: the game does not show a setting put straight on it." },
  { id: "machine", name: "Machine Settings", sets: true, path: "Adjustments › Machine Settings",
    tip: "The Machine Settings list (beside Machine Operation, Audio Settings and the rest). Its list is long already: anything here makes it scroll." },
];
// Simon (2026-12-03: "do you think we need special settings at all. It could just be a folder like all the others?"):
// Special Settings is a folder under Machine Settings now; three folder levels (FOLDER_DEPTH)
const FOLDER_DEPTH = 3;

// Simon (2026-12-02): "You SEEM to have the small six dot icon which denotes settings BUT you have used that on the
// draggable Add folder panel" - six dots mean a setting; a folder has this
export function FolderIcon() {
  return html`<svg class="mm-folder" viewBox="0 0 16 14" width="15" height="13" aria-hidden="true">
    <path d="M1 2.5A1.5 1.5 0 0 1 2.5 1h3.6l1.6 1.8h5.8A1.5 1.5 0 0 1 15 4.3v7.2a1.5 1.5 0 0 1-1.5 1.5h-11A1.5 1.5 0 0 1 1 11.5z"
      fill="none" stroke="currentColor" stroke-width="1.4" /></svg>`;
}

let editEnded = 0;

export function MapName({ value, placeholder, max, editing, onEdit, onSave, tip }) {
  if (editing) {
    // Simon (2026-12-03: "When I try and edit this - I cant although I can retype?"): the box opens with the name as it
    // shows, to edit - not empty with the name greyed in; left as PAD's own name, it stays PAD's (no name of the owner's)
    // Simon (2026-12-03: "when editing a folder or item - don't let the view jump to the service display"): clicks in
    // the box stay in it, and a click that ends the edit does not open the machine screen
    return html`<span class="mm-edit" onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}>
      <${NameBox} focus=${true} value=${value || placeholder} placeholder=${placeholder} max=${max}
      title=${`Up to ${max} characters`} onClose=${() => { editEnded = Date.now(); onEdit(false); }}
      onSave=${(v) => { editEnded = Date.now(); onSave(v === placeholder && !value ? "" : v); onEdit(false); }} /></span>`;
  }
  // Simon (2026-12-02): "Click in the panels in all cases to let the user rename"
  return html`<span class="mm-name" title=${tip || `${value || placeholder}: click to rename`} onClick=${(e) => { e.stopPropagation(); onEdit(true); }}>
    ${value || placeholder}</span>`;
}

// Simon (2026-12-02): "a visual parent and child feel ... like that node graph", then "I want ONE more folder level
// allowable" and "We need a pool of settings on the right in a list which is populated by checking the settings on and
// off. A checked setting arrives in the list. It can then be dragged onto any parent panel (ANY)". The menu as a map:
// the three parents on the left, their folders, the folders in those, every setting on the right, each wired to its
// parent in that folder's colour, and the pool of ticked settings not placed yet beside it. As in a file explorer, a
// drop on the top edge of a folder puts what is dragged before it, a drop on the rest puts it inside.
// Simon (2026-12-02): "We currently don't have much of a way to signal to the user that there is 'How it will look on
// the table' off the screen.. Perhaps we should have a button which auto scrolls down, and one to return so that the
// user learns where it is" - a jump to the map or the machine screen, the place landed on lit for a moment
// Simon (2026-12-14: "fix the settings column hiding under the side panels"): a map wider than the room beside its
// side panels is drawn smaller to fit (down to 50%), so its right-hand column is never cut off; past that it scrolls.
// The map's own sums stay in full-size pixels: a pointer's place on it is divided by the scale.
export const FIT_LEAST = 0.5;
export function useFit(W) {
  const ref = useRef(null);
  const [room, setRoom] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const ro = new ResizeObserver(() => setRoom(el.clientWidth));
    ro.observe(el);
    setRoom(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  const s = room && W > room ? Math.max(FIT_LEAST, (room - 4) / W) : 1;
  return [ref, s];
}

export function jumpTo(sel) {
  const el = document.querySelector(sel);
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block: "start" });
  el.classList.remove("sm-landed");
  void el.offsetWidth;                              // restart the highlight when it is still running
  el.classList.add("sm-landed");
  setTimeout(() => el.classList.remove("sm-landed"), 1600);
}

// Simon (2026-12-03): "make sure the boxes in the chart area are large enough to show all characters" - a name's
// width in the map's font (14px IBM Plex Sans), measured once per text
const NAME_FONT = '14px "IBM Plex Sans", system-ui, "Segoe UI", sans-serif';
const nameWidths = new Map();
export function nameWidth(text) {
  const t = String(text || "");
  if (nameWidths.has(t)) return nameWidths.get(t);
  let w = t.length * 8.5;                                   // no canvas (tests): a wide letter's width
  try {
    const c = nameWidth.ctx || (nameWidth.ctx = document.createElement("canvas").getContext("2d"));
    c.font = NAME_FONT;
    w = c.measureText(t).width;
  } catch (e) { /* the estimate stands */ }
  nameWidths.set(t, Math.ceil(w) + 6);
  return nameWidths.get(t);
}
// what a box holds beside its name: a folder's icon, count and remove button; a setting's grip and value box
const FOLDER_CHROME = 112;
const TILE_CHROME = 166;                // + the go-to icon (Simon, 2026-12-04)

function MenuMap({ lay, settings, onOpen }) {
  const fresh = () => ({ home: lay.home || [], machine: lay.machine || [], off: lay.unused || [], values: {},
    pages: (lay.pages || []).map((p, i) => ({ ...p, id: p.id || "p" + i, under: p.under || "machine", in: p.in || null })) });
  const [local, setLocal] = useState(fresh);
  const [drag, setDrag] = useState(null);
  const [over, setOver] = useState(null);           // { to, how: "before" | "inside" }
  const [flash, setFlash] = useState(null);
  // Simon (2026-12-03: "when you hover over any folder or setting that the line pulses and goes on top of anything
  // else"): what the pointer is over ("tile:<key>" or "pg:<id>")
  const [hot, setHot] = useState(null);
  const [edit, setEdit] = useState(null);
  // Simon (2026-12-03): "We need an undo feature (and redo)" - every change (a move, a folder made or removed, a name,
  // a value, a setting switched on or off) remembers the map as it was; Undo puts that back, Redo the one undone
  const [names, setNames] = useState(lay.names || {});
  const [hist, setHist] = useState({ undo: [], redo: [] });
  useEffect(() => { setLocal(fresh()); setNames(lay.names || {}); }, [lay]);
  // Simon (2026-12-03: "Make Special Settings and the other main panels name editable if this is possible"): Special
  // Settings and Machine Settings take the owner's names (each in the room its name has on the machine); Adjustments'
  // name is not in the game's table of page names, so it stays
  const rootName = (id) => ((lay.roots || {})[id]) || ROOTS.find((r) => r.id === id).name;
  const rootRoom = (id) => ((lay.root_room || {})[id]) || 0;
  const rootPath = (id) => (id === "adjust" ? "Service menu › Adjustments"
    : `Adjustments › ${rootName("machine")}`);
  // Simon (2026-12-03): "a click away on a blank piece of background should deselect" - a press anywhere but on a
  // name or value box lets go of the one being changed (a name box saves what was typed as it closes)
  useEffect(() => {
    const away = (e) => {
      const t = e.target;
      if (t.closest && t.closest("input, select, .sm-name")) return;
      const a = document.activeElement;
      if (a && a.closest && a.closest(".sm-board-card") && (a.tagName === "INPUT" || a.tagName === "SELECT")) a.blur();
      setEdit(null);
    };
    document.addEventListener("mousedown", away);
    return () => document.removeEventListener("mousedown", away);
  }, []);
  const mostServer = lay.rows_a_page || 2;
  const { home, machine, pages, off } = local;
  // PAD-2615: the times come from the settings, which are sent the moment one is saved. The layout is only sent again when
  // the card's whole menu has been read, seconds later: its boxes went back to the old time until then
  const info = { ...(lay.info || {}) };
  for (const x of settings || []) if (info[x.key] && (x.quiet || x.play)) info[x.key] = { ...info[x.key], quiet: x.quiet, play: x.play };
  const own = { custom: home, machine, adjust: [] };
  // Simon (2026-12-03): where Edition has no row of its own (a game with sub-pages) it is one of a folder's settings like
  // any other, and counts; elsewhere it is a row of the game's own and does not (edCost below)
  const count = (keys) => keys.filter((k) => k !== "edition" || !edAlone()).length;
  const label = (k) => (lay.labels || {})[k] || k;
  const byId = (id) => pages.find((p) => p.id === id);
  const kidsOf = (id) => pages.filter((p) => p.in === id);
  // how deep a folder is (1: on a parent), and how many levels it and the folders in it take
  const depthOf = (p) => { let d = 1; for (let up = p; up && up.in && d <= FOLDER_DEPTH; up = byId(up.in)) d++; return d; };
  const heightOf = (p, n = 0) => (n > FOLDER_DEPTH ? 1 : 1 + Math.max(0, ...kidsOf(p.id).map((q) => heightOf(q, n + 1))));
  const colourOf = (id) => { const i = pages.findIndex((p) => p.id === id); return PAGE_COLOURS[(i < 0 ? 0 : i) % PAGE_COLOURS.length]; };
  // every setting the app has, in the tab's order; "Settings": switched on and placed nowhere (no row, it keeps its
  // value); "Not used": switched off (not written)
  const every = Object.keys(info);
  for (const k of [...(lay.home || []), ...(lay.machine || []), ...(lay.pages || []).flatMap((p) => p.keys), ...(lay.pool || [])]) {
    if (!every.includes(k)) every.push(k);
  }
  const placed = new Set([...home, ...machine, ...pages.flatMap((p) => p.keys)]);
  // Simon (2026-12-02): "We need to be VERY clear about Edition especially because it has the penalty" - with EDITION in
  // the menu it has a row of its own, so every folder holds one setting fewer (Godzilla 1.16: 2, else 3)
  const sized = lay.rows_ed != null && lay.rows_no_ed != null;
  const edCost = sized && lay.rows_ed < lay.rows_no_ed;
  function edAlone() { return edCost; }
  const most = sized ? (placed.has("edition") ? lay.rows_ed : lay.rows_no_ed) : mostServer;
  const [ask, setAsk] = useState(null);             // { to, before, hit: [{ k, where }] }: Edition about to go in
  // the settings that no longer fit when a folder holds n: each one past the n-th of its folder (Edition aside)
  const overflowAt = (n) => {
    const out = [];
    const chk = (keys, where) => keys.filter((k) => k !== "edition").slice(n).forEach((k) => out.push({ k, where }));
    chk(machine, rootName("machine"));
    pages.forEach((q) => chk(q.keys, q.name));
    return out;
  };
  const pool = every.filter((k) => !placed.has(k) && !off.includes(k));
  const unused = every.filter((k) => off.includes(k) && !placed.has(k));
  const valueOf = (k) => local.values[k] || (info[k] || {}).value || 1;
  // the map as it is, for Undo / Redo
  const snap = () => ({
    home: [...home], machine: [...machine], off: [...off], names: { ...names },
    pages: pages.map((p) => ({ id: p.id, name: p.name, keys: [...p.keys], under: p.under, ...(p.in ? { in: p.in } : {}),
      ...(p.help ? { help: p.help } : {}) })),
    values: Object.fromEntries(every.map((k) => [k, valueOf(k)])),
    helps: { ...(lay.helps || {}) },               // Simon (2026-12-10): the owner's help lines too
    // Simon (2026-12-03: "I cannot undo a text change"): the owner's names of Special Settings and Machine Settings too
    roots: Object.fromEntries(["machine"].filter((id) => rootName(id) !== ROOTS.find((r) => r.id === id).name)
      .map((id) => [id, rootName(id)])),
  });
  const remember = () => setHist((h) => ({ undo: [...h.undo.slice(-49), snap()], redo: [] }));
  mapUndo.remember = remember;
  useEffect(() => () => { mapUndo.remember = null; }, []);
  const putBack = (st) => {
    const moved = mapMoved(snap(), st);
    markChanged(() => { const map = document.querySelector(".sm-board-card"); return map && moved.flatMap((q) => [...map.querySelectorAll(q)]); });
    setLocal({ ...local, home: st.home, machine: st.machine, off: st.off, values: st.values,
      pages: st.pages.map((p) => ({ ...p, in: p.in || null })) });
    setNames(st.names);
    call("svcmenu.apply_layout", st);
  };
  const undo = () => {
    if (!hist.undo.length) return;
    const st = hist.undo[hist.undo.length - 1];
    setHist({ undo: hist.undo.slice(0, -1), redo: [...hist.redo, snap()] });
    putBack(st);
  };
  const redo = () => {
    if (!hist.redo.length) return;
    const st = hist.redo[hist.redo.length - 1];
    setHist({ undo: [...hist.undo, snap()], redo: hist.redo.slice(0, -1) });
    putBack(st);
  };
  useEffect(() => {
    const keys = (e) => {
      if (!(e.ctrlKey || e.metaKey) || (e.target.closest && e.target.closest("input, textarea, select"))) return;
      if (!document.querySelector(".sm-board-card")) return;
      const k = e.key.toLowerCase();
      if (k === "z" && !e.shiftKey) { e.preventDefault(); undo(); }
      else if (k === "y" || (k === "z" && e.shiftKey)) { e.preventDefault(); redo(); }
    };
    document.addEventListener("keydown", keys);
    return () => document.removeEventListener("keydown", keys);
  });
  const setValue = (k, v) => { remember(); setLocal({ ...local, values: { ...local.values, [k]: v } }); call("svcmenu.set_value", k, v); };
  // a setting switched on or off through its own switch (the Play options tab's for Handicap and the rest)
  const switchTo = (k, on) => { if (on === off.includes(k)) call("svcmenu.set_row", k, on); };
  const save = (h, m, ps, moved, offNow) => {
    remember();
    setLocal({ ...local, home: h, machine: m, pages: ps, off: offNow || off });
    if (moved) { setFlash(moved); setTimeout(() => setFlash(null), 2500); }
    call("svcmenu.set_layout", h, ps.map((p) => ({ id: p.id, name: p.name, keys: p.keys, under: p.under, ...(p.in ? { in: p.in } : {}),
      ...(p.help ? { help: p.help } : {}) })), m);
  };
  const fits = (keys, key) => (key === "edition" && edCost) || keys.includes(key) || count(keys) < most;
  const room = lay.room || 0;                      // the most folders the game takes (Godzilla 1.16: 11)
  const full = room > 0 && pages.length >= room;
  const [warning, setWarning] = useState(null);     // { text, at }: why the last drop was refused
  const warn = (at, text) => {
    setWarning({ text, at, n: Date.now() });
    setTimeout(() => setWarning((w) => (w && w.at === at && w.text === text ? null : w)), 5000);
  };
  // why setting `key` may not go to a parent ("root:id"), a folder ("pg:id"), the Settings panel ("pool") or "Not
  // used" ("unused") - "" when it may
  const whySet = (to, key) => {
    const it = info[key] || {};
    const wantOn = to !== "unused";
    // Simon (2026-12-03: "I cannot put saved progress and video modes into the plan? They just bounce back"): a setting
    // that follows the project (it can't be switched on here) goes into the menu as a stand-in, still switched off
    if (wantOn && to !== "pool" && it.can === false) {
      // into a folder or parent: allowed (the fit is checked below)
    } else if (!wantOn && it.on === false) {
      // Simon (2026-12-03: "I can't move saved progress back into Not Used"): a stand-in is switched off already
    } else if (wantOn !== !off.includes(key) && it.can === false) {
      return `${label(key)} can't be switched ${wantOn ? "on" : "off"} here${it.note ? ": " + it.note : "."}`;
    }
    if (to === "pool" || to === "unused") return "";
    const [kind, id] = to.split(":");
    if (kind === "root") {
      if (id === "adjust") return "You can only attach folders to Adjustments. Settings are not allowed.";
      const r = ROOTS.find((q) => q.id === id);
      return fits(own[id], key) ? "" : `${rootName(id)} already has ${most} settings on it, the most it can take directly. Put this one in a folder.`;
    }
    const p = byId(id);
    if (!p) return "That folder is gone.";
    return fits(p.keys, key) ? "" : `${p.name} already holds ${most} settings, the most a folder can show on this game.`;
  };
  const canTake = (to, key) => !whySet(to, key);
  const place = (key, to, before, agreed) => {
    if (!canTake(to, key)) return;
    const intoMenu = to !== "pool" && to !== "unused";
    // Edition into the menu: say first what it costs and which settings it pushes out
    if (key === "edition" && edCost && intoMenu && !placed.has("edition") && !agreed) {
      setAsk({ to, before, hit: overflowAt(lay.rows_ed) });
      return;
    }
    const gone = key === "edition" && agreed ? overflowAt(lay.rows_ed).map((x) => x.k) : [];
    const h = home.filter((k) => k !== key && !gone.includes(k));
    const m = machine.filter((k) => k !== key && !gone.includes(k));
    const ps = pages.map((p) => ({ ...p, keys: p.keys.filter((k) => k !== key && !gone.includes(k)) }));
    const into = (keys) => { const at = before ? keys.indexOf(before) : -1; keys.splice(at < 0 ? keys.length : at, 0, key); };
    if (to !== "pool" && to !== "unused") {
      const [kind, id] = to.split(":");
      if (kind === "root") into(id === "custom" ? h : m);
      else into(ps.find((p) => p.id === id).keys);
    }
    const standIn = (info[key] || {}).can === false && to !== "unused";   // stays switched off: a stand-in
    const offNow = to === "unused" || (standIn && off.includes(key)) ? [...off.filter((k) => k !== key), key]
      : off.filter((k) => k !== key);
    save(h, m, ps, key, offNow);
    if (!standIn && (info[key] || {}).can !== false) switchTo(key, to !== "unused");
  };
  const newName = () => {
    for (let n = pages.length + 1; ; n++) if (!pages.some((p) => p.name === `New Folder ${n}`)) return `New Folder ${n}`;
  };
  // why folder src (a new one, or {id}) may not go to `to` ("root:id" / "pg:id"), before it or inside it - "" when it may
  const whyFolder = (src, to, how) => {
    if (to === "pool" || to === "unused") return "Only settings go here.";
    if (!src.id && full) return `No more folders: this game takes up to ${room}.`;
    const [kind, id] = to.split(":");
    if (kind === "root") return "";
    const t = byId(id);
    if (!t) return "That folder is gone.";
    const me = src.id ? byId(src.id) : null;
    if (me && t.id === me.id) return "A folder can't go inside itself.";
    if (how === "swap") return "";
    // Simon (2026-12-03): three folder levels - where it lands plus the folders it holds
    for (let up = t; up; up = up.in ? byId(up.in) : null) {
      if (me && up.id === me.id) return `${t.name} is inside ${me.name}, so ${me.name} can't go there.`;
    }
    const landsAt = how === "inside" ? depthOf(t) + 1 : depthOf(t);
    if (landsAt + (me ? heightOf(me) : 1) - 1 > FOLDER_DEPTH) {
      return me && heightOf(me) > 1
        ? `${me.name} and the folders in it would go more than ${FOLDER_DEPTH} folders deep there.`
        : `Folders go ${FOLDER_DEPTH} deep at most: ${t.name} can't hold another level.`;
    }
    return "";
  };
  const canFolder = (src, to, how) => !whyFolder(src, to, how);
  const moveFolder = (src, to, how) => {
    if (!canFolder(src, to, how)) return;
    let ps = pages.map((p) => ({ ...p, keys: [...p.keys] }));
    let p;
    if (src.id) { p = ps.find((q) => q.id === src.id); ps = ps.filter((q) => q !== p); }
    else p = { id: "f" + Date.now().toString(36), name: newName(), keys: [], under: "machine", in: null };
    const [kind, id] = to.split(":");
    if (how === "swap") {
      // Simon (2026-12-03): "if a user moves a folder in the same branch above another one they should swap places
      // along with all and any child folders and settings" - the two change places; what is in each goes with it
      ps = pages.map((q) => ({ ...q, keys: [...q.keys] }));
      const a = ps.findIndex((q) => q.id === src.id), b = ps.findIndex((q) => q.id === id);
      [ps[a], ps[b]] = [ps[b], ps[a]];
      save(home, machine, ps, "page:" + src.id);
      return;
    }
    if (kind === "root") { p.under = id; p.in = null; ps.push(p); }
    else {
      const t = ps.find((q) => q.id === id);
      if (how === "inside") { p.in = t.id; p.under = t.under; }
      else { p.in = t.in; p.under = t.under; }
      const at = ps.indexOf(t);
      ps.splice(how === "inside" ? ps.length : how === "after" ? at + 1 : at, 0, p);
    }
    for (const q of ps) if (q.in === p.id) q.under = p.under;        // its folders go with it
    save(home, machine, ps, "page:" + p.id);
  };
  const removeFolder = (id) => save(home, machine, pages.filter((q) => q.id !== id && q.in !== id), null);
  // where everything sits: each parent's own settings, then its folders (each folder's settings, then its folders)
  // each column as wide as its longest name needs (Simon, 2026-12-03), never narrower than before; a column for each
  // level of folders (three at most), then the settings
  const widest = (xs, min, chrome) => Math.max(min, ...xs.map((x) => nameWidth(x) + chrome));
  const deepest = Math.max(0, ...pages.map(depthOf));
  const colW = [0], colX = [0];
  for (let d = 1; d <= Math.max(1, deepest); d++) {
    colW[d] = widest(pages.filter((p) => depthOf(p) === d).map((p) => p.name), d === 1 ? MAP.fW : MAP.sW, FOLDER_CHROME);
    colX[d] = d === 1 ? MAP.fX : colX[d - 1] + colW[d - 1] + COL_GAP;
  }
  const tW = widest([...placed].map((k) => names[k] || label(k)), MAP.tW, TILE_CHROME);
  const M = { ...MAP, fW: colW[1], sX: colX[2] || MAP.sX, sW: colW[2] || MAP.sW, tW };
  const tileX = deepest ? colX[deepest] + colW[deepest] + COL_GAP : MAP.sX;
  let y = 0;
  const tiles = [], nodeY = {}, rootY = {}, bands = [];
  // PAD-2339: Quiet Hours' tile is taller, with its times and volume under its name
  // PAD-2470: and Play Times' with its times, PIN and minutes
  // PAD-2615: and the picture under them
  const tallOf = (k) => { const it = info[k] || {}; return it.play ? 206 : it.quiet ? 256 : M.tileH; };
  const putTiles = (keys, to) => { for (const k of keys) { tiles.push({ k, to, y, h: tallOf(k) }); y += M.row + tallOf(k) - M.tileH; } };
  const centre = (top) => top + (y - top - (M.row - M.tileH)) / 2 - M.pageH / 2;
  for (const r of ROOTS) {
    const top = y;
    if (r.sets && own[r.id].length) { putTiles(own[r.id], "root:" + r.id); y += M.groupGap; }
    // a folder's settings, then the folders in it (and theirs), each folder centred on what it holds
    const putFolder = (f, n) => {
      const fTop = y;
      putTiles(f.keys, "pg:" + f.id);
      if (n < FOLDER_DEPTH) for (const s of kidsOf(f.id)) putFolder(s, n + 1);
      if (y === fTop) y += M.row;
      nodeY[f.id] = centre(fTop);
    };
    for (const f of pages.filter((p) => !p.in && p.under === r.id)) {
      putFolder(f, 1);
      y += M.groupGap;
    }
    if (y - top < 84) y = top + 84;                  // a parent's box is 80 high
    rootY[r.id] = top + (y - top) / 2 - 40;
    // Simon (2026-12-05: "Move machine setup up to where I have put a red blob") - near the top of its part of the map,
    // close under Adjustments, whatever its folders below it hold
    if (r.id === "machine") rootY[r.id] = Math.max(top, Math.min(top + 205, y - 84));   // Simon: down half its width
    bands.push({ id: r.id, top: top - M.rootGap / 2 });
    y += M.rootGap;
  }
  const H = y;
  const W = tileX + M.tW + 4;
  const [fitRef, fit] = useFit(W);
  const nodeX = (p) => colX[depthOf(p)];
  const nodeW = (p) => colW[depthOf(p)];
  const outOf = (to) => {
    const [kind, id] = to.split(":");
    if (kind === "root") return [M.rootX + ROOT_X[id] + M.rootW, rootY[id] + 40];
    const p = byId(id);
    return [nodeX(p) + nodeW(p), nodeY[id] + M.pageH / 2];
  };
  const wire = (from, x2, y2, c, lit, key, more) => {
    const [x1, y1] = from;
    const mx = (x1 + x2) / 2;
    return html`<path key=${key} class=${cx("mm-wire", lit && "lit", more)} stroke=${c} style=${{ color: c }}
      d=${`M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}`} />`;
  };
  // every line on the map, so the hovered ones can be drawn again on top
  const lines = [
    ...pages.map((p) => ({ key: "w" + p.id, from: p.in ? outOf("pg:" + p.in) : outOf("root:" + p.under),
      x: nodeX(p), y: nodeY[p.id] + M.pageH / 2, c: colourOf(p.id), lit: flash === "page:" + p.id })),
    ...tiles.map((t) => ({ key: "t" + t.k, from: outOf(t.to), x: tileX, y: t.y + M.tileH / 2,
      c: t.to.startsWith("root:") ? ROOT_COLOUR : colourOf(t.to.slice(3)), lit: flash === t.k })),
  ];
  // the hovered item's line and the lines back up to its parent, plus (for a folder) the lines to what it holds
  const hotLines = new Set();
  // Simon (2026-12-03: "Custom Code - that should do the same thing"): a folder lights everything below it, every level
  const descend = (id, n) => {
    for (const t of tiles) if (t.to === "pg:" + id) hotLines.add("t" + t.k);
    if (n < FOLDER_DEPTH) for (const q of kidsOf(id)) { hotLines.add("w" + q.id); descend(q.id, n + 1); }
  };
  const climb = (id) => { for (let p = byId(id), n = 0; p && n <= FOLDER_DEPTH; p = p.in ? byId(p.in) : null, n++) hotLines.add("w" + p.id); };
  if (hot && !drag) {
    const [kind, id] = [hot.slice(0, hot.indexOf(":")), hot.slice(hot.indexOf(":") + 1)];
    if (kind === "tile") {
      const t = tiles.find((x) => x.k === id);
      if (t) { hotLines.add("t" + t.k); if (t.to.startsWith("pg:")) climb(t.to.slice(3)); }
    } else if (kind === "pg") {
      climb(id);
      descend(id, 0);
    } else if (kind === "root") {
      // Simon (2026-12-03): "if I hover over machine settings it should highlight all daughter branches ... Ditto with
      // Adjustments (with EVERYTHING)" - Machine Settings sits under Adjustments, so Adjustments lights it all
      const roots = id === "adjust" ? ROOTS.map((r) => r.id) : [id];
      for (const r of roots) {
        for (const t of tiles) if (t.to === "root:" + r) hotLines.add("t" + t.k);
        for (const p of pages.filter((q) => !q.in && q.under === r)) { hotLines.add("w" + p.id); descend(p.id, 0); }
      }
      if (id === "adjust") hotLines.add("hier");
    }
  }
  // Simon (2026-12-03): "ease it in so when you just run the mouse across it doesn't instantly respond which causes
  // flicker" - the lines light only once the pointer rests on an item, and stay lit a moment after it leaves (moving
  // straight onto another item goes from one to the other with no flash in between)
  const hoverOn = (what) => ({
    onMouseEnter: () => { clearTimeout(hoverTimer); hoverTimer = setTimeout(() => setHot(what), HOVER_IN_MS); },
    onMouseLeave: () => { clearTimeout(hoverTimer); hoverTimer = setTimeout(() => setHot(null), HOVER_OUT_MS); },
  });
  // Simon (2026-12-03: "I still cant move a folder 'up' by dragging - accessibility, can't put it above custom code or
  // in between that and another folder"): the top edge of a folder puts the dragged one above it, the bottom edge
  // below it (beside it, in the same list)
  const howAt = (e, to) => {
    if (!to.startsWith("pg:")) return "inside";
    const r = e.currentTarget.getBoundingClientRect();
    const at = (e.clientY - r.top) / r.height;
    if (at < 0.3) return "before";
    if (at > 0.7) return "after";
    // Simon (2026-12-03: "I can't put accessibility into custom code - won't drag into it"): the middle always puts
    // it inside; the edges move it above or below (the swap the middle once did is no longer needed)
    return "inside";
  };
  // Simon (2026-12-04: "If I drag Alt. Mode Options ... It ends up attached to machine settings. In fact this basically
  // applies to all of the folders"): a folder let go on the empty space of the map goes beside the nearest folder in the
  // column under the pointer (above it or below it, whichever side the pointer is), in that parent's part of the map; left
  // of the folder columns it goes to the bottom of that parent's own list
  const spaceAt = (x, y) => {
    const band = [...bands].reverse().find((b) => y >= b.top) || bands[0];
    const root = { to: "root:" + band.id, how: "inside" };
    if (x < colX[1] - COL_GAP / 2) return root;
    const mine = drag && drag.id ? drag.id : null;
    const within = (p) => { for (let q = p, n = 0; q && n <= FOLDER_DEPTH; q = q.in ? byId(q.in) : null, n++) if (q.id === mine) return true; return false; };
    const last = Math.max(1, deepest);
    let d = last;
    while (d > 1 && x < colX[d] - COL_GAP / 2) d--;
    for (; d >= 1; d--) {
      const near = pages.filter((p) => p.under === band.id && depthOf(p) === d && !within(p) && nodeY[p.id] != null)
        .sort((a, b) => Math.abs(nodeY[a.id] + M.pageH / 2 - y) - Math.abs(nodeY[b.id] + M.pageH / 2 - y))[0];
      if (near) return { to: "pg:" + near.id, how: y < nodeY[near.id] + M.pageH / 2 ? "before" : "after" };
    }
    return root;
  };
  const whyNot = (to, how) => (drag.kind === "set" ? whySet(to, drag.key)
    : whyFolder(drag.kind === "new" ? {} : { id: drag.id }, to, how));
  // every target takes the drop, so a refused one can say why (and flash red) instead of doing nothing
  const target = (to) => ({
    onDragOver: (e) => {
      if (!drag) return;
      e.preventDefault(); e.stopPropagation();       // the map's own empty-space drop must not take this over
      const how = drag.kind === "set" ? "inside" : howAt(e, to);
      const bad = !!whyNot(to, how);
      if (!over || over.to !== to || over.how !== how || over.bad !== bad) setOver({ to, how, bad });
    },
    // Simon (2026-12-14, the Attract menu map's fix brought here: "there is a small amount of flicker"): crossing the
    // box's own name or icon, or the gap to the next box, is no leaving - the map clears it when the pointer leaves it
    onDragLeave: (e) => { if (!e.relatedTarget || !(e.relatedTarget.closest && e.relatedTarget.closest(".sm-board-card .mm"))) setOver(null); },
    onDrop: (e) => {
      e.preventDefault(); e.stopPropagation();
      if (drag) {
        const how = drag.kind === "set" ? "inside" : howAt(e, to);
        const why = whyNot(to, how);
        if (why) warn(to, why);
        else if (drag.kind === "set") place(drag.key, to, null);
        else moveFolder(drag.kind === "new" ? {} : { id: drag.id }, to, how);
      }
      setDrag(null); setOver(null);
    },
  });
  // Simon (2026-12-14: "do the same for the service menu map"): a box's top and bottom zones reach NEAR px past its
  // border, so the gap between two boxes is one box's or the other's - for a folder above / below it, for a setting
  // before it (or, below the last setting of a box, at the end of that box)
  const NEAR = 10;
  const nearBox = (x, y) => {
    let best = null;
    const look = (to, bx, by, bw, bh, kind, after) => {
      if (x < bx || x > bx + bw || y < by - NEAR || y > by + bh + NEAR) return;
      const d = y < by ? by - y : y > by + bh ? y - by - bh : 0;
      if (d === 0) return;
      if (!best || d < best.d) best = { to, how: y < by ? "before" : "after", d, kind, after };
    };
    if (drag && drag.kind !== "set") {
      for (const p of pages) if (nodeY[p.id] != null) look("pg:" + p.id, nodeX(p), nodeY[p.id], nodeW(p), M.pageH, "page");
    } else if (drag) {
      // a setting by a folder's or a parent's border goes into it
      for (const p of pages) if (nodeY[p.id] != null) look("pg:" + p.id, nodeX(p), nodeY[p.id], nodeW(p), M.pageH, "into");
      for (const r of ROOTS) look("root:" + r.id, M.rootX + ROOT_X[r.id], rootY[r.id], M.rootW, 80, "into");
      tiles.forEach((t, j) => {
        const next = tiles[j + 1] && tiles[j + 1].to === t.to ? tiles[j + 1].k : null;
        look("tile:" + t.k, tileX, t.y, M.tW, t.h, "tile", { into: t.to, before: t.k, next });
      });
    }
    return best;
  };
  // ... and a label beside the box it would land by: inside it, above or below it, or in red why not
  const dropTag = () => {
    if (!drag || !over || over.to === "pool" || over.to === "unused") return null;
    const [kind, id] = [over.to.slice(0, over.to.indexOf(":")), over.to.slice(over.to.indexOf(":") + 1)];
    let x, y, name, h;
    if (kind === "root") { x = M.rootX + ROOT_X[id]; y = rootY[id]; name = rootName(id); h = 80; }
    else if (kind === "pg") { const p = byId(id); if (!p || nodeY[id] == null) return null; x = nodeX(p); y = nodeY[id]; name = p.name; h = M.pageH; }
    else if (kind === "tile") { const t = tiles.find((q) => q.k === id); if (!t) return null; x = tileX; y = t.y; name = names[id] || label(id); h = t.h; }
    else return null;
    const how = kind === "tile" ? (over.how === "after" ? "after" : "before") : over.how;
    let why = "";
    if (over.bad) {
      why = kind === "tile" ? (drag.kind === "set" ? whySet(over.into || "", drag.key) : "Only settings go here: drop a folder on a folder or a parent.")
        : whyNot(over.to, over.how);
    }
    const pg = kind === "pg" ? byId(id) : null;
    const where = !pg || drag.kind === "set" ? "" : pg.in ? `, inside ${(byId(pg.in) || {}).name || ""}` : `, under ${rootName(pg.under)}`;
    const text = why || (how === "inside" ? `Inside ${name}` : `${how === "before" ? "Above" : "Below"} ${name}${where}`);
    const end = kind === "tile";                         // a setting's label ends at the box's right edge
    return html`<div class=${cx("pm-drop-tag", why && "bad", end && "end")} style=${{ left: Math.max(0, end ? x + M.tW : x) + "px", top: Math.max(0, how === "after" ? y + h + 8 : y - 30) + "px" }}>
      ${why ? "✕ " : how === "inside" ? "↳ " : how === "before" ? "↑ " : "↓ "}${text}</div>`;
  };
  const denied = (to) => (warning && warning.at === to ? "deny" : "");
  const ring = (to) => {
    if (warning && warning.at === to && Date.now() - warning.n < 1400) return "deny";
    if (!drag) return "";
    if (over && over.to === to) return over.bad ? "deny-over" : over.how === "before" ? "over-before" : over.how === "after" ? "over-after" : "over";
    if (drag.kind === "set") return canTake(to, drag.key) ? "can" : "full";
    return canFolder(drag.kind === "new" ? {} : { id: drag.id }, to, "inside") || canFolder(drag.kind === "new" ? {} : { id: drag.id }, to, "before") ? "can" : "full";
  };
  // Simon (2026-12-10): "when you click an item - it scrolls you down to the table screen with the item highlighted" -
  // a setting's tile opens the screen it is on with its row picked
  const openFor = (to, key) => {
    if (edit || Date.now() - editEnded < 400) return;        // renaming: stay on the map (Simon, 2026-12-03)
    const [kind, id] = to.split(":");
    if (kind === "root") onOpen(id === "custom" ? null : { level: id }, key);
    else { const p = byId(id); if (p && p.category != null) onOpen(p.category, key); }
  };
  // Simon (2026-12-02): "allow the user to click in a settings box to choose a value to set the setting at by default.
  // If the setting is put in the service menu it will inherit that setting. If they don't it will ALWAYS have that
  // setting"
  const valueEl = (k, to) => {
    const it = info[k] || {};
    const labels = it.values || [];
    // Simon (2026-12-02): "I don't understand these null values" - a setting with nothing behind it yet says so; the
    // machine's row shows 0, "Not set up yet" (Simon, 2026-12-03)
    if (it.empty) {
      return html`<select class="mm-val" disabled=${true} onClick=${(e) => e.stopPropagation()}
          title=${`Nothing set up yet: ${SET_UP_WHERE[k] || "set it up on its own tab"}. On the machine it shows 0, "Not set up yet", and does nothing.`}>
        <option>Not set up yet</option></select>`;
    }
    if (!labels.length) return null;
    const why = to === "unused" ? "Not used: not written to the card"
      : to === "pool" && !it.fixed_ok ? "This setting cannot keep a value without a row: left here it is not written. Put it in the menu to use it."
      : it.empty ? "Nothing set up for it yet: the stand-in values do nothing"
      : to === "pool" ? "Not in the menu: the machine always uses this value" : "The value the menu row starts at";
    const dis = to === "unused" || (to === "pool" && !it.fixed_ok);
    const start = html`<select class="mm-val" value=${String(Math.min(valueOf(k), labels.length))} disabled=${dis} title=${why}
        onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}
        onChange=${(e) => setValue(k, Number(e.target.value))}>
      ${labels.map((l, i) => html`<option key=${i} value=${String(i + 1)}>${l}</option>`)}
    </select>`;
    // PAD-2339: Quiet Hours' two times and its volume, set here and not on the machine
    if (it.quiet && to !== "unused") {
      return html`${start}<${QuietTimes} quiet=${it.quiet} />`;
    }
    if (it.play && to !== "unused") return html`${start}<${PlayTimes} play=${it.play} />`;     // PAD-2470
    // PAD-2068 (DoomWalrus666): the most the row offers on the machine, picked here (Practice Ball Save's seconds)
    if (!(it.mosts || []).length) return start;
    return html`${start}<select class="mm-val mm-most" value=${String(it.most)} disabled=${to === "unused"}
        title="The most seconds the row offers the operator on the machine"
        onClick=${(e) => e.stopPropagation()} onMouseDown=${(e) => e.stopPropagation()}
        onChange=${(e) => call("svcmenu.set_most", k, Number(e.target.value))}>
      ${it.mosts.map((m) => html`<option key=${m} value=${String(m)}>up to ${m} s</option>`)}
    </select>`;
  };
  const tileEl = (k, to, style, colour) => html`<div key=${k} draggable=${edit !== k}
      class=${cx("mm-tile", "sm-key-" + k, k === "edition" && "fixed",   /* Simon (2026-12-17): found by goTo from the tab it is set on */ flash === k && "flash", drag && drag.key === k && "dragging",
        warning && warning.at === "tile:" + k && "deny",
        drag && over && over.to === "tile:" + k && (over.bad ? "deny-over" : over.how === "after" ? "over-after" : "over-before"),
        to === "pool" && "in-pool", to === "unused" && "in-off", (info[k] || {}).empty && "mm-blank",
        // Simon (2026-12-16): "any setting which has been setup - make it have a colour - perhaps a dim green"
        info[k] && !info[k].empty && !info[k].standin && "mm-setup")}
      title=${[(info[k] || {}).standin ? "A stand-in: this setting is switched off, so its row is in the menu but does nothing.\nSwitch it on where it is set up to make it real."
        : (info[k] || {}).empty ? "Nothing set up for this yet. It can still go in the menu, where it shows 0 and does nothing." : "",
        k === "edition" ? "Edition: lets the operator choose which image a Multi-boot SD card starts when the machine is next turned on." : "",
        k === "edition" && edCost ? `Edition needs a row of its own. In the menu, every folder holds ${lay.rows_ed} settings instead of ${lay.rows_no_ed}.` : ""]
        .filter(Boolean).join("\n")}
      style=${{ ...style, "--pc": colour }}
      onDragStart=${(e) => { e.dataTransfer.setData("text/plain", k); setDrag({ kind: "set", key: k }); }}
      onDragEnd=${() => { setDrag(null); setOver(null); }}
      onDragOver=${(e) => {
        if (!drag) return;
        if (to === "pool" || to === "unused") { if (drag.kind === "set") e.preventDefault(); return; }   // the panel lights
        e.preventDefault(); e.stopPropagation();
        const bad = drag.kind !== "set" ? true : !!whySet(to, drag.key);
        const at = "tile:" + k;
        if (!over || over.to !== at || over.bad !== bad) setOver({ to: at, how: "before", bad, into: to });
      }}
      onDragLeave=${(e) => { if (to !== "pool" && to !== "unused" && (!e.relatedTarget || !(e.relatedTarget.closest && e.relatedTarget.closest(".sm-board-card .mm")))) setOver(null); }}
      onDrop=${(e) => {
        e.preventDefault(); e.stopPropagation();
        if (drag && drag.kind === "set") {
          const why = whySet(to, drag.key);
          if (why) warn("tile:" + k, why); else place(drag.key, to, to === "pool" || to === "unused" ? null : k);
        } else if (drag) warn("tile:" + k, "Only settings go here: drop a folder on a folder or a parent.");
        setDrag(null); setOver(null);
      }}
      onClick=${() => (to === "pool" || to === "unused" ? null : openFor(to, k))}
      ...${to === "pool" || to === "unused" ? {} : hoverOn("tile:" + k)}>
    <span class="mm-grip" aria-hidden="true">⠿</span>
    <${MapName} value=${names[k] || ""} placeholder=${label(k)} max=${lay.name_max}
      editing=${edit === k} onEdit=${(on) => setEdit(on ? k : null)}
      onSave=${(v) => { remember(); setNames({ ...names, [k]: v }); call("svcmenu.set_name", k, v); }} />
    ${valueEl(k, to)}
    <${GoTo} k=${k} />
  </div>`;
  return html`<${Card} cls="sm-board-card" title="Arrange the menu"
      sub="drag a setting onto a folder; click a box to see it on the machine"
      extra=${html`<div class="row sm-jump">
        <${Button} size="sm" onClick=${undo} disabled=${!hist.undo.length}
          title=${hist.undo.length ? "Undo the last change to the menu (Ctrl+Z)" : "Nothing to undo yet"}>↶ Undo<//>
        <${Button} size="sm" onClick=${redo} disabled=${!hist.redo.length}
          title=${hist.redo.length ? "Redo the change you undid (Ctrl+Y)" : "Nothing to redo"}>↷ Redo<//>
        <${Button} size="sm" work onClick=${() => call("svcmenu.save_layout")}
          title="Save this layout to a file: the folders, where every setting sits, the names, the values, and which settings are used">Save layout…<//>
        <${Button} size="sm" onClick=${() => { const st = snap(); call("svcmenu.load_layout").then((ok) => ok && setHist((h) => ({ undo: [...h.undo.slice(-49), st], redo: [] }))); }}
          title="Load a layout saved before (from this project or another). Settings this project does not have are skipped.">Load layout…<//>
        <${Button} cls="sm-jump-btn" onClick=${() => jumpTo(".sm-hero")}
          title="Scroll down to the machine screen below: the menu as the operator will see it">See it on the machine ↓<//>
        <${Button} size="sm" kind="ghost" icon="refresh" onClick=${() => { remember(); call("svcmenu.auto_pages"); }}
          title="Lays out the settings you have switched on the way the example layout does. Your names for them stay.">Automatic layout<//>
        ${/* Simon (2026-12-05): "When example layout is being displayed make the Example button pulse red border
             please. User needs to be aware it isnt really the best idea" */ ""}
        <${Button} size="sm" kind="ghost" icon="list" cls=${lay.example ? "sm-example-on" : ""}
          onClick=${() => { remember(); call("svcmenu.example_pages"); }}
          title=${(lay.example ? "The menu is laid out as the example now. It is only an example: arrange it for your own card before a Write.\n\n" : "")
            + "Puts every setting into an example layout, so you can see the whole menu.\nNothing is switched on or off: a setting that isn't set up shows as a stand-in and does nothing."}>Example layout<//>
        ${/* Simon (2026-12-03): "we had better have a 'Clear' button" */ ""}
        <${Button} size="sm" kind="ghost" icon="x" onClick=${() => { remember(); call("svcmenu.clear_pages"); }}
          title=${"Removes every folder and takes every setting off the map, back to the Settings panel.\nNames, values and what is switched on stay. Undo puts it back."}>Clear<//>
      </div>`}>
    ${!lay.custom && !(lay.home || []).length && !(lay.machine || []).length && !(lay.pages || []).length
      ? html`<p class="sm-start-hint">To start, drag settings out of <b>Not used</b> onto a folder,
          or press <b>Example layout</b> to see every setting in place.</p>` : null}
    <p class="small muted">Two places in the machine's menu, top first. A folder holds ${most} setting${most === 1 ? "" : "s"}${edCost ? " (Edition is a row of its own and goes anywhere a setting can)" : ""}, and
      folders go ${FOLDER_DEPTH} deep. Drop a folder on the top or bottom edge of another to put it above or below it, or on the middle to put
      it inside.
      Click a name to rename it. On the machine a list shows its folders first, then its settings.</p>
    <div class="mm-warn-row" aria-live="polite">${warning ? html`<div key=${warning.n} class="mm-warn" role="alert">⚠ ${warning.text}</div>` : null}</div>
    ${lay.no_room ? html`<p class="small mm-left-off">This game's menu has no room for these settings, so none of them show on the machine. Practice Mode still goes on the card if you add it, and is always on.</p>` : null}
    ${Object.keys(lay.left_off || {}).length ? html`<p class="small mm-left-off">Left off the card: ${Object.keys(lay.left_off).map((k) => (lay.labels || {})[k] || k).join(", ")}. The folders under Special Settings are full. Switch some settings off to make room.</p>` : null}
    <div class="mm-wrap">
    <div class="mm-scroll" ref=${fitRef}><div class="mm-fit" style=${{ width: W * fit + "px", height: H * fit + "px" }}><div class="mm" style=${{ width: W + "px", height: H + "px", transform: fit < 1 ? `scale(${fit})` : "", transformOrigin: "0 0" }}
        onDragLeave=${(e) => { if (!e.relatedTarget || !e.currentTarget.contains(e.relatedTarget)) setOver(null); }}
        onDragOver=${(e) => {
          if (!drag) return;
          const r = e.currentTarget.getBoundingClientRect();
          const near = nearBox((e.clientX - r.left) / fit, (e.clientY - r.top) / fit);
          if (near && near.kind === "into") {                 // a setting by a folder's border: into it
            e.preventDefault();
            const bad = !!whySet(near.to, drag.key);
            if (!over || over.to !== near.to || over.how !== "inside" || over.bad !== bad) setOver({ to: near.to, how: "inside", bad });
            return;
          }
          if (near && near.kind === "tile") {                 // a setting in the gap by a setting
            e.preventDefault();
            const bad = !!whySet(near.after.into, drag.key);
            if (!over || over.to !== near.to || over.how !== near.how || over.bad !== bad) setOver({ to: near.to, how: near.how, bad, into: near.after.into });
            return;
          }
          if (drag.kind === "set") { if (over) setOver(null); return; }
          e.preventDefault();
          // the folder it will go beside shows its green line while the pointer is over empty space (spaceAt)
          const { to, how } = near || spaceAt((e.clientX - r.left) / fit, (e.clientY - r.top) / fit);
          const bad = !!whyNot(to, how);
          if (!over || over.to !== to || over.how !== how || over.bad !== bad) setOver({ to, how, bad });
        }}
        onDrop=${(e) => {
          if (!drag) return;
          const r = e.currentTarget.getBoundingClientRect();
          const near = nearBox((e.clientX - r.left) / fit, (e.clientY - r.top) / fit);
          if (near && near.kind === "into") {
            e.preventDefault();
            const why = whySet(near.to, drag.key);
            if (why) warn(near.to, why); else place(drag.key, near.to, null);
            setDrag(null); setOver(null);
            return;
          }
          if (near && near.kind === "tile") {
            e.preventDefault();
            const why = whySet(near.after.into, drag.key);
            if (why) warn(near.to, why);
            else place(drag.key, near.after.into, near.how === "before" ? near.after.before : near.after.next);
            setDrag(null); setOver(null);
            return;
          }
          // Simon (2026-12-03: "I can't drag this folder to below custom code"): a folder dropped on the empty space
          // goes where spaceAt says
          if (drag.kind === "set") return;
          e.preventDefault();
          const { to, how } = near || spaceAt((e.clientX - r.left) / fit, (e.clientY - r.top) / fit);
          const why = whyFolder(drag.kind === "new" ? {} : { id: drag.id }, to, how);
          if (why) warn(to, why);
          else moveFolder(drag.kind === "new" ? {} : { id: drag.id }, to, how);
          setDrag(null); setOver(null);
        }}>
      ${bands.map((b, i) => (i ? html`<div key=${"b" + b.id} class="mm-band" style=${{ top: b.top + "px", width: W + "px" }} />` : null))}
      <svg class="mm-wires" width=${W} height=${H} aria-hidden="true">
        ${[["adjust", "machine"]].map(([a, b]) => {
          // out of Adjustments' front (its right edge), round and into Machine Settings' rear (its left edge)
          const x1 = M.rootX + ROOT_X[a] + M.rootW, y1 = rootY[a] + 40;
          const x2 = M.rootX + ROOT_X[b], y2 = rootY[b] + 40;
          // Simon (2026-12-05: "make the S clear the borders of the boxes by enough to make it look nice")
          const reach = 130;
          return html`<path key=${"h" + b} class=${cx("mm-hier", hotLines.has("hier") && "hot")}
            d=${`M${x1},${y1} C${x1 + reach},${y1} ${x2 - reach},${y2} ${x2},${y2}`} />`;
        })}
        ${lines.map((l) => wire(l.from, l.x, l.y, l.c, l.lit, l.key, hotLines.size && !hotLines.has(l.key) && "dim"))}
      </svg>
      <svg class="mm-wires mm-hot" width=${W} height=${H} aria-hidden="true">
        ${lines.filter((l) => hotLines.has(l.key)).map((l) => wire(l.from, l.x, l.y, l.c, false, "h" + l.key, "hot"))}
      </svg>
      ${dropTag()}
      ${ROOTS.map((r) => html`<div key=${"root" + r.id}
          class=${cx("mm-node mm-root", "mm-r-" + r.id, r.id === "custom" && "mm-home", ring("root:" + r.id))}
          style=${{ left: M.rootX + ROOT_X[r.id] + "px", top: rootY[r.id] + "px", width: M.rootW + "px" }}
          title=${(r.sets ? `You can attach up to ${room || "several"} folders to here and directly attach up to ${most} settings`
            : "You can only attach folders to here. Settings are not allowed.")
            + (rootRoom(r.id) ? `\nClick the name to rename it (up to ${rootRoom(r.id)} characters).`
              : r.id === "adjust" ? "\nThis name is the game's own and can't be changed." : "")}
          onClick=${() => openFor("root:" + r.id)} ...${target("root:" + r.id)} ...${hoverOn("root:" + r.id)}>
        ${rootRoom(r.id) ? html`<b><${MapName} value=${rootName(r.id)} placeholder=${r.name} max=${rootRoom(r.id)}
            editing=${edit === "root:" + r.id} onEdit=${(on) => setEdit(on ? "root:" + r.id : null)}
            onSave=${(v) => { remember(); call("svcmenu.set_root_name", r.id, v || r.name); }} /></b>`
          : html`<b>${rootName(r.id)}</b>`}
        <span class="small">${r.sets ? `${count(own[r.id])}/${most} settings on it` : "folders only"}</span>
        <span class="small muted mm-path">${rootPath(r.id)}</span>
      </div>`)}
      ${pages.map((p) => html`<div key=${"p" + p.id} draggable=${edit !== "page:" + p.id}
          data-pg=${p.id} class=${cx("mm-node mm-page", p.in && "mm-sub", ring("pg:" + p.id), flash === "page:" + p.id && "flash")}
          style=${{ left: nodeX(p) + "px", top: nodeY[p.id] + "px", width: nodeW(p) + "px", "--pc": colourOf(p.id) }}
          title=${p.category == null ? "Not on the card yet: it holds no settings" : ""}
          onDragStart=${(e) => { e.dataTransfer.setData("text/plain", "page:" + p.id); setDrag({ kind: "page", id: p.id }); }}
          onDragEnd=${() => { setDrag(null); setOver(null); }}
          onClick=${() => openFor("pg:" + p.id)} ...${target("pg:" + p.id)} ...${hoverOn("pg:" + p.id)}>
        <${FolderIcon} />
        <${MapName} value=${p.name} placeholder="Folder name" max=${lay.page_max} editing=${edit === "page:" + p.id}
          onEdit=${(on) => setEdit(on ? "page:" + p.id : null)}
          onSave=${(v) => save(home, machine, pages.map((q) => (q.id === p.id ? { ...q, name: v || q.name } : q)), null)} />
        <span class="small mm-count">${count(p.keys)}/${most}</span>
        <button type="button" class="mm-x" title="Remove this folder (and the folders in it): its settings go back to the Settings panel"
          onClick=${(e) => { e.stopPropagation(); removeFolder(p.id); }}>×</button>
      </div>`)}
      ${tiles.map((t) => tileEl(t.k, t.to, { left: tileX + "px", top: t.y + "px", width: M.tW + "px" },
        t.to.startsWith("root:") ? ROOT_COLOUR : colourOf(t.to.slice(3))))}
    </div></div></div>
    ${ask ? html`<${Modal} title="Put Edition in the menu?" onClose=${() => setAsk(null)}
        footer=${html`<${Button} kind="ghost" onClick=${() => setAsk(null)}>Cancel<//>
          <${Button} kind="primary" onClick=${() => { const a = ask; setAsk(null); place("edition", a.to, a.before, true); }}>
            Put Edition in the menu<//>`}>
      <p>Edition needs a row of its own on the machine, so it takes one of the game's spare rows away from your folders.</p>
      <p><b>Every folder will hold ${lay.rows_ed} settings instead of ${lay.rows_no_ed}</b>, and so will Machine Settings and
        Special Settings themselves.</p>
      ${ask.hit.length ? html`<p>These settings will no longer fit, so they go back to the Settings panel:</p>
          <ul class="mm-hit">${ask.hit.map((x) => html`<li key=${x.k}><b>${label(x.k)}</b> (from ${x.where})</li>`)}</ul>
          <p class="small muted">You can put them in other folders afterwards.</p>`
        : html`<p>No settings are affected right now: no folder holds more than ${lay.rows_ed}.</p>`}
      <p class="small muted">Taking Edition out of the menu again lets every folder hold ${lay.rows_no_ed} once more.</p>
    <//>` : null}
    <div class="mm-side">
    <div class=${cx("mm-pool mm-usage", full && "full")}
        title=${room ? `This game takes up to ${room} folders in all, wherever they are. Folders inside folders count too.` : ""}>
      <div class="mm-pool-hd"><b>Folders</b>${room ? html` <span class="small muted"><b>${Math.max(0, room - pages.length)}</b> of ${room} available</span>` : null}</div>
      <div class=${cx("mm-node mm-new", drag && drag.kind === "new" && "dragging", full && "full", denied("new"))}
          draggable=${!full}
          title=${full ? `No more folders: this game takes up to ${room}. Remove one to add another.`
            : "Drag onto Adjustments or Machine Settings to add a folder there. Dropped on a folder, the middle puts it inside and the top or bottom edge puts it above or below. Then drag settings onto it."}
          onMouseDown=${() => { if (full) warn("new", `No more folders: this game takes up to ${room}. Remove one to add another.`); }}
          onDragStart=${(e) => { e.dataTransfer.setData("text/plain", "new"); setDrag({ kind: "new" }); }}
          onDragEnd=${() => { setDrag(null); setOver(null); }}>
        <${FolderIcon} /> + Add Folder
      </div>
      <p class="small muted">Drag this to a parent folder to make a new child folder.</p>
    </div>
    <div class=${cx("mm-pool", ring("pool"))} ...${target("pool")}>
      <div class="mm-pool-hd"><b>Settings</b> <span class="small muted">${pool.length} of ${every.length} available</span></div>
      <p class="small muted">Drag a setting to any parent folder to make the setting appear at that position in the
        service menu.</p>
      <p class="small muted">Drag a setting back here to remove it.</p>
      <p class="small muted">A setting left here will not be shown to the machine operator.</p>
      ${pool.map((k) => tileEl(k, "pool", {}, POOL_COLOUR))}
    </div>
    <div class=${cx("mm-pool mm-off", ring("unused"))} ...${target("unused")}>
      <div class="mm-pool-hd"><b>Not used</b> <span class="small muted">${unused.length}</span></div>
      <p class="small muted">A setting here is not active at all and is not written to the card.</p>
      ${unused.map((k) => tileEl(k, "unused", {}, OFF_COLOUR))}
    </div>
    </div>
    </div>
  <//>`;
}

// round 3 (David): "make it like the multi-boot menu too where it renders the REAL thing ... if it's not performant,
// then add a check-box to toggle it and leave it off by default" - the game itself in the emulator. Its first read
// starts the game, the next ones are seconds (PAD-2596)
function Real({ s, page, pi, sel }) {
  return html`<div class="sm-real">
    <${Check} checked=${s.real_on} label="Show the real menu from the emulator" title=${s.real_note}
      onChange=${(v) => { call("svcmenu.set_real", v); if (v && page) call("svcmenu.render", pi, sel); }} />
    ${s.real_on ? html`<div class="sm-real-bd">
      <div class="row"><${Button} size="sm" icon="refresh" disabled=${s.real_busy || !page}
          onClick=${() => call("svcmenu.render", pi, sel)}>Read the real menu<//>
        <span class="small muted">${s.real_note}</span></div>
      ${s.real_busy ? html`<div class="sm-wait"><${Spinner} /> Reading the page from the game. The first one waits for the game to start…</div>`
        : s.real_why ? html`<${Note} kind="warn">${s.real_why}<//>`
        : s.real_png ? html`<figure class="sm-real-fig"><img src=${mediaUrl(s.real_png)} alt=${"The game's own " + (s.real_for || "menu")} />
            <figcaption class="small muted">The game itself, in the emulator: ${s.real_for}</figcaption></figure>`
        : null}
    </div>` : null}
  </div>`;
}

// round 5 (David): "better highlight the 'custom code' tab and how the user gets there": the way there at the machine,
// and the Machine Settings list drawn with the page lit, as the operator steps to it
// Simon (2026-12-02): "I can't go back up levels ? I need to be able to click these ... to go to them on the service
// menu" - each step of the way opens that level's screen; the levels above Custom Code are the game's own lists
const LEVELS = {
  menu: { title: "Service menu", rows: ["Quick Adjustments", "Diagnostics", "Device Tests", "Audits", "Adjustments",
    "Stern Insider Connected", "Utilities"], go: { Adjustments: "adjust" } },
  adjust: { title: "Adjustments", rows: ["Pricing", "Game Play Settings", "Machine Settings"], go: { "Machine Settings": "machine" } },
};
// Simon (2026-12-03): the owner's name for Machine Settings, where the screens name it
const machineName = (menu) => ((menu && menu.roots) || {}).machine || "Machine Settings";
const levelOf = (level, menu) => (level !== "adjust" ? LEVELS[level] : {
  title: "Adjustments", rows: ["Pricing", "Game Play Settings", machineName(menu)], go: { [machineName(menu)]: "machine" } });

function WayThere({ menu, page, level, setLevel, onOwn, onSub }) {
  const own = menu.own;
  const dmd = page && page.style === "dmd";
  if (dmd) {
    return html`<div class="sm-way"><div class="sm-way-steps">${["Service menu", "Adjustments", "Standard Adjustments",
      "the last rows"].map((t, i) => html`<span key=${i} class="sm-way-step">${t}</span>`)}</div>
      <p class="small muted sm-way-note">This game has the older dot-matrix menu, with no pages to add: the app's rows are
      the last ones of Standard Adjustments (press minus on the first row to go round to them).</p></div>`;
  }
  // Simon (2026-12-02): a page of ours may hang under Adjustments or Machine Settings too
  const under = page && page.parent != null ? page.under || "custom" : "custom";
  const steps = [["Service menu", "menu"], ["Adjustments", "adjust"],
    ...(under !== "adjust" ? [[machineName(menu), "machine"]] : []),
    ...(under === "custom" ? [[own || (page && page.name) || "…", "own"]] : []),
    // Simon (2026-12-02: "ONE more folder level"): a folder in a folder is reached through that folder
    ...(page && page.parent != null && (menu.pages || []).some((q) => q.category === page.parent && q.parent != null)
      ? [[(menu.pages.find((q) => q.category === page.parent && q.parent != null) || {}).name, "dad"]] : []),
    ...(page && page.parent != null ? [[page.name, "sub"]] : [])];
  const at = level || (page && page.parent != null ? "sub" : "own");
  return html`<div class="sm-way">
    <div class="sm-way-steps" aria-label="The way there at the machine">
      ${steps.map(([t, lv], i) => html`<button type="button" key=${i} class=${cx("sm-way-step", lv === at && "last")}
          title=${lv === at ? "Shown below" : `Show ${t} on the machine screen`}
          onClick=${() => (lv === "own" ? onOwn() : lv === "sub" ? setLevel(null) : lv === "dad" ? onSub(page.parent)
            : setLevel(lv))}>${t}</button>
        ${i < steps.length - 1 ? html`<span class="sm-way-sep">›</span>` : null}`)}
    </div>
    <p class="small muted sm-way-note">${own || under !== "custom" ? `Open the coin door, press SELECT for the service
      menu, then ${steps.slice(1).map((x) => x[0]).join(", ")}. Click a step to see that screen.`
      : "The app's rows are on the page below."}</p>
  </div>`;
}

function LevelScreen({ menu, level, setLevel, onOwn, onSub, colourOf, ed, want }) {
  const own = menu.own || "Special Settings";
  const lv = level === "machine"
    ? { title: machineName(menu), rows: menu.machine_list || [], go: { [own]: "own" } }
    : levelOf(level, menu);
  // Simon (2026-12-02): the app's pages here (a list shows its pages, then its settings), and its settings on Machine
  // Settings itself
  const links = (level === "machine" ? menu.machine_links : level === "adjust" ? menu.adjust_links : null) || [];
  const mine = (level === "machine" ? menu.machine_rows : null) || [];
  const up = { adjust: "menu", machine: "adjust" }[level];
  // Simon (2026-12-10): the app's rows here are picked first, as on the machine, so their help shows (and changes); a
  // second click opens a folder
  const [pick, setPick] = useState(null);           // "l<category>" or "r<key>"
  useEffect(() => { setPick(want && mine.some((r) => r.key === want.key) ? "r" + want.key : null); }, [level, want]);
  const picked = pick && pick[0] === "l" ? links.find((l) => "l" + l.link === pick)
    : pick ? mine.find((r) => "r" + r.key === pick) : null;
  const row = picked ? (picked.link != null ? { caption: picked.name, help: picked.help || "", link: picked.link, ours: true }
    : { ...picked, ours: true }) : null;
  // Simon (2026-12-13): a folder the card lists after the settings here (link.after) is drawn below them
  const linkRow = (l) => html`<button type="button" key=${"l" + l.link}
      class=${cx("sm-row ours link", (!pick || pick === "l" + l.link) && "on", pick === "l" + l.link && "picked")}
      style=${colourOf ? { "--pc": colourOf(l.link) } : null}
      title=${pick === "l" + l.link ? `Open ${l.name}` : `Show ${l.name}'s help. Click again to open it`}
      onClick=${() => (pick === "l" + l.link ? onSub(l.link) : setPick("l" + l.link))}>
      <span class="sm-cap">${l.name} ›</span></button>`;
  return html`${up ? html`<div class="row sm-sub-back"><${Button} size="sm" kind="ghost" icon="left"
      onClick=${() => setLevel(up)} title="As the machine's BACK button">Back<//></div>` : null}
    <div class="sm-screen sm-list-screen" aria-label=${lv.title}>
      <div class="sm-title">${lv.title}</div>
      <div class="sm-body"><div class="sm-rows sm-list-rows">
        ${lv.rows.map((n) => {
          const go = lv.go[n];
          return html`<button type="button" key=${n} class=${cx("sm-row", go && "on ours")} disabled=${!go}
              title=${go ? `Open ${n}` : "The game's own: nothing of the app's here"}
              onClick=${() => (go === "own" ? onOwn() : go && setLevel(go))}><span class="sm-cap">${n}</span></button>`;
        })}
        ${links.filter((l) => !l.after).map(linkRow)}
        ${mine.map((r) => html`<button type="button" key=${"r" + r.key} class=${cx("sm-row ours", pick === "r" + r.key && "on picked")}
            title="Show its help" onClick=${() => setPick("r" + r.key)}>
            <span class="sm-cap">${r.caption}</span><span class="sm-val">${r.value}</span></button>`)}
        ${links.filter((l) => l.after).map(linkRow)}
      </div>
      ${row ? html`<${HelpBox} r=${row} now="" ed=${ed} />`
        : level === "machine" && menu.own_help ? html`<div class="sm-help"><div class="sm-help-text">${menu.own_help}</div></div>` : null}
      </div>
    </div>`;
}

function PageView({ page, picks, setPicks, sel, setSel, readOnly, onOpen, onBack, colourOf, ed }) {
  const rows = shownRows(page, picks);
  return html`${onBack ? html`<div class="row sm-sub-back"><${Button} size="sm" kind="ghost" icon="left" onClick=${onBack}
        title="As the machine's BACK button">Back<//></div>` : null}
    ${page.style === "dmd" ? html`<${DmdScreen} page=${page} sel=${sel} setSel=${setSel} picks=${picks} />`
      : html`<${Screen} page=${page} sel=${sel} setSel=${setSel} picks=${picks} onOpen=${readOnly ? null : onOpen}
          colourOf=${colourOf} ed=${readOnly ? null : ed} />`}
    ${readOnly ? null : html`<${Stepper} row=${rows[sel]} picks=${picks} setPicks=${setPicks} onOpen=${onOpen} />`}`;
}

export default function ServiceMenuTab() {
  const s = useNs("svcmenu");
  const menu = s.menu;
  const pages = (menu && menu.pages) || [];
  // the app's page (Custom Code, or the page holding its rows) first; the game's others read-only, secondary
  const oi = pages.findIndex((p) => p.ours && p.parent == null);
  // Simon (2026-12-02): the sub-pages of Custom Code open from it, as at the machine
  const [sub, setSub] = useState(null);
  const [level, setLevel] = useState(null);           // Simon (2026-12-02): a level above Custom Code shown, or none
  const lay = s.layout || {};
  const colourOf = (cat) => {
    const i = (lay.pages || []).findIndex((p) => p.category === cat);
    return i < 0 ? null : PAGE_COLOURS[i % PAGE_COLOURS.length];
  };
  // Simon (2026-12-10): the setting whose tile was clicked, picked on the screen it opens
  const [want, setWant] = useState(null);
  const openFromMap = (cat, key) => {
    if (cat && cat.level) { setSub(null); setLevel(cat.level); }
    else { setLevel(null); setSub(cat == null ? null : cat); }
    setWant(key ? { key, n: Date.now() } : null);
    jumpTo(".sm-hero");
  };
  const ed = { lay };
  const si = sub == null ? -1 : pages.findIndex((p) => p.category === sub && p.parent != null);
  const ours = si >= 0 ? pages[si] : oi >= 0 ? pages[oi] : null;
  const others = pages.filter((p, i) => i !== oi && p.parent == null);
  const [sel, setSel] = useState(0);
  const [picks, setPicks] = useState({});
  const [qi, setQi] = useState(0);
  const [qsel, setQsel] = useState(0);
  const other = others[Math.min(qi, others.length - 1)];
  // Simon (2026-12-10): the row picked stays picked when the menu is read again (after a help line or name is changed);
  // a folder opened starts on its first row of the app's, or on the setting whose tile was clicked on the map
  const [mem] = useState({ id: null });
  const rowId = (r) => (r ? (r.link != null ? "l" + r.link : "k" + r.key) : null);
  useEffect(() => { if (ours && ours.rows[sel]) mem.id = rowId(ours.rows[sel]); }, [sel, sub]);
  useEffect(() => {
    if (!ours) return;
    const first = ours.rows.findIndex((r) => r.ours);
    const at = want ? ours.rows.findIndex((r) => r.key === want.key && !r.link) : -1;
    setSel(at >= 0 ? at : first < 0 ? 0 : first);
  }, [sub, want]);
  useEffect(() => {
    if (!ours) return;
    const kept = ours.rows.findIndex((r) => rowId(r) === mem.id);
    const first = ours.rows.findIndex((r) => r.ours);
    setSel(kept >= 0 ? kept : first < 0 ? 0 : first);
  }, [menu]);
  const openSub = (c) => { setLevel(null); setSub(c); };
  const backSub = si >= 0 ? () => {
    const dad = pages[si].parent;
    if (pages.some((q) => q.category === dad && q.parent != null)) {   // a folder in a folder: back to that folder
      const into = pages.find((q) => q.category === dad && q.parent != null);
      setSub(dad);
      const at = into.rows.findIndex((r) => r.link === sub);
      if (at >= 0) setTimeout(() => setSel(at), 0);
      return;
    }
    const up = pages[si].under;
    if (up === "machine" || up === "adjust") { setSub(null); setLevel(up); return; }
    const home = oi >= 0 ? pages[oi] : null;
    setSub(null);
    const at = home ? home.rows.findIndex((r) => r.link === sub) : -1;
    if (at >= 0) setTimeout(() => setSel(at), 0);
  } : null;
  useEffect(() => { setQsel(0); }, [qi, menu]);
  const rows = ours ? shownRows(ours, picks) : [];
  // Simon (2026-12-03: "The apps page - what is that?"): with Special Settings a folder, nothing of the app's sits on a
  // page of its own - the machine screen starts on Machine Settings (or Adjustments), where its folders are listed
  const startLevel = (menu && ((menu.machine_links || []).length || (menu.machine_rows || []).length)) ? "machine"
    : (menu && (menu.adjust_links || []).length) ? "adjust" : null;
  const shownLevel = level || (ours ? null : startLevel);
  const onKey = (e) => {
    if (!ours || (e.target.closest && e.target.closest(".sm-others"))) return;
    if (e.key === "ArrowDown") { setSel(Math.min(rows.length - 1, sel + 1)); e.preventDefault(); }
    if (e.key === "ArrowUp") { setSel(Math.max(0, sel - 1)); e.preventDefault(); }
  };
  return html`<div class="page sm-page" onKeyDown=${onKey}>
    <${PageHead} title="Service menu" sub=${s.intro}>
      ${s.project ? html`<${Button} size="sm" icon="refresh" onClick=${() => call("svcmenu.refresh")}>Read again<//>` : null}
    <//>
    ${!s.project ? html`<${Empty} icon="list" title="No project">${s.none_why}<//>`
      : s.reading && !menu ? html`<${SkelBody} ns="svcmenu" text="Reading the game's menu…" />`
      : s.why ? html`<${Note} kind="warn">${s.why}<//>`
      : html`<div class=${cx("sm-layout", lay.on && "map-on")}>
        <div class="sm-main">
          ${/* Simon (2026-12-02: "I cannot see any way to drag and drop?" - it was under the machine's screen): first */
            lay.on ? html`<${MenuMap} lay=${lay} settings=${s.settings} onOpen=${openFromMap} colourOf=${colourOf} />` : null}
          <${Card} cls="sm-hero" title=${ours && !shownLevel ? (menu.own || ours.name) : "On the machine"}
              sub=${menu.source ? html`read from <span class="mono">${menu.source}</span>` : null}
              extra=${lay.on ? html`<${Button} cls="sm-jump-btn" onClick=${() => jumpTo(".sm-board-card")}
                title="Scroll back up to the map, where you arrange the menu">↑ Back to the map<//>` : null}>
            ${!ours && shownLevel ? html`<${LevelScreen} menu=${menu} level=${shownLevel} setLevel=${setLevel}
                onOwn=${() => { setLevel(null); setSub(null); }} onSub=${openSub} colourOf=${colourOf} ed=${ed} want=${want} />`
              : ours ? html`<${WayThere} menu=${menu} page=${ours} level=${level} setLevel=${setLevel} onSub=${openSub}
                  onOwn=${() => { setLevel(null); setSub(null); }} />
                ${level ? html`<${LevelScreen} menu=${menu} level=${level} setLevel=${setLevel}
                    onOwn=${() => { setLevel(null); setSub(null); }} onSub=${openSub} colourOf=${colourOf} ed=${ed} want=${want} />`
                  : html`<${PageView} page=${ours} picks=${picks} setPicks=${setPicks} sel=${sel} setSel=${setSel}
                    onOpen=${openSub} onBack=${backSub || (() => setLevel("machine"))} colourOf=${colourOf} ed=${ed} />`}
                <${Real} s=${s} page=${ours} pi=${si >= 0 ? si : oi} sel=${sel} />`
              : html`<${Empty} icon="list" title="Nothing of the app's in the menu yet">Drag a setting onto a folder in the
                  map above and it shows here, as the machine will show it.<//>`}
            ${menu.wide ? html`<p class="small muted">Folders the game itself puts on a page are not listed here. The real menu shows them.</p>` : null}
          <//>
          ${others.length ? html`<details class="sm-others">
            <summary>The game's other pages <span class="muted small">(read-only: nothing on them is changed)</span></summary>
            <${Seg} value=${qi} options=${others.map((p, i) => ({ value: i, label: p.name }))} onChange=${(v) => setQi(Number(v))} />
            <div class="small muted sm-path">${other.path}</div>
            <${PageView} page=${other} picks=${{}} setPicks=${() => {}} sel=${qsel} setSel=${setQsel} readOnly=${true} />
          </details>` : null}
        </div>
        ${lay.on ? null : html`<${Rows} s=${s} menu=${menu} />`}
      </div>`}
  </div>`;
}
