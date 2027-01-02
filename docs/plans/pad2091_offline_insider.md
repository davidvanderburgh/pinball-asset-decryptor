# PAD-2091: Insider Connected on the machine, with no Stern server

Report (PokeyCat, Discord): Stern IC games that track progression (D&D, Venom, Pokemon, John Wick) should keep it with
no connection to Stern's servers, so play is preserved when the servers shut down and works with no internet; and
achievements in every game, offline.

## How the stock machine does it (desk, D&D LE 1.11.0)

Two processes. The game (its "netgame" part, `net_connection.cpp` / `net_manager.cpp`) does everything Insider on the
machine: logins, the start menu's Insider boxes and Home Team roster, progression, and the achievement awards
themselves. `conagent` (`/games/<title>/conagent`, started by `/etc/init.d/conagent_monitor`, restarted within 1 s when
it exits) is a relay: it takes the game's requests over a local socket, does the HTTPS to Stern, and hands the server's
JSON body back untouched. So a stand-in for `conagent` that answers from a store on the card gives the unmodified game
its whole Insider side offline.

### The link (libagent 1.0.16, protocol 6; the same code on both sides)

- The game listens on the abstract unix socket `"\0/usr/local/spike/agent.uds"` (SOCK_STREAM, addrlen 30: the name's
  trailing NUL counted). The agent connects, retrying every second. One client at a time; the handshake re-runs on
  every connect.
- Frame: `"CaPM"` (u32 0x4D506143 LE), u32 body length (max 0x40000), u8 type, u8 id; then the body. Little-endian
  packed fields; `str` = u32 length + bytes, no NUL; `uuid16` = 16 raw bytes.
- Stop-and-wait: data ids 1..255 wrapping to 1; each data message (type >= 4) is ACKed (type 1, same id) or NACKed (2);
  the next goes out only after the ACK. A RESET (3) is answered by ACK id 0 and both counters restart at 1.
- Handshake: agent VERSION(4){u16 6} -> game VERSION{u16 picked}; the game sends CONFIG_SECURITY(6) / NETWORK(7) /
  TITLE(8) [/ DIAGNOSTICS(9)], each answered by CONFIG_ACCEPT(10){u32 config_type, u32 still-needed mask} (start mask
  0x0E; never CONFIG_DENY: the game gives up); then COMMS_ENABLE(12) is answered by SYSTEM_STATUS(15){u32 kind 1, u32
  status 0x2F, str game_auth JSON}. TITLE carries the machine uuid16, then serial, configuration, code package, code
  version, title id, model and an unused str.
- Requests: GAME_TO_SERVER_POST(41){u64 req, str endpoint, str JSON}, GAME_TO_SERVER_GET(42){u64 req, u8 cap, u8 n, str
  endpoint, n x {u8 type, str name}, u64 bool bits, values}, PLAYER_AUTHENTICATE(23){uuid16}, GAME_ACHIEVEMENT_QUERY(28)
  {u8 beta}. Every answer is SERVER_RESPONSE(22){u64 req (0 for auth/achievements), u32 http, u16 kind (2 auth, 7
  achievements, 8 POST, 9 GET), u8 has_body, u8 result (0 ok), str endpoint, str JSON}.

### What the game reads (the stand-in's replies)

- **Machine status** (SYSTEM_STATUS JSON): `machine` with `game_model.number` this game's; `team` = the Home Team's
  user uuids (the game then authenticates each one).
- **Login** (`player_auth`): `success` and `authorized` true and a `user` with `profile.user_uuid`, `first_name` /
  `username` / `profile.initials` (the names shown), `profile.account_hash` (keys the D&D saves: never changes for a
  person), `achievements` (earned ones `completed: true`), `persistent_player_data` + `property_checksum` (progression
  loaded at login). The game only asks for RFC 4122 v4 uuids.
- **Progression**: POST `/api/v2/game/player_properties` (the player's property lists and checksum; reply echoes them
  with `success`), GET of the same on demand (404 = nothing yet); D&D's characters through `/api/v1/game/data_store`
  `{key, payload, checksum}` and `data_retrieve` `{key}` -> `{"<key>": payload}`, keys `DND-<account_hash>-GSnn`.
- **Achievements**: the game awards them itself (event 0x7d in the game-events stream, the NEW INSIDER ACHIEVEMENT!
  overlay) but only from the descriptor list the server sends: no list, no achievements. Each descriptor names one of
  the game's own objectives (`OB_*`) or properties, so the list is PAD's own, built from the program.
- **Sessions**: `session_start` needs a non-zero `session_id`; update/end/game_events/high scores/audits only need
  200 `{}`.
- **Avatars** (Pokemon, Spike 3): each player's `avatar_url` is fetched through the agent, FILE_TRANSFER_REQUEST (33: u64 id, u64, u32 x3, url, local path `/connectivity/cache/Connectivity/Avatars/<url name>`), and the player stays a loading spinner on the Home Team screen until a FILE_TRANSFER_STATUS (34: u64 id, bytes, u64 x2, u32 x5, url, path) comes back. The 4th u32 is the state: 5 done, 0-2 or 6-7 failed. An empty url is never fetched and spins for good, so padagent names a loopback link and answers it failed at once: the game's own default avatar.
- **The emulator** never runs the card's init scripts: `s3run.sh` (Spike 3) and `run_game.sh` (Spike 2) start the card's padagent themselves when its `conagent_monitor` carries the hook (PokeyCat: no Home Team on the emulator before that). A stored Home Team setting of 0 in an emulator slot still outranks the card's default.

## Plan

1. **`padagent`** (C, ARM32 static, `tools/spike2_emu/insider/`): the link, the handshake, every request answered;
   the store under `/dump/pad_insider/` on the card's data partition (users, Home Team, property lists, saves, earned
   achievements), written whole and renamed over.
2. **The card**: a Play options tick, *Offline Insider*; on, the card's `conagent` link runs `padagent` instead of
   Stern's agent (Stern's stays on the card for a card written without it). The tick's Home Team box: player names;
   each gets a stable v4 uuid kept in the project, so the left flipper's Home Team roster logs them in. A scanned
   Insider QR code of anyone else logs in too, under the initials on the card.
3. **Achievements**: per program, a descriptor list made from its objectives and properties at Write time.
4. **Proof (emulator)**: D&D LE on the rig with `padagent` as a side process in the slot: a Home Team login, a game,
   a power cycle, the progression and the earned achievements back. Then the other progression titles (Venom, John
   Wick, Jaws, Pokemon on Spike 3 with an aarch64 build).

## Decisions

- **Stand-in agent, not hooks in the game**: the protocol is the same on every Spike 2 program (libagent), so one
  program serves every title and build with no per-build port.
- **Offline replaces online on that card**: while the tick is on, nothing reaches Stern (scores, achievements,
  progression stay on the machine).
- **PAD's own achievement list** from the game's objective and property names, no Stern text or icons.
- **Awards during the game (PAD-2839)**: a game checks an achievement as its counter moves only when bit 0 of the
  counter's flags is set. The build sets it in the program for every counter on the list, and off puts the stock flags back.
- **Pictures (PAD-2839)**: PAD's own star, medal, cup and crown, on the card beside padagent, which puts them in the
  game's picture folder when the game asks for one.
- **Title code (PAD-2839)**: the game drops saved progress sent under another title's code, and asks for it at boot, before
  any session names the title. The build reads the code from the program and writes it in padinsider.cfg (`title POK`).
