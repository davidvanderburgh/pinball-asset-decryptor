// Play options (PAD-1204): what changes how the game plays and keeps Insider Connected - Handicap per player,
// Prolonged Competition and inactivity pausing the timers (the score feed moved to the Network tab) - each with
// room to say what it does. David: the Modes tab's banner made people think every tick there cost them Insider
// Connected, and the ticks were crammed beside the mode list. The state and the actions are the Modes service's
// (the `modes` namespace); webui/tabs/playopts.py asks it to publish them for the project.
//
// Simon (2026-12-01): "Use the layout style you mocked up ... Online coop ... would be a sub category of "Play
// Option"" - the tab's own pages (Handicap, Co-op & Teams, Online co-op), hung under it in the left column
// (shell.js Rail) and opened with playopts.open_sub. Co-op & Teams is Nathan Hestley's: the grid of the styles each
// game offers, and the service menu's ALTERNATIVE MODES with the three rows after it.
import { html, useState, PageHead, Card, Button, Check, Note, Empty, Select, Icon, call, cx, tip } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { HandicapLevelsDialog } from "./modes_dialogs.js";

export const css = true;

function Said({ text, kind }) {
  return text ? html`<span class=${cx("small", kind === "err" ? "err-ink" : "muted")}>${text}</span>` : null;
}

function Option({ title, on, tip: does, onChange, children, disabled, lockTip }) {
  return html`<${Card} cls="po-opt" title=${title}>
    <p class="po-does">${does}</p>
    <${Check} checked=${on} wrap label=${title} disabled=${disabled} title=${lockTip} onChange=${onChange} />
    ${children}
  <//>`;
}

function Crumbs({ name }) {
  return html`<div class="po-crumbs"><button type="button" class="po-crumb" onClick=${() => call("playopts.open_sub", "")}>Play options</button>
    <span aria-hidden="true">›</span><span>${name}</span></div>`;
}

// ---------------------------------------------------------------- the tab itself: its pages, then the rest
const SUB_DOES = {
  handicap: "Each player picks how hard their own game is, -3 to +3, at their first ball.",
  coop: "2-4 players share one game, or play as teams; the styles each game offers and the service menu's Alternative Modes.",
  online: "Co-op with players on other machines, toward one shared goal.",
};

function Overview({ p, s, setLevels }) {
  const subs = p.subs || [];
  const rest = s.comp_shown || s.idle_shown || s.cvd_shown || s.spk_shown;
  return html`
    ${subs.length ? html`<div class="po-tiles">
      ${subs.map((x) => html`<button type="button" key=${x.key} class="po-tile" onClick=${() => call("playopts.open_sub", x.key)}>
        <div class="po-tile-top"><${Icon} name=${x.icon} />${x.label}<span class=${cx("chip sm", x.on && "ok")}>${x.on ? "On" : "Off"}</span></div>
        <p>${SUB_DOES[x.key]}</p></button>`)}
    </div>` : null}
    ${rest ? html`<div class="po-grid">
      ${s.comp_shown ? html`<${Option} title="Prolonged Competition" on=${s.comp_on} tip=${s.comp_tip}
          onChange=${(v) => call("modes.set_prolonged_comp", v)}>
        <${Said} text=${s.comp_note} kind=${s.comp_note_kind} />
      <//>` : null}
      ${s.idle_shown ? html`<${Option} title="Inactivity pauses timers" on=${s.idle_on} tip=${s.idle_tip}
          onChange=${(v) => call("modes.set_idle_pause", v)}>
        <${Said} text=${s.idle_note} kind=${s.idle_note_kind} />
      <//>` : null}
      ${s.cvd_shown ? html`<${Option} title="Color-blind insert colors" on=${s.cvd_on} tip=${s.cvd_tip}
          onChange=${(v) => call("modes.set_colour_blind", v, s.cvd_preset)}>
        <div class="row po-presets" role="group" aria-label="Color-blind preset">
          ${(s.cvd_presets || []).map((c) => html`<label key=${c.key} class="chk">
            <input type="radio" name="po-cvd" checked=${s.cvd_preset === c.key}
              onChange=${() => call("modes.set_colour_blind", s.cvd_on, c.key)} /><span>${c.name}</span></label>`)}
        </div>
        <${Said} text=${s.cvd_note} kind=${s.cvd_note_kind} />
      <//>` : null}
      ${s.spk_shown ? html`<${Option} title="Spoken scores" on=${s.spk_on} tip=${s.spk_tip}
          onChange=${(v) => call("modes.set_spoken_scores", v)}>
        <${Said} text=${s.spk_note} kind=${s.spk_note_kind} />
      <//>` : null}
    </div>` : null}
    ${!subs.length && s.hand_shown ? html`<div class="po-grid"><${HandicapCard} s=${s} setLevels=${setLevels} /></div>` : null}`;
}

