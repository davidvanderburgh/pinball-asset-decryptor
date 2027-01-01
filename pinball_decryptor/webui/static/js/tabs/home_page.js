// What the two pages this computer serves to the home network have in common on the Network tab: the phone page
// (PAD-2292, network.js) and League night (PAD-2340, league.js).
import { html, Button, call, cx } from "../core/ui.js";

export function Said({ text, kind }) {
  return text ? html`<span class=${cx("small", kind === "err" ? "err-ink" : kind === "ok" ? "ok-ink" : "muted")}>${text}</span>` : null;
}

export function ScanCode({ code }) {
  return html`<svg class="net-qr" viewBox=${`0 0 ${code.size} ${code.size}`} role="img" aria-label="The code to scan"
    shape-rendering="crispEdges"><rect width=${code.size} height=${code.size} fill="#fff" />
    <path d=${code.path} fill="#000" /></svg>`;
}

export function LetIn({ p }) {
  return p.firewall ? html`<${Said} text=${p.firewall} kind="err" />
    ${p.can_open ? html`<div class="row"><${Button} kind="primary" busy=${p.opening} disabled=${p.opening}
      onClick=${() => call("network.phone_firewall")}>Let phones in…<//></div>` : null}` : null;
}

export function ScoresHere({ n, s, p, off, missing }) {
  const here = p.scores_to || "";
  const ours = /^http:\/\/[0-9.]+:8765\/scores$/.test(s.feed_url || "");
  const set = !!here && s.feed_on && (s.feed_live || s.feed_serial) && s.feed_url === here;
  const can = !!(s.feed_shown && (n.project || s.feed_modes));
  const goes = s.feed_serial ? "It goes on the card the next time you write it. Save the relay program on the Score feed page again too: the address is in it."
    : s.feed_modes ? "It goes on the machine with the next update you build or send for this game."
    : n.maker === "pedretti" ? "It goes in the update the next time you write it."
    : "It goes on the card the next time you write it.";
  return set ? html`<${Said} text="The score feed is set to send to this computer." kind="ok" />
      <span class="small muted">${goes}</span>
      ${s.feed_serial && !s.feed_live ? html`<span class="small muted">This machine sends finished games only. To follow a game live and to use names, tick "Also during the game" on the Score feed page.</span>` : null}`
    : !s.feed_shown ? html`<${Said} text=${missing} kind="" />`
    : !can ? html`<${Said} text="Open this game's project first. The setting is saved with it." kind="" />`
    : html`${s.feed_on && ours && here && s.feed_url !== here ? html`<${Said} kind="err"
          text="This computer's address has changed since the score feed was set, so no scores arrive." />` : null}
      <div class="row"><${Button} disabled=${!here || n.running} onClick=${() => call("network.phone_scores")}
        title="Turns on the score feed, during the game too, with this computer's address.">Send scores here<//>
        <span class="small muted">${here ? goes : off}</span></div>`;
}
