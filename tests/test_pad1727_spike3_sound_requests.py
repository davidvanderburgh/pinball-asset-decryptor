"""PAD-1727: a Spike 3 port's ``data sound_requests`` is the request table the engine's own registry names.

The spoken scores' carrier priority write (the runtime's ``pm_sound_priority``) lands in ``sound_requests``. On
Pokemon LE and Pro 0.87, s3port took the first writable address loaded after the request count, which there is a
zeroed variable (LE: the priority write killed the game at boot) or another table (Pro: memory corrupted quietly).
The registry's {table, count, 32} triple, as spike3_requests reads it, is the table.

The checks against a program need it in ``PAD_S3_PROGRAMS`` (``<port name>.game``), as the other port tests.
"""
import os
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
PORTS = ROOT / "tools" / "spike2_emu" / "modes" / "sdk" / "ports" / "spike3"
PROGS = os.environ.get("PAD_S3_PROGRAMS", "")
FIXED = {"pokemon_le-0.87": 0x032D3FB0, "pokemon_pro-0.87": 0x032C3180,
         "pokemon_le-0.88": 0x032DAC88, "pokemon_pro-0.88": 0x032DAF48}   # PAD-2016


def _lines(name):
    return (PORTS / (name + ".port")).read_text(encoding="utf-8").splitlines()


def _data(name, key):
    return next(int(l.split()[2], 16) for l in _lines(name) if l.split()[:2] == ["data", key])


def test_the_pokemon_087_ports_name_the_registry_tables():
    for name, table in FIXED.items():
        assert _data(name, "sound_requests") == table, name


def test_s3port_takes_the_table_the_registry_names():
    src = (ROOT / "tools" / "spike3_emu" / "s3port.py").read_text(encoding="utf-8")
    body = src[src.index("def sound_engine("):]
    assert "t.u32(s + 16) == 32" in body and "a in named" in body


def _ports_with_programs():
    if not PROGS:
        return []
    return [p.stem for p in sorted(PORTS.glob("*.port")) if os.path.isfile(os.path.join(PROGS, p.stem + ".game"))]


@pytest.mark.parametrize("name", _ports_with_programs() or [pytest.param("-", marks=pytest.mark.skip(
    reason="PAD_S3_PROGRAMS has no Spike 3 program"))])
def test_every_port_with_its_program_names_the_registry_table(name):
    sys.path.insert(0, str(ROOT / "tools" / "spike3_emu"))
    import s3port as S
    path = os.path.join(PROGS, name + ".game")
    t = S.Elf(path)
    S.scan(t)
    count = _data(name, "sound_request_count")
    named = {v for s, v in t.ptr.items() if t.u32(s + 8) == t.u32(count) and t.u32(s + 16) == 32}
    assert _data(name, "sound_requests") in named, name
    placed = {l.split()[1]: int(l.split()[2], 16) for l in _lines(name) if l.startswith("site ")}
    assert S.sound_engine(t, placed)["data"]["sound_requests"] == _data(name, "sound_requests"), name
