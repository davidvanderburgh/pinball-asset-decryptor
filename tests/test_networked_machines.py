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
    """Nothing in what is sent to the machine writes: a mount is read-only with no journal replay, and is undone.
    Spike 3's hidden games volume is mounted read-only, or mounted again and made a read-only bind at once (or let
    go), and unmounted; the only thing removed is PAD's own copy of the menu pictures in /tmp."""
    allowed = (ms.S3_TOP, "rm -rf %s" % ms.S3_LOOK_MEDIA)
    for script in (ms.SURVEY_SCRIPT, ms.PART_SCRIPT, ms.TEST_SCRIPT, ms.S3_GAMES_SCRIPT):
        for a in allowed:
            script = script.replace(a, "")
        for bad in ("rm ", "mv ", "dd ", "mkfs", "> /", "tee ", "remount", "rw,"):
            assert bad not in script, (bad, script)
    assert "-o ro,noload" in ms.PART_SCRIPT and "umount" in ms.PART_SCRIPT
    assert "mount -o ro $dev $G" in ms.S3_TOP
    assert "mount -o remount,bind,ro $G 2>/dev/null || { umount $G; false; }" in ms.S3_TOP
    for script in (ms.SURVEY_SCRIPT, ms.S3_GAMES_SCRIPT):
        assert '[ -n "$t" ] && { umount $G; rmdir $G; }' in script


def test_the_tab_view():
    from pinball_decryptor.webui import machine_card_view as netmach
    v = netmach.view(facts(), "192.168.1.20")
    assert v["game"] == "Godzilla (LE / Premium)" and v["platform"] == "Stern Spike 2"
    assert v["card"]["size"] == "250 GB" and v["card"]["maker"] == "SanDisk"
    m = v["menu"]
    assert m["hl"] == 1                                   # the machine's last pick is highlighted
    assert [i["size"] for i in m["items"]] == ["14.1 GB", "6.2 GB", "55.0 MB"]
    assert m["colors"].get("background")                  # the card's theme, as the Multi-boot tab draws it


def test_it_lives_on_my_machines_not_a_tab():
    """Simon (2026-12-13): "Remove the current side tab please and use the existing top tab" (My machines)."""
    from pinball_decryptor.webui.tabs import TABS
    assert "netmach" not in [t[0] for t in TABS]
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "window.py"), encoding="utf-8") as f:
        assert "Networked Machines" not in f.read()
    with open(os.path.join(ROOT, "pinball_decryptor", "webui", "static", "js", "shell.js"), encoding="utf-8") as f:
        shell = f.read()
    for piece in ("MachSlide", "StockMachines", "NetPanel", "CardLine"):
        assert piece in shell, piece
    from pinball_decryptor.webui.tabs.shell_extras import ShellExtras
    for rpc_name in ("machines_look", "machines_name_stock", "machines_not_a_machine", "machines_read_card"):
        assert hasattr(ShellExtras, rpc_name), rpc_name


def test_its_temp_folder_is_named():
    from pinball_decryptor.core import pad_temp
    from pinball_decryptor.webui import machine_card_view as netmach
    assert any(n.prefix == netmach.ART_ROOT for n in pad_temp.NAMES)


# ---- Simon (2026-12-13): telling the machines apart from everything else on the network -----------------------
from pinball_decryptor.core import net_look as nl  # noqa: E402


def test_makers_come_from_the_ieee_registry():
    assert nl.maker("80-3f-5d-26-63-5d") == "Winstars Technology Ltd"          # stock Spike 2 Wi-Fi
    assert nl.maker("08:BE:AC:4C:C9:FA").startswith("Edimax")                  # JJP Harry Potter
    assert nl.maker("98-fe-54-04-c8-95").startswith("Raspberry Pi")             # Stern Spike 3 (Fallout)
    assert nl.maker("f0-22-1d-84-13-60").startswith("Shenzhen Glazero")         # an MA-M block
    assert nl.maker("fe-c2-a1-65-fc-15") == "" and nl.private_mac("fe-c2-a1-65-fc-15")   # a phone's made-up one
    assert nl.short_maker("Ubiquiti Inc") == "Ubiquiti"
    assert nl.short_maker("Chengdu Meross Technology Co., Ltd.") == "Chengdu Meross"


def _dev(**kw):
    d = dict(address="192.168.1.9", mac="", maker="", name="", pad=False, ubnt={}, web=None, ports=[])
    d.update(kw)
    return d


