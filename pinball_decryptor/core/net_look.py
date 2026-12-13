"""What is on the home network: each device's maker, the name it announces and, where it can be told, whether it is
a pinball machine; and what the router is (the Networked machines tab, Simon 2026-12-13).

Simon: "See if you can improve the guessing method" - the scan called every device with a dropbear SSH server a
pinball machine card, and Ubiquiti access points, a TP-Link device and a door intercom run dropbear too.  A stock
Stern or JJP card offers no service at all, so a machine that does not let this computer in is told by what it says
about itself and by the maker of its network card:

* a name it announces over mDNS: "stern-spike2" (a Stern Spike 2 card), "HarryPotter-765323309" (a JJP machine:
  its title and serial number), PAD's own ``_pad-machine`` service (a PAD card);
* its network card's maker, from the IEEE registry (``resources/net/oui.txt.gz``, tools/make_oui_table.py): a Stern
  Spike 2 card's Wi-Fi is Winstars, a JJP's Edimax.  A Stern Spike 3 is a Raspberry Pi - so is many another gadget,
  so a Raspberry Pi is only ever "possibly" one;
* Ubiquiti's discovery reply (model and firmware, no login), a web page's server name or title.

Simon's network on 2026-12-13 is where each rule was seen: two stock Spike 2 machines on Winstars (one named
stern-spike2 to the router), Harry Potter CE on Edimax announcing HarryPotter-<serial>, Fallout (Spike 3) on a
Raspberry Pi named SPI-NUK-<serial> to the router.  Nothing here logs in or changes anything; every probe is a
question any device on the network may ask.
"""

import concurrent.futures
import gzip
import ipaddress
import os
import re
import socket
import ssl
import struct
import subprocess
import sys
import threading
import time

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
OUI_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "resources", "net", "oui.txt.gz")
_oui = None
_oui_lock = threading.Lock()

#: what a network card's maker says about the device (substring of the IEEE name, lower case)
MACHINE_MAKERS = (
    ("winstars", "stern2"),
    ("edimax", "jjp"),
    ("raspberry pi", "stern3?"),
)

#: JJP titles as their machines name themselves (``HarryPotter-765323309``)
JJP_TITLES = {
    "harrypotter": "Harry Potter", "pirates": "Pirates of the Caribbean", "willywonka": "Willy Wonka",
    "gunsnroses": "Guns N' Roses", "eltonjohn": "Elton John", "toystory": "Toy Story 4", "avatar": "Avatar",
    "dialedin": "Dialed In", "hobbit": "The Hobbit", "wizardofoz": "The Wizard of Oz",
}

KIND_WORDS = {
    "pad": "PAD card",
    "padcard": "PAD card (not for this computer)",
    "stern2": "Stern Spike 2",
    "stern3": "Stern Spike 3",
    "stern3?": "Possibly a Stern Spike 3",
    "jjp": "Jersey Jack Pinball",
}


# ---- makers ------------------------------------------------------------------------------------------------------
def _table():
    """The maker table, read once.  Built aside and published whole, under a lock: :func:`look` asks from 32
    threads at once, and a half-read table named no maker for the first devices (Simon's .164 and .165)."""
    global _oui
    with _oui_lock:
        if _oui is None:
            got = {}
            try:
                with gzip.open(OUI_FILE, "rt", encoding="utf-8") as f:
                    for line in f:
                        k, _sep, v = line.rstrip("\n").partition("\t")
                        if k:
                            got[k] = v
            except OSError:
                pass
            _oui = got
    return _oui


def private_mac(mac):
    """A phone or computer's made-up address (the locally administered bit): its maker cannot be told."""
    try:
        return bool(int(norm_mac(mac)[1], 16) & 2)
    except (ValueError, IndexError):
        return False


def norm_mac(mac):
    """``80-3f-5d-26-63-5d`` / ``80:3F:5D:...`` -> ``803F5D26635D``; ``""`` when it isn't one."""
    h = re.sub(r"[^0-9A-Fa-f]", "", mac or "").upper()
    return h if len(h) == 12 else ""


def maker(mac):
    """The maker of the network card with address *mac* (the longest registered prefix), ``""`` when unknown."""
    h = norm_mac(mac)
    if not h or private_mac(h):
        return ""
    t = _table()
    for n in (9, 7, 6):
        if h[:n] in t:
            return t[h[:n]]
    return ""


