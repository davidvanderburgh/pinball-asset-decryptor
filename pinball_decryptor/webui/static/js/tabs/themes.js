// The Themes tab (Simon, 2026-12-16): "Themes should have its own tab, it should pick from an existing music mode in
// that tab. The service menu item simply chooses a theme. In the tab we expose how many themes and what each contains.
// The video look should leverage the colour profile setup - no independent controls, in the tab (like with scenes) have
// a side callout for the colour profiling - same code."
// Python: webui/tabs/themes.py (ns "themes"); the themes themselves are the image sets service's (ns "imgsets").
// The video look is edited in the Colors bar (color_pane.js ColorBar, as Scenes and Video host it) on the theme's key
// "@<n>:theme video" - a profile kept where a clip's own is.
import { html, useState, useEffect, PageHead, Empty, Select, Button, Field, Note, Check, Icon, Modal, Chip, Card, call }
  from "../core/ui.js";
import { useNs } from "../core/store.js";
import { goTo } from "../core/goto.js";
import { YearRing } from "../core/schedule_art.js";
import { MONTHS, MONTH_DAYS, two } from "../core/schedule_math.js";
import { ColorBar, barOpenAtStart, rememberBarOpen } from "./color_pane.js";

export const css = true;

const INTRO = "Each theme is a version of the game's look: its own pictures, a color look for every video, and its "
  + "own music. Theme 1 is the project as it is. The operator picks a theme in the service menu (Themes), and it "
  + "shows from the next power up. A theme with dates shows by itself on those days, every year.";

// PAD-2497: American Pinball, Barrels of Fun, Spooky, Pinball Brothers and Dutch Pinball - picked on our settings page, and it changes there and then
const INTRO_PAGE = "Each theme is a version of the game's look: its own pictures, its own videos, a color look, and its "
  + "own music. Theme 1 is the project as it is. The player picks a theme on the machine: with no game going, hold both "
  + "flippers for 5 seconds and change the Theme row. Most of it changes at once. A theme with dates shows by itself on those days, every year.";
const INTRO_JJP = "Each theme is a version of the game's look: its own pictures, its own videos, a color look, and its "
  + "own music. Theme 1 is the project as it is. The operator picks a theme in the game's menu, under SETTINGS, CUSTOM "
  + "CODE. Videos and music change at once, pictures at the next power up. A theme with dates shows by itself on "
  + "those days, every year.";

const TIPS = {
  dates: "Shows this theme by itself on these days, every year. The machine changes over when the game next starts, and "
    + "goes back to the usual theme after the last day. If the operator picks another theme meanwhile, their pick stays.",
  pictures: "Pictures this theme shows instead of theme 1's. Choose them on the Images tab with this theme picked.",
  clips: "Videos this theme plays instead of theme 1's. Choose them on the Video tab with this theme picked. Each one "
    + "is a whole video file on the machine.",
  scenes: "Scenes this theme lays out its own way: what is moved, resized, hidden or added there. Edit them on the "
    + "Scenes tab with this theme picked.",
  colours: "Pictures with a color profile of their own in this theme.",
  video: "A color look over every video the game plays while this theme is picked: black and white, sepia, warmer, "
    + "darker. Pictures and text are not changed.",
  videoEdit: "Opens the Colors bar on this theme's video look.",
  music: "The music this theme plays. Pick one of the project's Music modes. With none picked, the Music Mode row in "
    + "the machine's menu decides, as without themes.",
  noMusic: "The project has no Music modes yet. Make them on the Audio tab.",
  add: "Adds a theme. It starts the same as theme 1.",
  save: "Saves this theme to a file: its pictures, their color profiles, its scene edits, its video look, and which videos and music "
    + "it uses. Load it into this project or another one.",
  load: "Loads a saved theme as a new theme, or into one you have. Where something is already there and different, "
    + "you choose Replace or Skip.",
  inPictures: "Puts the theme's pictures inside the theme file. Unticked, the file names where they are, and loading "
    + "looks for them there. On by default.",
  inVideos: "Puts the theme's videos inside the theme file. They can make it big. Unticked, the file names where they "
    + "are, and loading looks for them there.",
  inMusic: "Puts the music files of the theme's music mode inside the theme file. They can make it big. Unticked, the "
    + "file names where they are, and loading looks for them there.",
  good: "Every file this theme uses is on this PC.",
  bad: "Some files this theme uses are not on this PC. Click to see which, and where they should be.",
  rowOn: "The Themes row is on the card. The operator picks a theme with it, and that also sets Image Set and Music "
    + "Mode to the theme's. Move or rename it on the Service menu tab.",
  rowOff: "Without the Themes row, the operator can't pick a theme on the machine, and the themes' video looks and "
    + "music are left off the card. Image Set alone picks only the pictures.",
};

