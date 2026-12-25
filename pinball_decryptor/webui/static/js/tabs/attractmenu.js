// The Attract menu tab (Simon, 2026-12-14: "It is an Attract Menu and like the service menu lets give it it's own tab
// above service menu. All settings for it should be in there including countdown"): the menu both flipper buttons open
// in attract - its countdown, then its PRACTICE folders (the map, the style, the controls, the List's size, colours
// and help lines; practice_map.js). The settings are saved through webui/tabs/attractmenu.py.
import { html, PageHead, Card, Button, Check, Note, Empty, Select, Icon, call } from "../core/ui.js";
import { goTo } from "../core/goto.js";

// Simon (2026-12-22): only a map that holds an entry of Practice Mode's (or one not set up) waits for it
const holdsPractice = (t) => (t || []).some((n) => ["mode", "time", "hold", "modes", "flipper"].includes(n.kind) || holdsPractice(n.items));

// Simon (2026-12-17: "a button on every setting that links to the setting in the service menu ... take you to that tab
// and flash that setting with a red border for say 5 seconds"): beside a "... in the service menu" tick
const toRow = (key, name) => html`<button type="button" class="mm-goto am-to-row" title=${`Show ${name} on the Service menu tab`}
  onClick=${() => goTo({ tab: "svcmenu", sel: ".sm-key-" + key, ms: 5000 })}><${Icon} name="external" /></button>`;
import { useNs } from "../core/store.js";
import { PracticeMap, StyleBar } from "./practice_map.js";
import { tipsAgain } from "./startmenu_tips.js";

// the map is the Service menu tab's (svcmenu.css), the screen and the List's drawing were the Play options tab's
// (playopts.css): both loaded here, as those tabs load them only when they are opened
for (const f of ["svcmenu", "playopts"]) {
  if (!document.querySelector(`link[href="/static/css/tabs/${f}.css"]`)) {
    const l = document.createElement("link");
    l.rel = "stylesheet"; l.href = `/static/css/tabs/${f}.css`;
    document.head.appendChild(l);
  }
}

function Countdown({ m }) {
  const counts = [{ value: "", label: `The game's own (${m.game_count || 10} seconds)` }];
  for (let c = m.count_min || 10; c <= (m.count_max || 60); c += m.count_step || 5) counts.push({ value: String(c), label: `${c} seconds` });
  const noCount = "PAD does not know where this game keeps its start menu countdown yet, so this would change nothing.";
  return html`<${Card} cls="po-opt goto-start-menu" title="Timing">
    <p class="po-does">How long the menu waits before it closes. The numbers in its corners count down, and start
      again at each flipper press.</p>
    <div class="row" style="gap:16px;flex-wrap:wrap;align-items:center">
      <${Select} value=${m.count == null ? "" : String(m.count)} options=${counts} disabled=${!m.count_known}
        title=${m.count_known ? "" : noCount} onChange=${(v) => call("attractmenu.set_start_menu", v === "" ? null : Number(v))} />
      <span class="am-tick-link"><${Check} checked=${!!m.count_row} wrap label="Menu Countdown in the service menu" disabled=${!m.count_known && !m.count_row}
        title=${m.count_known ? `Lets the operator change it at the machine. The row starts at the value set here. ${m.count_help || ""}` : noCount}
        onChange=${(v) => call("attractmenu.set_start_menu_row", v)} />
      ${toRow("menu_countdown", "Menu Countdown")}</span>
    </div>
    ${!m.count_known ? html`<span class="small muted">${noCount}</span>` : null}
  <//>`;
}

// Simon (2026-12-17: "This entire system should have an off facility. On by default"; "In the layout in PAD make it very
// clear that this will allow the operator to completely turn off all custom code Start menus and restore standard Stern
// ones"): the custom start menus on or off for the card, and the service menu row that lets the operator switch them off
function StartMenus({ s }) {
  const on = s.menus !== false;
  return html`<${Card} cls="po-opt goto-start-menus" title="Custom start menus">
    <div class=${on ? "am-menus" : "am-menus am-menus-off"}>
      <p class="po-does">${on
        ? "On: PAD draws the whole start menu, with the game's own entries, practice and co-op where you put them."
        : "Off: the card has the game's own start menu, exactly as Stern made it. The menu arranged on this tab stays off the card."}</p>
      <div class="row" style="gap:16px;flex-wrap:wrap;align-items:center">
        <${Check} checked=${on} wrap label="Use the custom start menus (On by default)"
          title="Untick it to give the card the game's own start menu, as Stern made it. Your arranged menu is kept for when you tick it again."
          onChange=${(v) => call("attractmenu.set_start_menus", v)} />
        <span class="am-tick-link"><${Check} checked=${!!s.menus_row} wrap disabled=${!on && !s.menus_row} label="Custom Start Menus in the service menu"
          title=${on ? `Adds a Custom Start Menus row (Off / On, On by default) to the operator menu.\nOff turns off every custom start menu and brings back the game's own start menu, as Stern made it. Players can't pick co-op, team or practice games, or a STANDARD style, while it is Off.\nIts help line on the machine: "${s.menus_help || ""}"`
            : "The custom start menus are off for this card, so the row would switch nothing."}
          onChange=${(v) => call("attractmenu.set_start_menu_row", v, "custom_menus")} />
        ${toRow("custom_menus", "Custom Start Menus")}</span>
      </div>
      ${on && s.menus_row ? html`<${Note} kind="warn">The operator can turn off every custom start menu at the machine, with Custom Start Menus in the service menu. Off brings back the game's own start menu, exactly as Stern made it, so players can't pick co-op, team or practice games, or a STANDARD style.<//>` : null}
    </div>
  <//>`;
}

