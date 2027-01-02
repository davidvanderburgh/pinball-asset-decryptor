# Common problems

[← Back to the README](../../README.md)

What new users most often run into, and what to do. New to the app? Start
with [Getting started: your first mod](getting-started.md), or the app's own
**Getting started** page (in the top bar), which has a short
video of each common job and the first-day problems below it.

Not listed here? **Report a problem** (the flag in the top bar) sends the developer
what happened, with the app's log, after showing you exactly what goes.

## Installing and starting

| What you see | What to do |
|---|---|
| A red ✗ in the prerequisites row | Hover it for what is missing. On Windows, run **Install Prerequisites** from the Start Menu (or ⚙ > **Prerequisites** > **Install / repair prerequisites…**), then **Re-check prerequisites**. On Linux, **Install Missing**. |
| Ubuntu failed to install | Restart Windows with **Restart** (with Fast Startup on, *Shut down* doesn't count), then run **Install Prerequisites** again. Still missing? Install Ubuntu from the Microsoft Store, open it once, and run it again. |
| WSL2 is still missing after the restart | Click **Install Missing** again. It checks what the restart changed, switches on whatever is still off, and names the cause if Windows stops it. |
| Install Prerequisites reports a problem with Ubuntu, WSL or virtualization | See [If Install Prerequisites reports a problem](install.md#if-install-prerequisites-reports-a-problem): each message has its fix. |
| macOS won't open the app | The first launch needs **Open Anyway** in System Settings > Privacy & Security ([macOS](install.md#macos)). |
| Can't read the SD card in a reader | On Windows that needs Administrator. The app's own shortcuts start it that way; started some other way, close it and use the shortcut. |
| PAD stops responding | Pick ⚙ > **Refresh**, or press **F5** or **Ctrl+R** (**Cmd+R** on a Mac). Your project and your changes stay. If PAD itself is stuck, **Restart PAD** in the box closes it and opens it again. |
| The disk is filling up | ⚙ > **Manage disk space** shows what the app keeps and frees it ([Disk space](install.md#disk-space-windows)). |

## Picking and extracting

| What you see | What to do |
|---|---|
| **Not recognized** | Usually the wrong kind of file, a copy that hasn't finished, or another manufacturer's file (the badge under the box offers a one-click switch). Check the game is listed in [Supported manufacturers](manufacturers.md). |
| Replace tabs show a lock | They need an extract first: pick the card, then **Extract** into a project folder. |
| **"The source image has changed"** | The card image is no longer the file you extracted from. Re-extract, or **Dismiss** it for that image. |
| My edits are gone after extracting again | Extracting again into the same folder overwrites it (it asks first). Use one project folder per game version. |
| **⚠ not on this card** on a row | A file from another version's project or mod pack. **Port + build** on the Mod Pack tab carries mods over to a new version. |

## Replacing

| What you see | What to do |
|---|---|
| Can't find the sound I want | Set **Type** to **Music**, **Sound FX** or **Callouts**, search part of its name, or tick **Play sequentially** and listen down the list. |
| My song is cut short, or has silence at its end (Stern Spike 2) | Each replacement plays at its own length on a card built as an image. A Direct-SD write cuts or pads it to the original's length: build an image instead. |
| A replacement is too loud or too quiet | Use **Loudness for this clip** beside the Replacement player. Changing the file's own level does nothing by default: replacements are matched to the original's loudness. To change that for the whole build, use **Replacement loudness** in Advanced Audio Options. |
| Picks made, but nothing changed | Picks only reach the card on a build: press the build button on **Write**. Picks are kept in the project folder between sessions. |

## Building and the machine

| What you see | What to do |
|---|---|
| **A build that won't fit** (Stern Spike 2 and Spike 3) | It stops before writing anything and names the card size that would take it: pick that under **SD card size** on Write and use a bigger card ([SD card size](using-the-app.md#sd-card-size-stern-spike-2-and-spike-3)). |
| **Restart WSL** comes up during a Write or Extract (Windows) | WSL, the Linux part of Windows, did not start. **Yes** restarts it and the same job carries on. If it still does not start, restart Windows (Restart, not Shut down). |
| The app says **ERROR_NO_SYSTEM_RESOURCES** (Windows) | Windows could not find enough memory in one piece to start WSL. **Yes** starts WSL with fewer processor cores, set in `.wslconfig` in your user folder for everything you run in WSL. If that does not help, restart Windows (Restart, not Shut down). |
| **Update built, but some files are not on the card** | The box names the files and says why. Fix that and run the Write again before you use the card. |
| A feature says it **needs an image build, not a direct SD write** | Longer sounds, music modes, play in turn and the like need a full image build. Use **Build / flash SD card…** and build the image. |
| **GAME VALIDATION ERROR** on the machine | A card the app built passes the machine's checks; a file changed by hand on the card afterwards won't. Rebuild from the app, and send a **Report a problem** if it still shows. |
| **The Mac would not let go of the USB stick** while making an install stick (Jersey Jack) | Something on the Mac is using the stick: unplug it, wait a few seconds, plug it back in and try again. If it happens again, close any program or Finder window that is using the stick, or restart the Mac. The ISO is fine: open **Build / make USB install stick…**, untick **Build a fresh image** and pick the ISO. |
| **The USB stick failed partway** or **disconnected partway** while making an install stick (Jersey Jack) | The stick is probably worn out or faulty, or has a bad connection: plug it straight into the computer, not through a hub, and try again. If it fails again, use another stick. The ISO is fine: open **Build / make USB install stick…**, untick **Build a fresh image** and pick the ISO. |
| **STERN UPDATE NOT INSTALLED** on the machine (Stern) | A card built here does not install Stern updates by itself, so your work is not replaced. To install one anyway (Stern's game then replaces yours), press INSTALL twice in the service menu, or put a file named `stern-update-ok.txt` on the USB stick beside the update. See [Stern updates on a card made with PAD](stern-updates.md). |
| I want the stock game back | Put the original card back in, or flash your backup image (**Save card as image…** on Select card makes one, with **From SD card** picked). |

## Emulate

| What you see | What to do |
|---|---|
| An amber notice on the Emulate tab | Something this PC needs is missing. **Set up emulator…** installs it; **Check setup…** writes the full answer to the log. |
| The first **Start** takes minutes | It builds the game's Linux from your card once. Later starts take seconds. |
| Black game window, no window, black videos, or a stuck window | See [When something goes wrong](emulate.md#when-something-goes-wrong). |
