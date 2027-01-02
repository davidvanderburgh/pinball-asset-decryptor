// PAD-2078 (DoomWalrus666): the Split Flipper Battle page under Play options. Two players at one machine, player 1 on
// the left flipper and player 2 on the right, each picks a fighter and they fight one to nine timed rounds. Everything here
// is the owner's to change: fighters (names, colours, abilities, bios, portraits), places, rounds, the combo phase,
// which shots are whose, and the music. The state is playopts.battle (plugins/stern/split_battle.py page_state).
import { BattleBotButton } from "./battle_bot.js";
import { html, useState, useEffect, Card, Button, Check, Note, Select, Field, Modal, call, cx } from "../core/ui.js";

const set = (path, v) => call("playopts.battle_set", path, v);
const num = (v) => { const n = parseInt(v, 10); return Number.isFinite(n) ? n : 0; };

function NumField({ value, path, width = 64, title, min, max }) {
  return html`<${Field} sm type="number" width=${width} value=${String(value)} min=${min} max=${max} title=${title}
    onCommit=${(v) => { if (num(v) !== value) set(path, num(v)); }} />`;
}

// round 23: a number in tenths (0.1, 0.2 ...)
const dec = (v) => { const n = Math.round(parseFloat(String(v).replace(",", ".")) * 10) / 10; return Number.isFinite(n) ? n : null; };

function DecField({ value, path, width = 64, title, min, max }) {
  return html`<${Field} sm type="number" width=${width} value=${String(value)} min=${min} max=${max} step="0.1" title=${title}
    onCommit=${(v) => { const n = dec(v); if (n !== null && n !== value) set(path, n); }} />`;
}

// round 23: the settings keep all nine rounds and play the first n_rounds of them
const playedRounds = (c) => ({ ...c, rounds: c.rounds.slice(0, c.n_rounds || 3) });

function FileBtn({ path, kind, file, label, tip }) {
  const name = file ? file.split("/").pop() : "";
  return html`<span class="row bt-file">
    <${Button} size="xs" kind="ghost" icon=${kind === "music" || kind === "sound" ? "wave" : kind === "font" ? "text" : "image"}
      title=${file ? "Choose another file." : tip || (kind === "picture" ? "Pick a picture of your own. With none, the card shows a plain panel in the fighter's color." : "Pick a WAV music file of your own. With none, the game's own music plays.")}
      onClick=${() => call("playopts.battle_file", path, kind)}>${name || label}<//>
    ${file ? html`<${Button} size="xs" kind="ghost" icon="x" title="Take this file off." onClick=${() => call("playopts.battle_file", path, kind, true)} />` : null}
  </span>`;
}

// round 26: plays an end-of-round sound as the machine will, the app's own or the owner's file
let heard = null;
function HearButton({ k, what }) {
  const [on, setOn] = useState(false);
  const stop = () => { if (heard) { heard.audio.pause(); heard.off(); heard = null; } };
  useEffect(() => () => { if (heard && heard.k === k) { heard.audio.pause(); heard = null; } }, []);
  const toggle = () => {
    const mine = heard && heard.k === k;
    stop();
    if (mine) return;
    call("playopts.battle_sound", k).then((r) => {
      if (!r || !r.wav) return;
      stop();
      const audio = new Audio(r.wav);
      const off = () => setOn(false);
      heard = { audio, k, off };
      audio.onended = () => { off(); if (heard && heard.audio === audio) heard = null; };
      audio.play().catch(off);
      setOn(true);
    });
  };
  return html`<${Button} size="xs" kind="ghost" icon=${on ? "stop" : "play"} title=${on ? "Stop." : `Plays the ${what} sound here.`}
    onClick=${toggle}>${on ? "Stop" : "Play"}<//>`;
}

// one of the battle's short sounds: a built-in one or a file, how much louder it plays (PAD-2844), and a button to hear it
function SoundPick({ b, k, sounds, what, tip }) {
  const v = b.cfg[k];
  return html`<${Select} sm width=${130} value=${v.file ? "" : v.sound} disabled=${!!v.file}
      options=${v.file ? [{ value: "", label: "Your own" }] : sounds || []} title="Picks one of the built-in sounds. A file of your own plays instead of it."
      onChange=${(x) => set(`${k}.sound`, x)} />
    <${FileBtn} path=${`${k}.file`} kind="sound" file=${v.file} label="Your own…" tip=${tip} />
    <span class="small muted">Louder by</span>
    <${NumField} value=${v.boost} path=${`${k}.boost`} width=${52} min=${0} max=${b.boost_max || 12}
      title="Plays this sound louder on the machine. 6 is clearly louder, 12 is the most. 0 by default." />
    <span class="small muted">dB</span>
    <${HearButton} k=${k} what=${what} />`;
}

// round 26 (DoomWalrus666): the last seconds of a round - its timer, its sounds and the playfield going dark
function RoundEnd({ b }) {
  const c = b.cfg;
  const sound = (k, sounds, what, tip) => html`<${SoundPick} b=${b} k=${k} sounds=${sounds} what=${what} tip=${tip} />`;
  return html`<h4 class="bt-h">End of the round</h4>
    <div class="po-kvs bt-kvs bt-end">
      <span class="k">Timer flashes for the last</span><span><${NumField} value=${c.timer.secs} path="timer.secs" min=${b.timer_min ?? 0} max=${b.timer_max || 15}
        title="Makes the timer bold and flashes it in the color beside this for the last seconds of a round. 0 never flashes it. 5 seconds by default." />
        <span class="small muted"> seconds, in</span>
        <input type="color" class="bt-color" value=${c.timer.color} title="The color the timer flashes in. Red by default."
          onChange=${(e) => set("timer.color", e.target.value)} /></span>
      <span class="k"><${Check} checked=${c.tick.on} label="Countdown sound" title="Plays a sound once a second as a round runs out. Off by default."
        onChange=${(v) => set("tick.on", v)} /></span>
      <span class="row">${c.tick.on ? html`<span class="small muted">last</span><${NumField} value=${c.tick.secs} path="tick.secs" min=${b.tick_min || 1} max=${b.tick_max || 15}
        title="How many seconds before the end the sound starts. 5 by default." /><span class="small muted">seconds</span>
        ${sound("tick", b.tick_sounds, "countdown", "Pick a WAV sound of your own to play each second. Only its first 0.9 seconds play, so it ends before the next one.")}` : null}</span>
      <span class="k"><${Check} checked=${c.timeup.on} label="Time's up sound" title="Plays a sound when the timer reaches 0. A knockout doesn't play it. Off by default."
        onChange=${(v) => set("timeup.on", v)} /></span>
      <span class="row">${c.timeup.on ? sound("timeup", b.timeup_sounds, "time's up", "Pick a WAV sound of your own to play when the timer reaches 0. Up to 10 seconds.") : null}</span>
    </div>
    <${Check} checked=${c.gi_dark} wrap label="Playfield lights out between rounds"
      title="Turns the playfield's general lighting off when the timer reaches 0. It comes back on when the next round's timer starts. Off by default."
      onChange=${(v) => set("gi_dark", v)} />`;
}