// Simon (2026-12-16): "We need a new service item in there for THEMES" - whether it is on the card, and a way to it
// PAD-2497: what this game's themes can't change, and why (plugins/mode_themes.py refusals)
function CannotLine({ no }) {
  if (no.why) return html`<${Note} kind="err">${no.why}<//>`;
  const said = [["pictures", "Pictures"], ["clips", "Videos"], ["look", "Video look"], ["music", "Music"]]
    .filter(([k]) => no[k] && !(k === "look" && no.look === no.clips));
  return html`${said.map((x) => html`<${Note} key=${x[0]}><b>${x[1]}:</b> ${no[x[0]]}<//>`)}`;
}

function RowLine({ rows }) {
  const on = !!rows.themes;
  const tip = on ? TIPS.rowOn : TIPS.rowOff;
  const words = on ? "Service menu: the Themes row picks the theme on the machine."
    : "Service menu: the Themes row is not on the card, so the operator can't pick a theme.";
  return html`<div class=${`themes-row ${on ? "on" : "off"}`} title=${tip}>
    <${Icon} name=${on ? "check" : "warn"} />
    <span>${words}</span>
    <span class="sp"></span>
    ${on ? null : html`<${Button} size="xs" kind="primary" onClick=${() => call("themes.tick_row", true)}>Put it on the card<//>`}
    <${Button} size="xs" onClick=${() => goTo({ tab: "svcmenu" })}>Service menu tab<//>
  </div>`;
}

// Simon (2026-12-16): "some kind of count with what we are missing - or perhaps 'GOOD' if everything is there"
function FilesState({ t }) {
  const [open, setOpen] = useState(false);
  const gone = t.missing || [];
  if (!gone.length) return html`<span title=${TIPS.good}><${Chip} kind="ok" sm>Files: GOOD<//></span>`;
  return html`<span title=${TIPS.bad}><${Chip} kind="warn" sm onClick=${() => setOpen(true)}>Files: ${gone.length} missing<//>
    ${open ? html`<${MissingList} title=${`Theme ${t.n} (${t.name}): files not on this PC`} gone=${gone}
      onClose=${() => setOpen(false)} />` : null}</span>`;
}

// each file that is not there: what it is, where it should be, and the folder in Explorer
function MissingList({ title, gone, onClose }) {
  return html`<${Modal} title=${title} icon="warn" xwide sticky onClose=${onClose}
      footer=${html`<${Button} kind="primary" onClick=${onClose}>Close<//>`}>
    <p class="small muted">Put each file back where it was, or choose another one for it (Images or Video tab with
      this theme picked, or the Audio tab for music). The theme plays theme 1's in its place until then.</p>
    <table class="themes-missing"><thead><tr><th>What</th><th>For</th><th>Where it should be</th><th></th></tr></thead>
      <tbody>${gone.map((g) => html`<tr>
        <td>${g.what}</td><td class="mono small">${g.rel}</td>
        <td class="mono small themes-path">${g.path || "(no file named)"}</td>
        <td><${Button} size="xs" icon="folder" disabled=${!g.folder && !g.path}
          title=${g.folder ? `Opens ${g.folder} in Explorer` : "No folder of it is on this PC"}
          onClick=${() => call("themes.reveal", g.path || g.folder)}>Show in Explorer<//></td></tr>`)}</tbody></table>
  <//>`;
}

