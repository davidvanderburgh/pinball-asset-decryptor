// Play options (PAD-1204): what changes how the game plays and keeps Insider Connected - Handicap per player,
// Prolonged Competition and inactivity pausing the timers (the score feed moved to the Network tab) - each with
// room to say what it does. David: the Modes tab's banner made people think every tick there cost them Insider
// Connected, and the ticks were crammed beside the mode list. The state and the actions are the Modes service's
// (the `modes` namespace); webui/tabs/playopts.py asks it to publish them for the project.
//
// Simon (2026-12-01): "Use the layout style you mocked up ... Online coop ... would be a sub category of "Play
// Option"" - the tab's own pages (Handicap, Co-op & Teams, Online co-op), hung under it in the left column
// (shell.js Rail) and opened with playopts.open_sub. Co-op & Teams is Nathan Hestley's: the grid of the styles each
// game offers, and the values the service menu's three co-op rows start on (Simon, 2026-12-02: no ALTERNATIVE MODES
// row; Awards, Characters, Save and Load moved here from the Modes tab).
import { html, useState, PageHead, Card, Button, Check, Note, Empty, Select, Icon, Field, call, cx, tip, mediaUrl } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { goTo } from "../core/goto.js";
import { MoveList } from "../core/movelist.js";
import { SubHead, SubTiles } from "../core/subpages.js";
import { HandicapLevelsDialog, CoopAwardsDialog, CoopCharsDialog } from "./modes_dialogs.js";
import { CaptionWordsDialog } from "./caption_words.js";
import { CaptionPic } from "./caption_pic.js";
import { BattlePage } from "./battle_page.js";
import { LampColours } from "./lamp_colours.js";

// the co-op dialogs' styles are the Modes tab's (Simon, 2026-12-02: they moved here from it)
if (!document.querySelector('link[href="/static/css/tabs/modes.css"]')) {
  const l = document.createElement("link");
  l.rel = "stylesheet"; l.href = "/static/css/tabs/modes.css";
  document.head.appendChild(l);
}

export const css = true;

function Said({ text, kind }) {
  return text ? html`<span class=${cx("small", kind === "err" ? "err-ink" : "muted")}>${text}</span>` : null;
}

// goto: the Service menu tab's go-to icon finds the card by its "goto-<name>" class (core/goto.js, Simon 2026-12-04)
function Option({ title, on, tip: does, onChange, children, disabled, lockTip, goto }) {
  return html`<${Card} cls=${cx("po-opt", goto && "goto-" + goto)} title=${title}>
    <p class="po-does">${does}</p>
    <${Check} checked=${on} wrap label=${title} disabled=${disabled} title=${lockTip} onChange=${onChange} />
    ${children}
  <//>`;
}

// ---------------------------------------------------------------- the tab itself: its pages, then the rest
const SUB_DOES = {
  handicap: "How hard the game is for every player, and each player's own handicap on top of it.",
  coop: "2-4 players share one game, or play as teams; the styles each game offers and the service menu's co-op rows.",
  online: "Co-op with players on other machines, toward one shared goal.",
  battle: "Two players, one flipper each, fight it out over one to nine rounds.",
  insider: "Insider Connected logins, progress and achievements kept on the machine, with no internet.",
  encounters: "Which Pokémon Discover meets in each place, and how often.",
  flipper: "Flipper skills to practise under PRACTICE on the start menu, with a clip of the technique on the screen.",
};

