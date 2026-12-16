// The Themes tab (Simon, 2026-12-16): "Themes should have its own tab, it should pick from an existing music mode in
// that tab. The service menu item simply chooses a theme. In the tab we expose how many themes and what each contains.
// The video look should leverage the colour profile setup - no independent controls, in the tab (like with scenes) have
// a side callout for the colour profiling - same code."
// Python: webui/tabs/themes.py (ns "themes"); the themes themselves are the image sets service's (ns "imgsets").
// The video look is edited in the Colors bar (color_pane.js ColorBar, as Scenes and Video host it) on the theme's key
// "@<n>:theme video" - a profile kept where a clip's own is.
import { html, useState, useEffect, PageHead, Empty, Select, Button, Field, Note, Check, Icon, call } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { goTo } from "../core/goto.js";
import { ColorBar, barOpenAtStart, rememberBarOpen } from "./color_pane.js";

export const css = true;

const INTRO = "Each theme is a version of the game's look: its own pictures, a color look for every video, and its "
  + "own music. Theme 1 is the project as it is. The operator picks a theme in the service menu (Themes), and it "
  + "shows from the next power up.";

const TIPS = {
  pictures: "Pictures this theme shows instead of theme 1's. Choose them on the Images tab with this theme picked.",
  clips: "Videos this theme plays instead of theme 1's. Choose them on the Video tab with this theme picked. Each one "
    + "is a whole video file on the card.",
  colours: "Pictures with a color profile of their own in this theme.",
  video: "A color look over every video the game plays while this theme is picked: black and white, sepia, warmer, "
    + "darker. The videos are not stored twice. Pictures and text are not changed.",
  videoEdit: "Opens the Colors bar on this theme's video look.",
  music: "The music this theme plays. Pick one of the project's Music modes. With none picked, the Music Mode row in "
    + "the service menu decides, as without themes.",
  noMusic: "The project has no Music modes yet. Make them on the Audio tab.",
  add: "Adds a theme. It starts the same as theme 1.",
  rowOn: "The Themes row is on the card. The operator picks a theme with it, and that also sets Image Set and Music "
    + "Mode to the theme's. Move or rename it on the Service menu tab.",
  rowOff: "Without the Themes row, the operator can't pick a theme on the machine, and the themes' video looks and "
    + "music are left off the card. Image Set alone picks only the pictures.",
};

