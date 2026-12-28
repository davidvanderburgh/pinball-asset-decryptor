"""PAD-2189: on a Mac the emulator's picture opens in Screen Sharing, which
refuses vnc://localhost:5900 as "your own screen" (5900 is macOS's own Screen
Sharing port). The boxes publish their VNC on other host ports, and the
Emulate tab opens the same port the box script publishes."""
import os
import re

from pinball_decryptor.webui import emulate_spooky_core as spooky
from pinball_decryptor.webui import macbox
from pinball_decryptor.webui.tabs import emulate

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


def _default_port(text, var):
    m = re.search(r"^PORT=\$\{%s:-(\d+)\}" % var, text, re.M)
    assert m, var
    return int(m.group(1))


def _url_port(url):
    return int(re.search(r"localhost:(\d+)$", url).group(1))


def test_the_stern_box_is_not_on_the_macs_own_screen_sharing_port():
    box = _read("tools", "spike2_emu", "docker", "padbox.sh")
    port = _default_port(box, "PAD_VNC_PORT")
    assert port != 5900
    assert _url_port(emulate.STERN_BOX_VNC_URL) == port
    # the Spike 2 run and the Spike 3 run both publish $PORT, not a literal
    assert box.count('-p "127.0.0.1:$PORT:5900"') == 2
    assert "127.0.0.1:5900:" not in box


def test_the_spooky_box_has_its_own_port_too():
    box = _read("tools", "spooky_emu", "docker", "spkbox.sh")
    port = _default_port(box, "PAD_SPK_VNC_PORT")
    assert port != 5900 and _url_port(spooky.BOX_VNC_URL) == port
    assert port != _url_port(emulate.STERN_BOX_VNC_URL)


def test_the_other_makers_boxes_have_ports_of_their_own():
    """PAD-2501.  test_rigbox.py: these are the ports rigbox.sh publishes."""
    ports = [_url_port(macbox.vnc_url(m)) for m in macbox.VNC_PORTS]
    others = {5900, _url_port(emulate.STERN_BOX_VNC_URL),
              _url_port(spooky.BOX_VNC_URL)}
    assert len(set(ports)) == len(ports) == 8 and not others & set(ports)


def test_the_app_opens_no_vnc_url_on_port_5900():
    for d, _, files in os.walk(os.path.join(ROOT, "pinball_decryptor")):
        for f in files:
            if f.endswith(".py"):
                with open(os.path.join(d, f), encoding="utf-8") as fh:
                    assert "localhost:5900\"" not in fh.read(), f
