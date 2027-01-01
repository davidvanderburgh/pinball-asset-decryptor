# The Duel relay

Two machines on different networks cannot reach each other, so a duel over the internet goes through this: a Cloudflare
Worker with one Durable Object (a "room") for each duel code. It passes each machine's packets to the others with the same
code. It stores nothing and logs no scores. What the machine does is in `tools/spike2_emu/modes/sdk/duel_far.h`, and the
whole picture in `docs/plans/duel.md`.

It is a Worker of its own, so a bad deploy cannot touch the donations one. The free plan's daily limits are shared by the
whole account.

## Deploy

Needs the Cloudflare account and Node. From this folder:

```bash
npx wrangler login
npx wrangler deploy
```

It has no secrets and no database. The app's cards use `pad-duel.davidvanderburgh.workers.dev` port 80
(`plugins/stern/duel.py`, `RELAY`): the machine has no TLS, so plain HTTP must stay on. To check a deploy, this must answer
"Only a machine talks here." with status 426:

```bash
curl -i "http://pad-duel.davidvanderburgh.workers.dev/v1/duel/GDZ7K2MN?m=0123456789abcdef"
```

and this must say the relay works, from the repo's root:

```bash
python -m pinball_decryptor.duel_relay --check pad-duel.davidvanderburgh.workers.dev:80
```

## Limits (free plan)

100,000 requests and 13,000 GB-s a day, then errors until 00:00 UTC; the machines then say the relay is closed and try
again. An idle machine sends only WebSocket pings, which cost nothing. A 30 minute duel is about 225 GB-s and at most 7,200
messages.

## Test

```bash
node --test worker.test.mjs
```

## Without Cloudflare

`python -m pinball_decryptor.duel_relay` is the same relay for any computer both machines can reach.