def test_what_simons_network_showed():
    kind = lambda **kw: nl.classify(_dev(**kw))[:2]                    # noqa: E731
    assert kind(maker="Edimax Technology Co. Ltd.", name="HarryPotter-765323309") == ("jjp", "Harry Potter (JJP)")
    assert kind(maker="Winstars Technology Ltd") == ("stern2", "Stern Spike 2")
    assert kind(name="stern-spike2") == ("stern2", "Stern Spike 2")
    assert kind(name="SPI-NUK-429230") == ("stern3", "Stern Spike 3")
    assert kind(maker="Raspberry Pi (Trading) Ltd")[0] == "stern3?"
    # a Raspberry Pi that offers a service or names itself is somebody's gadget, not a stock Spike 3
    assert kind(maker="Raspberry Pi (Trading) Ltd", ports=[22])[0] == "other"
    assert kind(maker="Raspberry Pi (Trading) Ltd", name="octopi")[0] == "other"
    assert kind(pad=True, maker="Winstars Technology Ltd")[0] == "padcard"
    # dropbear alone is no longer a machine: Ubiquiti access points, a TP-Link device
    assert kind(maker="Ubiquiti Inc", ubnt={"model": "UFP-UAP-B", "hostname": "U6-LR"}) == ("other", "Ubiquiti U6-LR")
    assert kind(mac="b2-42-a1-7d-5c-01", web={"server": "TP-LINK HTTPD/1.0", "title": ""}) == ("other",
                                                                                                "TP-Link device")


def test_jjp_names():
    assert nl.jjp_title("HarryPotter-765323309") == ("Harry Potter", "765323309")
    assert nl.jjp_title("meross-mss110-f4f5") is None
    assert nl.jjp_title("Laptop-12345") is None


def test_router_facts(monkeypatch):
    monkeypatch.setattr(nl, "upnp", lambda ip: {})
    from pinball_decryptor.core import machine_scan
    monkeypatch.setattr(machine_scan, "prefixes", lambda: {"192.168.1.200": 24})
    r = nl.router_facts(_dev(address="192.168.1.1", mac="fc:ec:da:41:06:8d", maker="Ubiquiti Inc", ports=[22, 53, 443],
                             ubnt={"model": "ER-6P", "firmware": "EdgeRouter.ER-e300.v3.0.1.5862409.250924.1408",
                                   "hostname": "ubnt"}, web={"title": "EdgeOS", "server": ""}),
                        own=["192.168.1.200"], count=62)
    assert (r["maker"], r["model"], r["firmware"]) == ("Ubiquiti", "ER-6P", "EdgeOS v3.0.1")
    assert r["admin"] == "https://192.168.1.1/" and r["name"] == "" and r["devices"] == 62
    assert r["this_pc"] == "192.168.1.200 on 192.168.1.0/24"
    assert r["services"] == ["Remote login (SSH)", "Name lookups (DNS)", "Web page (secure)"]


def test_godzilla_is_said_as_le_or_premium():
    """Simon (2026-12-13): "The machine at .97 is actually a Premium" - one code serves both."""
    from pinball_decryptor.webui import machine_card_view as netmach
    assert netmach.game_title("godzilla_le") == "Godzilla (LE / Premium)"
    assert netmach.game_title("godzilla") != ""
    assert netmach.view(facts(), "192.168.1.20")["game"] == "Godzilla (LE / Premium)"


def test_the_maker_table_ships_with_the_installers():
    for name in ("build_linux.sh", "build_macos.sh"):
        with open(os.path.join(ROOT, "installer", name), encoding="utf-8") as f:
            text = f.read()
        assert '"$STAGE_DIR/pinball_decryptor:pinball_decryptor"' in text, name
        for mod in ("core.net_look", "core.machine_survey", "webui.shellx_netlook", "webui.machine_card_view"):
            assert "pinball_decryptor.%s" % mod in text, (name, mod)


def test_makers_are_whole_from_the_first_question(monkeypatch):
    """32 threads ask at once: none may see a half-read table (it named no maker for Simon's .164 and .165)."""
    import concurrent.futures
    monkeypatch.setattr(nl, "_oui", None)
    with concurrent.futures.ThreadPoolExecutor(32) as ex:
        got = list(ex.map(nl.maker, ["80-3f-5d-26-63-5d"] * 64))
    assert set(got) == {"Winstars Technology Ltd"}


# ---- the machines PAD can't read, on My machines (webui/shellx_netlook.stock_rows) -------------------------------
from pinball_decryptor.webui.shellx_netlook import stock_rows  # noqa: E402

