"""PAD-2589: Pillow and PyAV both ship a libharfbuzz.0.dylib. The packed Mac app had PyAV's for both, so Pillow could not
draw text and a Write with play times on stopped. The Mac build gives each its own name first, and checks the app it made."""
import importlib.util
import re
import subprocess
from pathlib import Path

import pytest

from pinball_decryptor.webui import bundle_check as BC

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def tool():
    spec = importlib.util.spec_from_file_location("mac_unclash_libs", ROOT / "installer" / "mac_unclash_libs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def site(tmp_path, tool, monkeypatch):
    """A site-packages whose binaries are text files (their id, then what they load), and Apple's three tools over them."""
    def put(name, *lines):
        p = tmp_path / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("\n".join(lines), encoding="utf-8")
    signed = []

    def run(cmd, **_kw):
        binary = Path(cmd[-1])
        text = binary.read_text(encoding="utf-8")
        if cmd[0] == "otool":
            out = "%s:\n%s" % (binary, "".join("\t%s (compatibility version 1.0.0, current version 1.0.0)\n" % ref
                                               for ref in text.splitlines()))
            return subprocess.CompletedProcess(cmd, 0, stdout=out)
        if cmd[0] == "install_name_tool":
            lines, args = text.splitlines(), cmd[1:-1]
            while args:
                if args[0] == "-id":
                    lines[0], args = args[1], args[2:]
                else:
                    assert args[0] == "-change" and args[1] in lines
                    lines = [args[2] if line == args[1] else line for line in lines]
                    args = args[3:]
            binary.write_text("\n".join(lines), encoding="utf-8")
        else:
            assert cmd[0] == "codesign"
            signed.append(binary.name)
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(tool.subprocess, "run", run)
    put("PIL/.dylibs/libharfbuzz.0.dylib", "/DLC/PIL/.dylibs/libharfbuzz.0.dylib")
    put("PIL/_imagingft.so", "@loader_path/.dylibs/libharfbuzz.0.dylib")
    put("av/.dylibs/libharfbuzz.0.dylib", "/DLC/av/.dylibs/libharfbuzz.0.dylib", "/usr/lib/libSystem.B.dylib")
    put("av/.dylibs/libavfilter.dylib", "/DLC/av/.dylibs/libavfilter.dylib", "@loader_path/libharfbuzz.0.dylib")
    put("av/filter/graph.so", "@loader_path/../.dylibs/libharfbuzz.0.dylib", "@loader_path/../.dylibs/libavfilter.dylib")
    put("_beside.so", "@loader_path/av/.dylibs/libharfbuzz.0.dylib")
    return tmp_path, signed


def test_two_packages_with_one_library_name_each_keep_their_own(site, tool, capsys):
    root, signed = site
    assert list(tool.clashes(root)) == ["libharfbuzz.0.dylib"]
    tool.main([str(root)])
    assert tool.clashes(root) == {}
    new = "av_libharfbuzz.0.dylib"
    assert (root / "av/.dylibs" / new).read_text().splitlines() == ["@loader_path/" + new, "/usr/lib/libSystem.B.dylib"]
    assert not (root / "av/.dylibs/libharfbuzz.0.dylib").exists()
    assert "@loader_path/" + new in (root / "av/.dylibs/libavfilter.dylib").read_text()
    assert (root / "av/filter/graph.so").read_text().splitlines() == [
        "@loader_path/../.dylibs/" + new, "@loader_path/../.dylibs/libavfilter.dylib"]
    assert (root / "_beside.so").read_text() == "@loader_path/av/.dylibs/" + new
    assert (root / "PIL/_imagingft.so").read_text() == "@loader_path/.dylibs/libharfbuzz.0.dylib"
    assert sorted(signed) == ["_beside.so", "graph.so", "libavfilter.dylib", "libharfbuzz.0.dylib"]
    del signed[:]
    tool.main([str(root)])                                  # a second build on the same Mac
    assert signed == []


def test_the_mac_build_does_it_between_pip_and_pyinstaller():
    text = (ROOT / "installer" / "build_macos.sh").read_text(encoding="utf-8")
    step = text.index('\npython3 "$SCRIPT_DIR/mac_unclash_libs.py"\n')
    assert text.index("\npip3 install -r ") < step < re.search(r"^pyinstaller \\$", text, re.M).start()


def test_the_packed_app_is_checked_for_text(monkeypatch):
    assert not [p for p in BC.library_problems() if "Pillow" in p or "PIL." in p]
    from PIL import ImageFont

    def dead(*_a, **_k):
        raise ImportError("Symbol not found: _hb_ft_font_create_referenced")
    monkeypatch.setattr(ImageFont, "load_default", dead)
    assert "Libraries: Pillow's text: ImportError: Symbol not found: _hb_ft_font_create_referenced" in BC.library_problems()
    monkeypatch.setattr(BC, "tab_problems", list)
    monkeypatch.setattr(BC, "voice_problems", list)
    monkeypatch.setattr(BC, "makers", list)
    assert BC.problems() == []                              # a checkout: its packages are the user's own
    monkeypatch.setattr(BC.sys, "frozen", True, raising=False)
    assert any("Pillow's text" in p for p in BC.problems())