function Overview({ p, s, setLevels }) {
  const subs = p.subs || [];
  const rest = s.comp_shown || s.timed_shown || s.idle_shown || s.ask_shown || s.wqr_shown || s.lampc_shown || s.cvd_shown || s.spk_shown || s.cap_shown;
  return html`
    ${subs.length ? html`<${SubTiles} tab="playopts" subs=${subs} does=${SUB_DOES} />` : null}
    ${rest ? html`<div class="po-grid">
      ${s.comp_shown ? html`<${Option} goto="prolonged_comp" title="Prolonged Competition" on=${s.comp_on} tip=${s.comp_tip}
          onChange=${(v) => call("modes.set_prolonged_comp", v)}>
        <${Said} text=${s.comp_note} kind=${s.comp_note_kind} />
      <//>` : null}
      ${s.timed_shown ? html`<${Option} goto="timed_game" title="Timed game" on=${s.timed_on} tip=${s.timed_tip}
          onChange=${(v) => call("modes.set_timed_game", v)}>
        <label class="row po-timed"><span>Minutes for each player</span>
          <select value=${String(s.timed_minutes)} aria-label="Minutes for each player"
              onChange=${(e) => call("modes.set_timed_minutes", Number(e.target.value))}>
            ${(s.timed_choices || []).map((n) => html`<option key=${n} value=${String(n)}>${n}</option>`)}
          </select></label>
        <${Said} text=${s.timed_note} kind=${s.timed_note_kind} />
      <//>` : null}
      ${s.idle_shown ? html`<${Option} goto="idle" title="Inactivity pauses timers" on=${s.idle_on} tip=${s.idle_tip}
          onChange=${(v) => call("modes.set_idle_pause", v)}>
        <${Said} text=${s.idle_note} kind=${s.idle_note_kind} />
      <//>` : null}
      ${s.ask_shown ? html`<${Option} goto="saved_ask" title="Ask about saved progress" on=${s.ask_on} tip=${s.ask_tip}
          onChange=${(v) => call("modes.set_saved_ask", v)}>
        <${Said} text=${s.ask_note} kind=${s.ask_note_kind} />
      <//>` : null}
      ${s.wqr_shown ? html`<${Option} goto="wifi_qr" title="Phone Wi-Fi QR codes" on=${s.wqr_on} tip=${s.wqr_tip}
          onChange=${(v) => call("modes.set_wifi_qr", v)}>
        <${Said} text=${s.wqr_note} kind=${s.wqr_note_kind} />
      <//>` : null}
      ${s.lampc_shown ? html`<${LampColours} s=${s} />` : null}
      ${s.cvd_shown ? html`<${Option} goto="colour_blind" title="Color-blind insert colors" on=${s.cvd_on} tip=${s.cvd_tip}
          onChange=${(v) => call("modes.set_colour_blind", v, s.cvd_preset)}>
        <div class="row po-presets" role="group" aria-label="Color-blind preset">
          ${(s.cvd_presets || []).map((c) => html`<label key=${c.key} class="chk">
            <input type="radio" name="po-cvd" checked=${s.cvd_preset === c.key}
              onChange=${() => call("modes.set_colour_blind", s.cvd_on, c.key)} /><span>${c.name}</span></label>`)}
        </div>
        <${Said} text=${s.cvd_note} kind=${s.cvd_note_kind} />
      <//>` : null}
      ${s.spk_shown ? html`<${Option} goto="spoken_scores" title="Spoken scores" on=${s.spk_on} tip=${s.spk_tip}
          onChange=${(v) => call("modes.set_spoken_scores", v)}>
        <${Said} text=${s.spk_note} kind=${s.spk_note_kind} />
      <//>` : null}
      ${s.cap_shown ? html`<${Option} goto="captions" title="Captions" on=${s.cap_on} tip=${s.cap_tip}
          onChange=${(v) => call("modes.set_captions", v)}>
        <div class="row">
          <${Said} text=${s.cap_note} kind=${s.cap_note_kind} />
          ${s.cap_words ? html`<span class="grow"></span><${Button} size="sm" icon="list" onClick=${() => setLevels("words")}
            title="Lists every callout with its words. Play one and correct what it says.">Check the words<//>` : null}
        </div>
        ${s.cap_on && s.cap_note_kind !== "err" ? html`<${CaptionLook} s=${s} />` : null}
      <//>` : null}
    </div>` : null}
    ${!subs.length && (s.hand_shown || s.diff_shown) ? html`<div class="po-grid"><${HandicapCards} s=${s} setLevels=${setLevels} /></div>` : null}`;
}

/* PAD-2410: how the captions look: each choice, and a picture of the game's screen with one on it */
const CAP_SAMPLE = [[{ word: "Captions look like this", said: true, at: 0, n: 0 }]];

function CaptionLook({ s }) {
  const looks = s.cap_looks || [], look = s.cap_look || {};
  return html`<div class="cap-look">
    ${looks.map((l) => html`<div class="cap-look-row" key=${l.key} role="radiogroup" aria-label=${"Caption " + l.name.toLowerCase()}>
      <span class="lbl">${l.name}</span>
      <div class="row po-presets">
        ${l.choices.map((c, n) => html`<label key=${n} class="chk">
          <input type="radio" name=${"po-cap-" + l.key} data-look=${l.key} data-value=${n} checked=${look[l.key] === n}
            onChange=${() => call("modes.set_caption_look", l.key, n)} />
          ${l.key === "color" ? html`<i class="cap-look-dot" style=${{ background: `rgb(${c.data.join(",")})` }}></i>` : null}
          <span>${c.name}</span></label>`)}
      </div>
    </div>`)}
    <${CaptionPic} looks=${looks} look=${look} lines=${CAP_SAMPLE} label="How the captions look on the game's screen" />
    <div class="row"><span class="small muted">The operator menu gets a row for each, starting on what you pick here.</span>
      <span class="grow"></span>
      ${s.cap_look_own ? html`<${Button} size="sm" onClick=${() => call("modes.reset_caption_look")}
        title="Puts all of these back to how captions look out of the box.">Reset<//>` : null}</div>
  </div>`;
}

/* PAD-2061: the game difficulty for every player, then each player's handicap on top of it */
function HandicapCards({ s, setLevels }) {
  return html`${s.diff_shown ? html`<${DifficultyCard} s=${s} setLevels=${setLevels} />` : null}
    ${s.hand_shown ? html`<${HandicapCard} s=${s} setLevels=${setLevels} />` : null}`;
}

function DifficultyCard({ s, setLevels }) {
  return html`<${Option} goto="difficulty" title="Game difficulty" on=${s.diff_on} tip=${s.diff_tip}
      onChange=${(v) => call("modes.set_difficulty", v)}>
    <${Said} text=${s.diff_note} kind=${s.diff_note_kind} />
    ${s.diff_on && s.diff_note_kind !== "err" ? html`<div class="row"><${Button} size="sm" icon="list"
      onClick=${() => setLevels("presets")}
      title="What each preset, Very Easy to Extra Hard, changes on this card's game.">Presets…<//></div>` : null}
  <//>`;
}

function HandicapCard({ s, setLevels }) {
  return html`<${Option} goto="handicap" title="Handicap per player" on=${s.hand_on} tip=${s.hand_tip}
      onChange=${(v) => call("modes.set_handicap", v)}>
    <${Said} text=${s.hand_note} kind=${s.hand_note_kind} />
    ${s.hand_on && s.hand_note_kind !== "err" ? html`<div class="row"><${Button} size="sm" icon="list"
      onClick=${() => setLevels("levels")}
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
  return html`<${Card} cls="po-opt goto-coop-styles" title="Styles offered" sub="the card's author decides"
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

// Simon (2026-12-02, with Nathan Hestley: "Alternative modes row is unnecessary"; "Is there any reason that we shouldn't
// default this to be an option in the service menu tab?"): no ALTERNATIVE MODES row and no tick here - the three rows
// are ticked on the Service menu tab, each on its own; this card sets the values they start on and says which are on
const ROWS = [["alt_avail", "Modes Available", "MODES AVAILABLE"], ["alt_style", "Default Style", "DEFAULT STYLE"],
  ["alt_pick", "Style Selection", "STYLE SELECTION"]];

function RowsCard({ s }) {
  const usable = !!s.coop_grid_usable;
  const ticked = s.coop_rows || [];
  const off = usable ? "" : "Switch co-op play on first.";
  const h = s.coop_alt_help || {};
  const styleOpts = (s.coop_style_opts || []).map((o, i) => ({ value: o.value, label: i + "  " + o.label }));
  const ctl = {
    alt_avail: html`<${Select} sm value=${s.coop_alt_avail || "all"} options=${s.coop_alt_avail_opts} disabled=${!usable}
      title=${off || h.avail} onChange=${(v) => call("modes.set_coop_alt_default", "avail", v)} />`,
    // PAD-2002: a Spike 3 game has no grid or rows, but its card takes the default style
    alt_style: html`<${Select} sm value=${s.coop_style || "normal"} options=${styleOpts} disabled=${!usable && !s.coop_style_ok}
      title=${(!s.coop_style_ok && off) || "The style a game plays when the player does not choose one."} onChange=${(v) => call("modes.set_coop_style", v)} />`,
    alt_pick: html`<${Select} sm value=${s.coop_alt_pick || "player"} options=${s.coop_alt_pick_opts} disabled=${!usable}
      title=${off || h.pick} onChange=${(v) => call("modes.set_coop_alt_default", "pick", v)} />`,
  };
  return html`<${Card} cls="po-opt goto-coop-rows" title="Service menu rows" sub="the operator decides"
      extra=${html`<${Button} size="sm" icon="right" onClick=${() => call("ui.select_tab", "svcmenu")}
        title="Tick which rows go on the card on the Service menu tab">Service menu tab<//>`}>
    <p class="po-does">Each row is ticked on the Service menu tab. A ticked row lets the operator change it at the machine,
      starting on the value set here. Not ticked: Modes Available is All, Style Selection is Player choice, and Default
      Style is the value set here.</p>
    <div class=${cx("po-rows", !usable && !s.coop_style_ok && "greyed")}>
      ${ROWS.map(([k, name]) => html`
        <span class="lbl" key=${k + "l"}>${name}</span>
        <span key=${k + "c"}>${ctl[k]}</span>
        <span key=${k + "s"} class=${cx("chip sm", ticked.includes(k) ? "ok" : "")}
          ...${tip(ticked.includes(k) ? "On the card: the operator can change it." : "Not on the card: tick it on the Service menu tab to let the operator change it.")}>
          ${ticked.includes(k) ? "On the card" : "Not on the card"}</span>`)}
    </div>
  <//>`;
}

function Machine({ s }) {
  const [sel, setSel] = useState(0);
  const ticked = s.coop_rows || [];
  const h = s.coop_alt_help || {};
  const avail = (s.coop_alt_avail_opts || []).findIndex((o) => o.value === s.coop_alt_avail);
  const pick = (s.coop_alt_pick_opts || []).findIndex((o) => o.value === s.coop_alt_pick);
  const style = (s.coop_style_opts || []).findIndex((o) => o.value === (s.coop_style || "normal"));
  const all = { alt_avail: ["MODES AVAILABLE", avail < 0 ? 3 : avail, h.avail],
    alt_style: ["DEFAULT STYLE", style < 0 ? 0 : style, h.style], alt_pick: ["STYLE SELECTION", pick < 0 ? 1 : pick, h.pick] };
  const rows = ROWS.filter(([k]) => ticked.includes(k)).map(([k]) => all[k]);
  const at = Math.min(sel, Math.max(rows.length - 1, 0));
  return html`<${Card} cls="po-opt" title="On the machine" extra=${html`<span class="chip sm">service menu</span>`}>
    ${rows.length ? html`<div class="po-svc" role="listbox" aria-label="The service menu's rows">
      <div class="po-svc-ttl">SPECIAL SETTINGS</div>
      ${rows.map(([n, v], i) => html`<button type="button" key=${n} class=${cx("po-svc-r", i === at && "sel")}
          onClick=${() => setSel(i)}><span>${n}</span><span class="v">${v}</span></button>`)}
      <div class="po-svc-help">${rows[at][2]}</div>
    </div>
    <p class="hint">Where each row goes depends on the game's spare rows: the Service menu tab shows the real layout.</p>`
    : html`<p class="hint">No co-op rows in the service menu: the start menu offers what the grid ticks, and the player
      chooses. Tick rows on the Service menu tab to let the operator narrow it.</p>`}
  <//>`;
}