function HandicapCard({ s, setLevels }) {
  return html`<${Option} title="Handicap per player" on=${s.hand_on} tip=${s.hand_tip}
      onChange=${(v) => call("modes.set_handicap", v)}>
    <${Said} text=${s.hand_note} kind=${s.hand_note_kind} />
    ${s.hand_on && s.hand_note_kind !== "err" ? html`<div class="row"><${Button} size="sm" icon="list"
      onClick=${() => setLevels(true)}
      title="What each level, -3 to +3, does on this card's game.">Levels…<//></div>` : null}
  <//>`;
}

// ---------------------------------------------------------------- Co-op & Teams (Nathan Hestley, 2026-12-01)
// The runtime's own rule (pad_mode_runtime.c sty_grid_ok), for the page's summary: may `group` be played at `st`
// with ALTERNATIVE MODES `alt` (-1 not on the card) and MODES AVAILABLE `avail`
function gridOk(cells, group, st, alt, avail) {
  const own = group === "standard" || group === "challenge";
  if (own && st === "normal") return true;
  const c = cells.find((x) => x.group === group && x.style === st);
  if (!c || !c.on || !c.can) return false;
  if (alt === 0) return false;
  if (alt === 1) return st === "normal";
  if (alt === 2 && avail !== "all") return own ? avail === "standard" : avail === group;
  return true;
}

function offered(s, group, alt) {
  const cells = s.coop_grid || [];
  const styles = (s.coop_grid_styles || []).map((x) => x.key);
  const avail = s.coop_alt_avail || "all";
  const ok = styles.filter((st) => gridOk(cells, group, st, alt, avail));
  if (alt === 2 && s.coop_alt_pick === "default") {
    const want = group === "standard" || group === "challenge" ? (s.coop_style || "normal") : (s.coop_style || "normal");
    return ok.includes(want) ? [want] : ok.slice(0, 1);
  }
  return ok;
}

function GridCard({ s }) {
  const groups = s.coop_grid_groups || [];
  const styles = s.coop_grid_styles || [];
  const cells = s.coop_grid || [];
  const usable = !!s.coop_grid_usable;
  return html`<${Card} cls="po-opt" title="Styles offered" sub="the card's author decides"
      extra=${s.coop_grid_stock ? null : html`<${Button} size="sm" disabled=${!usable}
        title="Back to what every card offered before: everything but a challenge's Characters and Enhanced"
        onClick=${() => { for (const c of cells) {
          const stock = !(c.group === "challenge" && c.style !== "normal");
          if (c.can && c.on !== stock) call("modes.set_coop_grid", c.group, c.style, stock);
        } }}>Reset<//>`}>
    <p class="po-does">${s.coop_grid_tip}</p>
    <table class=${cx("po-gridt", !usable && "greyed")}>
      <thead><tr><th></th>${styles.map((st) => html`<th key=${st.key}>${st.label}</th>`)}</tr></thead>
      <tbody>
        ${groups.map((g) => html`<tr key=${g.key}><td class="po-g">${g.label}</td>
          ${styles.map((st) => {
            const c = cells.find((x) => x.group === g.key && x.style === st.key) || {};
            const why = !usable ? "Tick Co-op play first: the grid is for its games." : c.why;
            return html`<td key=${st.key} ...${tip(why || (g.label + " " + st.label + (c.on ? ": offered" : ": not offered")))}>
              <input type="checkbox" aria-label=${g.label + " " + st.label} checked=${!!c.on} disabled=${!usable || !c.can}
                onChange=${(e) => call("modes.set_coop_grid", g.key, st.key, e.target.checked)} /></td>`;
          })}</tr>`)}
      </tbody>
    </table>
    <p class="hint">Insider Connected: Standard and challenges played Normal or Characters report as always; Enhanced, and
      every co-op and team game, stay off it.</p>
  <//>`;
}