// round 26 (DoomWalrus666: "a TIEBREAKER phase"): a level battle is settled by the first flipper press after ATTACK
function TieCard({ b }) {
  const t = b.cfg.tie;
  const [shown, setShown] = useState("title");
  const [got, setGot] = useState(null);
  const key = JSON.stringify([shown, t.picture, t[shown], t.attack.words]);
  useEffect(() => {
    if (!t.on) return undefined;
    let live = true;
    call("playopts.battle_tie_preview", shown).then((r) => { if (live) setGot(r || {}); });
    return () => { live = false; };
  }, [key, t.on]);
  const tips = {
    title: "The first words, over both fighters. Leave it empty to skip them.",
    how: "Tells the players what to do. Leave it empty to skip it.",
    ready: "The words before the wait. They disappear, then the fighters shake and glow until the attack words come up.",
    attack: "The words that start the race, in flames. They stay up until a player presses.",
  };
  const secs = { title: "4", how: "7", ready: "3" };
  const wait = (k, v, other) => { const n = Math.round(parseFloat(String(v).replace(",", ".")) * 100) / 100;
    if (Number.isFinite(n) && n !== t[k]) set("tie", { ...t, [k]: n, ...(k === "min" ? { max: Math.max(n, other) } : { min: Math.min(n, other) }) }); };
  return html`<${Card} cls="po-opt goto-battle-tie" title="Tiebreaker">
    <p class="po-does">When a battle ends level, the two fighters meet in a ruined city for one last move. After a wait
      nobody knows, ATTACK appears. The first player to press their flipper button wins the battle, and pressing too soon
      loses it. A battle is level with the same health left, a tournament with the same number of rounds won.</p>
    <${Check} checked=${t.on} wrap label="Play a tiebreaker when the battle is level"
      title="Settles a level battle with a race to press the flipper button. On by default. Off: more health left over all the rounds wins, then more hits, and if both are the same it is a draw."
      onChange=${(v) => set("tie.on", v)} />
    ${t.on ? html`
    <div class="po-kvs bt-kvs">
      <span class="k">Wait before the attack</span><span>
        <${Field} sm type="number" width=${72} value=${String(t.min)} min=${b.tie_wait_min || 0.5} max=${b.tie_wait_max || 60} step="0.01"
          title="The shortest wait. Each tiebreaker waits a random time between the two numbers, and the screen never shows it. 3 seconds by default."
          onCommit=${(v) => wait("min", v, t.max)} />
        <span class="small muted">to</span>
        <${Field} sm type="number" width=${72} value=${String(t.max)} min=${b.tie_wait_min || 0.5} max=${b.tie_wait_max || 60} step="0.01"
          title="The longest wait. Hundredths work, like 7.27. 10 seconds by default."
          onCommit=${(v) => wait("max", v, t.min)} />
        <span class="small muted">seconds</span></span>
      <span class="k">Background</span><span><${FileBtn} path="tie.picture" kind="picture" file=${t.picture} label="Choose a picture…"
        tip="Shows your picture behind the tiebreaker. With none, a built-in ruined city at sunset is used." /></span>
    </div>
    ${(b.tie_texts || []).map((x) => {
      const v = t[x.key];
      const own = v.font.startsWith("battle/");
      const opts = own ? [{ value: v.font, label: "Your file: " + v.font.split("/").pop() }, ...(b.font_faces || [])] : (b.font_faces || []);
      return html`<div class="bt-tie" key=${x.key} onFocusCapture=${() => setShown(x.key)}>
        <div class="row" style="gap:6px"><span class="small muted bt-tie-k">${x.label}</span>
          <${Field} sm width="100%" value=${v.words} maxLength=${x.max} title=${tips[x.key]}
            onCommit=${(w) => { if (w !== v.words) set(`tie.${x.key}.words`, w); }} /></div>
        <div class="row bt-tie-look"><span class="bt-tie-k"></span>
          <input type="color" class="bt-color" value=${v.color} title="The color of these words."
            onChange=${(e) => { setShown(x.key); set(`tie.${x.key}.color`, e.target.value); }} />
          <${Select} sm width=${200} value=${v.font} options=${opts} title="The font of these words."
            onChange=${(f) => { setShown(x.key); set(`tie.${x.key}.font`, f); }} />
          <${FileBtn} path=${`tie.${x.key}.font`} kind="font" file=${own ? v.font : ""} label="Font file…"
            tip="Pick a font file of your own (TTF or OTF) for these words. It is kept in the project." />
          ${"secs" in v ? html`<${DecField} value=${v.secs} path=${`tie.${x.key}.secs`} width=${58} min=${b.tie_secs_min || 1} max=${b.tie_secs_max || 15}
            title=${`How long these words stay up. ${secs[x.key]} seconds by default.`} /><span class="small muted">seconds</span>` : null}
        </div></div>`;
    })}
    <div class="po-kvs bt-kvs bt-end">
      ${[["tieready", "Get ready sound", "the get ready words come up", b.tieready_sounds], ["tieattack", "Attack sound", "the attack words come up", b.tieattack_sounds]].map(([k, label, when, sounds]) => html`
        <span class="k" key=${k}><${Check} checked=${b.cfg[k].on} label=${label} title=${`Plays a sound when ${when}. Off by default.`}
          onChange=${(v) => set(`${k}.on`, v)} /></span>
        <span class="row">${b.cfg[k].on ? html`<${SoundPick} b=${b} k=${k} sounds=${sounds} what=${label.toLowerCase().replace(" sound", "")}
          tip=${`Pick a WAV sound of your own to play when ${when}. Up to 10 seconds.`} />` : null}</span>`)}
    </div>
    <div class="row" style="gap:8px;margin:8px 0 6px"><span class="small muted">Show</span>
      <${Select} sm width=${160} value=${shown} options=${(b.tie_texts || []).map((x) => ({ value: x.key, label: x.label }))} onChange=${setShown}
        title="Picks which of the four texts the picture shows, as the machine draws it." /></div>
    ${got && got.png ? html`<img class="bt-tieprev" src=${got.png} alt="The tiebreaker as the machine shows it"
      style="width:100%;display:block;border-radius:6px" />` : got && got.error ? html`<p class="hint">${got.error}</p>` : html`<p class="hint">Drawing the picture…</p>`}` : null}
  <//>`;
}

function RoundsCard({ b, pre = "" }) {
  const c = playedRounds(b.cfg);
  return html`<${Card} cls="po-opt" title="Rounds">
    <p class="po-does">A lit shot hurts the rival and fills your power bar. When a round's time is up the flippers stop
      and the balls drain. Ball save is on all round.</p>
    <table class="bt-rounds"><thead><tr><th></th><th>Seconds</th><th>Lit shots</th><th>How many</th><th>Move every</th>
      <th>Balls</th><th>Add balls</th><th>At second</th></tr></thead>
    <tbody>${c.rounds.map((r, i) => html`<tr key=${i}>
      <td><b>Round ${i + 1}</b></td>
      <td><${NumField} value=${r.seconds} path=${`${pre}rounds.${i}.seconds`} min=10 max=300 title="How long the round lasts." /></td>
      <td><${Select} sm width=${150} value=${r.lit} options=${b.lit_kinds} onChange=${(v) => set(`${pre}rounds.${i}.lit`, v)}
        title="All lit: every one of a player's shots is lit. A few, moving on: a few lit at a time, moving to others every few seconds. A few at random: a few lit at random, each hit lights others." /></td>
      <td>${r.lit === "all" ? "-" : html`<${NumField} value=${r.count} path=${`${pre}rounds.${i}.count`} min=1 max=6 title="How many of each player's shots are lit at once." />`}</td>
      <td>${r.lit === "rotate" ? html`<${NumField} value=${r.every} path=${`${pre}rounds.${i}.every`} min=3 max=60 title="Seconds before the lit shots move on." />` : "-"}</td>
      <td><${NumField} value=${r.balls} path=${`${pre}rounds.${i}.balls`} min=1 max=4 title="Balls in play from the start of the round." /></td>
      <td><${NumField} value=${r.add_balls} path=${`${pre}rounds.${i}.add_balls`} min=0 max=3 title="Balls added during the round." /></td>
      <td>${r.add_balls ? html`<${NumField} value=${r.add_at} path=${`${pre}rounds.${i}.add_at`} min=0 max=${r.seconds} title="Seconds into the round when the balls are added." />` : "-"}</td>
    </tr>`)}</tbody></table>
    <h4 class="bt-h">Bonus shots</h4>
    <p class="po-does">Some of each player's lit shots can be bonus shots. A hit on one does 2x, 3x or 4x the damage, and
      fills the power bar by as much. A round can have 2x, 3x and 4x shots lit at the same time, each with its own look and
      movement.</p>
    <table class="bt-rounds"><thead><tr><th></th><th>Worth</th><th>How many</th><th>Look</th><th>Moves</th>
      <th>Move every</th></tr></thead>
    <tbody>${c.rounds.flatMap((r, i) => [["bonus", 2], ["bonus3", 3], ["bonus4", 4]].map(([g, x]) => html`<tr key=${`${i}-${g}`}>
      <td>${x === 2 ? html`<b>Round ${i + 1}</b>` : ""}</td>
      <td>${x}x</td>
      <td><${NumField} value=${r[g]} path=${`${pre}rounds.${i}.${g}`} min=0 max=${b.bonus_max || 4}
        title=${`How many of each player's lit shots are ${x}x bonus shots. 0 gives this round none.`} /></td>
      ${r[g] ? html`
      <td><${Select} sm width=${100} value=${r[`${g}_look`]} options=${b.bonus_looks || []}
        title="How the shot's insert shows. Blinking flashes it fast. Fading glows it up and down. Strobe gives three quick flashes, then a rest. Heartbeat beats twice, then rests. Color and white swaps between the player's color and white. Chasing lights the bonus shots one at a time in turn."
        onChange=${(v) => set(`${pre}rounds.${i}.${g}_look`, v)} /></td>
      <td><${Select} sm width=${130} value=${r[`${g}_move`]} options=${b.bonus_moves || []}
        title="Stay put: the shots stay where they are. Move when hit: a shot moves to another lit shot once it is hit. Move in time: they move every few seconds. Both: they do both."
        onChange=${(v) => set(`${pre}rounds.${i}.${g}_move`, v)} /></td>
      <td>${r[`${g}_move`] === "time" || r[`${g}_move`] === "both" ? html`<${NumField} value=${r[`${g}_every`]}
        path=${`${pre}rounds.${i}.${g}_every`} min=2 max=60 title="Seconds before these shots move to other lit shots." />` : "-"}</td>`
      : html`<td>-</td><td>-</td><td>-</td>`}
    </tr>`))}</tbody></table>
    ${c.rounds.map((r, i) => r.lit !== "all" && (r.bonus || 0) + (r.bonus3 || 0) + (r.bonus4 || 0) > r.count ? html`<p class="po-does" key=${`over-${i}`}>
      Round ${i + 1} lights only ${r.count} shot${r.count === 1 ? "" : "s"} at a time, so it can't show
      all ${(r.bonus || 0) + (r.bonus3 || 0) + (r.bonus4 || 0)} bonus shots. The 4x shots get the lit shots first, then the 3x.</p>` : null)}
    <${SwapRows} b=${b} pre=${pre} />
  <//>`;
}

// PAD-2078 round 9 (DoomWalrus666): shots that belong to player 1 for a while, then player 2, back and forth
function SwapRows({ b, pre = "" }) {
  const c = playedRounds(b.cfg);
  const first = [{ value: "1", label: "Player 1" }, { value: "2", label: "Player 2" }];
  const toggle = (i, r, n, on) => set(`${pre}rounds.${i}.swap`, on ? [...r.swap, n] : r.swap.filter((x) => x !== n));
  return html`<h4 class="bt-h">Shots that change hands</h4>
    <p class="po-does">Tick shots to pass them back and forth between the players during a round. A ticked shot
      belongs to one player for the seconds you set, then to the other. It stays lit in its holder's color and
      blinks for 2 seconds before it changes hands.</p>
    <table class="bt-rounds"><thead><tr><th></th><th>Shots</th><th>Seconds each</th><th>First</th></tr></thead>
    <tbody>${c.rounds.map((r, i) => html`<tr key=${`swap-${i}`}>
      <td><b>Round ${i + 1}</b></td>
      <td><div class="bt-swap">${(b.shots || []).map((n) => html`<${Check} key=${n} label=${n}
        checked=${(r.swap || []).includes(n)} title="Tick to pass this shot between the players in this round."
        onChange=${(v) => toggle(i, r, n, v)} />`)}</div></td>
      <td>${r.swap && r.swap.length ? html`<${NumField} value=${r.swap_every} path=${`${pre}rounds.${i}.swap_every`}
        min=${b.swap_min || 2} max=${b.swap_max || 120} title="How many seconds a player holds these shots before they go to the other player." />` : "-"}</td>
      <td>${r.swap && r.swap.length ? html`<${Select} sm width=${100} value=${String(r.swap_first)} options=${first}
        title="Who holds these shots when the round starts." onChange=${(v) => set(`${pre}rounds.${i}.swap_first`, parseInt(v, 10))} />` : "-"}</td>
    </tr>`)}</tbody></table>`;
}

