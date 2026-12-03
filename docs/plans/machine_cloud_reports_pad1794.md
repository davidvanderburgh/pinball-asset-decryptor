# PAD-1794: the machine sends its own crash reports

Part of the machine-troubleshooting set. It builds on PAD-1787 (the flight recorder's crash records in
`/dump/pad_crashes`) and PAD-1790 (Game history in Machine care).

## What it is

When the app is closed, a crash stays on the machine until the app next finds it. With this feature on, the
machine posts its own crash records to PAD's server, and the app reads them when it starts.

- Off by default, and turned on per machine in Machine care ("Let the machine send its crash reports…"). The
  dialog says plainly what is sent.
- Sent: crash records, hang records (`hangs.log` blocks) and one health line a day (`/run/pad-health.now` `s`
  and `m` lines, plus `counts`). Nothing else.
- Readers: the owner's PC, by a key only that PC and the card hold. If the owner ticks "Share crashes with the
  mode's maker", the maker of the crashed mode can also read it, with no sign of which machine sent it.
- Storage: the existing Cloudflare worker (`tools/donations_worker`), D1 table `machine_reports`, kept 30 days.

## The card side: `resources/remote/pad-cloud.sh`

This is a POSIX sh script for the card's busybox 1.23.1 and openssl 1.0.2.

- Turning it on writes `/usr/local/bin/pad-cloud` (0755) and `pad-cloud.cfg` (0600: url, key, app key,
  share, optional ca), plus the boot link `/etc/rc5.d/S96padcloud`.
- At boot the script backgrounds itself and renices to 19. It waits 90 s, then checks once a minute. It never
  runs inside the game.
- A record is sent once it has been still for 10 s. At most 5 records go per post, at most one post every
  5 minutes. With no network, or a refusal from the server, it backs off quietly. What was sent is listed in
  `/dump/pad_cloud/sent`, and the last try in `/dump/pad_cloud/last`, which the app shows.
- Scrubbed before sending: Wi-Fi lines (ssid, psk, passwords, wpa_), IPv4 addresses, MAC addresses, 32-hex ids
  (Insider) and initials.
- HTTPS goes through `openssl s_client`, with `-verify_hostname` (or `-verify_ip`), `-verify_return_error` and
  the card's CA bundle. A certificate that is not for the server is refused.
- Maker sharing: the build writes `/usr/local/padmode/makers` (`<slug> <maker id>`). A crash whose `mode:`
  line names a listed mode carries `maker <id>` when share is on.
- Busybox limits: no `head -c` (use `dd`), no `nice`, no `setsid`, no `timeout`. A guard test pins these
  (`test_the_uploader_uses_only_what_the_cards_busybox_has`). The rig proof found the `head -c` case: the first
  run sent empty records.

## The server side: `tools/donations_worker/worker.js`

| Route | Who | What |
| --- | --- | --- |
| `POST /v1/machine/reports` | the card | text body: `pad-cloud 1`, `game <folder>`, then `@crash`/`@hang`/`@health` records |
| `GET /v1/machine/reports` | the owner's PC | its machine's rows, `since` |
| `DELETE /v1/machine/reports` | the owner's PC | all its rows (turning it off) |
| `GET /v1/maker/reports` | a maker's PC | crashes carrying its maker id, without the machine |

- Every route needs `X-PAD-Key` = the app key and `Authorization: Bearer <64 hex>`. Only `sha256(key)[:32]` is
  stored.
- Size limits apply per post and per record.
- Rate limits apply per key.
- Rows are pruned after 30 days.
- `mode: none (...)` (no PAD mode in the game) is stored as no mode.
- Migration for the live D1 database: `tools/donations_worker/migrate_pad1794.sql`.

## The app side

- `core/machine_cloud.py`: turn on or off, Send now, and the card's state. `fetch` merges new rows into the
  machine's `cloud.json` beside its Game history. Also the maker key (`pad_maker.key` beside settings, made
  only when the maker asks) and `maker_reports`.
- The fetch runs once per run, 90 s after start (`shellx_machines._cloud_pass`), and whenever Game history opens.
  There is no timer: a few requests a day per machine keep the worker well inside Cloudflare's free plan.
- UI: `static/js/core/machine_cloud.js` ("Sent by the machine", in My machines and the Network tab's Machine
  care). On the Modes tab: Save / load > "Crashes of the modes you share…".
- Saving modes to a file stamps `maker.id` into each of your own mode folders, so a shared mode's crashes find
  its maker.

## Proof (2026-12-02)

This ran on the rig: a hidden, muted Godzilla LE 1.16 run in PAD-Runtime slot 2, with no app running. The
uploader ran in the card root with the card's own busybox and openssl. The server was a local TLS
`local_worker.mjs` with a self-signed certificate for 172.24.0.1.

- Run A, uploads on: the crash test mode crashed the game. The uploader (nice 19) posted the record and got
  201. The app-side fetch read it with its full body. The packet capture shows TCP to the worker's port.
- Run B, uploads off (nothing of the uploader on the card): the same crash. The capture shows nothing to the
  worker. The only packets were the game's own UDP broadcast to port 1947, which run A had too.
- Rig gap found: slot roots hold empty plain files for `/dev/urandom` and `/dev/random`, so openssl cannot
  seed there. The proof bound the host's devices over them. A machine has real devices.

## Owed at release

- Deploy the worker.
- Run `wrangler d1 execute <db> --remote --file tools/donations_worker/migrate_pad1794.sql`.
