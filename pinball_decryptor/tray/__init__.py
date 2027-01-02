"""PAD in the tray (PAD-2776): the phone page, the TV, stream and topper pages, the phone alerts, trophies, names, League
night and chat votes go on here while PAD's window is closed.

It is a small program of its own. It loads none of the tools that work on cards and never starts WSL. The few things a
phone asks of the machine itself (its buttons, its screen) run in a helper that ends when it is not needed
(``helper.py``). ``pages.py`` owns the pages, ``net.py`` stands in for the app's Network tab, ``icon.py`` is the icon."""

#: what starts it
FLAG, HELPER = "--pages-tray", "--pages-machine"
TITLE = "PAD Pages"