FALLOUT = "98:fe:54:04:c8:95"
JAWS = "80:3f:5d:15:d7:47"


def _look(**over):
    devs = [
        dict(address="192.168.1.165", mac=FALLOUT, maker="Raspberry Pi (Trading) Ltd", name="", kind="stern3?",
             label="Possibly a Stern Spike 3", why="A Raspberry Pi that offers no service."),
        dict(address="192.168.1.187", mac=JAWS, maker="Winstars Technology Ltd", name="", kind="stern2",
             label="Stern Spike 2", why="Its Wi-Fi is made by Winstars."),
        dict(address="192.168.1.97", mac="90:de:80:bf:2c:89", maker="", name="stern-spike2", kind="padcard",
             label="PAD card", why=""),
        dict(address="192.168.1.5", mac="00:08:9b:ca:40:11", maker="ICP Electronics Inc.", name="HOMENAS",
             kind="other", label="HOMENAS", why=""),
    ]
    return devs


def test_naming_a_machine_confirms_it():
    """Simon (2026-12-13): "naming a machine yourself should mark it as Confirmed"."""
    rows, others, seen = stock_rows(_look(), {}, {FALLOUT: "Fallout LE"}, {}, known={"192.168.1.97"})
    by = {r["address"]: r for r in rows}
    assert by["192.168.1.165"]["title"] == "Fallout LE" and by["192.168.1.165"]["confirmed"]
    assert by["192.168.1.165"]["sure"]                      # a "possibly" the owner named is sure
    assert not by["192.168.1.187"]["confirmed"] and by["192.168.1.187"]["sure"]
    assert "192.168.1.97" not in by                         # a machine that lets this computer in is listed above
    assert [o["label"] for o in others] == ["HOMENAS"]
    assert set(seen) == {FALLOUT, JAWS}


def test_a_machine_missed_by_a_look_stays_listed():
    _rows, _others, seen = stock_rows(_look(), {}, {}, {})
    devs = [d for d in _look() if d["mac"] != JAWS]          # Jaws asleep this time
    rows, _o, _s = stock_rows(devs, seen, {}, {})
    jaws = next(r for r in rows if r["mac"] == JAWS)
    assert jaws["missing"] and jaws["label"] == "Stern Spike 2"


def test_a_better_reading_is_kept():
    first = _look()
    first[0].update(name="SPI-NUK-429230", kind="stern3", label="Stern Spike 3")
    _r, _o, seen = stock_rows(first, {}, {}, {})
    rows, _o, _s = stock_rows(_look(), seen, {}, {})         # this look only saw the Raspberry Pi
    assert next(r for r in rows if r["mac"] == FALLOUT)["label"] == "Stern Spike 3"


def test_not_a_machine_keeps_it_off_the_list():
    rows, others, seen = stock_rows(_look(), {}, {}, {FALLOUT: "2026-12-13"})
    assert FALLOUT not in {r["mac"] for r in rows}
    assert "192.168.1.165" in {o["address"] for o in others}
    assert FALLOUT not in seen


def test_machine_health_in_the_slide_out_and_a_new_view_waits_for_the_old_ones_stop():
    """Simon (2026-12-13): a Machine Health tab on the slide-out. Its view must not be killed by the stop of the one
    before it (the stop kills whatever the machine's pid file names)."""
    import pathlib
    web = pathlib.Path(ROOT) / "pinball_decryptor" / "webui"
    js = (web / "static" / "js" / "machines_extra.js").read_text(encoding="utf-8")
    assert 'call("network.open_health", "machine", true)' in js and 'call("network.close_health")' in js
    assert '["boot", "details", "health"]' in js
    net = (web / "tabs" / "network.py").read_text(encoding="utf-8")
    assert "self._health_stopping = th" in net and "stopping.join(25)" in net
    assert "health_inline=bool(inline)" in net
    assert "n.health_open && !n.health_inline" in (web / "static" / "js" / "tabs" / "network.js").read_text(encoding="utf-8")


