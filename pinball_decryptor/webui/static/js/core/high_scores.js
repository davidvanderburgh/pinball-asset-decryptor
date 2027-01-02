// PAD-2715: a machine's high score tables with a button to change a line's initials or remove it, on My machines and on
// Network > Machine care.  What is written on the machine is core/machine_scores.py's.
import { html, Button, call, cx } from "./ui.js";

export function HighScores({ n, mine, off, size = "" }) {
  const got = mine ? n.scores : null;
  const reading = mine && n.care_busy === "Reading the scores";
  const line = (t, l, ti, li) => {
    const who = l.initials.join(" / ").trim() || "No name";
    return html`<tr key=${ti + "." + li} class=${cx(l.own && "own")}>
      <td class="hs-place">${t.lines.length > 1 ? li + 1 : ""}</td>
      <td class="hs-who">${who}${l.full ? html` <span class="hs-full">${l.full}</span>` : null}</td>
      <td class="hs-score">${l.shown || l.score.toLocaleString("en-US")}</td>
      <td class="hs-acts"><div>
        ${l.fixed ? null : html`<${Button} size="sm" disabled=${off} label=${"Change the initials of " + who + ", " + t.name}
          title="Puts other initials on this score." onClick=${() => call("network.score_rename", got.stamp, ti, li)}>Initials…<//>`}
        ${l.own ? null : html`<${Button} size="sm" disabled=${off} label=${"Remove " + who + ", " + t.name}
          title="Takes this score off the machine." onClick=${() => call("network.score_remove", got.stamp, ti, li)}>Remove…<//>`}
      </div></td></tr>`;
  };
  return html`<div class="hs-box">
    <div class="row wrap">
      <${Button} size=${size} icon=${got ? "refresh" : "trophy"} disabled=${off} busy=${reading}
        title="Lists the scores saved on the machine. The game goes on." onClick=${() => call("network.scores_read")}>${reading
          ? "Reading…" : got ? "Read again" : "Read the scores"}<//>
      ${mine && n.scores_undo ? html`<${Button} size=${size} icon="undo" disabled=${off}
        title="Puts the machine's scores, settings and audits back as they were before your last change."
        onClick=${() => call("network.scores_undo")}>Undo the last change…<//>` : null}
    </div>
    ${got ? html`<div class="hs-list" tabindex="0" role="region" aria-label=${"High scores, " + got.game}><table>
      ${got.tables.map((t, ti) => html`<tbody key=${ti}>
        <tr><th colspan="4" scope="rowgroup">${t.name}</th></tr>
        ${t.lines.map((l, li) => line(t, l, ti, li))}
      </tbody>`)}
    </table></div>
    <span class="small muted">${got.game}.${got.tables.some((t) => t.lines.some((l) => l.own)) ? " The gray scores are the game's own." : ""}</span>
    ${got.note ? html`<span class="small">${got.note}</span>` : null}` : null}
  </div>`;
}