// Simon: "if there are conflicts - ask user to replace or skip (like a file copy)"
function LoadDialog({ first, names, onClose }) {
  const [into, setInto] = useState("0");                // Simon (2026-12-16): a new theme unless he picks one
  const [step, setStep] = useState("start");          // start -> ask -> done
  const [conflicts, setConflicts] = useState([]);
  const [at, setAt] = useState(0);
  const [answers, setAnswers] = useState({});
  const [rest, setRest] = useState(false);
  const [result, setResult] = useState(null);
  const options = [{ value: "0", label: "As a new theme" }]
    .concat(names.slice(1).map((n, i) => ({ value: String(i + 2), label: `Into theme ${i + 2} (${n})` })));
  const apply = async (got) => {
    const r = await call("themes.load_apply", Number(into), got);
    if (r) { setResult(r); setStep("done"); } else onClose();
  };
  const go = async () => {
    const info = await call("themes.load_check", Number(into));
    const cs = (info && info.conflicts) || [];
    if (!cs.length) return apply({});
    setConflicts(cs); setAt(0); setAnswers({}); setStep("ask");
    return null;
  };
  const answer = (what) => {
    const got = { ...answers };
    const until = rest ? conflicts.length : at + 1;
    for (let i = at; i < until; i++) got[conflicts[i].id] = what;
    setAnswers(got);
    if (until >= conflicts.length) apply(got);
    else setAt(until);
  };
  if (step === "done" && result) {
    return html`<${Modal} title=${`Loaded as theme ${result.n} (${result.name})`} icon="check" wide sticky onClose=${onClose}
        footer=${html`<${Button} kind="primary" onClick=${onClose}>Done<//>`}>
      <p>${result.done.length} part(s) set. The Images, Video and Themes tabs show them with theme ${result.n} picked.</p>
      ${result.skipped.length ? html`<p><b>Skipped:</b> ${result.skipped.join(", ")}</p>` : null}
      ${result.missing.length ? html`<${Note} kind="warn">${result.missing.length} file(s) are not on this PC. The
        theme's "Files" button on its card shows this list again whenever you need it.<//>
        <${MissingList} title="Files not on this PC" gone=${result.missing} onClose=${() => setResult({ ...result, missing: [] })} />`
        : html`<${Note} kind="ok">Files: GOOD. Every file the theme uses is on this PC.<//>`}
    <//>`;
  }
  if (step === "ask") {
    const c = conflicts[at];
    const left = conflicts.length - at;
    return html`<${Modal} title="Already there" icon="warn" sticky onClose=${onClose}
        footer=${html`<${Button} kind="primary" onClick=${() => answer("replace")}>Replace<//>
          <${Button} onClick=${() => answer("skip")}>Skip<//><${Button} kind="ghost" onClick=${onClose}>Cancel<//>`}>
      ${/^[a-z]+-(:|$)/.test(c.id)
        ? html`<p>This theme has its own <b>${c.what}</b>, and the theme file has none.</p>
          <p class="small">In this project now: ${c.mine}<br />In the theme file: ${c.theirs}</p>
          <p class="small muted">Replace takes it away, as the theme file has it. Skip keeps it.</p>`
        : html`<p>The theme you are loading has its own <b>${c.what}</b>.</p>
          <p class="small">In this project now: ${c.mine}<br />In the theme file: ${c.theirs}</p>`}
      ${left > 1 ? html`<${Check} checked=${rest} label=${`Do this for the other ${left - 1} as well`}
        onChange=${setRest} />` : null}
    <//>`;
  }
  const other = first.game && first.this_game && first.game !== first.this_game;
  return html`<${Modal} title=${`Load theme "${first.name}"`} icon="upload" sticky onClose=${onClose}
      footer=${html`<${Button} kind="primary" onClick=${go}>Load<//><${Button} onClick=${onClose}>Cancel<//>`}>
    <p>${first.pictures} picture(s), ${first.scenes ? `${first.scenes} edited scene(s), ` : ""}${first.clips} video(s)${first.look ? ", a video look" : ""}${first.music
      ? `, music (${first.music})` : ""}.</p>
    ${other ? html`<${Note} kind="warn">It was made for ${first.game}; this project is ${first.this_game}. Pictures and
      videos this game does not have are left out.<//>` : null}
    ${first.same_name ? html`<p class="small">This project already has a theme called ${first.name}. As a new theme it
      gets a name of its own.</p>` : null}
    <label class="small">Load it <${Select} sm value=${into} options=${options} onChange=${setInto} /></label>
    <p class="small muted">${into === "0" ? "A new theme is added with everything in the file."
      : "The file's parts go into that theme. Where the theme already has something different, you choose Replace or Skip."}</p>
  <//>`;
}

