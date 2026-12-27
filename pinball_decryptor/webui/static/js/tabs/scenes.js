// The Scenes tab (PAD-251): every scene of the card as the machine draws it, and the scene
// editor.  Python: webui/tabs/scenes.py (ns "scenes": which project shows) and
// webui/text_scenes.py (ns "text_scenes": the scenes themselves, ScenesPage).

import { html, useState, useEffect, PageHead, Empty, Select, Note, Button, call } from "../core/ui.js";
import { SkelBody } from "../core/skeleton.js";
import { useNs } from "../core/store.js";
import { SetPicker } from "../core/image_sets.js";
import { ScenesPage, ScenesActions } from "./text_scenes.js";
import { ColorBar, barOpenAtStart, rememberBarOpen } from "./color_pane.js";
import { FontBar, fontBarOpenAtStart, rememberFontBarOpen } from "./scene_fonts.js";
import { GodotScenesPage, GodotActions, GODOT_INTRO } from "./godot_scenes.js";
import { ApScreensPage, ApActions, AP_INTRO, AP_DEFS_INTRO } from "./ap_screens.js";
import { pickTheme } from "../core/themefade.js";

const INTRO = "Each scene of the card, drawn the way the machine draws it. Click a picture or a line of text to move, resize, recolour, hide or re-layer it, or add your own; Write puts it on the card. Preview colors change only the preview: the card is not changed.";

// Simon (themes, 2026-11-18): "We need a drop down in scenes to show the scene as it will appear in theme N" - a preview:
// the theme's pictures and colours (scene_variants.theme_pictures) drawn over theme 1's.
// Simon (2026-11-29): "I don't see why the user can't managed themes here as he can in images ... make the
// functionality the same as images" - the Images tab's own picker (Theme 1..N, Manage themes…), one theme picked for
// both tabs (image_sets.py LISTENERS). The editor changes the theme's own version of a scene where it has one
// (PAD-2256), else theme 1's, and the strip says which
function ThemeView({ s }) {
  const sets = useNs("imgsets");
  const cur = sets.current || 1;
  // the scenes follow the theme picked (a tab opened after a pick on the Images tab)
  useEffect(() => {
    if (s.alive && sets.on && sets.enabled && (s.preview_theme || 1) !== cur) call("text_scenes.set_preview_theme", cur);
  }, [s.alive, sets.on, sets.enabled, cur]);
  return html`<${SetPicker} cls="scenes-theme-pick" />`;
}

function ThemeStrip({ s }) {
  const sets = useNs("imgsets");
  const t = s.preview_theme || 1;
  if (!sets.on || !sets.enabled || t < 2) return null;
  const name = (sets.names || [])[t - 1] || "";
  // PAD-2256: the scene is the theme's own once it has a version of it (a file loaded into the theme, or the button)
  const tv = s.tree_view;
  const own = !!tv && tv.own_theme === t;
  return html`<div class="imgsets-strip"><${Note} kind="warn" action=${html`${tv ? html`<${Button} size="sm"
      title=${own ? "Drops this theme's changes to the scene and shows theme 1's version of it again"
        : "Gives this theme a copy of the scene to change. Theme 1's scene then stays as it is."}
      onClick=${() => call("text_scenes.theme_scene", !own)}>${own ? "Use theme 1's scene" : "Give this theme its own scene"}<//>` : null}
      <${Button} size="sm" onClick=${() => pickTheme(1)}>Back to theme 1<//>`}>
    <b>Showing theme ${t}: ${name}</b> - its pictures and color profiles, as the machine will show them. ${own
      ? "This scene is the theme's own: what you change here changes this theme only."
      : "Color changes to pictures go to this theme. Moving, resizing or hiding layers changes theme 1's scene, which this theme shows."}<//></div>`;
}

export default function ScenesTab() {
  const p = useNs("scenes");
  const s = useNs("text_scenes");
  // PAD-2160: a game made with Godot has a scene editor of its own
  if (p.kind === "godot") return html`<${GodotTab} p=${p} />`;
  if (p.kind === "ap") return html`<${ApTab} p=${p} />`;
  return html`<${SternScenes} p=${p} s=${s} />`;
}

function GodotTab({ p }) {
  const g = p.godot || {};
  let body;
  if (p.empty === "no_project") {
    body = html`<${Empty} title="No project folder yet" icon="folder">Extract a card on the Extract tab with Godot project ticked (or open a project), and its scenes show here.<//>`;
  } else {
    body = html`<${GodotScenesPage} g=${g} empty=${p.empty} mfr=${p.maker} />`;
  }
  return html`<div class="cpd-shell"><div class="page scenes-page">
    <${PageHead} title="Scenes" sub=${GODOT_INTRO}><${GodotActions} g=${g} /><//>
    ${body}
  </div></div>`;
}

function ApTab({ p }) {
  const a = p.ap || {};
  const body = p.empty === "no_project"
    ? html`<${Empty} title="No project folder yet" icon="folder">Extract a card on the Extract tab (or open a project), and its loading screen and text styles show here.<//>`
    : html`<${ApScreensPage} a=${a} empty=${p.empty} />`;
  return html`<div class="cpd-shell"><div class="page scenes-page">
    <${PageHead} title="Scenes" sub=${a.defs ? AP_DEFS_INTRO : AP_INTRO}><${ApActions} a=${a} /><//>
    ${body}
  </div></div>`;
}