// round 23 (DoomWalrus666: "a VARIABLE HARM tick box ... tick boxes next to each shot that has been assigned to a
// player"): the shots with their own damage
function HarmRows({ b, pre }) {
  const c = b.cfg;
  const own = c.shot_harm || {};
  const shots = (pre ? b.tour_harm_shots : b.harm_shots) || [];
  return html`<div class="bt-sub">
    <p class="po-does">Tick a shot to give it its own damage. Every hit on a ticked shot counts, so a spinner does its damage
      on each spin. The other shots do the Lit shot damage, at most twice a second.</p>
    <div class="po-kvs bt-shots">${shots.map(([n, who]) => html`
      <span class="k" key=${n + "k"}><${Check} label=${n} checked=${n in own} title="Tick to give this shot its own damage."
        onChange=${(v) => set(`${pre}shot_harm.${n}`, v ? c.damage : null)} /></span>
      <span key=${n + "v"}>${n in own ? html`<${DecField} value=${own[n]} path=${`${pre}shot_harm.${n}`}
        min=${b.harm_min || 0.1} max=${b.harm_max || 50} title="Health the rival loses each time this shot is hit while it is lit." />` : null}
        <span class="small muted"> ${who}</span></span>`)}</div>
    ${shots.length ? null : html`<p class="small muted">No shot belongs to a player yet. Give them out under Whose shots.</p>`}
  </div>`;
}

// PAD-2801: what of the battle decides how much health it needs. The healths themselves do not, so typing one asks nothing.
const healthKey = (c, pre) => JSON.stringify([pre, c.n_rounds, c.min_rounds, c.rounds, c.sides, c.damage, c.harm_var, c.shot_harm, c.power_fill,
  c.combo, c.allies_on, c.allies, c.fighters.map((s) => s.map((f) => [f.ability, f.power_own, f.power_fill, pre ? f.tour : null]))]);

// -> null while it is being worked out, {none} with nothing to work it out from, else {rounds, single, ko, capped}
function useHealth(c, pre) {
  const key = healthKey(c, pre);
  const [got, setGot] = useState(null);
  useEffect(() => {
    let live = true;
    const t = setTimeout(async () => {
      const r = await Promise.resolve(call("playopts.battle_health", pre ? "tour" : "normal")).catch(() => null);
      if (live && !(r && r.stale)) setGot({ key, r: r || { none: true } });
    }, 400);
    return () => { live = false; clearTimeout(t); };
  }, [key]);
  return got && got.key === key ? got.r : null;
}

function Recommended({ value, got, title }) {
  return html`<span class="small muted">Recommended</span>
    <${Field} sm readOnly cls="bt-rec" width=${64} title=${title} value=${!got ? "…" : got.none || !value ? "-" : String(value)} />`;
}

function HealthNote({ got, pre, c }) {
  if (!got) return html`<p class="small muted">Working out the recommended health…</p>`;
  if (got.none) return html`<p class="small muted">There is no recommended health until both players have a shot that can be lit.</p>`;
  // (a little over 20% is what whole numbers of health give)
  const ko = Math.max(...(pre ? got.ko : got.ko.slice(-1)));
  const often = ko > 0.23 ? "" : pre ? ", and the loser at 0 in about 15 to 20% of them" : ", and someone at 0 in about 15 to 20% of games";
  const games = pre ? "rounds" : c.n_rounds === 1 ? "games" : `games with all ${c.n_rounds} rounds`;
  const blast = c.fighters.some((s) => s.some((f) => f.ability.kind === "blast"));
  return html`<p class="small muted">${pre ? "The recommended health leaves both fighters low as each round ends" : "The recommended health leaves both players low as the last round ends"}${often}.
      It comes from simulated games between two average players. If your games end too early, raise every health by the same share. If too much health is left, lower them.</p>
    ${got.capped ? html`<${Note}>These settings need more than 1000 health, and 1000 is the most you can set.<//>`
      : ko > 0.23 ? html`<${Note}>With these settings someone reaches 0 in about ${Math.round(ko * 100)}% of ${games}. More health would leave both players far from 0 in the other ${pre ? "rounds" : "games"}.${blast
        ? " Blast takes a percent of full health, so a lower percent on it brings that down." : ""}<//>` : null}`;
}

function FightCard({ b, pre = "" }) {
  const c = b.cfg;
  const rec = useHealth(c, pre);
  const recTotal = (k) => rec && !rec.none ? rec.rounds.slice(0, k).reduce((a, v) => a + v, 0) : 0;
  const k = c.combo;
  const nums = Array.from({ length: b.rounds_max || 9 }, (_x, i) => ({ value: String(i + 1), label: String(i + 1) }));
  const n = c.n_rounds;
  const total = (c.round_health || []).slice(0, n).reduce((a, v) => a + v, 0);
  const row = pre ? "Number of Rounds: Tournament" : "Number of Rounds: Normal";
  return html`<${Card} cls="po-opt" title="The fight">
    <div class="po-kvs bt-kvs">
      <span class="k">Number of rounds</span><span><${Select} sm width=${70} value=${String(n)} options=${nums}
        title=${pre ? "How many rounds the tournament has. Each player picks a fighter for every round. 3 by default." : "How many rounds the battle has. Every round gets its own settings under Rounds. 3 by default."}
        onChange=${(v) => set(pre + "n_rounds", num(v))} /></span>
      <span class="k">Minimum number of rounds</span><span><${Select} sm width=${70} value=${String(c.min_rounds)} options=${nums.slice(0, n)}
        title=${`The fewest rounds the operator can choose. When it is lower than Number of rounds, the operator menu gets a ${row} row that goes from this number up to all of them. 3 by default.`}
        onChange=${(v) => set(pre + "min_rounds", num(v))} /></span>
      <span class="k">Health</span><span class="row" style="gap:10px"><${Field} sm type="number" width=${64} value=${String(c.health)} min=${b.health_min || 1} max=${b.health_max || 1000} disabled=${!!c.health_var}
        title=${pre ? "Each fighter's health at the start of every round. In the tournament, health is full again each round." : "Each fighter's health at the start. Health carries from round to round."}
        onCommit=${(v) => { if (num(v) !== c.health) set(pre + "health", num(v)); }} />
        <${Check} checked=${c.health_var} label="Variable" title=${pre ? "Gives each round its own health. Fighters start a round with that round's health. Off by default." : "Makes health depend on how many rounds are played. The health of every round played is added up, and each fighter starts with the total. Off by default."}
          onChange=${(v) => set(pre + "health_var", v)} />
        ${c.health_var ? null : html`<${Recommended} got=${rec} value=${rec && rec.single} title=${pre ? "One health for every round that leaves both fighters low as a round ends." : "One health for the whole battle that leaves both players low as the last round ends."} />`}</span>
      ${c.health_var ? (c.round_health || []).slice(0, n).map((v, i) => html`<span class="k bt-in" key=${`rh${i}k`}>Round ${i + 1} health</span>
        <span key=${`rh${i}v`}><${NumField} value=${v} path=${`${pre}round_health.${i}`} min=${b.health_min || 1} max=${b.health_max || 1000}
          title=${pre ? "The health both fighters start this round with." : "The health this round adds to each fighter's total when it is played."} />
          <${Recommended} got=${rec} value=${rec && rec.rounds && rec.rounds[i]} title=${pre ? "Health that leaves both fighters low as this round ends." : "Health for this round that leaves both players low as the last round ends."} /></span>`) : null}
      ${c.health_var && !pre ? html`<span class="k bt-in">Total</span><span class="small muted">${total} with all ${n} round${n === 1 ? "" : "s"}${c.min_rounds < n
        ? `, ${(c.round_health || []).slice(0, c.min_rounds).reduce((a, v) => a + v, 0)} with ${c.min_rounds}` : ""}${recTotal(n) ? `. Recommended: ${recTotal(n)}${c.min_rounds < n ? `, ${recTotal(c.min_rounds)} with ${c.min_rounds}` : ""}` : ""}</span>` : null}
      <div class="bt-wide"><${HealthNote} got=${rec} pre=${pre} c=${c} /></div>
      <span class="k">Lit shot damage</span><span class="row" style="gap:10px"><${DecField} value=${c.damage} path=${pre + "damage"} min=${b.harm_min || 0.1} max=${b.harm_max || 50} title="Health the rival loses for each lit shot you hit." />
        <${Check} checked=${c.harm_var} label="Variable damage" title="Lets you give single shots their own damage, like a little for each spin of a spinner and more for a ramp. Off by default."
          onChange=${(v) => set(pre + "harm_var", v)} /></span>
      <span class="k">Default power bar damage to fill</span><span><${DecField} value=${c.power_fill} path=${pre + "power_fill"} min=${b.fill_min || 0.5} max=${b.fill_max || 1000}
        title="How much damage a player's lit shots must do to fill their power bar. A full bar fires the ability by itself, then starts again. A fighter can have a number of its own in Fighters. 25 by default." /></span>
      <span class="k">Auto quit</span><span><${NumField} value=${c.idle} path="idle" min=0 max=${b.idle_max || 120}
        title="Ends the battle and the game when no flipper is pressed for this many seconds. 0 never ends it. The card gets a Battle Auto Quit row in the operator menu, starting at this value, so the operator can change it." />
        <span class="small muted"> seconds</span></span>
      <span class="k">Fighter size</span><span><${NumField} value=${c.size} path="size" min=${b.size_min || 100} max=${b.size_max || 200}
        title="How tall the fighters stand during the battle. 200 makes them nearly as tall as the screen, 100 about half as tall. 200 by default." />
        <span class="small muted"> %</span></span>
      <span class="k">Round card</span><span><${NumField} value=${c.card} path=${pre + "card"} min=${b.card_min || 2} max=${b.card_max || 15}
        title="How long each round's objectives stay on screen before the round starts: its time, its bonus shots and its balls. 5 seconds by default." />
        <span class="small muted"> seconds</span></span>
    </div>
    ${c.harm_var ? html`<h4 class="bt-h">Damage of each shot</h4><${HarmRows} b=${b} pre=${pre} />` : null}
    ${(pre || !b.tour_own) && (b.warnings || []).length ? b.warnings.map((w) => html`<${Note} kind="warn" key=${w}>${w}<//>`) : null}
    <${RoundEnd} b=${b} />
    <h4 class="bt-h">Victory sequence</h4>
    <p class="small muted">When the battle is over the flippers go dead, the playfield turns red and the balls drain. Then the winner glows and shakes, and the victory screen plays.</p>
    <div class="po-kvs bt-kvs">
      ${pre ? html`<span class="k">Round winner shows for</span><span><${NumField} value=${b.cfg.round_win} path="round_win" min=${b.round_win_min ?? 0} max=${b.round_win_max || 10}
        title="Shows who won each tournament round, with the health both players had left, while the winner glows, shakes and does its special move. Then the next round's card comes up. 0 skips it. 3 seconds by default." />
        <span class="small muted"> seconds, after each round</span></span>` : null}
      <span class="k">Winner glows for</span><span><${NumField} value=${c.win_wait} path=${pre + "win_wait"} min=${b.win_wait_min ?? 0} max=${b.win_wait_max || 10}
        title="How long the winner glows and shakes after the last ball drains, before the victory screen. 0 goes straight to it. 2 seconds by default." />
        <span class="small muted"> seconds</span></span>
      <span class="k">Building push speed</span><span><${NumField} value=${c.win_speed} path=${pre + "win_speed"} min=${b.win_speed_min || 25} max=${b.win_speed_max || 200}
        title="How fast the winner knocks the loser through the building. 50 plays it at half speed, 200 at double. 100 by default. A slow push keeps the victory screen up until it has finished." />
        <span class="small muted"> %</span></span>
      <span class="k">Countdown to the match</span><span><${NumField} value=${c.victory} path=${pre + "victory"} min=${b.victory_min || 3} max=${b.victory_max || 30}
        title="How long the victory screen stays up before the game goes on to the match and the start menu. Pressing both flippers or Action skips the wait. 8 seconds by default. A tournament's victory takes 8 seconds or more to play, so a shorter time waits for it." />
        <span class="small muted"> seconds</span></span>
    </div>
    <h4 class="bt-h">Combo phase, before the last round</h4>
    <${Check} checked=${k.on} wrap label="Play the combo phase" title="The players take turns to copy a button combination, like L R L A. It shows for a moment, then hides, and the player enters it from memory. Each player gets a different one."
      onChange=${(v) => set(pre + "combo.on", v)} />
    ${k.on ? html`<div class="po-kvs bt-kvs">
      <span class="k">Combos</span><span><${NumField} value=${k.count} path=${pre + "combo.count"} min=1 max=8 title="How many combinations each player gets." /></span>
      <span class="k">First length</span><span><${NumField} value=${k.first} path=${pre + "combo.first"} min=2 max=8 title="Buttons in the first combination." /></span>
      <span class="k">Longer by</span><span><${NumField} value=${k.grow} path=${pre + "combo.grow"} min=0 max=3 title="Buttons added each time both players have had a turn." /></span>
      <span class="k">Seconds shown</span><span><${NumField} value=${k.show} path=${pre + "combo.show"} min=1 max=10 title="How long the combination shows before it hides." /></span>
      <span class="k">Seconds to enter</span><span><${NumField} value=${k.seconds} path=${pre + "combo.seconds"} min=2 max=30 title="How long a player has to enter it once it hides." /></span>
      <span class="k">Intro seconds</span><span><${NumField} value=${k.intro} path=${pre + "combo.intro"} min=0 max=15 title="Shows both players' portraits before the combos start, so they are ready. 0 skips it." /></span>
      <span class="k">Pause between turns</span><span><${NumField} value=${k.pause} path=${pre + "combo.pause"} min=0 max=15 title="Seconds between turns to change places. The next player's portrait shows. 0 skips it." /></span>
      <span class="k">Health back</span><span><${NumField} value=${k.heal} path=${pre + "combo.heal"} min=0 max=100 title="The player who makes more combinations gets back this much health, in percent of full health. A tie gives none." /></span>
    </div>` : null}
  <//>`;
}