function AltCard({ s }) {
  const usable = !!s.coop_grid_usable;
  const on = !!s.coop_alt;
  const off = !usable ? "Tick Co-op play first." : !on ? "Tick Alternative Modes first: these are its rows' starting values." : "";
  const styleName = ((s.coop_style_opts || []).find((o) => o.value === (s.coop_style || "normal")) || {}).label || "Normal";
  return html`<${Card} cls="po-opt" title="Service menu: Alternative Modes" sub="the operator decides">
    <p class="po-does">${s.coop_alt_tip}</p>
    <${Check} checked=${on} wrap label="Alternative Modes in the service menu" disabled=${!usable}
      title=${usable ? "" : "Tick Co-op play first."} onChange=${(v) => call("modes.set_coop_alt", v)} />
    <div class=${cx("po-frm", !on && "greyed")}>
      <span class="lbl">Alternative Modes</span><span class="po-fixed" ...${tip(s.coop_alt_help && s.coop_alt_help.alt)}>2  All (to start with)</span>
      <span class="lbl">Modes Available</span>
      <${Select} sm value=${s.coop_alt_avail || "all"} options=${s.coop_alt_avail_opts} disabled=${!!off}
        title=${off || (s.coop_alt_help && s.coop_alt_help.avail)} onChange=${(v) => call("modes.set_coop_alt_default", "avail", v)} />
      <span class="lbl">Default Style</span>
      <${Select} sm value=${s.coop_style || "normal"} options=${(s.coop_style_opts || []).map((o, i) => ({ value: o.value, label: i + "  " + o.label }))}
        disabled=${!usable} title=${!usable ? "Tick Co-op play first." : "The style a game plays when none is chosen: the card's default, and where DEFAULT STYLE starts."}
        onChange=${(v) => call("modes.set_coop_style", v)} />
      <span class="lbl">Style Selection</span>
      <${Select} sm value=${s.coop_alt_pick || "player"} options=${s.coop_alt_pick_opts} disabled=${!!off}
        title=${off || (s.coop_alt_help && s.coop_alt_help.pick)} onChange=${(v) => call("modes.set_coop_alt_default", "pick", v)} />
    </div>
    <p class="hint">${on ? "The operator can change each one in the service menu; these are the values the card starts with. Default Style " + styleName + " is also the style a game plays when none is chosen."
      : "Unticked, the service menu has no Alternative Modes: the start menu offers everything ticked above and the player chooses."}</p>
  <//>`;
}

function Machine({ s }) {
  const [sel, setSel] = useState(0);
  const on = !!s.coop_alt;
  const h = s.coop_alt_help || {};
  const avail = (s.coop_alt_avail_opts || []).findIndex((o) => o.value === s.coop_alt_avail);
  const pick = (s.coop_alt_pick_opts || []).findIndex((o) => o.value === s.coop_alt_pick);
  const style = (s.coop_style_opts || []).findIndex((o) => o.value === (s.coop_style || "normal"));
  const rows = [["ALTERNATIVE MODES", 2, h.alt], ["MODES AVAILABLE", avail < 0 ? 3 : avail, h.avail],
    ["DEFAULT STYLE", style < 0 ? 0 : style, h.style], ["STYLE SELECTION", pick < 0 ? 1 : pick, h.pick]];
  return html`<${Card} cls="po-opt" title="On the machine" extra=${html`<span class="chip sm">service menu</span>`}>
    ${on ? html`<div class="po-svc" role="listbox" aria-label="The service menu's rows">
      <div class="po-svc-ttl">CUSTOM CODE</div>
      ${rows.map(([n, v], i) => html`<button type="button" key=${n} class=${cx("po-svc-r", i === sel && "sel", i > 0 && "sub")}
          onClick=${() => setSel(i)}><span>${n}</span><span class="v">${v}</span></button>`)}
      <div class="po-svc-help">${rows[sel][2]}</div>
    </div>
    <p class="hint">On a game with few spare rows they go on More Settings, one after another, as the Service menu tab shows.</p>`
    : html`<p class="hint">Not in the service menu. Tick Alternative Modes to let the operator switch these games off, to
      Normal only, or narrow them.</p>`}
  <//>`;
}

function Summary({ s }) {
  const groups = s.coop_grid_groups || [];
  const name = (k) => ((s.coop_grid_styles || []).find((x) => x.key === k) || {}).label || k;
  const alt = s.coop_alt ? 2 : -1;
  const pick = s.coop_alt && s.coop_alt_pick === "default";
  return html`<${Card} cls="po-opt" title="What the start menu offers" sub=${s.coop_alt ? "at the starting values" : ""}>
    <div class="po-kvs">
      ${groups.map((g) => {
        const got = offered(s, g.key, alt);
        const own = g.key === "standard" || g.key === "challenge";
        return html`<span class="k" key=${g.key + "k"}>${g.label}</span>
          <span key=${g.key + "v"}>${!got.length || (own && got.length === 1 && got[0] === "normal")
            ? (own ? "the game's own, Normal" : html`<span class="muted">not offered</span>`)
            : got.map(name).join(", ") + (got.length > 1 ? " - the player chooses" : pick ? " (Default only)" : "")}</span>`;
      })}
    </div>
  <//>`;
}