function SternScenes({ p, s }) {
  // PAD-350: the Color profiles bar on the right edge, open as it was left; PAD-452: the Font
  // bar's tab under it.  One of the two is open at a time, so the preview keeps its room
  const [colors, setColorsState] = useState(() => barOpenAtStart("scenes"));
  const [font, setFontState] = useState(() => !barOpenAtStart("scenes") && fontBarOpenAtStart());
  const setColors = (v) => {
    setColorsState(v);
    rememberBarOpen(v, "scenes");
    if (v) { setFontState(false); rememberFontBarOpen(false); }
  };
  const setFont = (v) => {
    setFontState(v);
    rememberFontBarOpen(v);
    if (v) { setColorsState(false); rememberBarOpen(false, "scenes"); }
  };
  // a name under Preview colors opens the bar on its profile
  const openColors = async (mode) => { await call("color.set_mode", mode); setColors(true); };
  const ready = !p.empty && s.alive;
  const fontOn = font && !!s.tree;              // (a scene with no tree has no editor)
  // PAD-368: the layer clicked, whose picture's own profile the bar shows (one with a switch)
  const t = s.tree_view;
  const lay = t && t.sel != null ? (t.layers || []).find((l) => l.id === t.sel) : null;
  const c = lay && lay.color;
  // PAD-438: a line of text has one too (kind "text"); a line in a font with colors of its
  // own shows that font picture's (kind "images")
  // Simon (2026-11-19): several layers selected said "No color profile is attached to this file" - only the layer
  // clicked reached the Colors bar. Now every selected layer's picture does (more, as the Images and Video tabs send
  // theirs): the one clicked first, then the rest of its kind; a picture two layers share counts once
  const sels = t && (t.sels || []).length > 1 ? t.sels : lay ? [lay.id] : [];
  const byId = new Map(((t && t.layers) || []).map((l) => [l.id, l]));
  const chosen = sels.map((id) => byId.get(id)).filter(Boolean);
  const usable = (l) => l.color && !l.color.locked && l.color.rel;
  const head = c && usable(lay) ? lay : chosen.find(usable) || null;
  const hc = head && head.color;
  let file = hc ? { kind: hc.kind || "images", rel: hc.rel, label: head.name, on: !!hc.on,
    attach: { ns: "scenes", node: head.id },
    more: [...new Set(chosen.filter((l) => l !== head && usable(l) && (l.color.kind || "images") === (hc.kind || "images"))
      .map((l) => l.color.rel))].filter((r) => r !== hc.rel) } : null;
  // Simon (2026-11-19): with "Show theme 2" picked the Colors bar still changed theme 1, and its Copy went to the Images
  // tab's theme - he copied into theme 1 while looking at theme 2. A picture's color is now the theme shown: its theme
  // key ("@<n>:<rel>", as the Images tab sends with a theme picked), switched through the Images tab (the layer's own
  // switch is theme 1's; the bar reads the theme's). PAD-2256: an added picture or a line of text in a scene the theme has
  // its own version of is the theme's too, switched through the layer; in a scene shared with theme 1 it is theme 1's.
  const sets = useNs("imgsets");
  const shownTheme = sets.on && sets.enabled && (sets.names || []).length > 1 ? (s.preview_theme || 1) : 1;
  const layerOwn = file && (file.kind === "text" || hc.added);
  if (layerOwn && shownTheme > 1) {
    if (t.own_theme === shownTheme) {
      const key = (r) => `@${shownTheme}:${r}`;
      file = { ...file, rel: key(file.rel), label: `${file.label} (theme ${shownTheme})`, more: file.more.map(key) };
    }
  } else if (file && shownTheme > 1 && file.kind === "images") {
    const key = (r) => `@${shownTheme}:${r}`;
    file = { ...file, rel: key(file.rel), label: `${file.label} (theme ${shownTheme})`, attach: { ns: "images" },
      more: file.more.map(key) };
  }
  const picked = { n: chosen.length, locked: chosen.filter((l) => l.color && l.color.locked).length,
    ok: hc ? chosen.filter((l) => usable(l) && (l.color.kind || "images") === (hc.kind || "images")).length : 0 };
  // PAD-514: a line of text's own color (set in the Font bar), shown in the Colors bar too
  const props = t && t.props && (t.sels || []).length < 2 ? t.props : null;
  const line = props && props.kind === "Text" && props.font && props.font.colour
    ? { ...props.font.colour, game: !!props.game_colors } : null;
  let body;
  if (p.empty === "no_project") {
    body = html`<${Empty} title="No project folder yet" icon="folder">Extract a Stern Spike 2 card on the Extract tab (or open a project) and its scenes show here.<//>`;
  } else if (p.empty === "unavailable") {
    body = html`<${Empty} title="The scenes could not open" icon="warn">The details are in the session log.<//>`;
  } else if (!s.alive) {
    body = html`<${SkelBody} ns="scenes" text="Opening the scenes…" />`;
  } else {
    body = html`<${ScenesPage} colorsOpen=${colors || fontOn} openColors=${openColors} openFont=${() => setFont(true)} />`;
  }
  return html`<div class="cpd-shell"><div class="page scenes-page">
    <${PageHead} title="Scenes" sub=${INTRO}><${ThemeView} s=${s} /><${ScenesActions} /><//>
    ${ready ? html`<${ThemeStrip} s=${s} />` : null}
    ${body}
  </div>${ready && s.tree ? html`<${FontBar} open=${fontOn} setOpen=${setFont} t=${t} />` : null}${ready
    ? html`<${ColorBar} host="scenes" open=${colors} setOpen=${setColors} file=${file} cls=${fontOn ? "cpd-beside" : ""}
        line=${line} openFont=${() => setFont(true)} picked=${picked} />`
    : null}</div>`;
}
