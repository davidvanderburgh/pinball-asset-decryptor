// PAD-2555: Twitch chat (webui/twitch_host.py; the votes are core/twitch_votes.py). The channel, the vote going on, what
// chat may pick, and an optional sign-in that lets PAD post in the chat.
import { html, cx, Card, Check, Field, Button, Note, call, pageZoom, useEffect, useLayoutEffect, useRef, useState } from "../core/ui.js";
import { DmdReveal, missing } from "../core/dmd.js";
import { EASE_OUT, OVERLAYS, dur, still } from "../core/motion.js";
import { MOMENT, MOMENT_TIE, SOON, drawSteps, endsAt, follow, lead, momentDue, share } from "../core/voteshow.js";
import { Said, LetIn, ScoresHere } from "./home_page.js";

const go = (what, ...args) => call("network.twitch_do", what, ...args);

const EFFECTS = {
  "award points": ["10% more points", "Adds a tenth of the player's score."],
  "award save": ["15 second ball save", "A ball lost in the next 15 seconds comes back."],
  "award ball": ["Add a ball", "Serves one more ball into play."],
  "award extra": ["Extra ball", "Gives the player an extra ball. Off by default."],
  "handicap points": ["Lose 10% of the score", "Takes a tenth of the player's score."],
  "handicap flippers": ["Crossed flippers", "The left button moves the right flipper and the right button the left one, for 15 seconds."],
  "handicap lights": ["Lights out", "The playfield's lights go dark for 15 seconds."],
};
const GROUPS = [
  ["mode", "Your modes", "The custom modes on the card. On by default."],
  ["stock", "The game's own modes", "Chat starts them at once, without the shots that lead to them. Off by default."],
  ["award", "Awards", ""],
  ["handicap", "Handicaps", ""],
];

function ChatState({ t }) {
  if (!t.on || !t.channel) return null;
  return t.state === "on" ? html`<${Said} text=${`Reading the chat of ${t.channel}. ${t.lines || 0} messages so far.`} kind="ok" />`
    : t.state === "missing" ? html`<${Said} text="Twitch has no channel with that name. Check the spelling." kind="err" />`
    : t.state === "lost" ? html`<${Said} text="The connection to Twitch was lost. PAD keeps trying." kind="err" />`
    : html`<${Said} text="Connecting to the chat…" />`;
}

function result(r) {
  if (!r.name) return "Nobody voted";
  return r.ok === null ? "On its way" : r.ok ? "It happened" : r.why ? `Not this time: ${r.why}` : "The machine did not answer";
}

// The time left and the line beside it: a ring that runs down with the seconds in it (PAD-2619). The app says the time once a second; between two
// words of it the page goes by its own clock.
function TimeLeft({ v }) {
  const arc = useRef(null), clock = useRef({ told: -1, ends: 0 }), c = clock.current;
  if (c.told !== v.left_ms) { c.ends = endsAt(c.ends, performance.now(), v.left_ms); c.told = v.left_ms; }
  const secs = () => Math.ceil(Math.max(0, c.ends - performance.now()) / 1000);
  const [, setShown] = useState(-1);
  const n = Math.min(v.seconds, secs()), calm = still();
  useEffect(() => { const every = setInterval(() => setShown(secs()), 100); return () => clearInterval(every); }, []);
  useLayoutEffect(() => {
    const el = arc.current, left = Math.max(0, c.ends - performance.now());
    const gone = 100 * (1 - (calm ? n / v.seconds : share(left, v.seconds)));
    el.style.strokeDashoffset = calm ? gone : 100;
    if (calm || !left || !el.animate) return undefined;
    const run = el.animate([{ strokeDashoffset: gone }, { strokeDashoffset: 100 }], { duration: left });
    return () => run.cancel();
  }, [c.ends, calm ? n : 0]);
  return html`<div class=${cx("tw-ring", n <= SOON && "soon")} role="timer" aria-label=${`${n} seconds left`}>
    <svg viewBox="0 0 52 52" aria-hidden="true"><circle cx="26" cy="26" r="22" />
      <circle class="arc" ref=${arc} cx="26" cy="26" r="22" pathLength="100" /></svg><span aria-hidden="true">${n}</span></div>
    <b>${n ? "Chat is voting" : "Counting the votes"}</b>`;
}

