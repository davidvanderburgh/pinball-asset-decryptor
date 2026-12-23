# Mod library

The packs listed on PAD's Mod Pack tab. The app reads `index.json` from the `main` branch, so a pack is live as
soon as its change is merged, with no release. Owners' side: [docs/guide/mod-library.md](../docs/guide/mod-library.md).

- `index.json`: the list
- `packs/`: packs up to 5 MB. A bigger one is a file of the `mod-library` release.
- `previews/`: one picture for each pack or game, at most 640 pixels wide

## Before a pack is listed

Look at and listen to everything in it. A program can check only some of this.

- [ ] The author made it, or may share it, and agreed to the name shown.
- [ ] No clips, songs or pictures from films, shows, albums or other artists.
- [ ] Nothing taken from the manufacturer's card.
- [ ] No programs, scripts, compiled modes or whole games (checked by the script).
- [ ] It was built into a card and seen in the emulator on the game it names.
- [ ] The description says what it changes and anything it costs, such as Insider Connected scores.

## Add or update one

```
python scripts/mod_library.py add pack.zip --id my-pack --name "My pack" --author "Their name" \
    --maker stern --era spike2 --match jaws_pro --games "Jaws Pro" --about "What it changes." --preview shot.png
python scripts/mod_library.py check
```

`--match` is the start of the card's file name; leave it out for a pack that fits every game of the maker. The
script leaves out the name of the card and the history of the author's project. Give an update a higher
`--version`.

## List a custom game

`games` in `index.json` is the "Shared by creators" shelf of the Custom games page. A game is a title, a picture
and a link to its creator's own web page. No game is kept here, and no entry links to a download.

- [ ] Its creator asked for it to be listed.
- [ ] The page is public and is about that game.
- [ ] The picture and the text are fit for everyone.

Save the `.padgame` file from the creator's Discord post, then:

```
python scripts/mod_library.py add-game my-game.padgame
```

## Remove one

Delete its entry from `index.json` and its files, then merge. A pack in the release is deleted there too.
