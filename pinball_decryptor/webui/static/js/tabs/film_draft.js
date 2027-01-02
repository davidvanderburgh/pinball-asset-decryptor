// PAD-2468 Draft from a movie: a proposal for every clip, every callout (PAD-2654) and every piece of music of a game, out
// of the user's own movie and songs. The music can be the movie's own (PAD-2779), with the voices taken out. Python (webui/film_draft.py) makes the proposals and the small clips; this shows them beside the game's own
// and takes the decisions. It is open while the video tab's "film_draft" key (d) says so, and goes on when it is closed.
import { html, useEffect, useMemo, useRef, useState, Button, Check, Chip, Icon, Modal, Note, Progress, Seg, Select, Spinner,
         Table, Twist, tip, call, cx, mediaUrl } from "../core/ui.js";
import { TimeBox } from "../core/kept.js";
import { showTime } from "../core/songtime.js";
import { play } from "../core/filmcut.js";
import { still as noMotion } from "../core/motion.js";

for (const href of ["/static/css/tabs/filmstrip.css", "/static/css/tabs/film_draft.css"]) {
  if (typeof document !== "undefined" && !document.querySelector(`link[href="${href}"]`)) {
    const l = document.createElement("link");
    l.rel = "stylesheet";
    l.href = href;
    document.head.appendChild(l);
  }
}

export const DRAFT_TIP = "Finds a part of your own movie for every clip, a line of it for every callout, and music from it or from your songs for every piece of music. You choose which ones to use.";

const T = {
  film: "Opens a movie of your own. It is only read, never changed.",
  songs: "Opens one or more songs. PAD finds a part of them for every piece of the game's music.",
  clips: "Finds a part of the movie for every clip. A whole movie takes 1 to 5 minutes. A few 4K movies take 20 minutes or more without a graphics card.",
  lines: "Listens to the movie and finds a spoken line for every callout. The first time, a whole movie and all the callouts of a game take about 7 minutes, or under 2 on a fast NVIDIA card.",
  music: "Finds the music in the movie, takes the voices out and gives every piece of the game's music a part of it. Songs you add fill what the movie has no music for.",
  redo: "Also makes proposals for clips, callouts and music that you have replaced already. Nothing is replaced until you say so.",
  start: "Reads what you chose and makes the proposals. Nothing in the game is changed yet.",
  back: "Closes this window. The draft goes on. Its icon in the status bar shows how far it is, and opens this window again.",
  keep: "Marks this one to be used, and goes on to the next. Shortcut: K.",
  drop: "Leaves the game's own in place, and goes on to the next. Shortcut: D.",
  another: "Shows the next best part for this one. Shortcut: A.",
  change: "Opens the movie at this part, so you can pick another moment, another length or another piece of the picture.",
  all: "Marks every row in the list below that you have not decided on yet.",
  again: "Forgets these proposals so you can choose another movie or other songs. Clips you already used stay in their slots.",
  use: "Cuts the ones you kept at full quality and puts them in their slots. Undo on the tab takes the clips back, and a button here takes back the music and lines.",
  songsBack: "Takes them out of their slots on the Audio tab and puts back what was there.",
  finder: "Lists every line of the movie that has a word you type, so you can pick one yourself.",
  toList: "Shows the callouts again.",
  who: "Shows only the lines of one speaker. PAD tells the speakers apart by their voices and numbers them.",
  useThis: "Puts this line beside the callout above and marks it to be used.",
  loud: "Plays the sound of your movie with the picture.",
  songStart: "Where the part starts in the song or the movie, in minutes and seconds, such as 1:05.5.",
};
const SURE = {
  good: { kind: "ok", label: "Good", title: "The movie shows much the same thing as the game's clip." },
  fair: { kind: "info", label: "Fair", title: "The movie shows something like the game's clip." },
  weak: { kind: "", label: "Weak", title: "The movie has nothing much like the game's clip. This part is the nearest." },
  own: { kind: "acc", label: "Yours", title: "You picked this part." },
};
const SONG_SURE = {
  good: { ...SURE.good, title: "The song sounds much like the game's music." },
  fair: { ...SURE.fair, title: "The song sounds something like the game's music." },
  weak: { ...SURE.weak, title: "None of your songs sounds much like the game's music. This part is the nearest." },
  own: SURE.own,
};
const FILM_SURE = {
  good: { ...SURE.good, title: "This music sounds much like the game's." },
  fair: { ...SURE.fair, title: "This music sounds something like the game's." },
  weak: { ...SURE.weak, title: "The movie has no free music much like the game's. This part is the nearest." },
  own: SURE.own,
};
const LINE_SURE = {
  good: { ...SURE.good, title: "The line says much the same as the callout, in about the same time." },
  fair: { ...SURE.fair, title: "The words are alike or the length fits, but not both." },
  weak: { ...SURE.weak, title: "No line of the movie fits the callout well. This one is the nearest." },
  own: { ...SURE.own, title: "You picked this line." },
};
const WHY = {
  replaced: "Already replaced",
  mode: "Belongs to a custom mode",
  unreadable: "Could not be read",
  clear: "Has see-through parts, which a movie cannot fill",
  blank: "Empty: it shows or plays nothing",
  wordless: "PAD heard no words in it",
  nomusic: "The movie has no more music for it",
  takes: "Holds several takes in one file",
};
const SHOW = [{ value: "all", label: "All" }, { value: "open", label: "To decide" }, { value: "good", label: "Good" }, { value: "kept", label: "Kept" }];
const LEFT_SHOWN = 200;
const NONE = [];