// Simon (2026-12-16): "We need a new service item in there for THEMES" - whether it is on the card, and a way to it
function RowLine({ rows }) {
  const on = !!rows.themes;
  return html`<div class=${`themes-row ${on ? "on" : "off"}`} title=${on ? TIPS.rowOn : TIPS.rowOff}>
    <${Icon} name=${on ? "check" : "warn"} />
    <span>${on ? "Service menu: the Themes row picks the theme on the machine."
      : "Service menu: the Themes row is not on the card, so the operator can't pick a theme."}</span>
    ${on ? null : html`<${Button} size="xs" kind="primary" onClick=${() => call("themes.tick_row", true)}>Put it on the card<//>`}
    <${Button} size="xs" onClick=${() => goTo({ tab: "svcmenu" })}>Service menu tab<//>
  </div>`;
}

function count(n, one, many) { return `${n} ${n === 1 ? one : many}`; }

function ThemeCard({ t, last, s, editing, openLook }) {
  const music = s.music || [];
  const options = [{ value: "0", label: "As the Music Mode row" }]
    .concat(music.map((name, i) => ({ value: String(i + 1), label: `${i + 1}: ${name}` })));
  const one = t.n === 1;
  const lookWords = !t.video_on ? "Off: videos play as they are."
    : t.video_shows ? `On: “${t.video_name}”.` : "On, but its profile changes nothing yet.";
  return html`<section class=${`card themes-card${editing ? " themes-editing" : ""}`}>
    <div class="hd themes-hd">
      <span class="themes-num mono">${t.n}</span>
      <${Field} sm value=${t.name} maxLength=${24} width=${200} title="Its name, as the service menu's help line shows it"
        onChange=${() => {}} onCommit=${(v) => { if (v.trim() && v.trim() !== t.name) call("themes.rename", t.n, v.trim()); }} />
      ${one ? html`<span class="small muted">the project as it is</span>` : null}
      <span class="sp"></span>
      ${one ? null : html`<span class="themes-acts">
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
      <div class="themes-cell" title=${TIPS.colours}>
        <span class="themes-k"><${Icon} name="brush" /> Picture colors</span>
        <span class="themes-v">${one ? "The project's own" : t.colours ? count(t.colours, "picture", "pictures") : "Same as theme 1"}</span>
      </div>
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
    </div>
  </section>`;
}

export default function ThemesTab() {
  const s = useNs("themes");
  const [fresh, setFresh] = useState("");
  const [open, setOpenState] = useState(() => barOpenAtStart("video"));
  const setOpen = (v) => { setOpenState(v); rememberBarOpen(v, "video"); };
  // the Colors bar saves the look through the color service: this tab re-reads what each theme holds after it
  const color = useNs("color");
  useEffect(() => { if (s.on) call("themes.refresh"); }, [color.name, color.file && color.file.own]);
  useEffect(() => { if (s.on) call("themes.refresh"); }, []);
  const themes = s.themes || [];
  const openLook = (n) => { call("themes.edit", n); setOpen(true); };
  const t = s.edit ? themes[s.edit - 1] : null;
  const file = t ? { kind: "videos", rel: `@${t.n}:theme video`, label: `Theme ${t.n} video look (${t.name})`,
    on: !!t.video_on, more: [] } : null;
  let body;
  if (!s.on) {
    body = html`<${Empty} title="No project folder yet" icon="folder">Extract a Stern Spike 2 card on the Extract tab (or open a project) and its themes show here.<//>`;
  } else if (!s.enabled) {
    body = html`<${Empty} title="Themes are off for this project" icon="star"
        action=${html`<${Button} kind="primary" onClick=${() => call("themes.set_enabled", true)}>Switch themes on<//>`}>
      Themes let the operator pick another look for the game in the service menu: its own pictures, a color look for
      the videos, and its own music.<//>`;
  } else {
    const full = themes.length >= (s.most || 8);
    body = html`<div class="themes-body">
      <div class="themes-count">
        <b>${count(themes.length, "theme", "themes")}</b>
        <span class="muted small">At most ${s.most || 8}. The service menu row (Themes) lists them by number.</span>
      </div>
      <${RowLine} rows=${s.rows || {}} />
      ${s.why ? html`<${Note} kind="err">${s.why}<//>` : null}
      ${themes.map((th, i) => html`<${ThemeCard} key=${`${th.n}:${th.name}`} t=${th} s=${s}
        last=${i === themes.length - 1} editing=${open && s.edit === th.n} openLook=${openLook} />`)}
      <div class="themes-add" title=${TIPS.add}>
        <${Field} sm value=${fresh} placeholder=${`Theme ${themes.length + 1}`} maxLength=${24} width=${220}
          disabled=${full} onChange=${setFresh} onCommit=${() => {}} />
        <${Button} size="sm" icon="plus" disabled=${full}
          onClick=${async () => { const got = await call("themes.add", fresh.trim()); if (got && got.ok) setFresh(""); }}>Add a theme<//>
        ${full ? html`<span class="small muted">That is the most the service menu can offer.</span>` : null}
      </div>
    </div>`;
  }
  return html`<div class="cpd-shell"><div class="page themes-page">
    <${PageHead} title="Themes" sub=${INTRO} />
    ${body}
  </div>${s.on && s.enabled
    ? html`<${ColorBar} host="video" startMode="assets" open=${open} setOpen=${setOpen} file=${file}
        picked=${{ n: file ? 1 : 0, locked: 0, ok: file ? 1 : 0 }} />`
    : null}</div>`;
}