def short_maker(name):
    """``"Ubiquiti Inc"`` -> ``"Ubiquiti"``, ``"Chengdu Meross Technology Co., Ltd."`` -> ``"Chengdu Meross"``."""
    name = re.sub(r"[,.]?\s*(Co\.?,?\s*)?(Ltd|Limited|Inc|Incorporated|Corporation|Corp|GmbH|LLC|AB|S\.?A\.?)\.?\s*$",
                  "", (name or "").strip(), flags=re.I)
    name = re.sub(r"\s+(Technology|Technologies|Electronics|Networks|Systems|Trading|International)\b.*$", "",
                  name, flags=re.I)
    return re.sub(r"[\s,.(]+$", "", name).strip() or (name or "")


# ---- the network --------------------------------------------------------------------------------------------------
def arp_table():
    """``{address: mac}`` of every device this computer has lately talked to (the neighbour table)."""
    out = {}
    cmds = (["arp", "-a"],) if sys.platform in ("win32", "darwin") else (["ip", "neigh"], ["arp", "-an"])
    for cmd in cmds:
        try:
            text = subprocess.run(cmd, capture_output=True, text=True, timeout=5, creationflags=_NO_WINDOW).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for ip, mac in re.findall(r"\(?(\d+\.\d+\.\d+\.\d+)\)?\s+(?:at\s+|dev \S+ lladdr\s+)?"
                                  r"([0-9a-fA-F]{1,2}(?:[-:][0-9a-fA-F]{1,2}){5})", text):
            m = ":".join(p.zfill(2) for p in re.split(r"[-:]", mac.lower()))
            if m.startswith(("ff:ff:ff", "01:00:5e", "33:33")) or m == "00:00:00:00:00:00":
                continue
            try:
                a = ipaddress.IPv4Address(ip)
            except ValueError:
                continue
            if a.is_multicast or str(a).endswith(".255"):
                continue
            out.setdefault(ip, m)
        if out:
            break
    return out


