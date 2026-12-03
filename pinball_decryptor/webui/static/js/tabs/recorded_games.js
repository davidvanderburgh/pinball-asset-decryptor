// The recorded games a mode ran in, on a mode's page: the Modes tab's (PAD-1792) and the Video modes tab's
// (PAD-1838). From every machine's game history this computer holds (core/game_timeline.games_with_mode).
// ns: the tab whose recorded_games(arg) and open_recorded_game(mid, file, mode) it calls; Open shows the game on
// the Network tab's timeline, on the mode's first start.

import { html, useEffect, useState, Button, call } from "../core/ui.js";

export function RecordedGamesList({ ns, arg }) {
  const [games, setGames] = useState(null);
  useEffect(() => {
    let live = true;
    setGames(null);
    if (arg) call(ns + ".recorded_games", arg).then((g) => { if (live) setGames(g || []); });
    return () => { live = false; };
  }, [ns, arg]);
  if (!arg) return null;
  if (games == null) return html`<div class="small muted">Looking…</div>`;
  if (!games.length) {
    return html`<div class="small muted">None yet. This computer copies the games your machine records whenever it finds the machine on your network. Your machine needs a card written with this version of the app.</div>`;
  }
  return html`<div class="stack">${games.map((g) => html`<div class="row" key=${g.mid + g.file}>
      <span class="small grow">${g.label}</span>
      <${Button} size="xs" onClick=${() => call(ns + ".open_recorded_game", g.mid, g.file, g.mode || arg)}
        title="Shows the game as a timeline, starting where this mode started.">Open<//></div>`)}</div>`;
}
