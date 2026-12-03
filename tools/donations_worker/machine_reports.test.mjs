// node --test machine_reports.test.mjs — PAD-1794: a machine's own crash
// reports, against a real SQLite database made by schema.sql (node:sqlite,
// the same stand-in for D1 as local_worker.mjs), so the SQL itself is tried.
import { test } from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import { DatabaseSync } from "node:sqlite";
import worker, { parseMachineBody, scrub } from "./worker.js";

const KEY = "a".repeat(64);
const OTHER = "b".repeat(64);
const MAKER_KEY = "c".repeat(64);
const sha = async (t) => [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(t)))]
  .map((b) => b.toString(16).padStart(2, "0")).join("");

function env() {
  const db = new DatabaseSync(":memory:");
  db.exec(fs.readFileSync(new URL("./schema.sql", import.meta.url), "utf8"));
  const DB = {
    prepare(sql) {
      const st = db.prepare(sql);
      let bound = [];
      const s = {
        bind(...a) { bound = a; return s; },
        async all() { return { results: st.all(...bound) }; },
        async first() { return st.get(...bound) || null; },
        async run() { return { meta: { changes: Number(st.run(...bound).changes) } }; },
      };
      return s;
    },
  };
  return { DB, db, APP_KEY: "app", ADMIN_KEY: "adm", IP_SALT: "s" };
}

async function call(e, method, path, { key = KEY, body, ip = "1.2.3.4", app = "app" } = {}) {
  const headers = { "X-PAD-Key": app, "CF-Connecting-IP": ip };
  if (key) headers.Authorization = "Bearer " + key;
  const r = await worker.fetch(new Request("http://w" + path, { method, headers, body }), e, { waitUntil() {} });
  return [r.status, await r.json()];
}

const CRASH = (at, maker = "") => [
  "@crash " + at + " crash-01.txt",
  ...(maker ? ["maker " + maker] : []),
  "signal: SIGSEGV",
  "mode: kaiju_rush (in the callback of kaiju_rush)",
  "log: wifi up 192.168.1.42 ssid=HomeNet",
  "@ a line of the record that starts with @",
].join("\n");
const BODY = (...recs) => ["pad-cloud 1", "game godzilla_le-1_16_0", ...recs].join("\n") + "\n";

test("a card posts its records and only its own PC reads them back", async () => {
  const e = env();
  let [st, got] = await call(e, "POST", "/v1/machine/reports",
    { body: BODY(CRASH(1764600000), "@hang 1764600100 hang\nhang: the game's tick has not run for 6 s",
      "@health 1764600200 daily\ns 1764600200 up=3600 load=40") });
  assert.equal(st, 201);
  assert.equal(got.added, 3);
  [st, got] = await call(e, "GET", "/v1/machine/reports");
  assert.equal(st, 200);
  assert.equal(got.keep_days, 30);
  assert.deepEqual(got.rows.map((r) => r.kind), ["health", "hang", "crash"]);
  const c = got.rows[2];
  assert.equal(c.game, "godzilla_le-1_16_0");
  assert.equal(c.mode, "kaiju_rush (in the callback of kaiju_rush)");
  assert.match(c.body, /^signal: SIGSEGV/);
  assert.match(c.body, /^@ a line of the record/m);           // " @" comes back as "@"
  assert.doesNotMatch(c.body, /192\.168|HomeNet/);              // scrubbed
  assert.equal(c.shared, 0);
  // the key is never stored, only its hash
  const raw = e.db.prepare("SELECT machine FROM machine_reports").all();
  assert.ok(raw.every((r) => r.machine === "" + raw[0].machine && !r.machine.includes("aaaa")));
  // another key sees nothing; no key, a bad key or no app key is refused
  [st, got] = await call(e, "GET", "/v1/machine/reports", { key: OTHER });
  assert.deepEqual([st, got.rows.length], [200, 0]);
  assert.equal((await call(e, "GET", "/v1/machine/reports", { key: "" }))[0], 401);
  assert.equal((await call(e, "GET", "/v1/machine/reports", { key: "xyz" }))[0], 401);
  assert.equal((await call(e, "POST", "/v1/machine/reports", { app: "no", body: BODY(CRASH(1)) }))[0], 403);
  // since: only what came after
  [st, got] = await call(e, "GET", "/v1/machine/reports?since=" + (Math.floor(Date.now() / 1000) + 5));
  assert.equal(got.rows.length, 0);
});

test("a record is stored once, however often the card sends it", async () => {
  const e = env();
  await call(e, "POST", "/v1/machine/reports", { body: BODY(CRASH(1764600000)) });
  const [, got] = await call(e, "POST", "/v1/machine/reports", { body: BODY(CRASH(1764600000), CRASH(1764600001)) });
  assert.equal(got.added, 1);
  assert.equal(e.db.prepare("SELECT COUNT(*) AS n FROM machine_reports").get().n, 2);
});