def gateway():
    """This computer's default router, ``""`` when the system won't say."""
    try:
        if sys.platform == "win32":
            text = subprocess.run(["route", "print", "-4", "0.0.0.0"], capture_output=True, text=True, timeout=5,
                                  creationflags=_NO_WINDOW).stdout
            m = re.search(r"^\s*0\.0\.0\.0\s+0\.0\.0\.0\s+(\d+\.\d+\.\d+\.\d+)", text, re.M)
        elif sys.platform == "darwin":
            text = subprocess.run(["route", "-n", "get", "default"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r"gateway:\s*(\d+\.\d+\.\d+\.\d+)", text)
        else:
            text = subprocess.run(["ip", "route", "show", "default"], capture_output=True, text=True, timeout=5).stdout
            m = re.search(r"default via (\d+\.\d+\.\d+\.\d+)", text)
        return m.group(1) if m else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _dns_name(name):
    return b"".join(bytes([len(p)]) + p.encode("ascii", "replace") for p in name.split(".") if p) + b"\0"


def mdns_name(ip, timeout=1.2):
    """The name *ip* gives itself over mDNS (``stern-spike2``, ``HarryPotter-765323309``), asked of it directly;
    ``""`` when it says none."""
    rev = ".".join(reversed(ip.split("."))) + ".in-addr.arpa"
    q = struct.pack(">HHHHHH", 0, 0, 1, 0, 0, 0) + _dns_name(rev) + struct.pack(">HH", 12, 1)
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(timeout)
    try:
        s.sendto(q, (ip, 5353))
        d, _a = s.recvfrom(4000)
    except OSError:
        return ""
    finally:
        s.close()
    got = re.findall(rb"[\x01-\x3f]([A-Za-z0-9][A-Za-z0-9_-]{2,62})\x05local\x00", d)
    return got[-1].decode("ascii", "replace") if got else ""


#: Ubiquiti's discovery (UDP 10001): tag -> field
_UBNT = {0x03: "firmware", 0x0b: "hostname", 0x0c: "model_short", 0x14: "model", 0x15: "model"}


def ubiquiti(timeout=2.0, bind=None, also=()):
    """``{address: {'model', 'firmware', 'hostname'}}`` from every Ubiquiti device that answers its discovery.
    Sent from this computer's home address (*bind*; a broadcast from any address can leave by another adapter -
    WSL's - and find nothing), twice, and straight to *also* (the router)."""
    if bind is None:
        own = _own_addresses()
        bind = str(own[0]) if own else ""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    out = {}
    try:
        s.bind((bind, 0))
        s.settimeout(0.3)
        targets = ["255.255.255.255"] + list(also)
        if bind:
            targets.append(str(ipaddress.IPv4Network("%s/24" % bind, strict=False).broadcast_address))
        for _round in range(2):
            for t in targets:
                try:
                    s.sendto(b"\x01\x00\x00\x00", (t, 10001))
                except OSError:
                    pass
        end = time.time() + timeout
        while time.time() < end:
            try:
                d, a = s.recvfrom(4000)
            except OSError:
                continue
            if len(d) < 4 or a[0] in out:
                continue
            rec, i = {}, 4
            while i + 3 <= len(d):
                typ, ln = d[i], struct.unpack(">H", d[i + 1:i + 3])[0]
                v = d[i + 3:i + 3 + ln]
                i += 3 + ln
                k = _UBNT.get(typ)
                if k and k not in rec:
                    rec[k] = v.decode("utf-8", "replace").strip()
            if rec.get("model_short") and not rec.get("model"):
                rec["model"] = rec["model_short"]
            out[a[0]] = rec
    except OSError:
        pass
    finally:
        s.close()
    return out


def web(ip, port, tls=False, timeout=2.0):
    """``{'server', 'title', 'status'}`` of the web page at *ip*:*port* (its front page only), or None."""
    try:
        s = socket.create_connection((ip, port), timeout=timeout)
    except OSError:
        return None
    try:
        if tls:
            ctx = ssl.create_default_context()
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
            s = ctx.wrap_socket(s, server_hostname=ip)
        s.settimeout(timeout)
        s.sendall(b"GET / HTTP/1.0\r\nHost: " + ip.encode() + b"\r\nUser-Agent: PAD\r\n\r\n")
        data = b""
        while len(data) < 32768:
            got = s.recv(4096)
            if not got:
                break
            data += got
    except OSError:
        return None
    finally:
        try:
            s.close()
        except OSError:
            pass
    text = data.decode("latin-1", "replace")
    head = text.split("\r\n\r\n", 1)[0]
    server = re.search(r"(?im)^server:\s*(.+?)\s*$", head)
    title = re.search(r"(?is)<title>\s*(.*?)\s*</title>", text)
    server = server.group(1) if server else ""
    return dict(status=head.split("\r\n", 1)[0], server="" if server.lower() == "server" else server,
                title=re.sub(r"\s+", " ", title.group(1))[:80] if title else "")


def open_ports(ip, ports=(22, 53, 80, 443), timeout=0.5):
    out = []
    for p in ports:
        try:
            socket.create_connection((ip, p), timeout=timeout).close()
            out.append(p)
        except OSError:
            pass
    return out


def upnp(ip, timeout=2.0):
    """The router's own description over UPnP (``{'name', 'maker', 'model', 'number'}``), when it offers one."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.settimeout(0.4)
    loc = ""
    try:
        msg = (b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\nMX: 1\r\n'
               b"ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n")
        s.sendto(msg, ("239.255.255.250", 1900))
        s.sendto(msg, (ip, 1900))
        end = time.time() + timeout
        while time.time() < end and not loc:
            try:
                d, a = s.recvfrom(4000)
            except OSError:
                continue
            if a[0] == ip:
                m = re.search(r"(?im)^location:\s*(\S+)", d.decode("latin-1"))
                loc = m.group(1) if m else ""
    except OSError:
        return {}
    finally:
        s.close()
    m = re.match(r"http://([\d.]+):(\d+)(/.*)?$", loc)
    if not m or m.group(1) != ip:
        return {}
    try:
        c = socket.create_connection((ip, int(m.group(2))), timeout=timeout)
        c.settimeout(timeout)
        c.sendall(("GET %s HTTP/1.0\r\nHost: %s\r\n\r\n" % (m.group(3) or "/", ip)).encode())
        data = b""
        while len(data) < 65536:
            got = c.recv(4096)
            if not got:
                break
            data += got
        c.close()
    except OSError:
        return {}
    xml = data.decode("utf-8", "replace")
    pick = lambda tag: (re.search(r"<%s>\s*(.*?)\s*</%s>" % (tag, tag), xml, re.S) or [None, ""])[1]  # noqa: E731
    return {k: v for k, v in dict(name=pick("friendlyName"), maker=pick("manufacturer"), model=pick("modelName"),
                                  number=pick("modelNumber")).items() if v}


# ---- what each device is -----------------------------------------------------------------------------------------
def jjp_title(name):
    """``HarryPotter-765323309`` -> ``("Harry Potter", "765323309")``; None for a name that isn't a JJP machine's."""
    m = re.match(r"^([A-Za-z]+)-(\d{5,})$", name or "")
    if not m:
        return None
    key = m.group(1).lower()
    if key in JJP_TITLES:
        return JJP_TITLES[key], m.group(2)
    return None


def _camel(word):
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", word)


def classify(dev):
    """*dev* ``{'address', 'mac', 'maker', 'name', 'pad', 'ubnt', 'web', 'ports'}`` -> ``(kind, label, why)``.
    kind: a :data:`KIND_WORDS` key for a machine, ``"other"`` for anything else."""
    name, mk = dev.get("name") or "", (dev.get("maker") or "").lower()
    by_maker = next((k for word, k in MACHINE_MAKERS if word in mk), "")
    if dev.get("pad"):
        return "padcard", KIND_WORDS["padcard"], "It announces PAD's own name on the network."
    if name.lower() == "stern-spike2":
        return "stern2", KIND_WORDS["stern2"], "It names itself stern-spike2."
    if re.match(r"^SPI-[A-Z]{3}-\d+$", name):
        return "stern3", KIND_WORDS["stern3"], "It names itself %s (serial number %s)." % (name, name.rsplit("-", 1)[1])
    jt = jjp_title(name)
    if jt:
        return "jjp", "%s (JJP)" % jt[0], "It names itself %s (serial number %s)." % (name, jt[1])
    if by_maker == "jjp" and re.match(r"^[A-Za-z]+-\d{5,}$", name):
        return "jjp", "%s (JJP)" % _camel(name.split("-")[0]), "It names itself %s." % name
    if by_maker == "stern2":
        return "stern2", KIND_WORDS["stern2"], "Its Wi-Fi is made by Winstars, as a Stern Spike 2 card's is."
    if by_maker == "jjp":
        return "jjp", "Possibly a Jersey Jack Pinball", "Its Wi-Fi is made by Edimax, as a JJP machine's is."
    if by_maker == "stern3?" and not dev.get("ports") and not dev.get("web") and not name:
        return "stern3?", KIND_WORDS["stern3?"], ("A Raspberry Pi that offers no service, as a stock Stern Spike 3 "
                                                   "is. Many other gadgets are Raspberry Pis too.")
    return "other", describe_other(dev), ""


def describe_other(dev):
    """What a device that isn't a pinball machine is, as well as can be told."""
    u = dev.get("ubnt") or {}
    if u.get("model"):
        return "Ubiquiti %s" % u.get("hostname") if u.get("hostname") and u["hostname"] != "ubnt" else \
            "Ubiquiti %s" % u["model"]
    w = dev.get("web") or {}
    if w.get("server") and "tp-link" in w["server"].lower():
        return "TP-Link device"
    if dev.get("name"):
        return dev["name"]
    if w.get("title"):
        return w["title"]
    if dev.get("maker"):
        return short_maker(dev["maker"])
    return "A phone or computer (private address)" if private_mac(dev.get("mac")) else "Unknown device"


def _nudge(hosts, burst, pause):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        for i, h in enumerate(hosts):
            try:
                s.sendto(b"", (h, 9))
            except OSError:
                pass
            if i % burst == burst - 1:
                time.sleep(pause)
    finally:
        s.close()


def wake(nets=None, wait=2.0):
    """Send one empty packet to every address of this computer's home networks (to the discard port: nothing
    answers it), so the system looks each device up and the neighbour table holds every device that is there -
    a device this computer has not talked to lately is missing from it otherwise (Simon's .164 and .165 after a
    restart of PAD).  Addresses still missing get a second, slower nudge: a sleeping Wi-Fi device misses a burst
    of lookups (PAD-1456 found the same in the machine scan)."""
    try:
        from .machine_scan import MAX_HOSTS, networks
        hosts = []
        for net in (nets if nets is not None else networks()):
            hosts.extend(str(h) for h in net.hosts())
        hosts = hosts[:MAX_HOSTS]
    except Exception:                                   # noqa: BLE001
        return
    _nudge(hosts, 64, 0.05)
    time.sleep(wait)
    have = set(arp_table())
    _nudge([h for h in hosts if h not in have], 16, 0.1)
    time.sleep(wait)


def look(addresses=None, pad_addresses=(), workers=32, log=None, nudge=True):
    """Every device this computer knows of on its networks, each ``{'address', 'mac', 'maker', 'name', 'kind',
    'label', 'why', ...}``, and the router: ``(devices, router)``.  A few seconds; never raises."""
    if nudge and addresses is None:
        wake()
    arp = arp_table()
    gw = gateway()
    own = {str(a) for a in _own_addresses()}
    ips = [ip for ip in (addresses or list(arp)) if ip not in own]
    if gw and gw not in ips:
        ips.append(gw)
    try:
        ub = ubiquiti(also=[gw] if gw else [])
    except Exception:                                   # noqa: BLE001
        ub = {}

    def one(ip):
        mac = arp.get(ip, "")
        dev = dict(address=ip, mac=mac, maker=maker(mac), name=mdns_name(ip), pad=ip in pad_addresses,
                   ubnt=ub.get(ip) or {}, ports=[], web=None)
        mk = dev["maker"].lower()
        if not dev["name"] and any(w in mk for w, _k in MACHINE_MAKERS):
            dev["name"] = mdns_name(ip, timeout=2.5)    # a sleeping Wi-Fi machine is slow to answer
        if ip == gw or (("raspberry pi" in mk) and not dev["name"]):
            dev["ports"] = open_ports(ip)
            for p, tls in ((443, True), (80, False)):
                if p in dev["ports"] and not dev["web"]:
                    dev["web"] = web(ip, p, tls)
        dev["kind"], dev["label"], dev["why"] = classify(dev)
        return dev

    with concurrent.futures.ThreadPoolExecutor(workers) as ex:
        devs = list(ex.map(one, ips))
    devs.sort(key=lambda d: tuple(int(x) for x in d["address"].split(".")))
    router = None
    for d in devs:
        if d["address"] == gw:
            router = d
    if router is not None:
        devs.remove(router)
        router = router_facts(router, own, len(devs))
    return devs, router


def _own_addresses():
    try:
        from .machine_scan import local_addresses
        return local_addresses()
    except Exception:                                   # noqa: BLE001
        return []


SERVICE_WORDS = {22: "Remote login (SSH)", 53: "Name lookups (DNS)", 80: "Web page", 443: "Web page (secure)"}


def router_facts(dev, own=(), count=0):
    """What the router panel shows: ``{'address', 'maker', 'model', 'firmware', 'name', 'admin', 'services',
    'mac', 'this_pc', 'devices'}``."""
    u = dev.get("ubnt") or {}
    w = dev.get("web") or {}
    try:
        up = upnp(dev["address"])
    except Exception:                                   # noqa: BLE001
        up = {}
    model = u.get("model") or up.get("model") or ""
    if up.get("number") and up["number"] not in model:
        model = ("%s %s" % (model, up["number"])).strip()
    makers = (u and "Ubiquiti") or up.get("maker") or short_maker(dev.get("maker"))
    ports = dev.get("ports") or []
    admin = ("https://%s/" % dev["address"]) if 443 in ports else ("http://%s/" % dev["address"]) if 80 in ports else ""
    soft = u.get("firmware") or ""
    m = re.match(r"^EdgeRouter\.[^.]+\.v(\d+\.\d+\.\d+)", soft)
    if m:
        soft = "EdgeOS v%s" % m.group(1)
    elif not soft and w.get("title"):
        soft = w["title"]
    sizes = {}
    try:
        from .machine_scan import prefixes
        sizes = prefixes()
    except Exception:                                   # noqa: BLE001
        pass
    pcs = []
    for a in own:
        if a in sizes:
            net = ipaddress.IPv4Network("%s/%d" % (a, sizes[a]), strict=False)
            if ipaddress.IPv4Address(dev["address"]) in net:
                pcs.append("%s on %s" % (a, net))
    return dict(address=dev["address"], maker=makers or "", model=model, firmware=soft,
                name=up.get("name") or (u.get("hostname") if u.get("hostname") not in ("", "ubnt") else "") or "",
                admin=admin, services=[SERVICE_WORDS.get(p, "Port %d" % p) for p in ports], mac=dev.get("mac", ""),
                card_maker=dev.get("maker", ""), web_title=w.get("title", ""), this_pc=", ".join(pcs) or "",
                devices=count)