// PAD-2078 round 15 (DoomWalrus666: "different font options for the authors for different parts of the mode");
// round 16: the text's outline, and "a preview of the fonts" under them
function FontsCard({ b }) {
  const fonts = b.cfg.fonts || {};
  const [png, setPng] = useState(null);
  const key = JSON.stringify([fonts, b.cfg.outline, b.cfg.text_colors, b.cfg.text_small, b.cfg.text_back, (b.cfg.fighters[0][0] || {}).color]);
  useEffect(() => {
    let live = true;
    call("playopts.battle_font_preview").then((r) => { if (live) setPng(r || {}); });
    return () => { live = false; };
  }, [key]);
  const tips = {
    title: "The font of the big words: VS, the round titles, COMBO BATTLE and the winner's name.",
    name: "The font of the fighters' names on every screen.",
    text: "The font of everything else: bios, abilities, the round's objectives and the hints.",
  };
  return html`<${Card} cls="po-opt" title="Fonts and readability">
    <div class="po-kvs bt-kvs">${(b.font_parts || []).map((part) => {
      const v = fonts[part.key] || "";
      const own = v.startsWith("battle/");
      const opts = own ? [{ value: v, label: "Your file: " + v.split("/").pop() }, ...(b.font_faces || [])] : (b.font_faces || []);
      return html`<span class="k" key=${part.key + "k"}>${part.label}</span><span class="row bt-file" key=${part.key}>
        <${Select} sm width=${220} value=${v} options=${opts} title=${tips[part.key] || ""}
          onChange=${(x) => set(`fonts.${part.key}`, x)} />
        <${FileBtn} path=${`fonts.${part.key}`} kind="font" file=${own ? v : ""} label="Font file…"
          tip="Pick a font file of your own (TTF or OTF) for this part. It is kept in the project." />
      </span>`;
    })}
      <span class="k">Outline</span><span><${Select} sm width=${220} value=${b.cfg.outline || "black"} options=${b.outlines || []}
        title="The color of the thin edge drawn round the words on the screen, so they stand out from the pictures behind them. Words that belong to no player are always white with a black outline. Black by default."
        onChange=${(x) => set("outline", x)} /></span>
      <span class="k">Colored words</span><span><${Select} sm width=${220} value=${b.cfg.text_colors || "easy"} options=${b.text_colors || []}
        title="Easy to read makes a dark color lighter for the fighters' names and other words, so they stand out from the outline. The lights and borders keep your color. Easy to read by default."
        onChange=${(x) => set("text_colors", x)} /></span>
      <span class="k">Small words</span><span><${Select} sm width=${220} value=${b.cfg.text_small || "normal"} options=${b.text_smalls || []}
        title="Large makes the small words on the screen a quarter bigger. Normal by default."
        onChange=${(x) => set("text_small", x)} /></span>
      <span class="k">Dark backing</span><span><${Check} checked=${b.cfg.text_back !== false} label="Behind the small words of the fight"
        title="Puts a see-through dark plate behind the names, the swap countdown and the messages, so a bright picture can't hide them. On by default."
        onChange=${(v) => set("text_back", v)} /></span>
    </div>
    <p class="hint">Fonts listed are the ones on this computer. Impact is the default for titles and names.</p>
    ${png && png.png ? html`<img class="bt-fontprev" src=${png.png} alt="The fonts as the battle shows them"
      style="max-width:100%;margin-top:6px;border-radius:6px" />` : png && png.error ? html`<p class="hint">${png.error}</p>` : null}
  <//>`;
}

function ShotsCard({ b }) {
  const sides = b.cfg.sides;
  const whose = (n) => (sides[0].shots.includes(n) ? 0 : sides[1].shots.includes(n) ? 1 : -1);
  const opts = [{ value: "0", label: "Player 1" }, { value: "1", label: "Player 2" }, { value: "-1", label: "No one" }];
  return html`<${Card} cls="po-opt" title="Whose shots">
    <p class="po-does">Player 1 has the left flipper, so the shots on the right side are theirs. Player 2 has the shots
      on the left. Their inserts light in the player's color.</p>
    <div class="po-kvs bt-shots">${(b.shots || []).map((n) => html`
      <span class="k" key=${n + "k"}>${n}${(b.one_colour || []).includes(n) ? html` <span class="small muted"
        title="This shot's inserts have one color of their own. Lit, they glow in that color, not in the player's color.">(one color)</span>` : null}</span>
      <span key=${n + "v"}><${Select} sm width=${110} value=${String(whose(n))} options=${opts}
        onChange=${(v) => call("playopts.battle_shot", n, parseInt(v, 10))} /></span>`)}</div>
  <//>`;
}