function count(n, one, many) { return `${n} ${n === 1 ? one : many}`; }

// A day of the year, "MM-DD": a date box would ask for a year too (PAD-2550)
function DayPick({ value, what, onChange }) {
  const [m, d] = value.split("-").map(Number);
  const put = (month, day) => onChange(`${two(month)}-${two(Math.min(day, MONTH_DAYS[month - 1]))}`);
  const days = Array.from({ length: MONTH_DAYS[m - 1] }, (_x, i) => String(i + 1));
  return html`<span class="themes-day"><span class="themes-day-k">${what}</span>
    <${Select} sm value=${String(d)} options=${days}
      onChange=${(v) => put(m, Number(v))} />
    <${Select} sm value=${String(m)} options=${MONTHS.map((name, i) => ({ value: String(i + 1), label: name }))}
      onChange=${(v) => put(Number(v), d)} /></span>`;
}

function ThemeDates({ t }) {
  const put = (from, to) => call("themes.set_dates", t.n, from, to);
  const d = t.dates;
  const over = t.dates_over || [];
  return html`<div class="themes-cell themes-dates" title=${TIPS.dates}>
    <span class="themes-k"><${Icon} name="clock" /> Dates</span>
    ${t.n === 1 ? html`<span class="themes-v">The usual look</span>` : html`
      <span class="themes-v"><${Check} checked=${!!d} label="Show by date"
        onChange=${(v) => (v ? put("12-01", "12-31") : put("", ""))} /></span>
      ${d ? html`<span class="themes-days"><${DayPick} what="From" value=${d.from} onChange=${(v) => put(v, d.to)} />
        <${DayPick} what="To" value=${d.to} onChange=${(v) => put(d.from, v)} /></span>` : null}
      ${d && d.to < d.from ? html`<span class="small muted">Runs over New Year.</span>` : null}
      ${over.length ? html`<span class="small muted">${over.join(", ")} shows instead on the days both have.</span>` : null}`}
  </div>`;
}