function CoopPage({ s }) {
  return html`<div class="po-sub-grid">
    <div class="po-col">
      <${Option} title="Co-op play" on=${s.coop_on} tip="2-4 players share one game and one score, or play as teams (2 vs 2, 2 vs 1, 3 vs 1). Hold both flipper buttons in attract for the start menu."
          disabled=${s.coop_locked} onChange=${(v) => call("modes.set_coop", v)}>
        <${Said} text=${s.coop_note} kind=${s.coop_note_kind} />
      <//>
      <${GridCard} s=${s} />
      <${AltCard} s=${s} />
    </div>
    <div class="po-col">
      <${Machine} s=${s} />
      <${Summary} s=${s} />
    </div>
  </div>`;
}

// ---------------------------------------------------------------- Online co-op
function OnlinePage({ p }) {
  const o = p.online || {};
  return html`<div class="po-sub-grid">
    <div class="po-col">
      <${Card} cls="po-opt" title="Online co-op">
        <p class="po-does">Machines in different places play toward one shared goal: each game played here is posted to
          the campaign's server. The campaign, the server and this machine's team are set up on the Network tab.</p>
        ${o.on ? html`<${Note} kind=${o.problem ? "warn" : "ok"}>${o.problem || html`On: posts to <b>${o.url}</b> for
          ${o.team} in campaign ${o.campaign}.`}<//>` : html`<${Note}>Not set up for this project.<//>`}
        <div class="row"><${Button} size="sm" icon="globe" onClick=${() => call("ui.select_tab", "network")}>Set it up on the Network tab<//></div>
      <//>
      <${Card} cls="po-opt" title="Service menu: Online Co-op">
        <p class="po-does">Puts ONLINE CO-OP (Off / On, On to start with) in the game's service menu, so the operator can
          stop this machine sending its online co-op counts. Its scores still go.</p>
        <${Check} checked=${!!o.row} wrap label="Online Co-op in the service menu" disabled=${!o.ready && !o.row}
          title=${!o.ready && !o.row ? "Set up online co-op on the Network tab first." : ""}
          onChange=${(v) => call("playopts.set_online_row", v)} />
        ${o.row && !o.ready ? html`<span class="small err-ink">Ticked, but online co-op is not set up: not on the card.</span>` : null}
      <//>
    </div>
    <div class="po-col">
      <${Card} cls="po-opt" title="On the machine" extra=${html`<span class="chip sm">service menu</span>`}>
        ${o.row ? html`<div class="po-svc"><div class="po-svc-ttl">CUSTOM CODE</div>
          <div class="po-svc-r sel"><span>ONLINE CO-OP</span><span class="v">ON</span></div>
          <div class="po-svc-help">${o.help}</div></div>`
          : html`<p class="hint">Not in the service menu.</p>`}
      <//>
    </div>
  </div>`;
}

const SUB_HEAD = {
  handicap: ["Handicap", "Each player picks how hard their own game is, so players of different skill can play one game fairly."],
  coop: ["Co-op & Teams", "Which co-op and team games the card offers, in which styles, and what the operator can change in the service menu."],
  online: ["Online co-op", "Co-op with players on other machines."],
};

export default function PlayOptionsTab() {
  const p = useNs("playopts");
  const s = useNs("modes");
  const [levels, setLevels] = useState(false);
  const any = s.hand_shown || s.comp_shown || s.idle_shown || s.cvd_shown || s.spk_shown || (p.subs || []).length;
  const sub = p.sub || "";
  const head = SUB_HEAD[sub];
  return html`<div class="page po-page">
    ${head ? html`<div class="pagehead"><div class="grow"><${Crumbs} name=${head[0]} /><h1 class="h1">${head[0]}</h1><p>${head[1]}</p></div></div>`
      : html`<${PageHead} title="Play options" sub=${p.intro} />`}
    ${!head && p.keeps_ic ? html`<div class="po-note"><${Note} kind="ok"><b>${p.keeps_ic_head}.</b> ${p.keeps_ic}${p.coop_ic ? " " + p.coop_ic : ""}<//></div>` : null}
    ${!p.project ? html`<${Empty} icon="gear" title="No project">${p.none_why}<//>`
      : !any ? html`<${Empty} icon="gear" title="Nothing for this game">None of the play options is offered for this card's game.<//>`
      : sub === "handicap" ? html`<div class="po-grid"><${HandicapCard} s=${s} setLevels=${setLevels} /></div>`
      : sub === "coop" ? html`<${CoopPage} s=${s} />`
      : sub === "online" ? html`<${OnlinePage} p=${p} />`
      : html`<${Overview} p=${p} s=${s} setLevels=${setLevels} />`}
    ${levels ? html`<${HandicapLevelsDialog} s=${s} onClose=${() => setLevels(false)} />` : null}
  </div>`;
}