function PlacesCard({ b }) {
  const locs = b.cfg.locations;
  return html`<${Card} cls="po-opt" title="Places" extra=${locs.length < b.max_places ? html`<${Button} size="xs" icon="plus"
      onClick=${() => set(`locations.${locs.length}`, { name: "NEW PLACE" })}>Add<//>` : null}>
    <p class="po-does">After both fighters are picked, the players choose where they fight. The two fighters face each
      other in front of it.</p>
    ${locs.map((l, i) => html`<div class="row bt-place" key=${i}>
      <${Field} sm width=${170} value=${l.name} maxLength=${20} onCommit=${(v) => { if (v !== l.name) set(`locations.${i}.name`, v); }} />
      <${FileBtn} path=${`locations.${i}.picture`} kind="picture" file=${l.picture} label="Picture…"
        tip="Pick a picture of the place. It fills the screen behind the fighters. With none, the card shows a city skyline." />
      ${locs.length > 1 ? html`<${Button} size="xs" kind="ghost" icon="x" title="Remove this place." onClick=${() => set(`locations.${i}`, null)} />` : null}
    </div>`)}
  <//>`;
}

function MusicCard({ b }) {
  const [mode, setMode] = useState("1");
  const key = (k) => (mode === "1" ? k : `${k}@${mode}`);
  return html`<${Card} cls="po-opt" title="Music">
    <p class="po-does">Your own music for each part of the battle. A part with none goes on with the music before it. Until the first part with music, the game's own plays.</p>
    <div class="row" style="gap:8px;margin:4px 0">
      <span class="small muted">For</span>
      <${Select} sm width=${180} value=${mode} options=${b.music_modes || []} onChange=${setMode}
        title="Pick a music mode to give it music of its own. The operator's Music Mode setting picks which plays. A part with no file for that mode plays music mode 1's." />
    </div>
    <div class="po-kvs">${(b.music_slots || []).map((m) => html`
      <span class="k" key=${m.key + "k"}>${m.label}</span>
      <span key=${m.key + "v"}><${FileBtn} path=${`music.${key(m.key)}`} kind="music"
        file=${(m.files || {})[mode] || (mode === "1" ? m.file : "")} label="Music…"
        tip=${mode === "1" ? (m.tip || "") : "Pick a WAV music file for this music mode. With none, this part plays music mode 1's."} /></span>`)}</div>
  <//>`;
}

// round 10 (DoomWalrus666: "a PREVIEW button next to each fighter"): the fight screen with this fighter and a rival.
// Round 11 ("I need to be able to preview the portrait"): or the select screen with this fighter chosen, the portrait's
// zoom and place beside it, drawn again on each change.
function PreviewDialog({ b, side, index, start = "fight", tour = false, onClose }) {
  const fighters = tour ? b.tour_fighters : b.cfg.fighters;       // round 28: as the picked version plays them
  const other = fighters[1 - side] || [];
  const mine = fighters[side] || [];
  const [screen, setScreen] = useState(start);
  const [rival, setRival] = useState(0);
  const [place, setPlace] = useState(0);
  const [got, setGot] = useState(null);
  const f = mine[index] || {};
  const at = (rest) => `fighters.${side}.${index}.${rest}`;
  const key = JSON.stringify(screen === "select" ? [mine, b.cfg.sides[side], b.cfg.outline, b.cfg.fonts] : [f, other[rival], b.cfg.size, b.cfg.locations[place]]);
  useEffect(() => {
    let live = true;
    setGot(null);
    call("playopts.battle_preview", side, index, rival, place, screen, tour ? "tour" : "normal").then((r) => { if (live) setGot(r || {}); });
    return () => { live = false; };
  }, [side, index, rival, place, screen, tour, key]);
  return html`<${Modal} xwide title=${"Preview: " + (f.name || "")} icon="image" onClose=${onClose}
      footer=${html`<${Button} onClick=${onClose}>Close<//>`}>
    <div class="row" style="gap:8px;margin-bottom:6px">
      <span class="small muted">Show</span>
      <${Select} sm width=${160} value=${screen} options=${[{ value: "fight", label: "Fight screen" }, { value: "select", label: "Select screen" }]}
        onChange=${setScreen} title="Fight screen: this fighter against a rival, at their sizes. Select screen: the fighter cards with this fighter chosen, to frame its portrait." />
    </div>
    ${screen === "select" ? html`<div class="row" style="gap:8px;margin-bottom:6px">
      ${f.picture && f.frame ? html`
      <span class="small muted">Portrait zoom</span>
      <${NumField} value=${f.frame.zoom} path=${at("frame.zoom")} width=${64} min=${b.zoom_min || 100} max=${b.zoom_max || 300}
        title="Zooms into the portrait. 100 fills the card with the whole picture's middle. 100 by default." />
      <span class="small muted">%  Across</span>
      <${NumField} value=${f.frame.x} path=${at("frame.x")} width=${56} min=${0} max=${100}
        title="Which part of the picture is in the middle of the card, from 0 (its left edge) to 100 (its right edge). 50 by default." />
      <span class="small muted">Down</span>
      <${NumField} value=${f.frame.y} path=${at("frame.y")} width=${56} min=${0} max=${100}
        title="Which part of the picture is in the middle of the card, from 0 (its top) to 100 (its bottom). Lower it to show more of the head. 50 by default." />`
      : html`<span class="small muted">This fighter has no portrait picture, so its card is a plain panel in its color.</span>`}
    </div>` : html`<div class="row" style="gap:8px;margin-bottom:6px">
      <span class="small muted">Against</span>
      <${Select} sm width=${180} value=${String(rival)} options=${other.map((o, i) => ({ value: String(i), label: o.name }))}
        onChange=${(v) => setRival(parseInt(v, 10))} title="The rival shown on the other side." />
      <span class="small muted">In front of</span>
      <${Select} sm width=${180} value=${String(place)} options=${b.cfg.locations.map((l, i) => ({ value: String(i), label: l.name }))}
        onChange=${(v) => setPlace(parseInt(v, 10))} title="The place shown behind the fighters." />
      <span class="small muted">Size</span>
      <${NumField} value=${f.size} path=${`${tour ? "tour." : ""}fighters.${side}.${index}.size`} width=${64} min=${b.fsize_min || 50} max=${b.fsize_max || 150}
        title="Makes this fighter bigger or smaller than the others. 100 by default." />
      <span class="small muted">%</span>
    </div>`}
    ${got && got.error ? html`<${Note} kind="warn">${got.error}<//>`
      : got && got.png ? html`<img src=${got.png} alt="" style="width:100%;display:block;border-radius:4px" />`
      : html`<p class="hint">Drawing the ${screen === "select" ? "select" : "fight"} screen…</p>`}
    <p class="hint">${screen === "select"
      ? "The cards are cut from the portrait as they are on the machine. The big card on the right is the chosen fighter."
      : "The fighters stand as they do in the battle, at their first standing frame. A fighter with no standing animation shows its portrait."}</p>
  <//>`;
}

// PAD-2257: the word the helper text names a color by; empty, the color's own name, shown in the empty box
function ColorWord({ b, value, auto, path, title }) {
  return html`<span class="small muted" style="margin-left:10px">Color word</span>
    <${Field} sm cls="bt-colorword" width=${130} value=${value} maxLength=${b.color_word_max || 16} placeholder=${auto}
      title=${title} onCommit=${(v) => { if (v !== value) set(path, v); }} />`;
}

// round 28 (DoomWalrus666: "change elements of the fighters based on whether it is normal version or tournament version"):
// the fields a fighter can have a value of its own of in the tournament; `at` names the field of the version shown
function AbilityFields({ b, f, at }) {
  const ab = b.abilities || [];
  const a = ab.find((x) => x.key === f.ability.kind) || {};
  return html`
    <${Field} sm width=${150} value=${f.ability.name} maxLength=${16} title="The ability's name, as the screen shows it."
      onCommit=${(v) => { if (v !== f.ability.name) set(at("ability.name"), v); }} />
    <${Select} sm width=${160} value=${f.ability.kind} options=${ab.map((x) => ({ value: x.key, label: x.label }))} title=${a.does ? a.does.replace("{v}", f.ability.value) : ""}
      onChange=${(v) => set(at("ability.kind"), v)} />
    ${a.hi ? html`<${NumField} value=${f.ability.value} path=${at("ability.value")} min=${a.lo} max=${a.hi} title=${"How strong: " + a.unit + "."} />
      <span class="small muted">${a.unit}</span>` : null}
    <span class="small muted bt-does">${a.does ? a.does.replace("{v}", f.ability.value) : ""}</span>`;
}

function PowerFields({ b, f, at }) {
  return html`
    <${Check} checked=${!!f.power_own} label="Own power bar damage to fill" title="Gives this fighter its own number for filling the power bar. A higher number means its ability fires less often. Off by default: it uses the default from The fight card."
      onChange=${(v) => set(at("power_own"), v)} />
    ${f.power_own ? html`<${DecField} value=${f.power_fill} path=${at("power_fill")} min=${b.fill_min || 0.5} max=${b.fill_max || 1000}
      title="How much damage this fighter's lit shots must do to fill its power bar." />` : null}`;
}

function SizeFields({ b, f, at }) {
  return html`
    <span class="small muted">Size</span>
    <${NumField} value=${f.size} path=${at("size")} width=${64} min=${b.fsize_min || 50} max=${b.fsize_max || 150}
      title="Makes this fighter bigger or smaller than the others during the battle, so Ghidorah can stand taller than Godzilla. 100 is the battle's Fighter size. The biggest fighter is kept to the screen's height and the others shrink with it. 100 by default." />
    <span class="small muted">%</span>`;
}