function Summary({ s }) {
  const groups = s.coop_grid_groups || [];
  const name = (k) => ((s.coop_grid_styles || []).find((x) => x.key === k) || {}).label || k;
  const ticked = s.coop_rows || [];
  const alt = ticked.length ? 2 : -1;
  const view = { ...s, coop_alt_avail: ticked.includes("alt_avail") ? s.coop_alt_avail : "all",
    coop_alt_pick: ticked.includes("alt_pick") ? s.coop_alt_pick : "player" };
  const pick = view.coop_alt_pick === "default";
  return html`<${Card} cls="po-opt" title="What the start menu offers" sub=${ticked.length ? "at the starting values" : ""}>
    <div class="po-kvs">
      ${groups.map((g) => {
        const got = offered(view, g.key, alt);
        const own = g.key === "standard" || g.key === "challenge";
        return html`<span class="k" key=${g.key + "k"}>${g.label}</span>
          <span key=${g.key + "v"}>${!got.length || (own && got.length === 1 && got[0] === "normal")
            ? (own ? "the game's own, Normal" : html`<span class="muted">not offered</span>`)
            : got.map(name).join(", ") + (got.length > 1 ? " - the player chooses" : pick ? " (Default only)" : "")}</span>`;
      })}
    </div>
  <//>`;
}

