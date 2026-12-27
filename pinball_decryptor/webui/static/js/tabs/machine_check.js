// PAD-1793: Check this machine (core/machine_check.py, NetworkTab.open_check / check_zip). Small rules over the
// games the machine recorded, its crash records and health numbers; each finding says whose it most likely is.
// David: "be able to diagnose effortlessly if there is an issue with any custom software mod or otherwise".
import { html, useEffect, useRef, Button, Select, call, cx } from "../core/ui.js";
import { lampDelay, lampTurns } from "../core/lamp.js";

const LEVELS = { 3: "Needs fixing", 2: "Worth a look", 1: "A note" };

function Moment({ m }) {
  return html`<div class="mc-moment">
    <div class="small"><b>${m.label}</b>${m.at ? html`<span class="muted">, ${m.at} in</span>` : null}</div>
    ${(m.lines || []).length ? html`<pre class="mc-lines">${m.lines.join("\n")}</pre>` : null}
  </div>`;
}

function FindingCard({ f }) {
  const moments = f.moments || [];
  return html`<li class=${cx("mc-finding", "mc-" + f.whose, "mc-lv" + f.level)}>
    <div class="row mc-head">
      <span class=${cx("mc-whose", "mc-" + f.whose)}>${f.whose_words}</span>
      <span class="mc-level">${LEVELS[f.level] || ""}</span>
    </div>
    <h3>${f.title}</h3>
    <p class="mc-seen">${f.seen}</p>
    <p class="mc-means">${f.means}</p>
    ${moments.length ? html`<details class="mc-evidence">
      <summary>${moments.length === 1 ? "The moment that shows it" : `The ${moments.length} moments that show it`}</summary>
      ${moments.map((m, i) => html`<${Moment} key=${i} m=${m} />`)}
    </details>` : null}
  </li>`;
}

// PAD-2560: a lamp for every check, lit in turn like the game's own lamp test. Kept outside the page's parts, so coming back to
// this tab doesn't play a finished check again.
let turns = null;

function Checks({ run, rows }) {
  const now = performance.now();
  turns = lampTurns(turns, run, rows, now);
  return html`<ul class="mc-checks" aria-label="The checks">
    ${rows.map((r) => html`<${Check} key=${run + r.id} r=${r} at=${turns.at[r.id]} now=${now} />`)}
  </ul>`;
}

function Check({ r, at, now }) {
  // worked out once, when its result comes: a later draw must not move an animation that is under way
  const delay = useRef(undefined);
  if (at !== undefined && delay.current === undefined) delay.current = lampDelay(at, now);
  const plays = typeof delay.current === "number";
  return html`<li class=${cx("mc-check", "mc-is-" + r.state, plays && "turn")} style=${plays ? `--turn: ${delay.current}ms` : ""}>
    <span class="mc-lamp" aria-hidden="true"></span>
    <span class="mc-name">${r.label}</span>
    <span class="mc-words small">${r.words}</span>
  </li>`;
}

export function MachineCheck({ n }) {
  const c = n.check || {};
  useEffect(() => {
    const onKey = (e) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector(".scrim, body > div > .menu")) return;
      e.preventDefault();
      call("network.close_check");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  const findings = c.findings || [];
  const busy = !!c.busy;
  const again = n.check_target && n.check_target !== "zip";
  return html`<div class="mh-wrap mc-wrap" role="dialog" aria-label="Machine check">
    <div class="mh-sheet">
      <div class="row mh-hd">
        <h2>Machine check</h2>
        <${Select} value=${n.check_target || ""} title="What to check"
          options=${(n.check_choices || []).map((o) => ({ value: o.id, label: o.label }))}
          onChange=${(v) => v !== "zip" && call("network.open_check", v)} />
        <span class="grow"></span>
        <${Button} disabled=${busy || !again} onClick=${() => call("network.open_check", n.check_target)}>Check again<//>
        <${Button} disabled=${busy} onClick=${() => call("network.check_zip")}>Check a logs zip…<//>
        <${Button} kind="ghost" icon="x" title="Close (Esc)" label="Close" onClick=${() => call("network.close_check")} />
      </div>
      <p class="small muted mh-intro">${n.check_maker
        ? "Looks over the games the machine recorded, its crashes and its free space. Each finding says whether it is most likely PAD's software, the game or the machine itself, with the moments that show it. Nothing on the machine is changed."
        : "Looks over the games the machine recorded, its crash records and its health numbers. Each finding says whether it is most likely PAD's software, the game or the machine itself, with the moments that show it. Nothing on the machine is changed."}</p>
      ${busy ? html`<p class="mc-status" role="status">${c.busy}</p>` : null}
      ${c.error ? html`<p class="mc-status err-ink" role="alert">${c.error}</p>` : null}
      ${!c.error && (c.checks || []).length ? html`<${Checks} run=${c.run} rows=${c.checks} />` : null}
      ${!busy && !c.error && c.line ? html`<div class="mc-summary" role="status">
        <div class=${cx("mc-verdict", findings.length ? "bad" : "ok")}>${c.verdict || "Nothing wrong found."}</div>
        <div class="small muted">${c.line}${c.when ? ` Checked at ${c.when}.` : ""}</div>
      </div>` : null}
      ${!busy && findings.length ? html`<ul class="mc-list">${findings.map((f, i) => html`<${FindingCard} key=${i} f=${f} />`)}</ul>` : null}
      ${!busy && n.address && !n.check_maker ? html`<div class="mc-stock">
        <div class="lbl">Is it PAD's modes?</div>
        <p class="small muted">Play one game with PAD's modes off: the game restarts as the stock game once, and the
          flight recorder still records it. Check again afterwards to compare the games with and without the modes.
          The modes are back the next time the game or the machine restarts.</p>
        <div class="row"><${Button} disabled=${!!n.care_busy || n.running} onClick=${() => call("network.play_stock_once")}>Play one game with PAD's modes off<//>
          ${n.care_busy ? html`<span class="small">${n.care_busy}…</span>` : n.care_note ? html`<span class=${cx("small", n.care_kind === "err" ? "err-ink" : "")}>${n.care_note}</span>` : null}</div>
      </div>` : null}
      ${!busy && (c.skipped || []).length ? html`<div class="mc-skipped">
        <div class="lbl">Not checked</div>
        <ul>${c.skipped.map((t) => html`<li key=${t} class="small muted">${t}</li>`)}</ul>
      </div>` : null}
    </div>
  </div>`;
}
