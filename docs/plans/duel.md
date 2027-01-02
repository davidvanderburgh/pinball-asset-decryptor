# Duel: two machines race the same game, live (PAD-2600)

Two Stern Spike 2 machines of one title, each with the DUEL row On. On one network no computer takes part. On two
networks they meet on a relay (PAD-2717, below).

## Where it lives

| Piece | File |
|---|---|
| The protocol: packet, pairing, states. No game facts in it, so another platform's runtime can include it | `tools/spike2_emu/modes/sdk/duel.h` |
| The Spike 2 adapter: score, ball, game over, the line and the panels (all shared with Race your best) | `tools/spike2_emu/modes/sdk/pad_mode_runtime.c`, "PAD-2600" |
| The row, the machine's name, `duel.cfg` | `pinball_decryptor/plugins/stern/duel.py` |
| The tick and the name | Network tab, Score feed page; the tick is also the Service menu tab's Duel row |

## On the network

One UDP packet of 96 bytes, port 28526. It is sent to the multicast group 239.255.80.68 and to 255.255.255.255 once a
second while a game is open to a rival, and straight to the rival every half second during a duel. Nothing is sent or
listened for while the row is Off. Without a duel code nothing leaves the local network: the multicast is sent with a time
to live of 1.

A packet carries the title's family, the machine's id for this power-up and its name, the game's number, its state,
ball and score, and the id and game of the rival it names.

## Over the internet (PAD-2717)

`duel.cfg` has `code <CODE>` and `relay <host> <port>`. `sdk/duel_far.h` then keeps one WebSocket to the relay,
`ws://<host>/v1/duel/<CODE>?m=<machine id>`, and sends the same 96-byte packets through it. The relay passes each packet to
the others with that code and does nothing else, so pairing, scores and the winner are `duel.h`'s as at home.

| | At home | Through the relay |
|---|---|---|
| Called | once a second, always | once a second on ball 1, and once when the state changes |
| The score told | every 0.5 s | every 0.5 s while it changes, else every 2 s |
| The rival is gone after | 10 s | 45 s |

- After 4 s without a word from a far rival the line on the screen says "NO LINE" with its last score.
- A dead line is found by a ping (2 s of silence in a game, then 4 s for the answer) and opened again, 1 to 4 s apart.
- A machine heard both ways is talked to at home.
- No TLS in the runtime: what goes through is a machine's name and its scores. The code is the only key to a room.
- An idle machine sends only a ping each 50 s. Cloudflare's free plan counts messages (100,000 requests a day for the
  account) and answers pings for nothing.
- Two relays with the same rules: `tools/duel_worker` (PAD's own, a Cloudflare Worker with a Durable Object a code) and
  `pinball_decryptor/duel_relay.py` (Python, to run anywhere). `tests/test_pad2717_duel_internet.py` checks they agree.
- A code never goes into a shared project or settings bundle (`project_bundle.CONNECTION_KEYS`). It is on the card.

## Pairing

1. A game is open from its first second until ball 2.
2. Each open machine picks the open rival with the lowest id and names it.
3. The duel is on when both name each other. A rival that does not name back in 2 seconds is left alone for 3.

Three machines give one duel and one machine that keeps waiting.

## The end

- Each machine sends its final score until the rival's packet says it holds it, so a lost packet cannot give two
  answers. Both work out the winner from the same two numbers.
- A machine that leaves (a second player, a reset, the row Off) stops naming the rival and says so six times.
- A machine that is silent for 10 seconds is gone. The duel then has no winner, and the other game carries on.

## The race in the app (PAD-2725)

- Every live post of a machine in a duel has a `duel` object: both machines' id, game, name, score, ball and whether the
  game is over, and the state. A `duel` event is posted when a duel starts or ends, and at most once a second when only
  the rival scored. See MODE_SDK.md.
- `core/duel_race.py` makes one race of the posts of one or both machines. A score only grows, so the higher of two is
  the right one. `/live/state` has the races in `duels`, the Network tab in `duel_race`.
- `static/js/core/duelrace.js` draws it, on the TV page and on the Duel card. It knows nothing of Stern: a platform whose
  posts have the same object gets the same race.
- Spike 2 is the only platform with Duel, so it is the only one with the race (PAD-2806). A platform that gets Duel must
  also send the `duel` object and list it in its feed's fields. `tests/test_pad2806_duel_race_parity.py` fails until it does.

## Another platform

It needs a socket, a clock, the score, the ball, game over, the number of players, and a way to draw one line and one
panel. `duel.h` holds the rest; `tests/test_pad2600_duel.py` runs it on a pretend network with loss and repeats.
