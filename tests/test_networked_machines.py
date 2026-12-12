"""The Networked machines tab (Simon, 2026-12-12): the machines on the network, what each one's SD card holds and a
mockup of its boot menu.  core/machine_survey.parse is fed the answer a real multi-boot card gave (Godzilla 1.16 +
Heisei + a TEST CARD entry on a 256 GB card), so no machine is needed."""

import os

from pinball_decryptor.core import machine_survey as ms

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

ANSWER = """@@game
godzilla_le/game
@@host
stern-spike2
@@spike
spike2
@@card
488685568
name=Stora
manfid=0x000003
oemid=0x2345
date=09/2025
type=SD
@@parts
1 8192 16384
2 24576 688128
3 712704 243363840
4 244076544 2
5 487446528 147454
6 487595008 1089534
7 244080640 243365888
@@disks
mmcblk2 63141888 SD
@@mounts
/dev/root / ext4 ro 0 0
/dev/mmcblk0p3 /games ext4 rw 0 0
/dev/mmcblk0p5 /data ext4 rw 0 0
/dev/mmcblk0p6 /dump ext4 rw 0 0
/dev/mmcblk2p1 /connectivity vfat rw 0 0
@@df
Filesystem           1K-blocks      Used Available Use% Mounted on
/dev/root               325011    155753    152055  51% /
/dev/mmcblk0p3       119670012  13805056 105848572  12% /games
/dev/mmcblk0p5           67295      2641     59494   4% /data
/dev/mmcblk0p6          519796      4756    476912   1% /dump
/dev/mmcblk2p1        30940992    818148  30122844   3% /connectivity
@@conf
# images.conf
image=/dev/mmcblk0p3|Godzilla Premium 1|16 Heisei Custom V2.3.2 Kaiju Edition|art0.png||
image=/dev/mmcblk0p7|vanilla 1|16 all rows|art1.png||
image=testcard|TEST CARD|test pictures, videos, scenes and sounds
default=0
timeout=15
back_hold=3
boot_menu=hidden
flip_guard=60
menu_rows=on
heading=SELECT GAME CODE
test_dir=/games/padtest
test_scene=test0.png|cac32730
test_sound=test1.wav|idx0000
test_layered=test3.mp4|Simon
theme=midnight
@@media
-rw-r--r--    1 root     root        371040 Dec  3 15:17 art0.png
-rw-r--r--    1 root     root        404797 Dec  3 15:17 art1.png
@@last
1
@@part 2
Filesystem volume name:   <none>
Block count:              344064
Free blocks:              169258
Block size:               1024
@@part 3
Filesystem volume name:   <none>
Block count:              30420480
Free blocks:              26466270
Block size:               4096
mount=/games
game=godzilla_le/game
13726816\t/games/godzilla_le
53704\t/games/padtest
452\t/games/spk
@@part 7
Filesystem volume name:   multi
Block count:              30420736
Free blocks:              28372109
Block size:               4096
mount=/run/pad-look-p7
game=godzilla_le/game
6091496\t/run/pad-look-p7/godzilla_le
368\t/run/pad-look-p7/spk
24\t/run/pad-look-p7/.pad_project
""".replace("\\t", "\t")

TEST = "@@test\n53704\t/games/padtest\n"


def facts():
    return ms.parse(ANSWER, TEST)


def test_the_machine_and_its_card():
    f = facts()
    assert f["game"] == "godzilla_le" and f["spike2"] and f["host"] == "stern-spike2"
    assert f["kind"] == "menu"
    assert f["card_bytes"] == 488685568 * 512
    assert ms.size_words(f["card_bytes"]) == "250 GB" and ms.label_size(f["card_bytes"]) == "256 GB"
    assert ms.card_maker(f["card"]["maker"]) == "SanDisk"
    assert f["running"] == 3 and f["last"] == 1