# PAD-2147: a Spike 3 multi-boot card (Fallout LE 0.82 + Pokemon LE 0.88, Pokemon chosen) as the card's own busybox
# answered with its games volume mapped and img1 bound over /games (C:/tmp/PAD-2147/sv/proof.sh); the card and
# partition lines are a 64 GB Spike 3 card's, the dm lines a running machine's.
ANSWER_S3 = """@@game
pokemon_le/game
@@host
spike3
@@spike
spike3
@@card
124735488
name=SN64G
manfid=0x000003
oemid=0x5344
date=05/2025
type=SD
@@parts
1 1 131072
2 131073 1228800
3 1359873 49152
4 1409025 2
5 1409026 50331648
6 51740675 69206016
@@mounts
/dev/dm-0 / ext4 ro 0 0
/dev/mapper/data /data ext4 rw 0 0
/dev/mapper/connectivity /connectivity ext4 rw 0 0
/dev/mapper/games /games ext4 rw 0 0
/dev/mapper/games /games ext4 rw 0 0
@@df
Filesystem           1K-blocks      Used Available Use% Mounted on
/dev/dm-0               537544    234580    263540  47% /
/dev/mapper/data         20000      1200     17000   7% /data
/dev/mapper/connectivity
                      24000000    300000  22500000   2% /connectivity
/dev/mapper/games     33000000  16000000  15300000  52% /games
@@conf
@@media
@@last
@@dm
dm-0 rootfs mmcblk0p2
dm-1 data mmcblk0p3
dm-2 connectivity mmcblk0p5
dm-3 games mmcblk0p6
@@conf
image=img0|Fallout LE|0.82|art0.png||music.ogg
image=img1|Pokemon LE|0.88|art1.png||
default=0
timeout=10
media=/games/pad/media
@@media
total 8884
-rw-r--r--    1 root     root         40000 Dec 15 08:21 art0.png
-rw-r--r--    1 root     root         50000 Dec 15 08:21 art1.png
-rw-r--r--    1 root     root       9000000 Dec 15 08:21 music.ogg
@@mediadir
/tmp/pad-look-media
@@last
1
@@imgs
img0 fallout_le/game
img1 pokemon_le/game
@@part 6
Filesystem volume name:   <none>
Block count:              8650752
Free blocks:              4650752
Block size:               4096
@@part 6
mount=/games
game=pad/padselect.sh
16744\t/run/pad-look-games/pad
8\t/run/pad-look-games/spike3
@@imgsize
2948\t/run/pad-look-games/pad/img0
4900\t/run/pad-look-games/pad/img1
""".replace("\\t", "\t")


def test_a_spike3_machine_its_locked_partitions_and_menu():
    f = ms.parse(ANSWER_S3)
    assert f["platform"] == "spike3" and not f["spike2"] and f["game"] == "pokemon_le"
    by = {p["n"]: p for p in f["parts"]}
    assert by[6]["role"] == "Games" and by[6]["mount"] == "/games" and by[3]["mount"] == "/data"
    assert by[2]["mount"] == "/" and by[5]["role"] == "Connectivity"
    assert by[6]["free"] == 4650752 * 4096                  # the volume's own counts, read through its mapping
    assert [x["name"] for x in by[6]["folders"]] == ["pad", "spike3"]
    assert "multi-boot" in by[6]["folders"][0]["what"]     # the menu hook's link is not taken for a game
    assert f["running"] == 6 and f["kind"] == "menu" and f["media_dir"] == ms.S3_LOOK_MEDIA
    items = f["menu"]["items"]
    assert [(i["game"], i["bytes"], i["running"]) for i in items] == [
        ("fallout_le", 2948 * 1024, False), ("pokemon_le", 4900 * 1024, True)]
    assert items[0]["where"] == "the games partition (/games/pad/img0)"


def test_a_spike3_card_view():
    from pinball_decryptor.webui import machine_card_view as netmach
    v = netmach.view(ms.parse(ANSWER_S3), "192.168.1.30")
    assert v["platform"] == "Stern Spike 3"
    assert "free for games" in v["summary"] and ms.size_words(4650752 * 4096) in v["summary"]
    assert [i["size"] for i in v["menu"]["items"]] == ["3.0 MB", "5.0 MB"]


def test_a_spike3_survey_reads_each_volume_through_its_mapping():
    first = ANSWER_S3.split("@@part 6")[0]
    sent = []

    class Machine:
        def sh(self, script, check=False, timeout=None):
            sent.append(script)
            return 0, (ANSWER_S3[len(first):] if len(sent) == 2 else first if len(sent) == 1 else "")

    f = ms.survey(Machine())
    assert f["platform"] == "spike3" and len(f["menu"]["items"]) == 2
    assert "dev=/dev/dm-3" in sent[1] and "dev=/dev/dm-0" in sent[1] and "dev=/dev/mmcblk0p1" in sent[1]
    assert ms.S3_GAMES_SCRIPT in sent[1] and "if [ 0 = 1 ]" in sent[1] and "if [ 1 = 1 ]" not in sent[1]
