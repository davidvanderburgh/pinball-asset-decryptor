# Stern updates on a card made with PAD

[← Back to the README](../../README.md)

Stern sends new game code over Insider Connected. Installing it writes
Stern's files over the card, and that removes the changes PAD made. This
page explains what PAD does about that, and how to install Stern's update
when you want it.

Holding an update back is for Spike 2 machines (Godzilla, for example).

## Getting Stern's update with PAD

**Is there a newer version for my machine?**

Open **My machines** and press **Check now**. A machine that is on is asked
which version it runs, and PAD reads which versions Stern has out. A machine
with a newer one shows **1.17 is out**. Tick **Check for new game code once a
day** to have it looked up daily.

This works on Spike 2 and Spike 3 machines, also when the machine was only
found on your network.

**How do I install it from PAD?**

Press **Get 1.17** and pick **Card image**. PAD downloads it from Stern and
checks it. Then press one of these:

- **Send to machine** puts it on the machine over your network. Settings,
  audits and high scores stay. PAD changes on that card are replaced.
- **Build / flash SD card** writes it to an SD card.
- **Update to 1.17** shows when the machine has a project. It puts your PAD
  changes onto the new version first.

**Can I install it with a USB stick instead?**

Yes, on a card without PAD changes. Press **Get 1.17**, pick **Update for a
USB stick** and choose the stick. Then start the update from the machine's
service menu.

**Does PAD download anything by itself?**

Not unless you ask it to. A download starts when you press **Get** or
**Update to**.

The one exception is **Build updates overnight** on My machines, off by
default. Tick it and leave PAD open at night: when newer code is out, PAD
downloads it, moves your changes onto it and builds the new card or update
file between 1:00 and 6:00. In the morning the machine's row says it is ready, and lists any
change that had no place in the new code. Nothing is sent to the machine until
you press **Use this build** and pick how to put it on.

## Leaving it alone

**My machine is set to install updates automatically. What happens when Stern sends an update?**

The machine downloads the update and keeps it. It does not install it, and
it does not restart. You see one notice on the screen, saying an update
is downloaded and waiting. The game then carries on as normal.

**Do I need to change the machine's update setting?**

No, not on a card written with this version of PAD. Any of the three
choices is safe.

**Will Insider Connected still work?**

Yes. Logging in, scores and downloads all work as before.
Only the install is held back.

**Why does PAD hold the install back?**

Stern's install replaces the game on the card with Stern's own. Everything
you changed with PAD in that game would be gone.

**Where can I see whether an update is waiting?**

In PAD, open **My machines**, pick the machine and open **Onboard Image
Information**. The **Stern update** box says which version is waiting and
what PAD did with it.

## Installing Stern's update anyway

**I want Stern's update. What is the best way?**

Use **Update to** on the machine's row in **My machines**. It puts your
PAD changes onto Stern's new version, so you get both. PAD downloads the new
version from Stern, or you pick a card image you have. Then send it to the
machine.

**I want Stern's own update, without my PAD changes. How?**

On the machine, open the service menu and press **INSTALL** on the Stern
update. The machine restarts and shows:

    UPDATE REPLACES
    PAD CHANGES
    PRESS INSTALL
    AGAIN TO CONFIRM

Press **INSTALL** a second time within 30 minutes. The machine restarts
and Stern's install runs.

You can also use a USB stick. Put Stern's update on it, with a file named
`stern-update-ok.txt` beside it. Then one press of **INSTALL**, or
switching on with the stick in, installs it.

**Will I be asked to confirm?**

Yes. The first press only asks. Nothing is installed until you press a
second time.

**I pressed INSTALL once by mistake. What now?**

Nothing. Leave it. After 30 minutes the first press no longer counts.

**I pressed INSTALL twice by mistake. Can I undo it?**

Not on the machine. Stern's game is now on the card. To get your PAD
changes back, write the card again from PAD, or send it from **My
machines**.

## What Stern's install changes

**What does it replace?**

The game program and its pictures, videos and sounds. Every change PAD
made to that game is gone.

**Do I lose my high scores?**

Normally no. The machine keeps high scores in a separate part of the card,
and Stern's update leaves that part alone. Even so, back up the card first
(**Save card as image** on the Select card tab).

**Do I lose my settings and audits?**

Normally no. They sit with the high scores and are kept the same way.
Settings PAD added to the service menu go away, because they come from
PAD's changes.

## Multi-boot cards

**My multi-boot card is playing a game I made with PAD, and the machine installs updates automatically. What happens?**

The same as on a single card. The update downloads and waits. It is not
installed, and the machine does not restart.

**My multi-boot card is playing Stern's own game, unchanged. Is that different?**

No. When PAD builds a multi-boot card, it turns off the automatic install
in every game on it, Stern's own games included. Nothing else in those
games changes.

**How do I install Stern's update on a multi-boot card?**

The same two ways: press **INSTALL** twice in the service menu, or use the
USB stick with `stern-update-ok.txt`.

**If Stern's update is installed on a multi-boot card, do I lose the boot menu?**

No, the menu stays. The update goes into the game that was running. On a
compact card, games share files, so the update changes every game that
shares them.

## Older cards

**My card was made with an older version of PAD. What happens?**

Most older cards refuse the install too. But the game keeps asking, and
the machine restarts about every 11 minutes while an update waits. A card
from the oldest versions of PAD does not refuse it at all, and Stern's
install runs.

To fix it, write the card again with this version of PAD. For a multi-boot
card, load it on the Multi-boot tab and write it again. Until then, set the machine's
update setting to **No auto download**.