// The choices, never sorted: viewers type a row's number. hop: the row the draw's light is on, null when nothing is drawn.
function Choices({ v, hop, over }) {
  const opts = v.opts, most = Math.max(1, ...opts.map((o) => o[1])), front = lead(opts);
  const board = useRef(null), mark = useRef(null), was = useRef({});
  const drawing = hop != null;
  const on = over ? v.win - 1 : !drawing && front.first.length === 1 ? front.first[0] : -1;
  const level = (i) => !over && front.tied && front.first.includes(i);
  useLayoutEffect(() => {
    const place = () => {
      const m = mark.current, row = board.current.querySelectorAll("li")[on];
      if (row) {
        if (!m.classList.contains("on")) m.style.transition = "none";      // it comes up on its row, and slides from there on
        m.style.transform = `translateY(${row.offsetTop}px)`;
        m.style.height = row.offsetHeight + "px";
        void m.offsetWidth;
        m.style.transition = "";
      }
      m.classList.toggle("on", !!row);
    };
    place();
    const ro = window.ResizeObserver ? new ResizeObserver(place) : null;
    if (ro) ro.observe(board.current);
    return () => { if (ro) ro.disconnect(); };
  }, [on, opts.length]);
  useLayoutEffect(() => {
    if (was.current.id !== v.id) was.current = { id: v.id };
    const now = follow(was.current, front);
    was.current = { id: v.id, sole: now.sole };
    const row = board.current.querySelectorAll("li")[now.took];
    if (!row || over || !row.animate || still()) return;
    row.animate([{ backgroundColor: getComputedStyle(row).getPropertyValue("--accent-line").trim() }, { backgroundColor: "transparent" }],
      { duration: 900, easing: EASE_OUT });
  });
  return html`<div class="tw-board" ref=${board}><div class="tw-mark" ref=${mark} aria-hidden="true"></div>
    <ol class="tw-opts">${opts.map((o, i) => html`<li key=${i} class=${cx(over && on === i && "win", level(i) && "level", hop === i && "hop")}>
      <span class="tw-no">${i + 1}</span><span class="tw-name">${o[0]}</span>
      <span class="tw-bar"><i style=${`width:${Math.round(100 * o[1] / most)}%`}></i></span><span class="tw-n">${o[1]}</span>
      <span class="tw-say">${level(i) ? "Tied" : on === i ? (over ? "Winner" : "In the lead") : ""}</span></li>`)}</ol></div>`;
}

// The winner has the page for a moment. The streamer may be in the middle of something, so it takes no focus, and clicks go
// through it to the page.
function Moment({ m, out, onClose }) {
  const el = useRef(null), n = m.votes;
  useLayoutEffect(() => {
    const page = el.current.closest(".page");
    const place = () => {
      const b = page.getBoundingClientRect(), z = pageZoom();
      Object.assign(el.current.style, { left: b.left / z + "px", top: b.top / z + "px", width: b.width / z + "px", height: b.height / z + "px" });
    };
    place();
    const ro = window.ResizeObserver ? new ResizeObserver(place) : null;
    if (ro) ro.observe(page);
    const key = (e) => {
      if (e.key === "Escape" && !e.defaultPrevented && !document.querySelector(OVERLAYS + ", .menu")) onClose();
    };
    window.addEventListener("keydown", key);
    return () => { if (ro) ro.disconnect(); window.removeEventListener("keydown", key); };
  }, []);
  return html`<div class=${cx("tw-moment", out && "out")} ref=${el}><div class="tw-moment-in">
    <div class="tw-moment-top">Chat picked</div>
    <${DmdReveal} text=${m.name} cls="tw-dmd" pitches=${BIG} />
    <b class=${missing(m.name).length ? "tw-moment-name" : "tw-unseen"}>${m.name}</b>
    <div class="tw-moment-n">${n === 1 ? "1 vote" : `${n} votes`}</div>
    ${m.tied.length ? html`<p>${n === 1 ? `Tied with ${both(m.tied)} at 1 vote each.` : `Tied with ${both(m.tied)} at ${n} votes each.`}</p>
      <p>PAD drew the winner at random.</p>` : null}
    <${Button} onClick=${onClose}>Close<//></div></div>`;
}

const BIG = [9, 8, 7, 6, 5, 4, 3, 2];     // the dot sizes of the winner's name
const both = (names) => (names.length < 2 ? names.join("") : names.slice(0, -1).join(", ") + " and " + names[names.length - 1]);

