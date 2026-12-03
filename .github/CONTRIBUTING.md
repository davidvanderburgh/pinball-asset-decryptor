# Contributing

Thanks for wanting to help. Pinball Asset Decryptor (PAD) is mostly built by
one maintainer, so the most useful help is a clear report of what went wrong
or what you would like to see.

## Report a bug

The fastest way is **Report a problem** in the app's top bar. It sends the
app's log and your card's details, and shows you exactly what goes first. The
app tells you when a release fixes it.

You can also [open an issue](https://github.com/davidvanderburgh/pinball-asset-decryptor/issues/new/choose).
Say which game and code version you used, what you did, what you expected,
and what happened instead.

Never attach a game image, update file or extracted assets to an issue. They
are the manufacturer's copyrighted work.

## Ask a question or share a mod

Join the [PAD Discord server](https://discord.gg/343hTHykka). It is the
quickest place to get help and to show off what you made.

## Suggest a feature or a new game

Open an issue with the **Feature request** form. For a new game, say which
manufacturer and code version, and where the update file comes from.

## Send a change

1. Open an issue first, so we can agree on the approach before you write it.
2. Fork the repository and make your change on a branch.
3. Run the app from source and the tests that cover your change. See
   [Development](../docs/development.md) for how.
4. Open a pull request. The template asks what changed and how you tested it.

Some rules that keep the app consistent:

- **Words in the app** (tooltips, help, dialogs, log lines) say plainly what a
  control does, for an operator standing at the machine.
  [CLAUDE.md](../.claude/CLAUDE.md) has the full style rules, with an example.
- **No user ever builds a dependency.** Any tool the app needs is pinned and
  shipped prebuilt.
- **No game code, audio, video or art** from any manufacturer goes in the
  repository.

By sending a pull request you agree that your change is released under the
project's [MIT License](../LICENSE).

## Code of conduct

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md).