// Simon (2026-12-02): "Move the following from Modes Tab to the Co-Op/Teams section of Play Options: Awards designer,
// Characters designer, Save button, and Load button" - co-op has one home
function CoopPage({ s }) {
  const [aw, setAw] = useState(false);
  const [ch, setCh] = useState(false);
  const can = !!s.coop_awards_ok;
  const why = can ? "" : s.coop_on ? "Not for this game." : "Switch co-op play on first.";
  return html`<div class="po-sub-grid">
    <div class="po-col">
      <${Option} goto="coop-play" title="Co-op play" on=${s.coop_on} tip="2-4 players share one game and one score, or play as teams (2 vs 2, 2 vs 1, 3 vs 1). Hold both flipper buttons in attract for the start menu."
          disabled=${s.coop_locked} onChange=${(v) => call("modes.set_coop", v)}>
        <${Said} text=${s.coop_note} kind=${s.coop_note_kind} />
        <div class="row po-coop-btns">
          <${Button} size="sm" icon="star" disabled=${!can} onClick=${() => setAw(true)} title=${why || s.coop_awards_tip}>Awards…<//>
          <${Button} size="sm" icon="list" disabled=${!can} onClick=${() => setCh(true)} title=${why || s.coop_chars_tip}>Characters…<//>
          <${Button} size="sm" icon="save" disabled=${!can} work onClick=${() => call("modes.coop_settings_save")} title=${why || s.coop_save_tip}>Save…<//>
          <${Button} size="sm" icon="folder" disabled=${!can} onClick=${() => call("modes.coop_settings_load")} title=${why || s.coop_load_tip}>Load…<//>
        </div>
      <//>
      <${GridCard} s=${s} />
      <${RowsCard} s=${s} />
    </div>
    <div class="po-col">
      <${Machine} s=${s} />
      <${Summary} s=${s} />
    </div>
    ${aw ? html`<${CoopAwardsDialog} s=${s} onClose=${() => setAw(false)} />` : null}
    ${ch ? html`<${CoopCharsDialog} s=${s} onClose=${() => setCh(false)} />` : null}
  </div>`;
}