// Simon (2026-12-16: "The new work we are doing should read from anything existing in the attract area"): what the
// Attract, Audio and Modes tabs set that touches this menu, each with a button to its tab
function Linked({ l }) {
  const go = (tab) => html`<${Button} size="sm" icon="right" onClick=${() => call("ui.select_tab", tab)}>${{ attract: "Attract tab", audio: "Audio tab", modes: "Modes tab" }[tab]}<//>`;
  const rows = [];
  if (l.code) {
    const one = l.code.items === 1;
    rows.push([`Flipper code: ${l.code.words}. It plays ${one ? "a clip" : `${l.code.items} clips`} in attract. `
      + `While ${one ? "it plays" : "they play"}, the flipper buttons belong to ${one ? "it" : "them"}, so this menu only opens once ${one ? "it ends" : "they end"}. `
      + `The Action button ends ${one ? "it" : "them"} early. Presses on this menu never count towards the code.`, "attract"]);
  }
  if (l.sounds) rows.push([`Attract flipper sounds: ${l.sounds}. They stay quiet while this menu is up.`, "audio"]);
  if ((l.challenges || []).length) rows.push([`Your own challenges: ${l.challenges.map((c) => c.folder ? `${c.name} (in ${c.folder})` : c.name).join(", ")}. `
    + "The machine adds them to this menu. They are not drawn on the map yet. "
    + (l.champions ? "Their champions are shown in attract." : "Their champions are not shown in attract."), "modes"]);
  if (l.replaced) rows.push(["The game's own attract is replaced, as for a whole new game. This menu still offers the game's own entries: hide or rename them here if they no longer fit.", "attract"]);
  else if (l.hidden) rows.push([`${l.hidden} of the game's own attract screen${l.hidden === 1 ? " is" : "s are"} hidden. This menu is not affected.`, "attract"]);
  return html`<${Card} cls="po-opt" title="Set on other tabs">
    ${rows.length ? rows.map(([t, tab], k) => html`<div key=${k} class="row" style="gap:12px;align-items:center;justify-content:space-between;margin:4px 0">
        <span class="small">${t}</span>${go(tab)}</div>`)
      : html`<span class="small muted">Nothing on the Attract, Audio or Modes tabs affects this menu.</span>`}
  <//>`;
}

export default function AttractMenuTab() {
  const a = useNs("attractmenu");
  const m = a.practice || {}, tips = a.tips || {};
  return html`<div class="page po-page">
    <${PageHead} title="Start menu" sub="The menu both flipper buttons open in attract: everything on it, and how long it waits.">
      <${Check} checked=${tips.map !== false && tips.preview !== false} label="Show the welcome tips"
        title="The two boxes that show you round the map and the preview. Tick it to see them again. Untick it to turn both off."
        onChange=${(v) => { if (v) tipsAgain(); call("attractmenu.set_tip", null, v); }} />
    <//>
    ${!a.project ? html`<${Empty} icon="list" title="No project">${a.none_why}<//>` : html`<div class="am-body">
      ${(a.left_out || []).length ? html`<${Note} kind="warn">${a.left_out.join(" ")}<//>` : null}
      <${StartMenus} s=${a.startmenu || {}} />
      <${Countdown} m=${a.startmenu || {}} />
      <${Linked} l=${a.links || {}} />
      ${m.tree ? html`<${Card} cls="po-opt" title="How the player moves through the menu"><${StyleBar} m=${{ ...m, game_text: a.game_text || {} }} /><//>` : null}
      ${!m.practice && holdsPractice(m.tree) ? html`<${Note} kind="warn">Practice Mode is not ticked on the Service menu tab, so the practice entries are left off the card. They are the dimmed boxes on the map.
        <${Button} size="sm" icon="right" onClick=${() => call("ui.select_tab", "svcmenu")} title="Opens the Service menu tab, where Practice Mode is ticked.">Service menu tab<//><//>` : null}
      ${m.tree ? html`<${PracticeMap} key=${a.project} m=${{ ...m, project: a.project, tips: a.tips, countdown: (a.startmenu || {}).count || (a.startmenu || {}).game_count || 10, game_text: a.game_text || {} }} />` : null}
    </div>`}
  </div>`;
}
