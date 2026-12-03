"""PAD-1881: a Spike 3 run (ACDC) stuttered and fell behind.

* Every Spike 3 run rendered on DXCore's adapter 0 - on David's machine the
  Radeon iGPU, not the RTX 5090 - because s3run.sh, unlike Spike 2's watch.sh,
  never named one. Measured on rig 5 in a window: 7.4 ms a swap on the iGPU,
  2.1 ms on the RTX. s3run.sh (and Spooky's runner) now ask gpupick.py.
* Barrels of Fun asked, but pasted the name ("NVIDIA GeForce RTX 5090") into an
  unquoted env list: `env -i` then ran a program called "GeForce". Covered in
  test_pad1307_rig_hygiene.py.
* Every Stop printed s3run's ~300-line INNER here-document into the Emulate
  tab's log: bash's "PID Killed <command>" notice for the killed game job.
  quiet_kill disowns first.
"""
import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
S3RUN = ROOT / "tools" / "spike3_emu" / "s3run.sh"
SPOOKY = ROOT / "tools" / "spooky_emu" / "run_game.sh"


def _runtime():
    if not shutil.which("wsl.exe"):
        return False
    try:
        r = subprocess.run(["wsl.exe", "-d", "PAD-Runtime", "-e", "true"],
                           capture_output=True, timeout=30)
        return r.returncode == 0
    except Exception:
        return False


needs_runtime = pytest.mark.skipif(os.name != "nt" or not _runtime(),
                                   reason="needs the PAD-Runtime WSL distro")


def _wsl(script, tmp_path):
    f = tmp_path / ("s_%s.sh" % uuid.uuid4().hex[:6])
    f.write_bytes(script.replace("\r\n", "\n").encode())
    win = str(f).replace("\\", "/")
    r = subprocess.run(["wsl.exe", "-d", "PAD-Runtime", "--cd", "/", "-e", "bash", "-c",
                        'bash "$(wslpath -a "$0")"', win], capture_output=True, timeout=120)
    return r.returncode, (r.stdout + r.stderr).decode("utf-8", "replace")


def test_s3run_names_the_fast_gpu_for_the_renderer():
    t = S3RUN.read_text(encoding="utf-8")
    pick = t.index('gpupick.py')
    launch = t.index('setsid "$B/padglhost"')
    assert pick < launch
    block = t[pick - 300:launch]
    assert 'RENV+=(MESA_D3D12_DEFAULT_ADAPTER_NAME="$PAD_GL_ADAPTER")' in block
    assert '[ "${PAD_GL_ADAPTER:-}" = default ] && PAD_GL_ADAPTER=' in block
    # the renderer the run really got goes into the log
    assert "' | OpenGL'" in t[launch:launch + 1200]


def test_spooky_names_the_fast_gpu_quoted():
    t = SPOOKY.read_text(encoding="utf-8")
    assert "gpupick.py" in t
    assert "MESA_D3D12_DEFAULT_ADAPTER_NAME='$ADAPTER'" in t


def _quiet_kill():
    t = S3RUN.read_text(encoding="utf-8")
    m = re.search(r"^quiet_kill\(\) \{.*?^\}\n", t, re.S | re.M)
    assert m, "quiet_kill() is gone from s3run.sh"
    return m.group(0)


def test_s3run_stops_its_jobs_quietly():
    t = S3RUN.read_text(encoding="utf-8")
    end = t[t.index("end_game() {"):]
    end = end[:end.index("\n}\n")]
    assert 'quiet_kill -KILL "$INNERPID"' in end
    assert not re.search(r"^\s*kill .*\$(BUSPIDS|AUDPID|HOSTPID)", t, re.M)


@needs_runtime
def test_quiet_kill_leaves_no_killed_notice(tmp_path):
    """The real function, a real background job with a long command text:
    killed plainly, bash prints the notice with the command; via quiet_kill,
    nothing - and no zombie is left behind."""
    body = ("set -u\n" + _quiet_kill() +
            "sleep 30 <<'HEREDOC_MARK' &\nTHE_INNER_SCRIPT_TEXT\nHEREDOC_MARK\n"
            "P=$!\n"
            "sleep 0.3; %s -KILL $P; sleep 0.3\n"
            "for i in 1 2 3; do :; done\n"
            "kill -0 $P 2>/dev/null && echo STILL_THERE\n"
            "ps -o stat= -p $P 2>/dev/null | grep -q Z && echo ZOMBIE\n"
            "echo END\n")
    rc, plain = _wsl(body % "kill", tmp_path)
    assert "END" in plain and "THE_INNER_SCRIPT_TEXT" in plain, plain
    rc, quiet = _wsl(body % "quiet_kill", tmp_path)
    assert "END" in quiet, quiet
    for bad in ("THE_INNER_SCRIPT_TEXT", "Killed", "STILL_THERE", "ZOMBIE"):
        assert bad not in quiet, quiet
