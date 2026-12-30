// Start menu (PAD-2372) for Jersey Jack, Spooky, Pinball Brothers, Barrels of Fun, American Pinball and Dutch Pinball:
// the practice menu's lines, dragged into order and into folders, renamed or left off, beside the menu as the machine
// shows it. Python half: webui/tabs/titlemenu.py (core/practice_layout.py).
import { html, useState, PageHead, Card, Button, Check, Note, Empty, Field, Icon, tip, call, cx } from "../core/ui.js";
import { useNs } from "../core/store.js";
import { useReorder } from "../core/reorder.js";
import { START, keep, lines, heading, move, both, pick } from "../core/menu_walk.js";

export const css = true;

// the lines around the one picked, as many as the machine's list shows
function around(all, at, n) {
  const lo = Math.max(0, Math.min(at - (n - 1), all.length - n));
  return all.slice(lo, lo + n).map((v, i) => ({ v, on: lo + i === at }));
}

function Preview({ s }) {
  const [was, setAt] = useState(START);
  const [played, setPlayed] = useState("");
  const at = keep(s.items, was);
  const all = lines(s.items, at, s.normal, s.back);
  const go = (to) => { setPlayed(""); setAt(to); };
  const start = () => {
    const it = pick(s.items, at);
    const folder = !it && at.sel > 0;
    setPlayed(folder ? "Both flipper buttons open a folder. Start does nothing on it."
      : it ? `Starts ${it.label}.` : at.open >= 0 ? "Start does nothing here. Both flipper buttons go back." : "Starts a normal game.");
  };
  return html`<div class=${cx("sm-screen", s.list ? "list" : "one", s.maker)}>
      <div class="sm-head">${heading(s.items, at, s.title)}${s.list && (s.maker === "pb" || all.length > s.list) ? ` (${at.sel + 1} of ${all.length})` : ""}</div>
      <div class="sm-lines">${(s.list ? around(all, at.sel, s.list) : [{ v: all[at.sel], on: true }])
        .map((l) => html`<div class=${cx("sm-line", l.on && "on")}>${l.v}</div>`)}</div>
      <div class="sm-hint">${s.hint}   ${s.count}</div>
    </div>
    <div class="sm-btns">
      <${Button} size="sm" title="Goes one line up, as the left flipper button does." onClick=${() => go(move(s.items, at, -1))}>Left flipper<//>
      <${Button} size="sm" title="Goes one line down, as the right flipper button does." onClick=${() => go(move(s.items, at, 1))}>Right flipper<//>
      <${Button} size="sm" title="Opens the folder that is lit, or goes back out of one." onClick=${() => go(both(s.items, at))}>Both<//>
      <${Button} size="sm" title="Says what the Start button would play here." onClick=${start}>Start<//>
    </div>
    <div class="small muted">${played || "Try the menu. Nothing here is saved."}</div>`;
}

const KIND = { folder: "folder", games: "list" };

