"""PAD-2408: Spike 3 multi-boot built, checked, updated and cut short, on small real LUKS cards.

The work is tools/spike3_emu/s3multi_selftest.py; it makes its own cards with a throwaway key and maps them with
the kernel's dm-crypt, so it needs root on Linux. Skipped anywhere else."""
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

TOOL = Path(__file__).resolve().parents[1] / "tools" / "spike3_emu" / "s3multi_selftest.py"
ROOT = sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() == 0


@pytest.mark.skipif(not ROOT or not os.path.exists("/dev/mapper/control") or not shutil.which("cryptsetup"),
                    reason="needs root on Linux with device mapper and cryptsetup")
@pytest.mark.parametrize("part", ["compact", "check_catches", "check_record", "update", "beside", "extract", "old_leftovers", "test_entry",
                                  "killed"])
def test_selftest(part):
    r = subprocess.run([sys.executable, str(TOOL), "--only", part], capture_output=True, text=True, timeout=900)
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