def test_partitions_their_use_and_folders():
    parts = {p["n"]: p for p in facts()["parts"]}
    assert sorted(parts) == [1, 2, 3, 4, 5, 6, 7]
    assert parts[2]["mount"] == "/" and parts[2]["label"] == ""      # /dev/root, "<none>"
    assert parts[3]["used"] == (30420480 - 26466270) * 4096
    assert parts[7]["label"] == "multi" and parts[7]["game"] == "godzilla_le"
    assert [f["name"] for f in parts[7]["folders"]] == ["godzilla_le", "spk", ".pad_project"]
    assert parts[5]["used"] == 2641 * 1024                           # from df: dumpe2fs had no answer
    assert parts[1]["used"] is None                                  # not a file system


def test_the_menu_items_and_the_space_each_takes():
    items = facts()["menu"]["items"]
    assert [i["kind"] for i in items] == ["game", "game", "testcard"]
    # the "|" splits a title exactly as the machine draws it
    assert items[0]["title"] == "Godzilla Premium 1" and items[0]["sub"].startswith("16 Heisei")
    # the games partition's own folders, without the TEST CARD's files kept on it
    assert items[0]["bytes"] == (13726816 + 452) * 1024 and items[0]["running"]
    assert items[1]["bytes"] == (6091496 + 368 + 24) * 1024 and items[1]["part"] == 7
    assert items[2]["bytes"] == 53704 * 1024 and len(items[2]["tests"]) == 3


def test_a_one_game_card_has_no_menu():
    text = ANSWER.split("@@conf")[0] + "@@media\n@@last\n"
    f = ms.parse(text)
    assert f["kind"] == "game" and f["menu"] is None


def test_a_test_card():
    text = ANSWER.replace("theme=midnight", "theme=midnight\ntestcard=on")
    assert ms.parse(text)["kind"] == "testcard"


def test_menu_words_say_the_settings_plainly():
    words = dict(ms.menu_words(facts()["menu"]["settings"]))
    assert words["Timeout"].startswith("15 s")
    assert "right flipper is held" in words["Shown"]
    assert "60 s" in words["Flipper hold"]
    assert dict(ms.menu_words({"timeout": "0"}))["Timeout"].startswith("None")
    assert "Flipper hold" not in dict(ms.menu_words({"boot_menu": "menu"}))


def test_survey_reads_only():
    """Nothing in what is sent to the machine writes: a mount is read-only with no journal replay, and is undone."""
    for script in (ms.SURVEY_SCRIPT, ms.PART_SCRIPT, ms.TEST_SCRIPT):
        for bad in ("rm ", "mv ", "dd ", "mkfs", "> /", "tee ", "remount", "rw,"):
            assert bad not in script, (bad, script)
    assert "-o ro,noload" in ms.PART_SCRIPT and "umount" in ms.PART_SCRIPT


def test_the_tab_view():
    from pinball_decryptor.webui.tabs import netmach
    v = netmach.view(facts(), "192.168.1.20")
    assert v["game"] == "Godzilla LE" and v["platform"] == "Stern Spike 2"
    assert v["card"]["size"] == "250 GB" and v["card"]["maker"] == "SanDisk"
    m = v["menu"]
    assert m["hl"] == 1                                   # the machine's last pick is highlighted
    assert [i["size"] for i in m["items"]] == ["14.1 GB", "6.2 GB", "55.0 MB"]
    assert m["colors"].get("background")                  # the card's theme, as the Multi-boot tab draws it


def test_the_tab_sits_below_write():
    from pinball_decryptor.webui.tabs import TABS
    keys = [t[0] for t in TABS]
    assert keys.index("netmach") == keys.index("write") + 1
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "window.py"), encoding="utf-8") as f:
        win = f.read()
    assert '"Networked Machines": _testcard_available(mfr),' in win


def test_its_temp_folder_is_named():
    from pinball_decryptor.core import pad_temp
    from pinball_decryptor.webui.tabs import netmach
    assert any(n.prefix == netmach.ART_ROOT for n in pad_temp.NAMES)