// ---------------------------------------------------------------- Online co-op
function OnlinePage({ p }) {
  const o = p.online || {};
  return html`<div class="po-sub-grid">
    <div class="po-col">
      <${Card} cls="po-opt goto-online-play" title="Online co-op">
        <p class="po-does">Machines in different places play toward one shared goal: each game played here is posted to
          the campaign's server. The campaign, the server and this machine's team are set up on the Network tab.</p>
        ${o.on ? html`<${Note} kind=${o.problem ? "warn" : "ok"}>${o.problem || html`On: posts to <b>${o.url}</b> for
          ${o.team} in campaign ${o.campaign}.`}<//>` : html`<${Note}>Not set up for this project.<//>`}
        <div class="row"><${Button} size="sm" icon="globe" onClick=${() => goTo({ tab: "network", sub: "feed", sel: ".goto-online-coop" })}>Set it up on the Network tab<//></div>
      <//>
      <${Card} cls="po-opt goto-online-row" title="Service menu: Online Co-op">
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
        ${o.row ? html`<div class="po-svc"><div class="po-svc-ttl">SPECIAL SETTINGS</div>
          <div class="po-svc-r sel"><span>ONLINE CO-OP</span><span class="v">ON</span></div>
          <div class="po-svc-help">${o.help}</div></div>`
          : html`<p class="hint">Not in the service menu.</p>`}
      <//>
    </div>
  </div>`;
}

// ---------------------------------------------------------------- PAD-2091: Offline Insider
function InsiderPage({ p }) {
  const o = p.insider || {};
  const team = o.team || [];
  const put = (t) => call("playopts.insider_set_team", t);
  const edit = (i, k, v) => put(team.map((x, j) => (j === i ? { ...x, [k]: v } : x)));
  return html`<div class="po-sub-grid">
    <div class="po-col">
      <${Option} goto="insider" title=${o.tick || "Offline Insider"} on=${!!o.on} tip=${o.help}
        onChange=${(v) => call("playopts.insider_set_on", v)} />
    </div>
    <div class="po-col">
      <${Card} cls="po-opt goto-home-team" title="Home Team" extra=${html`<span class="chip sm">${team.length} / ${o.max || 8}</span>`}>
        <p class="po-does">${o.team_help}</p>
        ${team.length ? html`<${MoveList} class="col" style="gap:6px">${team.map((x, i) => html`<div class="row" style="gap:6px" key=${x.uuid || i}>
          <${Field} value=${x.name} placeholder="Name" cls="grow" sm maxLength=${o.max_name || 16} disabled=${!o.on}
            onChange=${(v) => edit(i, "name", v)} />
          <${Field} value=${x.initials} placeholder="ABC" sm width=${70} maxLength=${3} disabled=${!o.on}
            onChange=${(v) => edit(i, "initials", v.toUpperCase())} />
          <${Button} size="sm" icon="trash" disabled=${!o.on} title="Take this player off the Home Team."
            onClick=${() => put(team.filter((_, j) => j !== i))} />
        </div>`)}<//>` : html`<p class="hint">No players yet.</p>`}
        <div class="row"><${Button} size="sm" icon="plus" disabled=${!o.on || team.length >= (o.max || 8)}
          onClick=${() => put([...team, { name: "Player " + (team.length + 1), initials: "" }])}>Add a player<//></div>
      <//>
    </div>
  </div>`;
}

// ---------------------------------------------------------------- PAD-2177: Pokémon encounters
function PlaceCard({ pl, max }) {
  const [who, setWho] = useState("");
  const add = () => { if (who.trim()) call("playopts.enc_add", pl.biome, who.trim(), 10).then((ok) => ok && setWho("")); };
  return html`<${Card} cls="po-opt" title=${pl.name} extra=${html`<span class="chip sm">${pl.rows.length} Pokémon</span>`}>
    <div style="max-height:340px;overflow:auto">
      <table class="bt-rounds enc-table"><thead><tr><th>No.</th><th>Pokémon</th><th>Weight</th><th>Chance</th><th></th></tr></thead>
      <tbody>${pl.rows.map((r, i) => html`<tr key=${i}>
        <td>${r.dex}</td><td>${r.name}${r.added ? html` <span class="chip sm" title=${r.extra ? "The game has no record of this Pokémon, only its picture. The card adds it, catchable." : "The game can't catch this Pokémon. The card makes it catchable."}>new</span>` : null}</td>
        <td><${Field} sm type="number" width=${76} value=${String(r.weight)} min=0 max=${max}
          title="How often this Pokémon turns up here. 0 means never."
          onCommit=${(v) => { const n = parseInt(v, 10); if (Number.isFinite(n) && n !== r.weight) call("playopts.enc_set_weight", pl.biome, r.dex, n); }} /></td>
        <td>${r.weight ? r.pct + "%" : "never"}</td>
        <td><${Button} size="sm" kind="ghost" icon="trash" disabled=${pl.rows.length < 2}
          title=${"Takes " + r.name + " out of " + pl.name + "."}
          onClick=${() => call("playopts.enc_remove", pl.biome, r.dex)} /></td>
      </tr>`)}</tbody></table>
    </div>
    <div class="row" style="gap:6px;margin-top:6px">
      <${Field} sm cls="grow" value=${who} placeholder="Number or name" onChange=${setWho}
        title="A Pokémon to add here, by its Pokédex number or its name. It starts with a weight of 10." />
      <${Button} size="sm" icon="plus" disabled=${!who.trim()} title=${"Adds this Pokémon to " + pl.name + " with a weight of 10."}
        onClick=${add}>Add<//>
    </div>
  <//>`;
}

