# Accessibility

We want everyone who mods a pinball machine to be able to use Pinball Asset
Decryptor (PAD), whatever the way they see, hear or use a computer.

## Where it runs

The app is a web page in a native window: Edge WebView2 on Windows, WKWebView
on macOS and Qt WebEngine on Linux. Your system's screen reader, display
scaling and high-contrast settings reach it through that window.

## What works today

- **Keyboard:** controls can be reached with Tab, and the one with focus is
  outlined. Editors take Ctrl+Z to undo and Ctrl+Y to redo.
- **Reduced motion:** when your system asks for less motion, the app's
  animations are turned down.
- **Screen readers:** most icon-only buttons carry a text label, tabs say
  which one is open, and pop-up dialogs are announced as dialogs.
- **Look and size:** the ⚙ settings menu has a light or dark look (or follows
  your system), a zoom to make everything larger, and a choice of language.

## Known limits

- There is no high-contrast look of the app's own yet.
- The emulator windows, the playfield view and the image and video editors are
  visual. A screen reader can't describe what they show.
- Some steps happen on the machine itself, such as its operator menu. Those
  depend on the machine, not the app.

## Report a barrier

If something stops you using the app, tell us. Use **Report a problem** in the
app, open an [issue](https://github.com/davidvanderburgh/pinball-asset-decryptor/issues/new/choose)
with the **Accessibility barrier** form, or ask on the
[PAD Discord server](https://discord.gg/343hTHykka). Say what you were trying
to do and what assistive technology you use. Barriers are treated as bugs.