function ThemeCard({ t, last, s, editing, openLook }) {
  const music = s.music || [];
  const options = [{ value: "0", label: "As the Music Mode row" }]
    .concat(music.map((name, i) => ({ value: String(i + 1), label: `${i + 1}: ${name}` })));
  const one = t.n === 1;
  const lookWords = !t.video_on ? "Off: videos play as they are."
    : t.video_shows ? `On: “${t.video_name}”.` : "On, but its profile changes nothing yet.";
  return html`<section data-ak=${t.n} class=${`card themes-card${editing ? " themes-editing" : ""}`}>
    <div class="hd themes-hd">
      <span class="themes-num mono">${t.n}</span>
      <${Field} sm value=${t.name} maxLength=${24} width=${200} title="Its name, as the machine shows it"
        onChange=${() => {}} onCommit=${(v) => { if (v.trim() && v.trim() !== t.name) call("themes.rename", t.n, v.trim()); }} />
      ${one ? html`<span class="small muted">the project as it is</span>` : null}
      <span class="sp"></span>
      <${FilesState} t=${t} />
      <${Button} size="sm" kind=${t.saved ? "" : "primary"} icon="download"
        title=${t.saved ? `${TIPS.save} Saved: nothing has changed since it was saved to ${t.saved_to}. Click to save it again.`
          : `${TIPS.save} ${t.saved_to ? "It has changed since it was saved." : "It has not been saved yet."}`}
        onClick=${() => call("themes.save_theme", t.n)}>Save…<//>
      ${one ? html`<span class="themes-acts themes-acts-off">
        <span title="You cannot re-order the main theme"><${Button} size="sm" kind="ghost" icon="up" disabled /></span>
        <span title="You cannot re-order the main theme"><${Button} size="sm" kind="ghost" icon="down" disabled /></span>
        <span title="You cannot delete the main theme"><${Button} size="sm" kind="ghost" icon="trash" disabled /></span>
      </span>` : html`<span class="themes-acts">
        <${Button} size="sm" kind="ghost" icon="up" title="Move up" disabled=${t.n < 3} onClick=${() => call("themes.move", t.n, t.n - 1)} />
        <${Button} size="sm" kind="ghost" icon="down" title="Move down" disabled=${last} onClick=${() => call("themes.move", t.n, t.n + 1)} />
        <${Button} size="sm" kind="ghost" icon="trash" title="Remove this theme and everything made for it"
          onClick=${() => call("themes.remove", t.n)} />
      </span>`}
    </div>
    <div class="bd themes-grid">
      <div class="themes-cell" title=${TIPS.pictures}>
        <span class="themes-k"><${Icon} name="image" /> Pictures</span>
        <span class="themes-v">${one ? "The project's own" : t.pictures ? count(t.pictures, "picture changed", "pictures changed") : "Same as theme 1"}</span>
        <${Button} size="xs" onClick=${async () => { await call("themes.pictures", t.n); goTo({ tab: "images" }); }}>Edit pictures<//>
      </div>
      <div class="themes-cell" title=${TIPS.clips}>
        <span class="themes-k"><${Icon} name="video" /> Videos</span>
        <span class="themes-v">${one ? "The project's own" : t.clips ? count(t.clips, "video changed", "videos changed") : "Same as theme 1"}</span>
        <${Button} size="xs" onClick=${async () => { await call("themes.pictures", t.n); goTo({ tab: "video" }); }}>Edit videos<//>
      </div>
      ${s.page ? null : html`<div class="themes-cell" title=${TIPS.scenes}>
        <span class="themes-k"><${Icon} name="scenes" /> Scenes</span>
        <span class="themes-v">${one ? "The project's own" : t.scenes ? count(t.scenes, "scene of its own", "scenes of its own") : "Same as theme 1"}</span>
        <${Button} size="xs" onClick=${async () => { await call("themes.pictures", t.n); goTo({ tab: "scenes" }); }}>Edit scenes<//>
      </div>`}
      ${s.page ? null : html`<div class="themes-cell" title=${TIPS.colours}>
        <span class="themes-k"><${Icon} name="brush" /> Picture colors</span>
        <span class="themes-v">${one ? "The project's own" : t.colours ? count(t.colours, "picture", "pictures") : "Same as theme 1"}</span>
      </div>`}
      <div class="themes-cell" title=${TIPS.video}>
        <span class="themes-k"><${Icon} name="film" /> Video look</span>
        <span class="themes-v"><${Check} checked=${!!t.video_on} label=${lookWords}
          onChange=${(v) => { call("themes.set_video", t.n, v); if (v) openLook(t.n); }} /></span>
        <${Button} size="xs" kind=${editing ? "primary" : ""} title=${TIPS.videoEdit} disabled=${!t.video_on}
          onClick=${() => openLook(t.n)}>Edit look<//>
      </div>
      <div class="themes-cell" title=${music.length ? TIPS.music : TIPS.noMusic}>
        <span class="themes-k"><${Icon} name="music" /> Music</span>
        <span class="themes-v"><${Select} sm value=${String(t.music || 0)} options=${options} disabled=${!music.length}
          onChange=${(v) => call("themes.set_music", t.n, Number(v))} /></span>
      </div>
      ${s.can_date ? html`<${ThemeDates} t=${t} />` : null}
    </div>
  </section>`;
}