function Row({ r, s, more }) {
  const folder = r.kind === "folder", games = r.kind === "games";
  const shown = r.name || r.label;
  const rename = (v) => { if (v.trim() !== shown) call("titlemenu.rename", r.key, v); };
  const act = (fn, ...a) => () => call("titlemenu." + fn, r.key, ...a);
  return html`<div data-ak=${r.key} class=${cx("sm-row", folder && "folder")} style=${`--deep:${r.depth}`} ...${more}>
    <span class="sm-grip ro-grip" ...${tip(folder ? "Drag to move the folder and all that is in it" : "Drag to move this line")}><${Icon} name="grip" /></span>
    <span class="sm-ic"><${Icon} name=${KIND[r.kind] || "play"} /></span>
    ${games ? html`<span class="sm-name">The game's own modes</span>`
      : html`<${Field} sm value=${shown} maxLength=${s.name_max} selectAll onCommit=${rename}
          title=${folder ? "The folder's name on the menu" : "The name on the menu. Leave it blank for the mode's own name."} />`}
    <span class="sm-more small muted">${folder && r.empty ? "Empty, so the machine leaves it out"
      : games ? "All of them, in the game's order" : r.name && !folder ? `Its own name: ${r.label}` : ""}</span>
    <span class="sm-acts">
      <${Button} size="sm" icon="up" title="Moves it up" onClick=${act("step", -1)} />
      <${Button} size="sm" icon="down" title="Moves it down" onClick=${act("step", 1)} />
      <${Button} size="sm" icon="left" title="Takes it out of its folder" disabled=${!r.depth} onClick=${act("out")} />
      <${Button} size="sm" icon="right" title=${r.above ? `Puts it in ${r.above}` : "Puts it in the folder right above it. There is none here."}
        disabled=${!r.above} onClick=${act("into")} />
      <${Button} size="sm" icon="x" title=${folder ? "Removes the folder. What is in it stays on the menu." : "Leaves it off the menu. You can put it back below."}
        onClick=${act("leave_off")} />
    </span>
  </div>`;
}

function AddGame() {
  const [name, setName] = useState("");
  const add = async () => { if (await call("titlemenu.add_game", name)) setName(""); };
  return html`<div class="sm-add">
    <${Field} sm value=${name} onChange=${setName} placeholder="COMA SONG" title="The mode's name, as the menu on the machine shows it" />
    <${Button} size="sm" icon="plus" disabled=${!name.trim()} onClick=${add}>Add one of the game's modes<//>
    <span class="small muted">Gives that mode a line of its own. Type its name as the machine's menu shows it. A name the game doesn't know is left out.</span>
  </div>`;
}

function Lines({ s }) {
  const ids = s.rows.map((r) => r.key);
  const ro = useReorder({ order: ids, canDrag: () => ids.length > 1,
    onDrop: (id, to) => call("titlemenu.move", id, to.by, to.after) });
  return html`<div class="sm-rows" ...${ro.list}>
      ${s.rows.map((r) => html`<${Row} key=${r.key} r=${r} s=${s} more=${ro.row(r.key)} />`)}
    </div>
    ${s.rows.length ? null : html`<div class="muted small">Every mode is left off. The menu only offers a normal game.</div>`}
    ${s.unused.length ? html`<div class="sm-off"><div class="lbl">Not on the menu</div>
      ${s.unused.map((r) => html`<div class="sm-row off" key=${r.key}>
        <span class="sm-ic"><${Icon} name=${KIND[r.kind] || "play"} /></span>
        <span class="sm-name">${r.kind === "games" ? "The game's own modes" : r.name || r.label}</span><span class="sm-more"></span>
        <${Button} size="sm" icon="undo" title="Puts it back at the end of the menu" onClick=${() => call("titlemenu.put_back", r.key)}>Put back<//>
      </div>`)}</div>` : null}
    ${s.group ? html`<${AddGame} />` : null}`;
}

export default function StartMenuTitle() {
  const s = useNs("titlemenu");
  const head = html`<${PageHead} title="Start menu" sub=${s.intro} />`;
  const error = s.error ? html`<${Note} kind="err">${s.error}<//>` : null;
  if (!s.label) {
    return html`<div class="page sm-page">${head}<${Empty} icon="list" title="No game picked">${s.none_why}<//>${error}</div>`;
  }
  if (s.why || !s.count) {
    return html`<div class="page sm-page">${head}${error}
      ${s.why ? html`<${Empty} icon="list" title="This game has no start menu">${s.why}<//>` : null}</div>`;
  }
  const practice = (s.options || []).find((o) => o.key === "practice") || {};
  const [least, most] = s.count_range;
  const put = (fn, was) => (v) => { if (String(v).trim() !== String(was)) call("titlemenu." + fn, v); };
  return html`<div class="page sm-page">${head}${error}
    <div class="cols c75">
      <div class="stack">
        <${Card} title="Lines on the menu" sub="Drag a line to move it."
          extra=${html`<${Button} size="sm" icon="folder" title="Adds an empty folder at the top. Drag modes into it." onClick=${() => call("titlemenu.add_folder")}>New folder<//>
            <${Button} size="sm" icon="undo" disabled=${!s.edited} title="Puts back the usual order, names, countdown and wording. Folders go." onClick=${() => call("titlemenu.reset")}>Start over<//>`}>
          ${s.own ? null : html`<div class="small muted">No modes of your own yet. Make one on the Modes tab and it shows up here.</div>`}
          <${Lines} key=${s.label} s=${s} />
        <//>
      </div>
      <div class="stack">
        <${Card} title="On the machine" sub=${`With no game on, hold both flipper buttons for ${s.hold}.`}>
          <${Preview} key=${s.label} s=${s} />
        <//>
        <${Card} title="How it works">
          <${Check} checked=${s.on} wrap label="Practice menu" title="Lets a player pick one mode before a game and play just that mode. Practice scores stay off the high score tables."
            onChange=${(v) => call("titlemenu.set_practice", v)} />
          ${practice.note ? html`<div class="small err-ink">${practice.note}</div>` : null}
          <label class="sm-set"><span class="lbl">Closes after</span>
            <${Field} sm value=${String(s.count)} maxLength=${3} title=${`Seconds with no button pressed before the menu closes, ${least} to ${most}. ${s.count_range[2]} by default.`}
              onCommit=${put("set_count", s.count)} /><span class="small muted">seconds with no button pressed</span></label>
          <label class="sm-set"><span class="lbl">Heading</span>
            <${Field} sm value=${s.title} maxLength=${s.name_max} title=${`The words at the top of the menu. ${s.title_default} by default.`} onCommit=${put("set_title", s.title)} /></label>
          <label class="sm-set"><span class="lbl">First line</span>
            <${Field} sm value=${s.normal} maxLength=${s.name_max} title=${`The line that starts a normal game. ${s.normal_default} by default.`} onCommit=${put("set_normal", s.normal)} /></label>
        <//>
      </div>
    </div>
  </div>`;
}