test("a maker reads only the crashes shared with them, with no sign of the machine", async () => {
  const e = env();
  const maker = (await sha(MAKER_KEY)).slice(0, 32);
  await call(e, "POST", "/v1/machine/reports", { body: BODY(CRASH(1764600000, maker), CRASH(1764600005),
    "@hang 1764600010 hang\nhang") });
  await call(e, "POST", "/v1/machine/reports", { key: OTHER, ip: "5.6.7.8", body: BODY(CRASH(1764600020, maker)) });
  let [st, got] = await call(e, "GET", "/v1/maker/reports", { key: MAKER_KEY });
  assert.equal(st, 200);
  assert.equal(got.rows.length, 2);
  for (const r of got.rows) {
    assert.deepEqual(Object.keys(r).sort(), ["at", "body", "game", "id", "kind", "mode", "name"]);
    assert.equal(r.kind, "crash");
  }
  // the owner sees which of theirs were shared
  [, got] = await call(e, "GET", "/v1/machine/reports");
  assert.deepEqual(got.rows.filter((r) => r.kind === "crash").map((r) => r.shared), [0, 1]);
  // a maker key that is a machine's key reads nothing as a maker
  [, got] = await call(e, "GET", "/v1/maker/reports", { key: KEY });
  assert.equal(got.rows.length, 0);
});

test("the limits: size, records, posts an hour for a card and for an address", async () => {
  const e = env();
  assert.equal((await call(e, "POST", "/v1/machine/reports", { body: "hello" }))[0], 400);
  assert.equal((await call(e, "POST", "/v1/machine/reports", { body: BODY("@nonsense 1 x") }))[0], 400);
  assert.equal((await call(e, "POST", "/v1/machine/reports", { body: BODY("x".repeat(70000)) }))[0], 413);
  const many = Array.from({ length: 21 }, (_, i) => CRASH(1764600000 + i)).join("\n");
  assert.equal((await call(e, "POST", "/v1/machine/reports", { body: BODY(many) }))[0], 400);
  for (let i = 0; i < 12; i++) {
    assert.equal((await call(e, "POST", "/v1/machine/reports", { body: BODY(CRASH(1764700000 + i)) }))[0], 201);
  }
  assert.equal((await call(e, "POST", "/v1/machine/reports", { body: BODY(CRASH(1764800000)) }))[0], 429);
  // an address making up keys is held too
  const e2 = env();
  let last = 0;
  for (let i = 0; i < 61; i++) {
    const key = i.toString(16).padStart(64, "0");
    [last] = await call(e2, "POST", "/v1/machine/reports", { key, body: BODY(CRASH(1764600000)) });
  }
  assert.equal(last, 429);
});

test("rows go after 30 days, and the owner can delete them all", async () => {
  const e = env();
  await call(e, "POST", "/v1/machine/reports", { body: BODY(CRASH(1764600000), CRASH(1764600001)) });
  e.db.prepare("UPDATE machine_reports SET received = received - 31 * 86400 WHERE at = 1764600000").run();
  let [, got] = await call(e, "GET", "/v1/machine/reports");
  assert.equal(got.rows.length, 1);
  await call(e, "POST", "/v1/machine/reports", { key: OTHER, body: BODY(CRASH(1764600000)) });
  [, got] = await call(e, "DELETE", "/v1/machine/reports");
  assert.equal(got.deleted, 1);
  assert.equal(e.db.prepare("SELECT COUNT(*) AS n FROM machine_reports").get().n, 1);   // the other card's
});

test("the scrub takes addresses, Wi-Fi, account ids and initials", () => {
  const out = scrub("ip 10.0.0.7 mac 00:1a:2b:3c:4d:5e\nssid=Home\npsk=secret\nuser 0123456789abcdef0123456789abcdef\n" +
                    "initials: DAV entered");
  assert.equal(out, "ip [address] mac [mac]\nuser [id]\ninitials: [initials] entered");
  const [got] = parseMachineBody(BODY(CRASH(5)));
  assert.equal(got.recs[0].name, "crash-01.txt");
});

test("a crash with no PAD mode in the game has no mode", async () => {
  const [got] = parseMachineBody("pad-cloud 1\ngame godzilla_le\n@crash 1764600000 crash-00.txt\n"
    + "mode: none (PAD's mode library is not in this game)\nsignal: 11 SIGSEGV\n");
  assert.equal(got.recs[0].mode, "");
  assert.match(got.recs[0].body, /^mode: none/m);                 // still in the record itself
});