const still = (path, w, h, v) => `${mediaUrl(path).replace("/media?", "/clip?")}&w=${w}&h=${h}&v=${encodeURIComponent(v)}`;
export function filmTime(t) {
  const s = Math.max(0, Math.floor(t || 0)), two = (n) => String(n).padStart(2, "0");
  return s >= 3600 ? `${Math.floor(s / 3600)}:${two(Math.floor(s / 60) % 60)}:${two(s % 60)}` : `${Math.floor(s / 60)}:${two(s % 60)}`;
}
// the row after *key* that is still to be decided; from the top again at the end; the same one when none is left
export function nextOpen(rows, key, keep) {
  const at = rows.findIndex((r) => r.key === key);
  for (let i = 1; i <= rows.length; i++) {
    const r = rows[(at + i) % rows.length];
    if (r.key !== key && !keep[r.key]) return r.key;
  }
  return key;
}
export function shown(rows, keep, show, find) {
  const word = find.trim().toLowerCase();
  return rows.filter((r) => (show === "all" || (show === "open" ? !keep[r.key] : show === "good" ? r.sure === "good" : keep[r.key] === "keep"))
    && (!word || `${r.key} ${r.words || ""} ${r.film_words || ""}`.toLowerCase().includes(word)));
}
// what a row belongs to: the clips, the music or the callouts
const partOf = (key) => (key.startsWith("song:") ? "songs" : key.startsWith("line:") ? "lines" : "clips");
const bare = (key) => key.replace(/^(song|line):/, "");
// a line that is more than a tenth longer than its callout is not said faster to fit it
export const tooLong = (r) => Math.max(0, r.end - r.start > r.seconds * 1.1 + 0.05 ? r.end - r.start - r.seconds : 0);

