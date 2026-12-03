"""PAD-1883: runbridge.sh (the bridged-renderer measurement script) forced
GALLIUM_DRIVER=d3d12 without naming an adapter, so on a machine with an
integrated GPU beside a discrete one it measured the integrated one. It now
asks gpupick.py, the same rule as watch.sh (PAD-258) and s3run.sh (PAD-1881).

The test cuts the script's own renderer block out and runs it in bash with a
stub gpupick.py, so what is proven is the shipped text, not a copy of it.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNBRIDGE = ROOT / "tools" / "spike2_emu" / "runbridge.sh"


def _block():
    t = RUNBRIDGE.read_text(encoding="utf-8")
    m = re.search(r'^if \[ "\$MODE" = gpu \]; then\n.*?^fi\n', t, re.S | re.M)
    assert m, "renderer block not found in runbridge.sh"
    return m.group(0)


def test_block_picks_before_the_host_starts():
    t = RUNBRIDGE.read_text(encoding="utf-8")
    assert t.index("gpupick.py") < t.index('"$PAD_GLHOST_BIN" "$RING_HOST"')
    assert 'export MESA_D3D12_DEFAULT_ADAPTER_NAME="$PAD_GL_ADAPTER"' in _block()


def _bash():
    if os.name == "nt":
        # `bash` on this machine is WSL; use the PAD-Runtime distro's.
        return None
    return shutil.which("bash")


def _run(tmp_path, mode, env_lines):
    rig = tmp_path / "rig"
    rig.mkdir(exist_ok=True)
    (rig / "gpupick.py").write_text('print("NVIDIA GeForce RTX 5090")\n')
    script = "\n".join([
        "set -u",
        'RIG="$1"', "IS_WSL=1", "MODE=%s" % mode,
        "unset MESA_D3D12_DEFAULT_ADAPTER_NAME PAD_GL_ADAPTER",
        *env_lines,
        _block(),
        'echo "ADAPTER=[${MESA_D3D12_DEFAULT_ADAPTER_NAME:-}]"',
        'echo "DRIVER=[${GALLIUM_DRIVER:-}]"',
    ]) + "\n"
    f = tmp_path / "s.sh"
    f.write_bytes(script.encode())
    if os.name == "nt":
        if not shutil.which("wsl.exe"):
            pytest.skip("needs WSL")
        win_s, win_r = str(f).replace("\\", "/"), str(rig).replace("\\", "/")
        cmd = ["wsl.exe", "-d", "PAD-Runtime", "--cd", "/", "-e", "bash", "-c",
               'bash "$(wslpath -a "$0")" "$(wslpath -a "$1")"', win_s, win_r]
    else:
        cmd = [_bash() or "bash", str(f), str(rig)]
    r = subprocess.run(cmd, capture_output=True, timeout=120)
    if os.name == "nt" and r.returncode != 0 and b"ADAPTER=" not in r.stdout:
        pytest.skip("PAD-Runtime distro not available")
    return r.stdout.decode("utf-8", "replace")


def test_gpu_mode_names_the_picked_adapter(tmp_path):
    out = _run(tmp_path, "gpu", [])
    assert "ADAPTER=[NVIDIA GeForce RTX 5090]" in out
    assert "DRIVER=[d3d12]" in out
    assert "renderer: d3d12 (GPU: NVIDIA GeForce RTX 5090)" in out


def test_callers_adapter_wins(tmp_path):
    out = _run(tmp_path, "gpu", ["PAD_GL_ADAPTER=AMD"])
    assert "ADAPTER=[AMD]" in out


def test_default_keeps_mesas_own_pick(tmp_path):
    out = _run(tmp_path, "gpu", ["PAD_GL_ADAPTER=default",
                                 "export MESA_D3D12_DEFAULT_ADAPTER_NAME=stale"])
    assert "ADAPTER=[]" in out
    assert "renderer: d3d12 (GPU)" in out


def test_soft_mode_names_no_adapter(tmp_path):
    out = _run(tmp_path, "soft", ["export MESA_D3D12_DEFAULT_ADAPTER_NAME=stale"])
    assert "ADAPTER=[]" in out
    assert "DRIVER=[]" in out