// The end of a vote on this page: {hop, m, out}. hop: the row the draw's light is on (null: no draw), m: the winner's moment.
function useEnding(v) {
  const seen = useRef({ open: 0, shown: 0 }), timers = useRef([]);
  const [end, setEnd] = useState({ hop: null, m: null, out: false });
  const later = (ms, fn) => timers.current.push(setTimeout(fn, ms));
  const stop = () => { timers.current.forEach(clearTimeout); timers.current = []; };
  const close = () => {
    stop();
    setEnd((e) => ({ ...e, out: true }));
    later(dur("--dur-slow"), () => setEnd({ hop: null, m: null, out: false }));
  };
  useLayoutEffect(() => {
    if (v.state === "open" && seen.current.open !== v.id) { stop(); setEnd({ hop: null, m: null, out: false }); }
    if (!momentDue(seen.current, v.id, v.state)) return;
    const tied = v.tied || [], [name, votes] = v.opts[v.win - 1];
    const m = { name, votes, tied: tied.filter((i) => i !== v.win).map((i) => v.opts[i - 1][0]) };
    const show = () => { setEnd({ hop: null, m, out: false }); later(m.tied.length ? MOMENT_TIE : MOMENT, close); };
    const steps = still() ? [] : drawSteps(tied, v.win);
    if (!steps.length) { show(); return; }
    let at = 0;
    for (const s of steps) {
      if (at) later(at, () => setEnd({ hop: s.at - 1, m: null, out: false }));
      else setEnd({ hop: s.at - 1, m: null, out: false });
      at += s.ms;
    }
    later(at + 250, show);
  }, [v.id, v.state]);
  useEffect(() => stop, []);
  return [end, close];
}

function VoteNow({ t }) {
  const v = t.vote || {}, opts = v.opts || [];
  const on = t.on && t.state === "on";
  const [end, close] = useEnding(v);
  const drawing = v.state === "won" && end.hop != null;
  const results = (v.results || []).slice(drawing ? 1 : 0);      // the list doesn't give the draw away
  return html`<${Card} cls="net-opt goto-net-twitch-vote" title="The vote">
    ${v.state === "open" || v.state === "won" ? html`
      <div class="tw-head">${v.state === "open" ? html`<${TimeLeft} key=${v.id} v=${v} />`
        : html`<b>${drawing ? "It's a tie. PAD draws the winner." : `Chat picked ${opts[v.win - 1][0]}`}</b>`}</div>
      <${Choices} v=${v} hop=${drawing ? end.hop : null} over=${v.state === "won" && !drawing} />`
      : html`<p class="net-does">${!t.on ? "Turn on the votes above first."
        : v.state === "none" ? "Nobody voted, so nothing happens."
        : !v.playing ? "Votes start by themselves once a game is played on the machine."
        : v.next && t.auto ? `The next vote opens in ${v.next} seconds, once no mode is running.` : "Waiting for the next vote."}</p>`}
    <div class="row"><${Button} kind="primary" disabled=${!on || v.state === "open" || v.state === "won"} onClick=${() => go("vote_now")}
      title="Opens a vote now, without waiting for the next one.">Start a vote now<//>
      <${Said} text=${t.note} kind="err" /></div>
    ${results.length ? html`<div class="lbl">Last votes</div>
      <ul class="tw-last">${results.map((r, i) => html`<li key=${i}><span class="tw-name">${r.name || "No votes"}</span>
        <span class="muted small">${r.name ? `${r.votes} ${r.votes === 1 ? "vote" : "votes"} · ` : ""}${result(r)}</span>
        ${(r.tied || []).length ? html`<span class="muted small">Drawn from a tie</span>` : null}</li>`)}</ul>` : null}
    <div class="tw-moment-at" role="status">${end.m ? html`<${Moment} m=${end.m} out=${end.out} onClose=${close} />` : null}</div>
  <//>`;
}

function Picks({ n, t }) {
  const offers = t.offers || [];
  return html`<${Card} cls="net-opt goto-net-twitch-picks" title="What chat can pick" sub=${(t.game || "").replace(/[_-]/g, " ")}>
    <p class="net-does">Each vote offers a few of the ticked ones, picked at random.</p>
    ${GROUPS.map(([kind, title, about]) => {
      const list = offers.filter((o) => o.kind === kind);
      if (!list.length) return null;
      return html`<div class="net-field" key=${kind}><span class="lbl">${title}</span>
        ${about ? html`<span class="small muted">${about}</span>` : null}
        <div class="tw-picks">${list.map((o) => {
          const known = EFFECTS[o.do];
          return html`<${Check} key=${o.key} checked=${o.on} wrap label=${known ? known[0] : o.name} title=${known ? known[1] : ""}
            onChange=${(v) => go("tick", o.key, v)} />`;
        })}</div></div>`;
    })}
    ${offers.some((o) => o.kind === "mode" || o.kind === "stock") ? null
      : html`<span class="small muted">The modes show up here once a game was played on the machine with the votes on.</span>`}
    ${n.maker === "cgc" ? html`<span class="small muted">Chat can only vote on a card that has at least one of your custom modes.</span>` : null}
    ${n.maker === "stern" ? html`<span class="small muted">A game that chat changed keeps its scores off Insider Connected.</span>` : null}
  <//>`;
}