// ---------------------------------------------------------------- choosing the movie and the songs
function Pick({ d, redo, setRedo, want, setWant }) {
  const songs = d.songs || [];
  const gone = (path) => call("video.draft_unpick", path);
  const load = (want.clips && !d.no_film ? d.download || 0 : 0) + (want.lines && d.can_lines ? d.lines_download || 0 : 0) + (want.music && d.can_music ? d.music_download || 0 : 0);
  const learns = [want.clips && !d.no_film && "what a picture shows", want.lines && d.can_lines && !d.no_lines && "what is said", want.music && d.can_music && !d.no_music && "where music plays"].filter(Boolean);
  return html`<div class="fd-pick">
    <section class="fd-src">
      <div class="fd-head"><${Icon} name="video" cls="lg" /><b>Your movie</b></div>
      ${d.film ? html`<div class="fd-file"><span class="grow fd-name">${d.film.name}</span>
          ${d.film.seconds ? html`<span class="mono muted nw">${filmTime(d.film.seconds)}</span>` : null}
          <${Button} kind="ghost" size="sm" icon="x" title="Take the movie off" onClick=${() => gone(d.film.path)} /></div>`
        : html`<div class="muted">Every clip of the game gets a part of it with the same length, picked by what the clip shows.${d.can_lines ? " Every callout gets a line somebody says in it." : ""}${d.can_music ? " The game's music comes from the movie's own, without the voices." : ""}</div>`}
      ${d.no_film ? html`<${Note} kind="warn">${d.no_film}<//>` : null}
      ${d.no_lines ? html`<${Note} kind="warn">${d.no_lines}<//>` : null}
      ${d.no_music ? html`<${Note} kind="warn">${d.no_music}<//>` : null}
      ${d.no_film && (!d.can_lines || d.no_lines) && (!d.can_music || d.no_music) ? null : html`<${Button} drop icon="folder" title=${T.film} onClick=${() => call("video.draft_pick_film")}>${d.film ? "Choose another movie…" : "Choose a movie…"}<//>`}
      ${d.can_lines || d.can_music ? html`<div class="fd-want"><span class="lbl">Use it for</span>
          <${Check} checked=${want.clips && !d.no_film} disabled=${!!d.no_film} onChange=${(v) => setWant({ ...want, clips: v })} title=${T.clips} label="Clips" />
          ${d.can_lines ? html`<${Check} checked=${want.lines && !d.no_lines} disabled=${!!d.no_lines} onChange=${(v) => setWant({ ...want, lines: v })} title=${T.lines} label="Callouts" />` : null}
          ${d.can_music ? html`<${Check} checked=${want.music && !d.no_music} disabled=${!!d.no_music} onChange=${(v) => setWant({ ...want, music: v })} title=${T.music} label="Music" />` : null}</div>` : null}
      ${load ? html`<div class="small muted">${`The first draft downloads ${Math.round(load / 1000000)} MB, which PAD needs to understand ${learns.length > 2 ? `${learns[0]}, ${learns[1]} and ${learns[2]}` : learns.join(" and ")}. The movie itself stays on this computer.`}</div>` : null}
    </section>
    ${d.can_songs ? html`<section class="fd-src">
      <div class="fd-head"><${Icon} name="music" cls="lg" /><b>Your songs</b></div>
      ${songs.length ? html`<div class="fd-files">${songs.map((s) => html`<div class="fd-file" key=${s.path}><span class="grow fd-name">${s.name}</span>
          <${Button} kind="ghost" size="sm" icon="x" title="Take this song off" onClick=${() => gone(s.path)} /></div>`)}</div>`
        : html`<div class="muted">Every piece of the game's music gets a part of one, picked by how fast and how loud it is.${d.film && d.can_music && want.music && !d.no_music ? " With the movie's music ticked, they fill what it has no music for." : ""}</div>`}
      <${Button} drop icon="folder" title=${T.songs} onClick=${() => call("video.draft_pick_songs")}>${songs.length ? "Add songs…" : "Choose songs…"}<//>
    </section>` : null}
  </div>
  <${Check} checked=${redo} onChange=${setRedo} title=${T.redo} label="Also draft what I have replaced already" />`;
}

// ---------------------------------------------------------------- the pair at the top
// One of the two pictures. A file the page cannot play is asked for as a copy.
function Side({ label, sub, path, wait, bad, w, h, at, video, muted, onReady, onFail, children }) {
  return html`<figure class="fd-side"><figcaption><b>${label}</b><span class="mono muted nw">${sub}</span></figcaption>
    <div class="fd-pic" style=${`aspect-ratio:${w}/${h}`}>
      ${path ? html`<video key=${path} ref=${video} src=${mediaUrl(path)} poster=${still(path, 512, 512, at)} muted=${muted} playsinline preload="auto"
          onLoadedData=${(e) => (e.currentTarget.videoWidth ? onReady() : onFail && onFail())} onError=${onFail}></video>` : null}
      ${bad ? html`<div class="fd-over">${bad}</div>` : wait ? html`<div class="fd-over"><${Spinner} /><span>${wait}</span></div>` : null}
    </div>${children}</figure>`;
}

function ClipPair({ d, row, file, proxyFormat, loud, hold }) {
  const a = useRef(null), b = useRef(null);
  const [failed, setFailed] = useState(false);
  const copy = (d.stock || {})[row.key];
  const stock = hold ? "" : copy || (failed ? "" : row.stock);
  // both start together, and start again together when the longer one is over
  const again = () => { for (const r of [a, b]) { const el = r.current; if (el && el.readyState >= 2) { el.currentTime = 0; const p = el.play(); if (p) p.catch(() => {}); } } };
  useEffect(() => {
    const t = setInterval(() => {
      const on = [a.current, b.current].filter((el) => el && el.readyState >= 2);
      if (on.length && on.every((el) => el.ended)) again();
    }, 60);
    return () => clearInterval(t);
  }, []);
  useEffect(() => { if (b.current) b.current.muted = !loud; }, [loud, file]);
  const fail = () => { if (!failed) { setFailed(true); call("video.draft_stock", row.key, proxyFormat()); } };
  return html`<div class="fd-pair">
    <${Side} label="The game's clip" sub=${showTime(row.seconds)} path=${stock} video=${a} muted w=${row.w} h=${row.h} at="0" onReady=${again} onFail=${copy ? null : fail}
      wait=${stock ? "" : "Preparing a preview copy…"} bad=${failed && copy === "" ? "This clip cannot be shown here." : ""} />
    <${Side} label="From your movie" sub=${`${filmTime(row.start)} – ${filmTime(row.end)}`} path=${hold ? "" : file} video=${b} muted=${!loud} w=${row.w} h=${row.h}
      at=${`${row.start}`} onReady=${again} wait=${file == null ? "Cutting this part…" : ""} bad=${file === "" ? "This part could not be cut." : ""} />
  </div>`;
}

function Tune({ label, sub, path, wait, id, on, setOn, words, chip }) {
  const el = useRef(null);
  const [at, setAt] = useState(0);
  const playing = on === id;
  useEffect(() => {
    const a = el.current;
    if (!a) return;
    if (playing) { const p = a.play(); if (p) p.catch(() => setOn("")); } else a.pause();
  }, [playing, path]);
  return html`<div class="fd-tune"><${Button} icon=${playing ? "stop" : "play"} disabled=${!path} title=${playing ? "Stop" : "Play"} onClick=${() => setOn(playing ? "" : id)} />
    <div class="grow fd-tunebox"><div class="row"><b>${label}</b><span class="grow muted fd-name">${sub}</span>${chip || null}${wait ? html`<span class="small muted nw">${wait}</span>` : null}</div>
      ${words ? html`<div class="fd-words">${words}</div>` : null}
      <div class="fd-line"><i style=${`width:${at * 100}%`}></i></div></div>
    ${path ? html`<audio key=${path} ref=${el} src=${mediaUrl(path)} preload="metadata" onEnded=${() => { setOn(""); setAt(0); }}
      onTimeUpdate=${(e) => setAt(e.currentTarget.duration ? e.currentTarget.currentTime / e.currentTarget.duration : 0)}></audio>` : null}</div>`;
}

function SongPair({ d, row, file }) {
  const [on, setOn] = useState("");
  const songs = [...(d.reel && d.film ? [{ value: d.film.path, label: d.film.name }] : []), ...(d.songs || []).map((s) => ({ value: s.path, label: s.name }))];
  const when = row.film ? filmTime : showTime;
  const set = (song, start) => call("video.draft_song_set", row.key, song, start);
  return html`<div class="fd-tunes">
    <${Tune} id="stock" label="The game's music" sub=${showTime(row.seconds)} path=${row.stock} on=${on} setOn=${setOn} />
    <${Tune} id="song" label=${row.film ? "From your movie" : "From your songs"} sub=${`${row.song_name}, ${when(row.start)} – ${when(row.end)}`} path=${file} on=${on} setOn=${setOn}
      wait=${file == null ? (row.film ? "Taking the voices out…" : "Cutting this part…") : file === "" ? "This part could not be cut." : ""} />
    <div class="row fd-songset">
      <label class="lbl nw" for="fd-song">From</label>
      <${Select} id="fd-song" sm label="From" value=${row.song} options=${songs} onChange=${(v) => set(v, 0)} />
      <${TimeBox} id="fd-start" label="Starts at" title=${T.songStart} value=${row.start} onSet=${(t) => set(row.song, t)} />
      ${row.repeat ? html`<span class="small muted">${`This part lasts ${showTime(row.end - row.start)} and repeats to fill the tune.`}</span>` : null}
    </div></div>`;
}

const Voice = ({ v }) => (v ? html`<${Chip} sm>${`Voice ${v}`}<//>` : html`<span class="muted" ...${tip("PAD could not tell who says this.")}>–</span>`);

function LinePair({ row, file }) {
  const [on, setOn] = useState("");
  const over = tooLong(row);
  return html`<div class="fd-tunes">
    <${Tune} id="stock" label="The game's callout" sub=${showTime(row.seconds)} path=${row.stock} on=${on} setOn=${setOn} words=${row.words} />
    <${Tune} id="line" label="From your movie" sub=${`${filmTime(row.start)}, ${showTime(row.end - row.start)}`} path=${file} on=${on} setOn=${setOn} words=${row.film_words}
      chip=${row.voice ? html`<${Voice} v=${row.voice} />` : null} wait=${file == null ? "Cutting this line…" : file === "" ? "This line could not be cut." : ""} />
    <div class="small muted">${over ? `This line is ${over.toFixed(1)} s longer than the callout, so the game may cut its end off.`
      : "This plays the movie as it is. PAD takes the music out from under the line when you use it."}</div></div>`;
}

// Every line of the movie with a word in it, to put one beside the callout above.
function Finder({ d, row, files, saving }) {
  const [text, setText] = useState("");
  const [who, setWho] = useState("0");
  const [got, setGot] = useState({ total: 0, hits: NONE });
  const [on, setOn] = useState("");
  const sound = useRef(null), asked = useRef(0);
  useEffect(() => {
    const n = ++asked.current;
    const t = setTimeout(async () => { const found = await call("video.draft_line_find", text, Number(who)); if (n === asked.current && found) setGot(found); }, 150);
    return () => clearTimeout(t);
  }, [text, who]);
  const path = on && files[on];
  useEffect(() => {
    if (path === "") { setOn(""); return; }
    if (path && sound.current) { const p = sound.current.play(); if (p) p.catch(() => setOn("")); }
  }, [path, on]);
  const play = (key) => { if (on === key) { setOn(""); return; } setOn(key); call("video.draft_line_play", key); };
  const speakers = [{ value: "0", label: "Anyone" }, ...(d.voices || []).map(([v, n]) => ({ value: String(v), label: `Voice ${v} (${n})` }))];
  const columns = [
    { key: "play", label: "", width: "44px", render: (h) => html`<${Button} size="sm" kind="ghost" icon=${on === h.key ? "stop" : "play"} title=${on === h.key ? "Stop" : "Play"} onClick=${() => play(h.key)} />` },
    { key: "words", label: "Line in the movie", width: "minmax(0,1fr)", render: (h) => html`<span class="fd-name" ...${tip(h.words)}>${h.words}</span>` },
    { key: "voice", label: "Voice", width: "84px", render: (h) => html`<${Voice} v=${h.voice} />` },
    { key: "at", label: "In the movie", width: "96px", render: (h) => html`<span class="mono">${filmTime(h.start)}</span>` },
    { key: "long", label: "Length", width: "80px", render: (h) => html`<span class="mono">${showTime(h.end - h.start)}</span>` },
    { key: "do", label: "", width: "128px", render: (h) => html`<${Button} size="sm" icon="check" title=${T.useThis} disabled=${saving || !row} onClick=${() => call("video.draft_line_set", row.key, h.key)}>Use this one<//>` },
  ];
  const asks = text.trim() || who !== "0";
  return html`<div class="row fd-bar">
      <span class="field sm fd-find wide"><${Icon} name="search" /><input type="text" autofocus placeholder="Type a word somebody says" aria-label="Find a word in the movie" spellcheck="false" value=${text} onInput=${(e) => setText(e.currentTarget.value)} /></span>
      ${speakers.length > 1 ? html`<label class="lbl nw" for="fd-who">Said by</label><${Select} id="fd-who" sm label="Said by" title=${T.who} value=${who} options=${speakers} onChange=${setWho} />` : null}
      <span class="grow"></span>
      <span class="small muted nw">${asks ? (got.total > got.hits.length ? `The first ${got.hits.length} of ${got.total} lines` : got.total === 1 ? "1 line" : `${got.total} lines`) : ""}</span></div>
    <${Table} cls="fd-tbl" columns=${columns} rows=${got.hits} rowKey=${(h) => h.key} rowHeight=${40}
      empty=${html`<div class="fd-none muted">${asks ? "Nobody says this in the movie." : "Type a word to see every line that has it."}</div>`} />
    ${path ? html`<audio key=${on} ref=${sound} src=${mediaUrl(path)} onEnded=${() => setOn("")}></audio>` : null}`;
}

// ---------------------------------------------------------------- the list
// A cell that tells Python its row is drawn.
function Drawn({ k, seen, children }) {
  useEffect(() => seen(k), [k]);
  return children;
}
// A still in the list. The rows that are drawn tell Python, so theirs are cut first. The movie's shows the scene that flew
// to it (pic) until its small clip is there; hold: that scene is still on its way.
function Still({ path, at, k, seen, movie, pic, hold }) {
  const [bad, setBad] = useState(false);
  useEffect(() => { setBad(false); }, [path]);
  useEffect(() => { if (seen) return seen(k); return undefined; }, [k]);
  const cls = cx("fd-still", movie && "fd-movie"), under = pic && path !== "" && !bad ? `background-image:url("${mediaUrl(pic)}")` : "";
  if (hold || (path == null && !pic)) return html`<span class=${cx(cls, "wait")}></span>`;
  if (path == null) return html`<span class=${cls} style=${under}></span>`;
  return html`<span class=${cls} style=${under}>${path && !bad ? html`<img key=${path} src=${still(path, 160, 90, at)} alt="" loading="lazy" onError=${() => setBad(true)} />`
    : html`<${Icon} name="video" />`}</span>`;
}

function Left({ left, part }) {
  const [open, setOpen] = useState(false);
  const mine = left.filter(([k]) => partOf(k) === part);
  const by = {};
  for (const [k, why] of mine) (by[why] = by[why] || []).push(bare(k));
  if (!mine.length) return null;
  return html`<div class="fd-left"><button type="button" class="fd-more" aria-expanded=${open ? "true" : "false"} onClick=${() => setOpen(!open)}>
      <${Twist} open=${open} /><span>${`Without a proposal: ${mine.length}`}</span></button>
    ${open ? html`<div class="fd-whys">${Object.keys(by).map((why) => html`<div key=${why}><div><b>${WHY[why] || why}</b> <span class="muted">${by[why].length}</span></div>
      <div class="small muted fd-names">${by[why].slice(0, LEFT_SHOWN).map((n) => html`<span key=${n}>${n}</span>`)}</div></div>`)}</div>` : null}</div>`;
}

// The movie as a strip of film, its frames appearing as they are read; the part still to read is dark.
function FilmStrip({ tiles, pct }) {
  return html`<div class="fc-strip" aria-hidden="true"><div class="fc-tiles">${tiles.map((t, i) => html`<div class="fc-tile" key=${i}>
      ${t ? html`<img src=${mediaUrl(t)} alt="" />` : null}</div>`)}</div>
    <i class="fc-unread" style=${`transform:scaleX(${1 - Math.min(100, pct || 0) / 100})`}></i></div>`;
}

function Review({ d, rows, songs, lines, left, keep, files, strip, proxyFormat, saving }) {
  const [part, setPart] = useState(rows.length ? "clips" : lines.length ? "lines" : songs.length ? "songs" : "clips");
  const [finder, setFinder] = useState(false);
  const [show, setShow] = useState("all");
  const [find, setFind] = useState("");
  const [cur, setCur] = useState({});
  const [loud, setLoud] = useState(false);
  const song = part === "songs", talk = part === "lines", every = song ? songs : talk ? lines : rows;
  const list = useMemo(() => shown(every, keep, show, find), [every, keep, show, find]);
  const row = every.find((r) => r.key === cur[part]) || list[0] || every[0];
  const pick = (key) => setCur((c) => ({ ...c, [part]: key }));
  const open = list.filter((r) => !keep[r.key]);

  const there = useRef(new Set()), due = useRef(0), top = useRef("");
  const seen = (key) => {
    const tell = () => { clearTimeout(due.current); due.current = setTimeout(() => call("video.draft_seen", [...new Set([top.current, ...there.current])].filter(Boolean)), 200); };
    there.current.add(key); tell();
    return () => { there.current.delete(key); tell(); };
  };
  useEffect(() => () => clearTimeout(due.current), []);
  useEffect(() => { if ((talk || song) && row) { top.current = row.key; seen(row.key)(); } else top.current = ""; }, [talk, song, row && row.key]);

  // PAD-2562: a new draft arrives as the movie, cut up. Until it is over the pair waits, and a row waits for its scene.
  const root = useRef(null), stage = useRef(null);
  const [hold, setHold] = useState(() => !!(strip && strip.scenes.length && rows.length) && !noMotion());
  const [flying, setFlying] = useState(() => (hold ? strip.scenes.map((s) => s.key) : NONE));
  useEffect(() => {
    if (!strip || !strip.scenes.length) return undefined;
    const landed = () => { setFlying(NONE); setHold(false); call("video.draft_landed"); };
    if (!hold) { landed(); return undefined; }
    const tiles = strip.tiles.map((t) => t && mediaUrl(t)), shots = Object.fromEntries(Object.entries(strip.pics).map(([k, p]) => [k, mediaUrl(p)]));
    return play({ stage: stage.current, list: root.current, scenes: strip.scenes, tiles, pics: shots, begin: setFlying, land: (key) => setFlying((f) => f.filter((k) => k !== key)), done: landed });
  }, []);
  const pics = (strip && strip.pics) || {};

  const decide = (r, choice) => {
    const same = keep[r.key] === choice;
    call("video.draft_keep", [r.key], same ? null : choice);
    if (!same && row && r.key === row.key) pick(nextOpen(list.length ? list : every, r.key, { ...keep, [r.key]: choice }));
  };
  const another = (r) => { pick(r.key); call("video.draft_another", r.key); };
  const keys = (e) => {
    if (!row || saving || e.ctrlKey || e.altKey || e.metaKey || /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName)) return;
    const k = e.key.toLowerCase();
    if (k === "k") decide(row, "keep"); else if (k === "d") decide(row, "drop"); else if (k === "a" && row.of > 1) another(row); else return;
    e.preventDefault();
  };
  const marks = (r) => html`<span class="fd-acts" onClick=${(e) => e.stopPropagation()}>
    <${Button} size="sm" icon="check" cls=${cx(keep[r.key] === "keep" && "fd-on")} title=${T.keep} onClick=${() => decide(r, "keep")}>Keep<//>
    <${Button} size="sm" kind="ghost" icon="x" cls=${cx(keep[r.key] === "drop" && "fd-off")} title=${T.drop} onClick=${() => decide(r, "drop")}>Drop<//></span>`;
  const match = (r) => { const s = (song ? (r.film ? FILM_SURE : SONG_SURE) : talk ? LINE_SURE : SURE)[r.sure] || SURE.weak; return html`<${Chip} sm kind=${s.kind} title=${s.title}>${s.label}<//>`; };
  const columns = song ? [
    { key: "name", label: "Music", width: "minmax(0,1.3fr)", render: (r) => html`<${Drawn} k=${r.key} seen=${seen}><span class="fd-name" ...${tip(r.key.slice(5))}>${r.name}</span><//>` },
    { key: "long", label: "Length", width: "80px", render: (r) => html`<span class="mono">${showTime(r.seconds)}</span>` },
    { key: "song", label: "From", width: "minmax(0,1fr)", render: (r) => html`<span class="fd-name">${r.song_name}</span>` },
    { key: "at", label: "Starts at", width: "80px", render: (r) => html`<span class="mono">${filmTime(r.start)}</span>` },
    { key: "sure", label: "Match", width: "74px", render: match },
    { key: "do", label: "", width: "176px", render: marks },
  ] : talk ? [
    { key: "words", label: "The game says", width: "minmax(0,1fr)", render: (r) => html`<${Drawn} k=${r.key} seen=${seen}><span class="fd-two"><span class="fd-name">${r.words}</span><span class="fd-name small muted" ...${tip(bare(r.key))}>${r.name}</span></span><//>` },
    { key: "film", label: "Your movie says", width: "minmax(0,1fr)", render: (r) => html`<span class="fd-two"><span class="fd-name" ...${tip(r.film_words)}>${r.film_words}</span><span class="small muted mono">${filmTime(r.start)}</span></span>` },
    { key: "voice", label: "Voice", width: "84px", render: (r) => html`<${Voice} v=${r.voice} />` },
    { key: "long", label: "Lengths", width: "112px", render: (r) => html`<span class="mono nw" ...${tip("The callout's length, and the line's.")}>${`${r.seconds.toFixed(1)} / ${(r.end - r.start).toFixed(1)} s`}</span>` },
    { key: "sure", label: "Match", width: "74px", render: match },
    { key: "do", label: "", width: "176px", render: marks },
  ] : [
    { key: "pics", label: "Game and movie", width: "188px", render: (r) => html`<span class="fd-stills"><${Still} path=${r.stock} at="0" k=${r.key} seen=${seen} />
      <${Still} path=${files[r.key]} at=${`${r.start}`} k=${r.key} movie pic=${pics[r.key]} hold=${flying.includes(r.key)} /></span>` },
    { key: "name", label: "Clip", width: "minmax(0,1fr)", render: (r) => html`<span class="fd-name" ...${tip(r.key)}>${r.name}</span>` },
    { key: "long", label: "Length", width: "80px", render: (r) => html`<span class="mono">${showTime(r.seconds)}</span>` },
    { key: "at", label: "In the movie", width: "96px", render: (r) => html`<span class="mono">${filmTime(r.start)}</span>` },
    { key: "sure", label: "Match", width: "74px", render: match },
    { key: "do", label: "", width: "176px", render: marks },
  ];
  const parts = [["clips", "Clips", rows], ["lines", "Callouts", lines], ["songs", "Music", songs]].filter((p) => p[2].length || p[0] === part)
    .map(([value, label, some]) => ({ value, label: `${label} ${some.length}` }));
  const finding = talk && finder && !!row;
  const kept = every.filter((r) => keep[r.key] === "keep").length;
  return html`<div class=${cx("fd-review", saving && "fd-busy")} ref=${root} onKeyDown=${keys}>
    ${row ? html`<div class=${cx("fd-top", hold && "fc-hold")}>
      ${hold ? html`<div class="fc-stage" aria-hidden="true"><b class="fc-cap">Cutting your movie into the game</b><div class="fc-play" ref=${stage}></div></div>` : null}
      <div class="fd-main">${song ? html`<${SongPair} key=${row.key} d=${d} row=${row} file=${files[row.key]} />`
        : talk ? html`<${LinePair} key=${row.key} row=${row} file=${files[row.key]} />`
        : html`<${ClipPair} key=${row.key} d=${d} row=${row} file=${files[row.key]} proxyFormat=${proxyFormat} loud=${loud} hold=${hold} />`}</div>
      <div class="fd-side2">
        <div class="fd-title" ...${tip(bare(row.key))}>${row.name}</div>
        <div class="row">${match(row)}${row.of > 1 && row.sure !== "own" ? html`<span class="small muted nw">${`${row.n + 1} of ${row.of}`}</span>` : null}</div>
        <div class="fd-big">
          <${Button} kind=${keep[row.key] === "keep" ? "" : "primary"} icon="check" cls=${cx(keep[row.key] === "keep" && "fd-on")} title=${T.keep} onClick=${() => decide(row, "keep")}>${keep[row.key] === "keep" ? "Kept" : "Keep"}<//>
          <${Button} icon="x" cls=${cx(keep[row.key] === "drop" && "fd-off")} title=${T.drop} onClick=${() => decide(row, "drop")}>${keep[row.key] === "drop" ? "Dropped" : "Drop"}<//>
          <${Button} icon="refresh" title=${T.another} disabled=${row.of < 2} onClick=${() => another(row)}>Another<//>
          ${song || talk ? null : html`<${Button} icon="edit" title=${T.change} onClick=${() => call("video.draft_change", row.key)}>Change…<//>`}
        </div>
        ${song || talk ? null : html`<${Check} checked=${loud} onChange=${setLoud} title=${T.loud} label="Sound" />`}
      </div></div>` : null}
    <div class="row fd-bar">
      ${parts.length > 1 ? html`<${Seg} value=${part} onChange=${setPart} options=${parts} />` : null}
      ${talk ? html`<${Button} size="sm" icon=${finding ? "undo" : "search"} title=${finding ? T.toList : T.finder} onClick=${() => setFinder(!finder)}>${finding ? "Back to the callouts" : "Find a line in the movie…"}<//>` : null}
      ${finding ? null : html`<${Seg} value=${show} options=${SHOW} onChange=${setShow} />`}
      ${finding ? null : html`<span class="field sm fd-find"><${Icon} name="search" /><input type="text" placeholder=${talk ? "Find in this list" : "Find a name"} aria-label=${talk ? "Find in this list" : "Find a name"} spellcheck="false" value=${find} onInput=${(e) => setFind(e.currentTarget.value)} /></span>`}
      <span class="grow"></span>
      <span class="small muted nw">${`${kept} of ${every.length} kept`}</span>
      ${finding ? null : html`<${Button} size="sm" title=${T.all} disabled=${!open.length} onClick=${() => call("video.draft_keep", open.map((r) => r.key), "keep")}>${`Keep these ${open.length}`}<//>`}
    </div>
    ${talk && d.warn ? html`<${Note} kind="warn">${d.warn}<//>` : null}
    ${song && d.music_warn ? html`<${Note} kind="warn">${d.music_warn}<//>` : null}
    ${finding ? html`<${Finder} d=${d} row=${row} files=${files} saving=${saving} />` : html`<${Table} cls="fd-tbl" marked columns=${columns} rows=${list} rowKey=${(r) => r.key} rowHeight=${song ? 40 : talk ? 48 : 60} selected=${row && row.key}
      onSelect=${(r) => pick(r.key)} onActivate=${(r) => decide(r, "keep")} rowClass=${(r) => (keep[r.key] === "drop" ? "fd-dropped" : "")}
      empty=${html`<div class="fd-none muted">Nothing here.</div>`} />
    <${Left} left=${left} part=${part} />`}
  </div>`;
}

// ---------------------------------------------------------------- the window
export function FilmDraftModal({ d, rows, songs, lines, left, keep, files, strip, proxyFormat }) {
  const [redo, setRedo] = useState(!!d.redo);
  const [want, setWant] = useState({ clips: d.clips !== false, lines: d.lines !== false, music: d.music !== false });
  const [err, setErr] = useState("");
  const [sure, setSure] = useState(false);          // "Start another draft" was pressed once
  const step = d.step, saving = step === "use", review = step === "review" || saving;
  const hide = () => call("video.draft_hide");
  useEffect(() => { setErr(""); setSure(false); }, [step, keep]);
  const go = async (what, ...args) => {
    setErr("");
    const got = await call(what, ...args);
    if (got !== true && got) setErr(got);
  };
  const kept = [["clips", rows], [(songs || []).some((r) => r.film) ? "music" : "songs", songs], ["lines", lines]].map(([what, some]) => [what, (some || []).filter((r) => keep[r.key] === "keep").length]).filter((k) => k[1]);
  const all = kept.reduce((n, k) => n + k[1], 0), use = `Use ${kept.length > 1 ? "what" : `the ${kept.length ? kept[0][0] : (rows || []).length ? "clips" : (lines || []).length ? "lines" : (songs || []).some((r) => r.film) ? "music" : "songs"}`} I kept: ${all}`;
  const film = d.film && ((want.clips && !d.no_film) || (want.lines && d.can_lines && !d.no_lines) || (want.music && d.can_music && !d.no_music));
  let footer;
  if (step === "work") {
    footer = html`<span class="grow"></span><${Button} onClick=${() => call("video.draft_cancel")}>Cancel<//>
      <${Button} kind="primary" title=${T.back} onClick=${hide}>Go on in the background<//>`;
  } else if (review) {
    footer = saving ? html`<span class="grow"><div class="row"><span class="small muted nw">${d.text}</span><${Progress} pct=${d.pct} /></div></span>
        <${Button} onClick=${() => call("video.draft_cancel")}>Stop<//>`
      : sure ? html`<span class="grow">Forget these proposals and what you kept?</span><${Button} onClick=${() => setSure(false)}>No<//>
        <${Button} kind="primary" onClick=${() => call("video.draft_restart")}>Start another draft<//>`
      : html`<${Button} kind="ghost" icon="refresh" title=${T.again} onClick=${() => setSure(true)}>Start another draft…<//>
        ${d.songs_back ? html`<${Button} kind="ghost" icon="undo" title=${T.songsBack} onClick=${() => call("video.draft_songs_back")}>${`Take the ${d.songs_back} back`}<//>` : null}
        <span class="grow">${d.made < d.of ? html`<div class="row"><span class="small muted nw">${`Making previews: ${d.made} of ${d.of}`}</span><${Progress} pct=${(100 * d.made) / d.of} /></div>` : null}</span>
        <${Button} onClick=${hide}>Close<//>
        <${Button} kind="primary" title=${T.use} disabled=${!all} onClick=${() => go("video.draft_use")}>${use}<//>`;
  } else {
    footer = html`<span class="grow"></span><${Button} onClick=${hide}>Cancel<//>
      <${Button} kind="primary" title=${T.start} disabled=${!film && !(d.songs || []).length} onClick=${() => go("video.draft_start", redo, want.clips, want.lines, want.music)}>Make the draft<//>`;
  }
  const error = err || d.error;
  return html`<${Modal} dock="film" title="Draft from a movie" icon="video" cls=${cx("fd-modal", review && "fd-full")} xwide sticky onClose=${hide} footer=${footer}>
    ${error ? html`<${Note} kind="err">${error}<//>` : null}
    ${d.note ? html`<${Note} kind="ok">${d.note}<//>` : null}
    ${step === "work" ? html`<div class="fd-work">${d.film && d.clips !== false ? html`<${FilmStrip} tiles=${(strip && strip.tiles) || NONE} pct=${d.pct} />` : null}
        <div class="row"><${Spinner} /><b class="grow">${d.text}</b><span class="mono">${`${d.pct}%`}</span></div>
        <${Progress} pct=${d.pct} />
        <div class="muted">${d.clips === false ? "" : "A whole movie takes 1 to 5 minutes. A few 4K movies take 20 minutes or more without a graphics card. "}You can close this window and go on with something else in PAD.</div></div>`
      : review ? html`<${Review} d=${d} rows=${rows || []} songs=${songs || []} lines=${lines || []} left=${left || []} keep=${keep} files=${files || {}} strip=${strip} proxyFormat=${proxyFormat} saving=${saving} />`
      : html`<${Pick} d=${d} redo=${redo} setRedo=${setRedo} want=${want} setWant=${setWant} />`}
  <//>`;
}
