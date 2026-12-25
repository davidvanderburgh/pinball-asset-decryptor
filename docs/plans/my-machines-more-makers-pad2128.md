# My machines for the remaining makers (PAD-2128)

Spooky, American Pinball, Dutch Pinball, Chicago Gaming, Pinball Brothers and
Pedretti each register a machine kind (`machines.register_kind`) and, where
the maker has a page the app may read, a code source
(`code_watch.register_source`). The shared code is `core/machine_kinds.py`;
each maker's part is `plugins/<maker>/machine_info.py`, registered at the end
of its `manufacturer.py`.

## Where each maker's newest build is read (checked 2026-12-14, app UA)

| Maker | Page | What is read |
|---|---|---|
| Spooky | spookypinball.com/game-support/ | each `<h2>` game's download links: the build in the name, else the `/v1.19/` folder |
| American Pinball | americanpinball.com/support/updates/ | `<game>-gamecode_YY.MM.DD[letter].pkg` names |
| Dutch Pinball | dutchpinball.com/games/ + one page per game | `/tbl/` and `/bop2/software/<ver>/` links; AAIW's "AAIW v1.05 (Latest" words |
| Chicago Gaming | Freshdesk article 12000108289 "How do I update my game with the current code?" | each `<Game> v1.0.4` line |
| Pedretti | Freshdesk folder 101000449430 (TOTAN Software Updates) | "0.982 -> 0.992" article titles |
| Pinball Brothers | pinballbrothers.freshdesk.com, one folder per game (Predator: one article) | article titles, "Alien - Delta Game UPDATE 4.1.4" (PAD-2449; found 2026-12, the maker's own site had answered 403) |

Nothing is downloaded. Funhouse 2.0 has no check: Pedretti's public articles
ship the original Funhouse Remake code, not the fh2 kit PAD opens.

## Builds

* Dated builds (Spooky's 2026.10.30, a base image's date) and numbered ones
  (1.21) are two series and are never compared with each other
  (`machine_kinds.newer`). A file whose name carries no build (Spooky's
  `code_H78.pkg`) is listed but never compared.
* AP's trailing letter is a fourth number (26.07.27B = 26.7.27.2).
* Pedretti writes TOTAN builds as one decimal (0.97, 0.982, 0.992); the
  update's `version.json` reads `0.9.92`. Both become (0, fraction to 4
  places).
* "Stock": a file whose print matches the maker's own download (the `STOCK`
  tables, measured from the library files that match the page's names and
  sizes).