function EncountersPage({ p }) {
  const e = p.encounters || {};
  if (e.error) return html`<${Note} kind="err">${e.error}<//>`;
  if (e.reading || !e.places) return html`<p class="hint">Reading the game's Pokémon from the card…</p>`;
  return html`<div class="col" style="gap:12px">
    <${Card} cls="po-opt goto-encounters" title="Your encounters" extra=${html`<span class="chip sm">${e.edited ? "Changed" : "The game's own"}</span>`}>
      <p class="po-does">A Pokémon's weight sets how often it turns up in that place. A weight of 20 turns up twice as
        often as 10. A weight of 0 is never met.</p>
      <p class="po-does">Add a Pokémon to a place by its number or name, or take one out. To make big changes, save the encounters to a file, edit it in a spreadsheet and load it back.
        The file has the columns biome, dex (or name) and weight.</p>
      <p class="po-does">The game lets you catch ${e.catchable} of the ${e.species} Pokémon it knows. Put any of the
        others in a place and the card makes it catchable too, kept in the player's collection like the rest.</p>
      ${e.can_add ? html`<p class="po-does">The game's pictures include ${e.can_add} Pokémon it never uses. Put one in a place in a loaded file, by number or name, and the card adds it to the game. The same works for a Pokémon you add to the game's Godot project, with a row in its species data and a picture.</p>` : null}
      <div class="row" style="gap:6px;flex-wrap:wrap">
        <${Button} size="sm" icon="save" title="Saves the four places' Pokémon and weights as a CSV file."
          onClick=${() => call("playopts.enc_export", "pools")}>Save to a file<//>
        <${Button} size="sm" icon="folder" title="Loads a CSV or TSV file. It replaces the Pokémon and weights here."
          onClick=${() => call("playopts.enc_import")}>Load from a file<//>
        <${Button} size="sm" icon="list" title="Saves every Pokémon this game knows as a CSV file, with its number, what it evolves from and whether it can be caught. Pokémon the card can add are listed too."
          onClick=${() => call("playopts.enc_export", "species")}>Save the species list<//>
        <${Button} size="sm" kind="ghost" icon="trash" disabled=${!e.edited} title="Puts the game's own Pokémon and weights back."
          onClick=${() => call("playopts.enc_reset")}>Back to the game's own<//>
      </div>
      <p class="hint">Rows used: ${e.used} of ${e.room}. Desert and Mountain always take the same number of rows.</p>
      ${e.used > e.stock_room ? html`<p class="hint">That is more than the ${e.stock_room} rows the game holds itself, so the card's mode software holds them.</p>` : null}
      ${(e.added || []).length ? html`<p class="hint">Made catchable on the card: ${e.added.join(", ")}.</p>` : null}
      ${(e.new || []).length ? html`<p class="hint">Added to the game on the card: ${e.new.join(", ")}.</p>` : null}
      ${e.problem ? html`<${Note} kind="err">${e.problem}<//>` : null}
    <//>
    <div class="po-grid">${e.places.map((pl) => html`<${PlaceCard} key=${pl.biome} pl=${pl} max=${e.max_weight} />`)}</div>
  </div>`;
}

// ---------------------------------------------------------------- Flipper Techniques (Simon, 2026-12-12)
function FlipperPage({ p }) {
  const f = p.flipper || {};
  return html`<div class="po-sub-grid">
    <div class="po-col">
      <${Card} cls="po-opt goto-flipper" title="Flipper Techniques">
        <p class="po-does">Adds FLIPPER TECHNIQUES to the start menu, under PRACTICE. The player picks 10, 5 or 1 minute and practises a flipper skill while a clip of it plays on the screen.</p>
        <${Check} checked=${!!f.on} wrap label="Flipper Techniques on the card" onChange=${(v) => call("playopts.set_flipper", v)} />
        ${f.on && !f.practice ? html`<${Note} kind="warn">It needs Practice Mode, which is not ticked on the Service menu tab. Without it Flipper Techniques is not on the card.<//>` : null}
        ${f.on && f.practice ? html`<p class="hint">It shows under PRACTICE whenever the operator has Practice Mode On.</p>` : null}
        <div class="row"><${Button} size="sm" icon="right" onClick=${() => call("ui.select_tab", "svcmenu")}
          title="Practice Mode is ticked on the Service menu tab">Service menu tab<//></div>
      <//>
      <${Card} cls="po-opt" title="What the player gets">
        <ul class="po-list">
          <li>The ball save lasts the whole time.</li>
          <li>The ball launches by itself after 30 seconds. The player can launch it sooner.</li>
          <li>The lights by the slingshots stay lit. The rest are dimmed.</li>
          <li>A light next to anything the ball hits flashes. Lights PAD cannot place never flash.</li>
          <li>When the time is up, play goes on until the ball drains. Then the start menu comes back.</li>
          <li>Holding Action for 5 seconds goes back to the start menu.</li>
          <li>The game sends nothing to Insider Connected.</li>
        </ul>
      <//>
    </div>
    <div class="po-col">
      <${Card} cls="po-opt" title="The technique">
        <label class="small muted">Name on the screen</label>
        <${Field} value=${f.name || ""} maxLength=${f.name_max || 32} onChange=${() => {}}
          onCommit=${(v) => call("playopts.set_flipper_name", v)} title="Shown over the clip, in capitals." />
        <label class="small muted">Clip</label>
        <div class="small">${f.stand_in ? "PAD's stand-in drawing of a post pass" : f.clip}</div>
        ${f.problem ? html`<${Note} kind="warn">${f.problem} The stand-in drawing plays instead.<//>` : null}
        <div class="row">
          <${Button} size="sm" icon="folder" onClick=${() => call("playopts.choose_flipper_clip")}
            title="An animated GIF. PAD copies it into the project.">Choose clip…<//>
          <${Button} size="sm" icon="x" disabled=${f.stand_in && !f.problem} onClick=${() => call("playopts.clear_flipper_clip")}
            title="Use PAD's stand-in drawing instead of the chosen clip.">Use the stand-in<//>
        </div>
        ${f.preview ? html`<img class="po-ftq-preview" src=${mediaUrl(f.preview)} alt="The clip" />` : null}
        <p class="hint">Use a clip you have the right to use. A long or large clip is shortened to fit the card.</p>
      <//>
    </div>
  </div>`;
}

const SUB_HEAD = {
  handicap: ["Handicap", "How hard the game is for everyone, and a handicap for each player so players of different skill can play one game fairly."],
  coop: ["Co-op & Teams", "Which co-op and team games the card offers, in which styles, and what the operator can change in the service menu."],
  online: ["Online co-op", "Co-op with players on other machines."],
  insider: ["Offline Insider", "Insider Connected on the machine itself: logins, progress and achievements with no internet and no Stern servers."],
  battle: ["Split Flipper Battle", "Two players fight with one flipper each. Change the fighters, places, rounds, shots and music."],
  encounters: ["Encounters", "Which Pokémon you can meet in each of the four places while Discovering, and how often. Write puts them on the card."],
  flipper: ["Flipper Techniques", "Practise a flipper skill for 10, 5 or 1 minute, with a clip of it on the screen."],
};

export default function PlayOptionsTab() {
  const p = useNs("playopts");
  const s = useNs("modes");
  const [levels, setLevels] = useState(false);
  const any = s.hand_shown || s.diff_shown || s.comp_shown || s.timed_shown || s.idle_shown || s.ask_shown || s.wqr_shown || s.lampc_shown || s.cvd_shown || s.spk_shown || s.cap_shown || (p.subs || []).length;
  const sub = p.sub || "";
  const head = SUB_HEAD[sub];
  return html`<div class="page po-page">
    ${head ? html`<${SubHead} tab="playopts" tabLabel="Play options" title=${head[0]} sub=${head[1]} />`
      : html`<${PageHead} title="Play options" sub=${p.intro} />`}
    ${!head && p.keeps_ic ? html`<div class="po-note"><${Note} kind="ok"><b>${p.keeps_ic_head}.</b> ${p.keeps_ic}${p.coop_ic ? " " + p.coop_ic : ""}${s.timed_shown ? " " + s.timed_ic : ""}<//></div>` : null}
    ${!p.project ? html`<${Empty} icon="gear" title="No project">${p.none_why}<//>`
      : !any ? html`<${Empty} icon="gear" title="Nothing for this game">None of the play options is offered for this card's game.<//>`
      : sub === "handicap" ? html`<div class="po-grid"><${HandicapCards} s=${s} setLevels=${setLevels} /></div>`
      : sub === "coop" ? html`<${CoopPage} s=${s} />`
      : sub === "online" ? html`<${OnlinePage} p=${p} />`
      : sub === "battle" ? html`<${BattlePage} p=${p} />`
      : sub === "insider" ? html`<${InsiderPage} p=${p} />`
      : sub === "encounters" ? html`<${EncountersPage} p=${p} />`
      : sub === "flipper" ? html`<${FlipperPage} p=${p} />`
      : html`<${Overview} p=${p} s=${s} setLevels=${setLevels} />`}
    ${levels === "words" ? html`<${CaptionWordsDialog} looks=${s.cap_looks} look=${s.cap_look} onClose=${() => setLevels(false)} />`
      : levels ? html`<${HandicapLevelsDialog} s=${s} kind=${levels === "presets" ? "presets" : "levels"} onClose=${() => setLevels(false)} />` : null}
  </div>`;
}