export default function ThemesTab() {
  const s = useNs("themes");
  const [fresh, setFresh] = useState("");
  const [loading, setLoading] = useState(null);
  const startLoad = async () => { const info = await call("themes.load_pick"); if (info) setLoading(info); };
  const [open, setOpenState] = useState(() => barOpenAtStart("themes"));
  const setOpen = (v) => { setOpenState(v); rememberBarOpen(v, "themes"); };
  // the Colors bar saves the look through the color service: this tab re-reads what each theme holds after it
  const color = useNs("color");
  useEffect(() => { if (s.on) call("themes.refresh"); }, [color.name, color.file && color.file.own]);
  useEffect(() => { if (s.on) call("themes.refresh"); }, []);
  // PAD-2615: a theme's dates as they are being dragged on the year ring, for its boxes too
  const [live, setLive] = useState({});
  const themes = (s.themes || []).map((th) => (th.dates && live[th.n] ? { ...th, dates: live[th.n], saved_dates: th.dates } : th));
  const openLook = (n) => { call("themes.edit", n); setOpen(true); };
  const t = s.edit ? themes[s.edit - 1] : null;
  const look = { n: t ? t.n : 0, name: t ? t.name : "", on: !!(t && t.video_on) };
  let body;
  if (!s.on) {
    body = html`<${Empty} title="No project folder yet" icon="folder">Extract a game on the Extract tab (or open a project) and its themes show here.<//>`;
  } else if (!s.enabled) {
    body = html`<${Empty} title="Themes are off for this project" icon="star"
        action=${html`<${Button} kind="primary" onClick=${() => call("themes.set_enabled", true)}>Switch themes on<//>`}>
      ${s.page ? "Themes let the player pick another look for the game on the machine: its own pictures and videos, a color look, and its own music."
        : "Themes let the operator pick another look for the game in the service menu: its own pictures, a color look for the videos, and its own music."}<//>`;
  } else {
    const full = themes.length >= (s.most || 8);
    body = html`<div class="themes-body">
      <div class="themes-count">
        <b>${count(themes.length, "theme", "themes")}</b>
        <span class="muted small">At most ${s.most || 8}. ${s.page ? "The Theme row on the machine lists them by name." : "The service menu row (Themes) lists them by number."}</span>
      </div>
      ${s.page ? null : html`<${RowLine} rows=${s.rows || {}} />`}
      <${CannotLine} no=${s.no || {}} />
      ${s.why ? html`<${Note} kind="err">${s.why}<//>` : null}
      ${s.can_date && themes.some((th) => th.dates) ? html`<${Card} title="Dates" sub="which theme shows by itself, and when" cls="themes-year">
        <${YearRing} themes=${themes} onLive=${(n, v) => setLive((was) => ({ ...was, [n]: v }))}
          put=${(n, from, to) => call("themes.set_dates", n, from, to)} /><//>` : null}
      ${themes.map((th, i) => html`<${ThemeCard} key=${`${th.n}:${th.name}`} t=${th} s=${s}
        last=${i === themes.length - 1} editing=${open && s.edit === th.n} openLook=${openLook} />`)}
      <div class="themes-add" title=${TIPS.add}>
        <${Field} sm value=${fresh} placeholder=${`Theme ${themes.length + 1}`} maxLength=${24} width=${220}
          disabled=${full} onChange=${setFresh} onCommit=${() => {}} />
        <${Button} size="sm" icon="plus" cls="themes-blue" disabled=${full}
          onClick=${async () => { const got = await call("themes.add", fresh.trim()); if (got && got.ok) setFresh(""); }}>Add a theme<//>
        ${full ? html`<span class="small muted">That is the most the machine can offer.</span>` : null}
        <span class="sp"></span>
        <${Button} size="sm" icon="upload" cls="themes-blue" title=${TIPS.load} onClick=${startLoad}>Load a theme…<//>
        <span class="themes-include"><span class="small muted">Save with its:</span>
          <span title=${TIPS.inPictures}><${Check} checked=${(s.include || {}).pictures !== false} label="Pictures"
            onChange=${(v) => call("themes.set_include", "pictures", v)} /></span>
          <span title=${TIPS.inVideos}><${Check} checked=${!!(s.include || {}).videos} label="Videos"
            onChange=${(v) => call("themes.set_include", "videos", v)} /></span>
          <span title=${TIPS.inMusic}><${Check} checked=${!!(s.include || {}).music} label="Music"
            onChange=${(v) => call("themes.set_include", "music", v)} /></span></span>
      </div>
      ${loading ? html`<${LoadDialog} first=${loading} names=${themes.map((x) => x.name)}
        onClose=${() => setLoading(null)} />` : null}
    </div>`;
  }
  return html`<div class="cpd-shell"><div class="page themes-page">
    <${PageHead} title="Themes" sub=${s.page === "jjp" ? INTRO_JJP : s.page ? INTRO_PAGE : INTRO} />
    ${body}
  </div>${s.on && s.enabled
    ? html`<${ColorBar} host="themes" open=${open} setOpen=${setOpen} theme=${look} />`
    : null}</div>`;
}