function HoldFields({ b, f, at }) {
  return html`
    <span class="small muted">Hold</span>
    <${NumField} value=${f.sprite.hold} path=${at("sprite.hold")} width=${52} min=${b.hold_min || 1} max=${b.hold_max || 6}
      title="How many seconds the special move stays on screen. A longer animation still plays to its end. 2 by default." />
    <span class="small muted">s</span>
    <${Check} checked=${f.sprite.shake} label="Shake" title="Makes the fighter shake while its special move is on screen. On by default."
      onChange=${(v) => set(at("sprite.shake"), v)} />
    <${Check} checked=${f.sprite.front} label="In front" title="Draws this fighter in front of its rival where the two overlap. Player 1's fighter is in front when neither or both have it. Off by default."
      onChange=${(v) => set(at("sprite.front"), v)} />`;
}

// round 28: a fighter as the tournament plays it; what is the same for both versions is not shown to change here
function TourFighter({ b, f, side, index, own, onPreview }) {
  const at = (rest) => `tour.fighters.${side}.${index}.${rest}`;
  return html`<div class="bt-fighter" style=${`border-left:6px solid ${f.color}`}>
    <div class="row" style="gap:6px">
      <b>${f.name}</b>
      <span class="small muted">${f.sub}</span>
      <span class="grow"></span>
      ${own ? html`<${Button} size="xs" kind="ghost" icon="undo" cls="bt-fsame" onClick=${() => set(`tour.fighters.${side}.${index}`, null)}
        title="Makes this fighter play the tournament as it plays the normal battle again.">Same as the normal battle<//>` : null}
      <${Button} size="xs" kind="ghost" icon="eye" title="Shows the fight screen with this fighter and a rival at their sizes in the tournament."
        onClick=${onPreview}>Preview<//>
    </div>
    <div class="row" style="gap:6px;margin-top:4px"><${AbilityFields} b=${b} f=${f} at=${at} /></div>
    <div class="row bt-ownpower" style="gap:6px;margin-top:4px"><${PowerFields} b=${b} f=${f} at=${at} /></div>
    <div class="row" style="gap:6px;margin-top:4px">
      <${SizeFields} b=${b} f=${f} at=${at} />
      <span class="small muted" style="margin-left:12px">Special move</span>
      <${HoldFields} b=${b} f=${f} at=${at} />
    </div>
  </div>`;
}

export function FightersDialog({ b, version = "normal", onClose }) {
  const [shown, setShown] = useState(version);
  const tour = !!(b.cfg.tournament && b.tour_fighters && shown === "tour");
  const [side, setSide] = useState(0);
  const [preview, setPreview] = useState(-1);
  const [previewOn, setPreviewOn] = useState("fight");
  const open = (i, screen) => { setPreviewOn(screen); setPreview(i); };
  const list = b.cfg.fighters[side] || [];
  const at = (i, rest) => `fighters.${side}.${i}.${rest}`;
  return html`<${Modal} xwide title="Fighters" icon="star" onClose=${onClose}
      footer=${html`<${Button} onClick=${onClose}>Close<//>`}>
    <div class="row bt-sides" role="tablist">
      ${[0, 1].map((k) => html`<${Button} key=${k} size="sm" kind=${side === k ? "primary" : ""} onClick=${() => setSide(k)}>
        Player ${k + 1}: ${b.cfg.sides[k].title}<//>`)}
      <span class="grow"></span>
      ${list.length < b.max_fighters && !tour ? html`<${Button} size="sm" icon="plus"
        onClick=${() => set(`fighters.${side}.${list.length}`, { name: "NEW FIGHTER", color: side ? "#ff4040" : "#40a0ff" })}>Add fighter<//>` : null}
    </div>
    ${b.cfg.tournament ? html`<div class="row bt-fversion" style="gap:8px;margin:6px 0">
      <span class="small muted">Settings for</span>
      <${Select} sm width=${200} value=${tour ? "tour" : "normal"} onChange=${setShown}
        options=${[{ value: "normal", label: "Normal battle" }, { value: "tour", label: "Battle Tournament" }]}
        title="Picks which version of the battle the fighters' values below are for." />
    </div>` : null}
    ${tour ? html`<p class="po-does">Each fighter plays the tournament as it plays the normal battle until you change a value here.
      Names, colors, pictures, sounds and bios are the same for both.</p>` : html`<div class="row" style="gap:8px;margin:6px 0">
      <span class="small muted">Title on the select screen</span>
      <${Field} sm width=${260} value=${b.cfg.sides[side].title} maxLength=${28}
        onCommit=${(v) => { if (v !== b.cfg.sides[side].title) set(`sides.${side}.title`, v); }} />
    </div>`}
    <div class="bt-fighters">${list.map((f, i) => {
      if (tour) return html`<${TourFighter} key=${`t${side}-${i}`} b=${b} f=${b.tour_fighters[side][i]} side=${side} index=${i}
        own=${Object.keys(f.tour || {}).length > 0} onPreview=${() => open(i, "fight")} />`;
      return html`<div class="bt-fighter" key=${side + "-" + i} style=${`border-left:6px solid ${f.color}`}>
        <div class="row" style="gap:6px">
          <input type="color" class="bt-color" value=${f.color} title="The fighter's color: its frame, its health and power bars, and its player's inserts."
            onChange=${(e) => set(at(i, "color"), e.target.value)} />
          <${Field} sm width=${150} value=${f.name} maxLength=${14} title="The fighter's name, as the screen shows it."
            onCommit=${(v) => { if (v !== f.name) set(at(i, "name"), v); }} />
          <${Field} sm width=${220} value=${f.sub} maxLength=${60} placeholder="Film and year" title="The line under the name."
            onCommit=${(v) => { if (v !== f.sub) set(at(i, "sub"), v); }} />
          <${FileBtn} path=${at(i, "picture")} kind="picture" file=${f.picture} label="Portrait…" />
          <span class="grow"></span>
          <${Button} size="xs" kind="ghost" icon="eye" title="Shows the fight screen with this fighter and a rival at their sizes in the battle."
            onClick=${() => open(i, "fight")}>Preview<//>
          ${list.length > 1 ? html`<${Button} size="xs" kind="ghost" icon="x" title="Remove this fighter." onClick=${() => set(`fighters.${side}.${i}`, null)} />` : null}
        </div>
        <div class="row bt-swatches">
          <span class="small muted">Quick colors</span>
          ${(b.colour_presets || []).map((c) => html`<button type="button" key=${c.value}
            class=${cx("bt-swatch", (f.color || "").toLowerCase() === c.value && "on")} style=${`background:${c.value}`}
            title=${`${c.label}. These 12 colors stay easy to tell apart on the playfield inserts, even side by side.`}
            onClick=${() => set(at(i, "color"), c.value)}></button>`)}
          <${ColorWord} b=${b} value=${f.color_word || ""} auto=${((b.color_names || [])[side] || [])[i]} path=${at(i, "color_word")}
            title="The word the helper text uses for this fighter's color. Leave it empty to use the name shown." />
        </div>
        <div class="row" style="gap:6px;margin-top:4px">
          <${AbilityFields} b=${b} f=${f} at=${(rest) => at(i, rest)} />
        </div>
        <div class="row bt-ownpower" style="gap:6px;margin-top:4px">
          <${PowerFields} b=${b} f=${f} at=${(rest) => at(i, rest)} />
        </div>
        <div class="row" style="gap:6px;margin-top:4px">
          <${SizeFields} b=${b} f=${f} at=${(rest) => at(i, rest)} />
          ${f.picture && f.frame ? html`
          <span class="small muted" style="margin-left:12px">Portrait zoom</span>
          <${NumField} value=${f.frame.zoom} path=${at(i, "frame.zoom")} width=${64} min=${b.zoom_min || 100} max=${b.zoom_max || 300}
            title="Zooms into the portrait. 100 fills the card with the whole picture's middle. 100 by default." />
          <span class="small muted">%  Across</span>
          <${NumField} value=${f.frame.x} path=${at(i, "frame.x")} width=${56} min=${0} max=${100}
            title="Which part of the picture is in the middle of the card, from 0 (its left edge) to 100 (its right edge). 50 by default." />
          <span class="small muted">Down</span>
          <${NumField} value=${f.frame.y} path=${at(i, "frame.y")} width=${56} min=${0} max=${100}
            title="Which part of the picture is in the middle of the card, from 0 (its top) to 100 (its bottom). Lower it to show more of the head. 50 by default." />
          <${Button} size="xs" kind="ghost" icon="eye" title="Shows the fighter select screen with this portrait as the machine cuts it. You can change the zoom and place there and see each change."
            onClick=${() => open(i, "select")}>Preview<//>` : null}
        </div>
        <div class="row" style="gap:6px;margin-top:4px">
          <span class="small muted" title="How the fighter looks on the fight screen. With no file, its portrait stands there and moves.">On screen</span>
          <${FileBtn} path=${at(i, "sprite.idle")} kind="sprite" file=${f.sprite.idle} label="Standing…"
            tip="Pick how the fighter looks while it waits: a picture, an animated GIF or a short video clip. It plays over and over." />
          <${FileBtn} path=${at(i, "sprite.hit")} kind="sprite" file=${f.sprite.hit} label="Hit…"
            tip="Pick what the fighter does when it hits a lit shot: a picture, an animated GIF or a short video clip. It plays once." />
          <${FileBtn} path=${at(i, "sprite.special")} kind="sprite" file=${f.sprite.special} label="Special…"
            tip="Pick what the fighter does when it uses its ability: a picture, an animated GIF or a short video clip. It plays once." />
          <${HoldFields} b=${b} f=${f} at=${(rest) => at(i, rest)} />
          <${FileBtn} path=${at(i, "sprite.hurt")} kind="sprite" file=${f.sprite.hurt} label="Hurt…"
            tip="Pick how the fighter looks when the rival hits it: a picture, an animated GIF or a short video clip. It shows for about a second. With none, the fighter flashes red." />
          <${NumField} value=${f.sprite.fps} path=${at(i, "sprite.fps")} width=${56} min=${0} max=${30}
            title="Frames a second for the fighter's animations. 0 plays each file at its own speed." />
          <span class="small muted">fps</span>
          <${Check} checked=${f.sprite.flip} label="Mirror" title="Flips the fighter's animations left to right, so it faces its rival."
            onChange=${(v) => set(at(i, "sprite.flip"), v)} />
        </div>
        <div class="row" style="gap:6px;margin-top:4px">
          <${FileBtn} path=${at(i, "intro")} kind="video" file=${f.intro} label="Intro video…"
            tip="Pick a video that plays full screen, with its sound, when this fighter is picked. Player 1's plays first, then player 2's. Up to 30 seconds. Pressing both flippers together skips it." />
          <${FileBtn} path=${at(i, "sound_special")} kind="sound" file=${f.sound_special} label="Special move sound…"
            tip="Pick a WAV sound that plays when this fighter uses its special move." />
          <${FileBtn} path=${at(i, "sound_win")} kind="sound" file=${f.sound_win} label="Victory sound…"
            tip="Pick a WAV sound that plays when this fighter wins the battle." />
          <${FileBtn} path=${at(i, "sound_pick")} kind="sound" file=${f.sound_pick} label="Pick sound…"
            tip="Pick a WAV sound that plays when a player picks this fighter on the select screen." />
        </div>
        <div class="row" style="margin-top:4px">
          <${Field} sm width="100%" value=${f.bio} maxLength=${180} placeholder="A short bio for the select screen"
            onCommit=${(v) => { if (v !== f.bio) set(at(i, "bio"), v); }} />
        </div>
      </div>`;
    })}</div>
    ${preview >= 0 && preview < list.length ? html`<${PreviewDialog} b=${b} side=${side} index=${preview} start=${previewOn} tour=${tour} onClose=${() => setPreview(-1)} />` : null}
  <//>`;
}

// round 18 (DoomWalrus666: "Allies - 3 per side to choose from, each player picks 1"; "a tournament, 1 character per
// round"): the allies each player picks from, and the tournament, in a folder of the start menu with the battle
// round 19 (DoomWalrus666: "a drop-down selector, like audio profiles, where all the game elements can be set
// differently for tournament setup"): which set of fight numbers the cards below show and change
function SetPicker({ b, view, onView }) {
  return html`<${Card} cls="po-opt" title="Fight settings">
    <div class="row" style="gap:8px">
      <span class="small muted">Settings for</span>
      <${Select} sm width=${200} value=${view} onChange=${onView}
        options=${[{ value: "normal", label: "Normal battle" }, { value: "tour", label: "Battle Tournament" }]}
        title="Picks which version of the battle the round and fight settings below are for." />
      ${view === "tour" && b.tour_own ? html`<${Button} size="xs" kind="ghost" icon="undo" onClick=${() => set("tour", null)}
        title="Gives the tournament the normal battle's health, rounds and other fight settings again.">Same as the normal battle<//>` : null}
    </div>
    <p class="po-does">The Battle Tournament can have its own number of rounds, health, round lengths, combo phase and other fight
      settings. Until you change one, it plays by the normal battle's. The fighters can have their own abilities, power bars
      and sizes too: click Fighters… and pick Battle Tournament there. Auto quit, the overall fighter size, the end of the round, the
      tiebreaker, allies, places, fonts and music are the same for both.</p>
  <//>`;
}

function ExtrasCard({ b, onAllies }) {
  const c = b.cfg;
  return html`<${Card} cls="po-opt goto-battle-tourney" title="Allies and tournament">
    <${Check} checked=${c.allies_on} wrap label="Allies"
      title="After picking a fighter, each player picks an ally. The ally comes in by itself to help, when its trigger happens. The card gets a Battle Allies row in the operator menu (On by default)."
      onChange=${(v) => set("allies_on", v)} />
    ${c.allies_on ? html`<div class="row po-coop-btns">
      <${Button} size="sm" icon="list" onClick=${onAllies}
        title="The allies each player picks from: names, colors, what they do and when they come in.">Allies…<//>
      <span class="small muted">${c.allies[0].length} for player 1, ${c.allies[1].length} for player 2</span>
    </div>` : null}
    <${Check} checked=${c.tournament} wrap label="Tournament"
      title="Adds a tournament to the battle. The start menu gets a Split Flipper folder with the normal battle and the tournament in it. You can move and rename them on the Start menu tab. Each player picks a fighter for every round. All the rounds are always played, with full health each round. The player who wins more rounds wins. The card gets a Battle Tournament row in the operator menu (On by default)."
      onChange=${(v) => set("tournament", v)} />
  <//>`;
}

// round 20 (DoomWalrus666: "Simplified insert colors", "Helper text"): one color per player, and a line in the fight
// that names it
function ColorsCard({ b }) {
  const c = b.cfg;
  const max = b.helper_max || 40;
  const tok = b.color_token || "{COLOR}";
  const example = `SHOOT FOR ${tok} SHOTS`;
  const messages = [c.helper[0], c.helper[1] || c.helper[0]].map((m) => (m || "").replace(/\{\s*colou?r\s*\}/gi, tok));
  const first = (k) => c.fighters[k][0] || {};
  const word = (k) => (c.simple_on ? (c.simple_words || [])[k] || (b.simple_names || [])[k]
    : first(k).color_word || ((b.color_names || [])[k] || [])[0]) || "";
  // the box's own text, not the saved message: a click right after typing gets here before the edit is back
  const addColor = (k, e) => {
    const v = e.currentTarget.closest(".bt-helper").querySelector("input").value.trim();
    const next = v ? `${v} ${tok}` : example;
    if (next.length <= max) set(`helper.${k}`, next);
  };
  return html`<${Card} cls="po-opt goto-battle-colors" title="Simplified colors and helper text">
    <${Check} checked=${c.simple_on} wrap label="Simplified colors"
      title="Gives each player one color for the whole battle, whichever fighter they pick. Names, borders, bars, allies and lit shots all use it. The card gets a Battle Simple Colors row in the operator menu (On by default). Off: each fighter's own color."
      onChange=${(v) => set("simple_on", v)} />
    ${c.simple_on ? [0, 1].map((k) => html`<div class="row bt-swatches bt-simple" key=${k}>
      <span class="small muted">Player ${k + 1}</span>
      <input type="color" class="bt-color" value=${c.simple_colors[k]} title=${`Player ${k + 1}'s color.`}
        onChange=${(e) => set(`simple_colors.${k}`, e.target.value)} />
      ${(b.colour_presets || []).map((p) => html`<button type="button" key=${p.value}
        class=${cx("bt-swatch", (c.simple_colors[k] || "").toLowerCase() === p.value && "on")} style=${`background:${p.value}`}
        title=${`${p.label}. These 12 colors stay easy to tell apart on the playfield inserts, even side by side.`}
        onClick=${() => set(`simple_colors.${k}`, p.value)}></button>`)}
      <${ColorWord} b=${b} value=${(c.simple_words || [])[k] || ""} auto=${(b.simple_names || [])[k]} path=${`simple_words.${k}`}
        title=${`The word the helper text uses for player ${k + 1}'s color. Leave it empty to use the name shown.`} />
    </div>`) : null}
    ${c.simple_on && (b.one_colour || []).length ? html`<p class="hint">Shots with inserts of one fixed color keep that color.</p>` : null}
    <${Check} checked=${c.helper_on} wrap label="Helper text"
      title="Shows your message under each player's power bar during the rounds, in white with a black outline. A circle in the player's color sits beside it. The card gets a Battle Helper Text row in the operator menu (On by default)."
      onChange=${(v) => set("helper_on", v)} />
    ${c.helper_on ? [0, 1].map((k) => html`<div class="row bt-helper" key=${k} style="gap:8px;margin-top:4px">
      <span class="small muted">Player ${k + 1}</span>
      <${Field} sm width=${300} value=${c.helper[k]} maxLength=${max} placeholder=${k ? "Same as player 1" : example}
        title=${k ? "Player 2's message. Leave it empty to show player 1's." : "Player 1's message, shown as you type it."}
        onCommit=${(v) => { if (v !== c.helper[k]) set(`helper.${k}`, v); }} />
      <${Button} size="xs" kind="ghost" icon="plus" disabled=${c.helper[k].length + tok.length + 1 > max}
        title="Adds the player's color to the end of the message. The machine shows the color word there."
        onClick=${(e) => addColor(k, e)}>Insert color<//>
      ${messages[k].includes(tok) ? html`<span class="small muted bt-helper-eg">${first(k).name && !c.simple_on
        ? `With ${first(k).name}: ` : "Shows: "}${messages[k].split(tok).join(word(k))}</span>` : null}
    </div>`) : null}
    ${c.helper_on ? html`<p class="hint">${tok} in a message becomes the color word of the player's fighter. While simplified
      colors are on, it becomes the player's simplified color word.</p>` : null}
    ${c.helper_on && !c.simple_on && messages.some((m) => m && !m.includes(tok)) ? html`<p class="hint">A message
      without ${tok} stays the same whichever fighter is picked.</p>` : null}
  <//>`;
}

export function AlliesDialog({ b, onClose }) {
  const [side, setSide] = useState(0);
  const list = b.cfg.allies[side] || [];
  const kinds = b.ally_kinds || [];
  const trigs = b.triggers || [];
  const kindOpts = kinds.map((a) => ({ value: a.key, label: a.label }));
  const trigOpts = trigs.map((t) => ({ value: t.key, label: t.label }));
  const at = (i, rest) => `allies.${side}.${i}.${rest}`;
  return html`<${Modal} wide title="Allies" icon="star" onClose=${onClose}
      footer=${html`<${Button} onClick=${onClose}>Close<//>`}>
    <div class="row bt-sides" role="tablist">
      ${[0, 1].map((k) => html`<${Button} key=${k} size="sm" kind=${side === k ? "primary" : ""} onClick=${() => setSide(k)}>
        Player ${k + 1}: ${b.cfg.sides[k].title}<//>`)}
      <span class="grow"></span>
      ${list.length < (b.max_allies || 3) ? html`<${Button} size="sm" icon="plus"
        onClick=${() => set(`allies.${side}.${list.length}`, { name: "NEW ALLY", color: side ? "#ff8040" : "#40ffc0" })}>Add ally<//>` : null}
    </div>
    <p class="hint">With one ally, it joins without a pick. With none, that player fights alone.</p>
    <div class="bt-fighters">${list.map((a, i) => {
      const k = kinds.find((x) => x.key === a.kind) || {};
      const t = trigs.find((x) => x.key === a.trigger) || {};
      return html`<div class="bt-fighter" key=${side + "-" + i} style=${`border-left:6px solid ${a.color}`}>
        <div class="row" style="gap:6px">
          <input type="color" class="bt-color" value=${a.color} title="The ally's color on its card and when it comes in."
            onChange=${(e) => set(at(i, "color"), e.target.value)} />
          <${Field} sm width=${150} value=${a.name} maxLength=${14} title="The ally's name, as the screen shows it."
            onCommit=${(v) => { if (v !== a.name) set(at(i, "name"), v); }} />
          <span class="grow"></span>
          <${Button} size="xs" kind="ghost" icon="x" title="Remove this ally." onClick=${() => set(`allies.${side}.${i}`, null)} />
        </div>
        <div class="row" style="gap:6px;margin-top:4px;flex-wrap:wrap">
          <span class="small muted">Portrait</span>
          <${FileBtn} path=${at(i, "picture")} kind="picture" file=${a.picture} label="Portrait…"
            tip="Pick the ally's portrait. It shows where the players choose an ally, and beside the health bar. With none, the ally's color and name show." />
          <span class="small muted">In the fight</span>
          <${FileBtn} path=${at(i, "stand")} kind="sprite" file=${a.stand} label="Picture…"
            tip="Pick how the ally looks when it runs in to stand beside its player: a picture, an animated GIF or a video clip. With none, its portrait shows." />
          <span class="small muted">Special move</span>
          <${FileBtn} path=${at(i, "special")} kind="sprite" file=${a.special} label="Special move…"
            tip="Pick how the ally looks while it does its special move: a picture, an animated GIF or a video clip. With none, its picture in the fight stays up." />
          ${a.stand || a.special ? html`<${Check} checked=${!!a.flip} label="Mirror" title="Turns the ally's fight and special move pictures to face the other way."
            onChange=${(v) => set(at(i, "flip"), v)} />` : null}
          <span class="small muted">Sound</span>
          <${FileBtn} path=${at(i, "sound")} kind="sound" file=${a.sound} label="Sound…"
            tip="Pick a WAV sound that plays each time the ally comes in." />
        </div>
        <div class="row" style="gap:6px;margin-top:4px">
          <span class="small muted">Does</span>
          <${Select} sm width=${160} value=${a.kind} options=${kindOpts} onChange=${(v) => set(at(i, "kind"), v)} />
          ${k.hi ? html`<${NumField} value=${a.value} path=${at(i, "value")} min=${k.lo} max=${k.hi} title=${"How strong: " + k.unit + "."} />
            <span class="small muted">${k.unit}</span>` : null}
          <span class="small muted bt-does">${k.does ? k.does.replace("{v}", a.value) : ""}</span>
        </div>
        <div class="row" style="gap:6px;margin-top:4px">
          <span class="small muted">Comes in</span>
          <${Select} sm width=${160} value=${a.trigger} options=${trigOpts} onChange=${(v) => set(at(i, "trigger"), v)} />
          ${t.hi ? html`<${NumField} value=${a.tvalue} path=${at(i, "tvalue")} min=${t.lo} max=${t.hi} title=${t.unit} />
            <span class="small muted">${t.unit}</span>` : null}
          <span class="small muted">Times</span>
          <${NumField} value=${a.uses} path=${at(i, "uses")} width=${52} min=${b.uses_min || 1} max=${b.uses_max || 3}
            title="How many times the ally comes in during one battle." />
          <span class="small muted bt-does">${t.when ? t.when.replace("{v}", a.tvalue) : ""}</span>
        </div>
      </div>`;
    })}</div>
  <//>`;
}

export function BattlePage({ p }) {
  const b = p.battle || {};
  const [fighters, setFighters] = useState(false);
  const [allies, setAllies] = useState(false);
  const [view, setView] = useState("normal");               // round 19: which set of fight numbers is shown
  if (!b.offered) return html`<${Note}>The split flipper battle is not offered for this card's game.<//>`;
  if (b.error) return html`<${Note} kind="warn">${b.error}<//>`;
  const c = b.cfg;
  const tour = c.tournament && view === "tour" && b.tour;     // round 19: the tournament's own fight numbers
  const pre = tour ? "tour." : "";
  const fb = tour ? { ...b, cfg: { ...c, ...b.tour } } : b;
  return html`<div class="po-sub-grid">
    <div class="po-col">
      <${Card} cls="po-opt goto-battle" title="Split Flipper Battle">
        <p class="po-does">Two players share one game, one flipper each, and fight as the game's heroes and villains over ${c.n_rounds === 1 ? "one round" : `${c.n_rounds} rounds`}. It is a
          new entry on the start menu's Challenge list.</p>
        <${Check} checked=${b.on} wrap label="Split Flipper Battle on the card" onChange=${(v) => call("playopts.battle_set_on", v)} />
        ${b.on && (b.problems || []).length ? b.problems.map((w) => html`<${Note} kind="warn" key=${w}>${w}<//>`) : null}
        ${(b.warnings || []).map((w) => html`<${Note} kind="warn" key=${w}>${w}<//>`)}
        <div class="row" style="gap:8px;margin-top:6px">
          <span class="small muted">Name on the Challenge list</span>
          <${Field} sm width=${220} value=${c.title} maxLength=${28} onCommit=${(v) => { if (v !== c.title) set("title", v); }} />
        </div>
        <div class="row" style="gap:8px;margin-top:6px">
          <span class="small muted">Loading picture</span>
          <${FileBtn} path="loading" kind="picture" file=${c.loading} label="Choose a picture…"
            tip="Shows your picture full screen from the moment the battle is picked until it is ready to play. With none, the fighter select comes up as soon as it can." />
          ${c.loading ? html`<span class="row" style="gap:4px"><${NumField} value=${c.loading_secs} path="loading_secs" min=${b.loading_min || 0} max=${b.loading_max || 10}
            title="The least time the loading picture stays up. It stays longer while the battle is still getting ready. 2 seconds by default." />
            <span class="small muted"> seconds</span></span>` : null}
        </div>
        <div class="row" style="gap:8px;margin-top:6px">
          <span class="small muted">Victory building</span>
          <${FileBtn} path="building" kind="picture" file=${c.building} label="Choose a picture…"
            tip="Shows your picture as the building the loser is knocked through on the victory screen. It breaks apart and burns. With none, a built-in city building is used. A tall picture works best." />
        </div>
        <div class="row po-coop-btns">
          <${Button} size="sm" icon="list" onClick=${() => setFighters(true)}
            title="The fighters each player picks from: names, colors, abilities, bios and portraits.">Fighters…<//>
          ${b.on ? html`<${BattleBotButton} />` : null}
          <${Button} size="sm" kind="ghost" icon="undo" onClick=${() => call("playopts.battle_reset")}
            title="Put back the game's own fighters, places and rounds. Your picture and music files stay in the project.">Back to the preset<//>
        </div>
        <div class="row po-coop-btns">
          <${Button} size="sm" kind="ghost" icon="save" onClick=${() => call("playopts.battle_export")}
            title="Saves every battle setting to one file, with the pictures, videos and music they use. Load it in another project to get the same battle there.">Save to a file…<//>
          <${Button} size="sm" kind="ghost" icon="folder" onClick=${() => call("playopts.battle_import")}
            title="Replaces these battle settings with ones saved to a file, pictures, videos and music included. Shots this game doesn't have are left out.">Load from a file…<//>
        </div>
        <p class="hint">An ability fires by itself the moment its power bar is full. ${c.fighters[0].length} fighters for player 1, ${c.fighters[1].length} for player 2.</p>
      <//>
      ${c.tournament ? html`<${SetPicker} b=${b} view=${view} onView=${setView} />` : null}
      <${RoundsCard} b=${fb} pre=${pre} />
      <${FightCard} b=${fb} pre=${pre} />
      <${TieCard} b=${b} />
      <${ExtrasCard} b=${b} onAllies=${() => setAllies(true)} />
      <${ColorsCard} b=${b} />
      <${FontsCard} b=${b} />
    </div>
    <div class="po-col">
      <${ShotsCard} b=${b} />
      <${PlacesCard} b=${b} />
      <${MusicCard} b=${b} />
    </div>
    ${fighters ? html`<${FightersDialog} b=${b} version=${tour ? "tour" : "normal"} onClose=${() => setFighters(false)} />` : null}
    ${allies ? html`<${AlliesDialog} b=${b} onClose=${() => setAllies(false)} />` : null}
  </div>`;
}