function SignIn({ t }) {
  return html`<${Card} cls="net-opt goto-net-twitch-signin" title="Post in your chat">
    <p class="net-does">With a sign-in, PAD posts each vote's choices and its result in your chat. Voting works without it.</p>
    ${t.login ? html`<div class="row"><${Said} text=${`Signed in as ${t.login}.`} kind="ok" />
        <${Button} onClick=${() => go("sign_out")} title="PAD forgets the sign-in and stops posting.">Sign out<//></div>`
      : t.code ? html`<ol class="net-steps">
          <li>Open <span class="mono">${t.code.where.replace(/^https:\/\//, "")}</span> where you are signed in to Twitch.</li>
          <li>Type this code: <span class="mono net-topic tw-code">${t.code.code}</span></li></ol>
        <div class="row"><${Button} kind="primary" onClick=${() => go("open_twitch")}>Open Twitch<//>
          <${Button} onClick=${() => go("copy")}>Copy the code<//><${Button} onClick=${() => go("cancel")}>Cancel<//></div>`
      : html`${t.own_client ? html`<ol class="net-steps">
          <li>Make an app at dev.twitch.tv. Type any name, use http://localhost as the redirect address, and pick
            the type <b>Public</b>.</li>
          <li>Copy its client ID here:</li></ol>
        <div class="row"><${Field} value=${t.client} width=${300} maxLength=${48} mono placeholder="Client ID" onChange=${() => {}}
            onCommit=${(v) => go("client", v)} title="Tells Twitch which app asks to post. It is not a password." />
          <${Button} onClick=${() => go("open_console")}>Open dev.twitch.tv<//></div>` : null}
        <div class="row"><${Button} kind="primary" busy=${t.signing} disabled=${t.signing || (t.own_client && !t.client)}
          onClick=${() => go("sign_in")}>Sign in with Twitch<//></div>`}
    <${Said} text=${t.sign_why} kind="err" />
    <span class="small muted">The sign-in stays on this computer. PAD can only read and post chat messages with it.</span>
  <//>`;
}

export function TwitchPage({ n, s }) {
  const t = n.twitch || {}, p = n.phone || {};
  const number = (k, label, unit, title) => html`<label class="tw-num" title=${title}><span>${label}</span>
    <${Field} type="number" value=${t[k]} width=${76} onChange=${() => {}} onCommit=${(v) => go("set", k, v)} /><span>${unit}</span></label>`;
  return html`
    <${Card} cls="net-opt goto-net-twitch" title="Votes from your chat">
      <p class="net-does">During a game the machine's screen shows a few choices. Viewers type a number in chat, and the
        winner happens in the game: a mode, an award or a handicap.</p>
      <div class="net-field"><span class="lbl">Your Twitch channel</span>
        <${Field} key=${t.channel} value=${t.channel} width=${280} maxLength=${80} placeholder="yourchannel" onChange=${() => {}} onCommit=${(v) => go("channel", v)}
          title="The name in the address of your Twitch page. PAD reads its chat and needs no password for it." /></div>
      <${Check} checked=${!!t.on} wrap label="Let chat vote" onChange=${(v) => go("turn", v)}
        title="Reads your chat and lets viewers vote during a game, while PAD is open. Off by default." />
      ${t.on && !t.channel ? html`<${Said} text="Type your channel's name above." kind="err" />` : null}
      <${ChatState} t=${t} />
      <${Said} text=${t.why} kind="err" />
      ${t.on ? html`<${LetIn} p=${p} />` : null}
      <div class="lbl">Votes</div>
      <${Check} checked=${!!t.auto} wrap label="Start votes by themselves" onChange=${(v) => go("set", "auto", v)}
        title="Opens a vote again and again during a game. Without it only the button opens one. On by default." />
      <div class="tw-nums">
        ${number("choices", "Choices", "", "How many things a vote offers. 2 to 4.")}
        ${number("seconds", "Open for", "seconds", "How long chat can vote. 15 to 120. A stream runs some seconds behind the game, so leave time for that.")}
        ${number("gap", "Then wait", "seconds", "The time from one vote's end to the next vote. 30 to 600.")}
      </div>
      ${(t.vote || {}).game ? null : html`<div class="lbl">The machine</div>
      ${s.feed_no_votes ? html`<${Said} text=${s.feed_no_votes} kind="" />` : html`<${ScoresHere} n=${n} s=${s} p=${p} off="Turn on the votes first."
        missing="This game has no score feed yet, so chat can't vote on it." />
      <span class="small muted">A card written by an older PAD has to be written again first.</span>`}`}
    <//>
    <${VoteNow} t=${t} />
    <${Picks} n=${n} t=${t} />
    <${SignIn} t=${t} />`;
}
