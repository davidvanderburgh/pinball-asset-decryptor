"""The renderer losing the GPU must not end the run (PAD-117).

THE FAULT, reported 2026-09-08 against v0.194.0.  A Beatles card, a WSL
session that had been up 1190 hours, and a run that ended one second after it
started::

    [padglhost] window opened 1360x768 on DISPLAY=:0
    libEGL warning: DRI3 error: Could not get DRI3 device
    Inconsistency detected by ld.so: dl-setup_hash.c: 36: _dl_setup_hash:
        Assertion (bitmask_nwords & (bitmask_nwords - 1)) == 0 failed!
    [watch] the renderer died on startup:

``watch.sh`` then ran ``exit 1``, so there was no run at all - no guest, no
sound, no playfield - and the last word the user got was a glibc assertion
about a hash table.

TWO THINGS ARE WRONG THERE AND BOTH ARE TESTED HERE.

* **The verdict.**  padglhost opens its window BEFORE it asks for an EGL
  display, so everything after "window opened" is Mesa loading a driver -
  ``dri/d3d12_dri.so`` and then ``libd3d12core.so`` out of ``/usr/lib/wsl/lib``,
  because this script exports ``GALLIUM_DRIVER=d3d12`` on every run.  That
  directory is an overlay of the GPU libraries WSL injects from Windows, and
  Windows replaces them under a VM that is already running.  So the loader
  abort is a STALE-LIBRARY fault with exactly one cure, a VM restart, and
  ``pad_renderer_verdict`` is where that is decided.  These tests drive the
  real shell function against the real log.

* **The trade.**  The GPU is an optimisation; runbridge.sh has had a software
  mode since it was written.  A renderer that cannot start on d3d12 now gets a
  second attempt on llvmpipe, and only a second death ends the run.  That half
  lives in watch.sh, which needs WSL, a card image and a broken GPU stack to
  run, so it is checked as TEXT - and what is checked is ORDER, which is the
  property that would actually break: diagnose, keep the failed log, switch to
  software, try again, and only then give up.
"""
import os
import re
import shutil
import subprocess

import pytest

RIG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   "tools", "spike2_emu")
BASH = shutil.which("bash")

pytestmark = pytest.mark.skipif(not os.path.isdir(RIG), reason="rig not present")


def src(name):
    with open(os.path.join(RIG, name), encoding="utf8", errors="replace") as f:
        return f.read()


def line_of(text, needle):
    """1-based line number of the first line containing `needle`."""
    for i, line in enumerate(text.split("\n"), 1):
        if needle in line:
            return i
    raise AssertionError("not found: %r" % needle)


#: The renderer's log as the reporter's machine wrote it, trimmed to the lines
#: watch.sh would have had in front of it.  The assertion text is glibc's own,
#: minus the backticks it wraps the expression in - nothing here reads those,
#: and they are a paste trap in every other file this string travels through.
REPORTED_LOG = """\
[padglhost] no switch list for beatles yet; playfield keys and the trough latch WAIT for it
[padglhost] key binds exported to /home/home/spike2root/dump/padbinds
[padglhost] keyboard -> switches via /home/home/spike2root/dump/padsw
[padglhost] window opened 1360x768 on DISPLAY=:0
libEGL warning: DRI3 error: Could not get DRI3 device
libEGL warning: Ensure your X server supports DRI3 to get accelerated rendering
Inconsistency detected by ld.so: dl-setup_hash.c: 36: _dl_setup_hash: Assertion (bitmask_nwords & (bitmask_nwords - 1)) == 0 failed!
"""

#: EVERYTHING RELATIVE, AND THE SCRIPT ON DISK: the same rule
#: test_spike2_display_guard.py records - on Windows `bash` is as likely to be
#: WSL's launcher as Git's, and that one sees a C:\... path as a name with no
#: directories in it.
_DRIVER = """#!/bin/bash
RIG=$(pwd); export RIG
PAD_HOME=$RIG; export PAD_HOME
. "$RIG/padpath.sh"
echo "VERDICT=$(pad_renderer_verdict "$RIG/hostlog")"
echo "MISSING=$(pad_renderer_verdict "$RIG/no-such-log")"
echo "NOARG=$(pad_renderer_verdict)"
echo "ADVICE<<"
pad_renderer_advice "$(pad_renderer_verdict "$RIG/hostlog")"
echo ">>"
exit 0
"""


def _drive(tmp_path, hostlog, driver=None, files=()):
    """Ask the real shell functions what this renderer log means.  ``files``
    is more (name, text) for the driver to read beside it."""
    rig = tmp_path / ("rig%d" % len(list(tmp_path.glob("rig*"))))
    rig.mkdir(parents=True)
    shutil.copy(os.path.join(RIG, "padpath.sh"), str(rig / "padpath.sh"))
    for name, text in (("hostlog", hostlog),
                       ("driver.sh", driver or _DRIVER)) + tuple(files):
        with open(str(rig / name), "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    os.chmod(str(rig / "driver.sh"), 0o755)
    out = subprocess.run([BASH, "driver.sh"], cwd=str(rig),
                         capture_output=True, text=True)
    facts, advice, in_advice = {}, [], False
    for line in (out.stdout + out.stderr).splitlines():
        if line == "ADVICE<<":
            in_advice = True
            continue
        if line == ">>":
            in_advice = False
            continue
        if in_advice:
            advice.append(line)
        elif "=" in line:
            key, _, value = line.partition("=")
            facts[key.strip()] = value.strip()
    facts["advice"] = "\n".join(advice)
    return facts


# --------------------------------------------------------------------------
# THE VERDICT, driven for real.
# --------------------------------------------------------------------------

@pytest.mark.skipif(not BASH, reason="no bash")
def test_the_reported_log_reads_as_a_loader_fault(tmp_path):
    """The ticket's own log, through the real function."""
    assert _drive(tmp_path, REPORTED_LOG)["VERDICT"] == "loader"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_the_loader_verdict_survives_a_reworded_assertion(tmp_path):
    """glibc has respelled this assertion before, and the file:line is a path
    into ITS source tree.  Only the loader's own name is stable, so that is
    what the function may key on."""
    log = ("[padglhost] window opened 1360x768 on DISPLAY=:0\n"
           "Inconsistency detected by ld.so: dl-lookup.c: 111: check_match: "
           "Assertion something entirely different failed!\n")
    assert _drive(tmp_path, log)["VERDICT"] == "loader"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_missing_library_is_its_own_verdict(tmp_path):
    """A library that is not INSTALLED is an apt problem, not a stale-overlay
    one, and the two cures have nothing in common."""
    log = ("padglhost: error while loading shared libraries: libEGL.so.1: "
           "cannot open shared object file: No such file or directory\n")
    facts = _drive(tmp_path, log)
    assert facts["VERDICT"] == "nolib"
    assert "Set up emulator" in facts["advice"]
    assert "Restart WSL" not in facts["advice"]


@pytest.mark.skipif(not BASH, reason="no bash")
def test_no_ring_still_points_at_the_rootfs(tmp_path):
    """ensurebuild.sh's own recorded case - four errors, none of them about the
    thing that is missing.  It must not be swept into the graphics answer."""
    log = "open ring: No such file or directory\n"
    facts = _drive(tmp_path, log)
    assert facts["VERDICT"] == "ring"
    assert "card image" in facts["advice"]


@pytest.mark.skipif(not BASH, reason="no bash")
def test_an_unrecognised_death_says_nothing_rather_than_guessing(tmp_path):
    """A verdict with no advice is the honest answer: the renderer's own last
    twenty lines are already on screen above it."""
    facts = _drive(tmp_path, "[padglhost] window opened 1360x768\nsegfault\n")
    assert facts["VERDICT"] == "unknown"
    assert facts["advice"] == ""


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_log_that_is_not_there_is_unknown_not_an_error(tmp_path):
    """watch.sh asks for the verdict on a path the renderer may never have
    created.  Both spellings of "no log" answer, rather than failing."""
    facts = _drive(tmp_path, REPORTED_LOG)
    assert facts["MISSING"] == "unknown"
    assert facts["NOARG"] == "unknown"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_the_loader_advice_names_the_one_thing_that_fixes_it(tmp_path):
    """A VM restart, in both spellings the user has - the tab's button and the
    Windows command - because nothing inside Linux can re-lay that overlay."""
    advice = _drive(tmp_path, REPORTED_LOG)["advice"]
    assert "Restart WSL" in advice
    assert "wsl --shutdown" in advice
    assert "/usr/lib/wsl/lib" in advice
    # It must not read as an emulator fault, which is what an ld.so assertion
    # reads as to everyone who is not glibc.
    assert re.search(r"not part of Ubuntu", advice)


# --------------------------------------------------------------------------
# THE SECOND ATTEMPT, read out of watch.sh.
# --------------------------------------------------------------------------

def test_the_first_death_no_longer_ends_the_run():
    """The `exit 1` that used to follow "died on startup" immediately is what
    this ticket is about."""
    text = src("watch.sh")
    died = line_of(text, '[watch] the renderer died on startup:')
    retry = line_of(text, "TRYING THE RENDERER AGAIN IN SOFTWARE")
    assert died < retry
    # Nothing may exit between the two: that is the whole bug.
    between = "\n".join(text.split("\n")[died:retry - 1])
    assert "exit 1" not in between


def test_the_order_is_diagnose_keep_switch_retry_give_up():
    """Each step is only useful in this order.  Advice after the retry would
    describe a run that had already moved on; the log copy after the retry
    would copy the retry's own truncated file; a give-up before the retry is
    the fault itself."""
    # From the death onwards, so `pad_gl_software`'s own definition - which is
    # necessarily above all of this - is not what gets found.
    text = src("watch.sh")
    text = text[text.index('echo "[watch] the renderer died on startup:"'):]
    steps = ["the renderer died on startup:",
             "pad_renderer_advice",
             'cp -f "$HOSTLOG" "$HOSTLOG.gpu"',
             "TRYING THE RENDERER AGAIN IN SOFTWARE",
             "        pad_gl_software",
             "if pad_gl_try; then",
             "the software renderer died too"]
    seen = [line_of(text, s) for s in steps]
    assert seen == sorted(seen), dict(zip(steps, seen))


def test_software_means_both_loaders_are_told():
    """LIBGL_ALWAYS_SOFTWARE is what the DRI loader reads, GALLIUM_DRIVER what
    the gallium loader reads.  Naming one leaves the other free to find the
    driver that just died - and this script's own d3d12 export is still in the
    environment at that point."""
    text = src("watch.sh")
    body = text[text.index("pad_gl_software() {"):]
    body = body[:body.index("\n}\n")]
    assert "GALLIUM_DRIVER=llvmpipe" in body
    assert "LIBGL_ALWAYS_SOFTWARE=1" in body
    # The adapter pin is a d3d12 setting and would otherwise stay in the log
    # as a claim about which GPU rendered a run that used none.
    assert "unset MESA_D3D12_DEFAULT_ADAPTER_NAME" in body
    # The cfg block printed d3d12 long before this; a run whose log names a
    # driver it did not use cannot be compared with any other run.
    assert "cfg GALLIUM_DRIVER=llvmpipe" in body


def test_each_attempt_starts_from_no_ring():
    """The startup wait is `[ -s $RING_HOST ] && break`.  Left in place by the
    dead attempt, that file makes the retry's wait return instantly and the
    liveness check land 0.3 s after a launch instead of ~1 s."""
    text = src("watch.sh")
    body = text[text.index("pad_gl_try() {"):]
    body = body[:body.index("\n}\n")]
    assert line_of(body, 'rm -f "$RING_HOST"') < line_of(body, "$PAD_GLHOST_BIN")
    assert line_of(body, "$PAD_GLHOST_BIN") < line_of(body, '[ -s "$RING_HOST" ]')
    # Still the pgid teardown holds: HOSTPG is what the trap kills, and a retry
    # that did not update it would leak the second renderer.
    assert "HOSTPG=$!" in body


def test_software_can_be_asked_for_without_breaking_a_gpu():
    """PAD_GL_SOFTWARE=1 is how the fallback's own path gets exercised on a
    machine whose GPU works, and the answer for one that is known not to."""
    text = src("watch.sh")
    assert '"${PAD_GL_SOFTWARE:-0}" = 1' in text
    assert line_of(text, '"${PAD_GL_SOFTWARE:-0}" = 1') < \
        line_of(text, "if ! pad_gl_try; then")


def test_the_gpu_attempt_is_still_the_default():
    """No machine that works today may quietly drop to software: the retry is
    reached only through a death."""
    text = src("watch.sh")
    assert "export GALLIUM_DRIVER=${GALLIUM_DRIVER:-d3d12}" in text
    assert line_of(text, "PAD_GL_MODE=gpu") < line_of(text, "if ! pad_gl_try; then")
    # A second software death exits rather than looping.
    assert '[ "$PAD_GL_MODE" = gpu ]' in text


def test_d3d12_is_forced_on_wsl_and_only_on_wsl():
    """PAD-182: naming WSLg's driver on a Linux desktop kills the renderer.

    d3d12 needs libd3d12core.so out of /usr/lib/wsl/lib, which Windows injects
    into the VM and which no real machine has - so on a Linux desktop the forced
    driver meant the GPU attempt could not start, every run took the software
    retry, and the log said "the renderer died on startup" about a box whose own
    driver was the right answer and was never asked.  Mesa's own choice is that
    answer off WSL, so the export is fenced by the rig's one WSL predicate.
    """
    text = src("watch.sh")
    i = text.index("export GALLIUM_DRIVER=${GALLIUM_DRIVER:-d3d12}")
    fence = text[:i].rindex('if [ "$IS_WSL" = 1 ]; then')
    # Nothing between the fence and the export but the export itself.
    assert text[fence:i].count("\n") == 1, \
        "the d3d12 export must be the body of the IS_WSL test, not near it"
    # ...and the caller still wins on both platforms, which is what `:-` means.
    assert "${GALLIUM_DRIVER:-d3d12}" in text


def test_an_old_cpu_renderer_gets_the_vector_memcpy():
    """PAD-357: on an i5-3570K glibc's `rep movsb` into d3d12's GPU-mapped
    upload buffer took ~190 ms a frame (5 fps); raising the thresholds gave
    35-41 fps.  Only the renderer, only WSL, only x86 without AVX2, and a
    caller's own GLIBC_TUNABLES wins."""
    text = src("watch.sh")
    i = text.index("GL_TUNABLES=${GLIBC_TUNABLES:-}")
    block = text[i:text.index("\nfi\n", i)]
    assert '[ "$IS_WSL" = 1 ]' in block
    assert "\\bsse2\\b" in block and "! grep -q '^flags.*\\bavx2\\b'" in block
    assert "glibc.cpu.x86_rep_movsb_threshold=0x40000000" in block
    assert "glibc.cpu.x86_rep_stosb_threshold=0x40000000" in block
    # Passed to padglhost's launch only, never exported to the guest.
    assert "export GLIBC_TUNABLES" not in text
    body = text[text.index("pad_gl_try() {"):]
    body = body[:body.index("\n}\n")]
    assert line_of(body, "${GL_TUNABLES:+GLIBC_TUNABLES=$GL_TUNABLES}") < \
        line_of(body, '"$PAD_GLHOST_BIN"')


def test_the_gpu_driver_is_recorded_rather_than_assumed():
    """Because "put d3d12 back" is only right where d3d12 was ever set.

    The software retry has to be undoable exactly, and on a Linux desktop the
    thing to go back to is NO forced driver at all.  A PAD_ name so the cfg
    block prints it without being told to - a log that does not say which driver
    rendered the run cannot be compared with any other run.
    """
    text = src("watch.sh")
    assert "export PAD_GL_DRIVER=${GALLIUM_DRIVER:-mesa-default}" in text
    assert line_of(text, "export PAD_GL_DRIVER=") < line_of(text, "pad_gl_gpu() {")


# --------------------------------------------------------------------------
# PAD-127: THE RENDERER IS UP AND THERE IS NO WINDOW.
# --------------------------------------------------------------------------
#
# THE FAULT, reported 2026-09-11 with a photograph of the Windows taskbar
# preview of a window that never painted: "whenever I do an update for PAD I
# get no video screen after the update.  I do get the table fine ... a reboot,
# so far, always resolves it."  The table is the virtual playfield, which under
# WSL is a Windows process, so it is the one part of a run that this cannot
# touch - which is exactly why the rest of the run looked healthy.
#
# PAD-117 above gave the GPU path a second chance in software, but only through
# a DEATH: its gate is ``if ! pad_gl_try``.  A renderer that starts, cannot get
# a window surface out of the driver and carries on headless is ALIVE, so it
# walked past that gate, and the run kept its guest, its sound and its playfield
# and lost its picture for the whole session.  Same fault, same cure, and the
# same measurement justifies it.

#: The reporter's failure as the renderer's own log writes it.  The DRI3 line
#: is what comes with it on a WSL whose GPU libraries have gone stale - it is
#: not what is matched on, and it is here so that it cannot be.
_SURFACE_LOG = (
    "[padglhost] keyboard -> switches via /home/home/spike2root/dump/padsw\n"
    "libEGL warning: DRI3 error: Could not get DRI3 device\n"
    "[padglhost] window opened 1360x768 on DISPLAY=:0\n"
    "[padglhost] eglCreateWindowSurface failed 0x3003; falling back to "
    "headless\n"
)

#: The OTHER headless line, and the one no renderer can cure.
_DISPLAY_LOG = (
    "[padglhost] PAD_GL_WINDOW=1 but XOpenDisplay failed (DISPLAY=:0); "
    "staying headless\n"
)

_HL_DRIVER = """#!/bin/bash
RIG=$(pwd); export RIG
PAD_HOME=$RIG; export PAD_HOME
. "$RIG/padpath.sh"
R=$(pad_headless_reason "$RIG/hostlog"); echo "RC=$?"; echo "REASON=$R"
M=$(pad_headless_reason "$RIG/no-such-log"); echo "MISSRC=$?"; echo "MISSING=$M"
N=$(pad_headless_reason); echo "NOARGRC=$?"; echo "NOARG=$N"
exit 0
"""


def _reason(tmp_path, hostlog):
    return _drive(tmp_path, hostlog, _HL_DRIVER)


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_failed_window_surface_is_the_surface_reason(tmp_path):
    """The reporter's log, through the real function.  This is the case worth
    asking a different driver about: the X window EXISTS and the graphics
    driver would not give a surface for it."""
    facts = _reason(tmp_path, _SURFACE_LOG)
    assert facts["REASON"] == "surface"
    assert facts["RC"] == "0"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_no_x_display_is_a_different_reason_and_not_retried(tmp_path):
    """No renderer of any kind can put a window on a server that is not there,
    so this one must not read as the retryable case - a retry would cost a
    second launch and print a second identical failure."""
    facts = _reason(tmp_path, _DISPLAY_LOG)
    assert facts["REASON"] == "display"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_the_second_displays_surface_failure_is_not_the_main_windows(tmp_path):
    """Item 44's second display prints "eglCreateWindowSurface failed" too, and
    a run that says that still HAS its main window.  Matching the call instead
    of the tail of the line would restart a perfectly good renderer."""
    log = ("[padglhost] window opened 1360x768 on DISPLAY=:0\n"
           "[padglhost] display 2: eglCreateWindowSurface failed 0x3003; its "
           "feed decodes but is not presented\n")
    facts = _reason(tmp_path, log)
    assert facts["REASON"] == ""
    assert facts["RC"] == "1"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_healthy_log_and_a_missing_one_both_answer_nothing(tmp_path):
    """The caller asks only after pad_window_line has said the word headless.
    One that asks anyway gets no answer rather than a guess, and a log the
    renderer never created is not an error."""
    facts = _reason(tmp_path, "[padglhost] window opened 1360x768\n")
    assert facts["REASON"] == "" and facts["RC"] == "1"
    assert facts["MISSING"] == "" and facts["MISSRC"] == "1"
    assert facts["NOARG"] == "" and facts["NOARGRC"] == "1"


# --------------------------------------------------------------------------
# The second chance itself, read out of watch.sh.
# --------------------------------------------------------------------------

def _retry_block():
    """The new block, from its own banner to the line that follows it."""
    text = src("watch.sh")
    start = text.index("A RENDERER THAT CAME UP WITH NO WINDOW")
    return text[start:text.index("grep -aE 'window opened", start)]


def test_the_no_window_retry_is_decided_before_the_verdict_is_printed():
    """Order, and it is the whole shape of the fix: the death gate first (a
    renderer that never started cannot be asked about its window), then this,
    then the verdict - which must describe the attempt the user actually got."""
    text = src("watch.sh")
    death = line_of(text, "if ! pad_gl_try; then")
    retry = line_of(text, "the renderer is UP BUT HAS NO WINDOW")
    verdict = line_of(text, 'GLWIN=$(pad_window_line "$HOSTLOG")')
    assert death < retry < verdict


def test_the_retry_fires_only_for_the_surface_reason():
    """pad_headless_reason is the gate.  Retrying the display case would be a
    second launch that fails in exactly the same way."""
    body = _retry_block()
    assert '"$(pad_headless_reason "$HOSTLOG")" = surface' in body


def test_the_retry_fires_only_from_the_gpu_attempt():
    """PAD_GL_SOFTWARE=1 already put this run in software, and a machine whose
    software renderer has no window has nothing left to try."""
    assert '[ "$PAD_GL_MODE" = gpu ]' in _retry_block()


def test_the_live_renderer_is_stopped_before_another_starts():
    """Unlike the death path, this one asks a LIVE padglhost to stand down:
    two of them would fight over one ring path."""
    body = _retry_block()
    assert line_of(body, "pad_gl_stop") < line_of(body, "pad_gl_software")
    assert line_of(body, "pad_gl_software") < line_of(body, "if pad_gl_try")


def test_stopping_the_renderer_is_sigint_first_and_waits():
    """SIGKILL would strand on the desktop exactly the ghost window this retry
    exists to remove: padglhost's shutdown destroys its X windows so WSLg's
    mirror sees them go, and that takes a moment it has to be given."""
    text = src("watch.sh")
    body = text[text.index("pad_gl_stop() {"):]
    body = body[:body.index("\n}\n")]
    assert line_of(body, "kill -INT") < line_of(body, "pad_pids -x padglhost")
    assert line_of(body, "pad_pids -x padglhost") < line_of(body, "kill -9")
    # And the pgid teardown would have killed is cleared, so a trap firing
    # after this cannot signal a process group that has been replaced.
    assert 'HOSTPG=""' in body


def test_the_failed_gpu_attempts_log_is_kept():
    """pad_gl_try truncates $HOSTLOG, and those lines are the only record of
    what the GPU path did - the same reason the death path keeps them."""
    body = _retry_block()
    assert 'cp -f "$HOSTLOG" "$HOSTLOG.gpu"' in body
    assert line_of(body, 'cp -f "$HOSTLOG" "$HOSTLOG.gpu"') < \
        line_of(body, "pad_gl_software")


def test_a_software_renderer_that_dies_gives_the_gpu_one_back():
    """The opposite trade from the death path's, because what is at stake is
    different: there the GPU renderer was already dead, here it was alive and
    serving a run with a game, sound and a playfield in it.  A run with no
    picture beats no run at all."""
    body = _retry_block()
    assert "did not start either" in body
    assert line_of(body, "did not start either") < line_of(body, "pad_gl_gpu")
    # ...and only then, with neither renderer starting, does the run end.
    assert line_of(body, "pad_gl_gpu") < line_of(body, "exit 1")


def test_going_back_to_the_gpu_names_the_driver_it_restores():
    """The software switch exported two variables; putting one back and
    leaving the other would run d3d12's name over llvmpipe's loader.

    THE DRIVER IS RESTORED FROM WHAT WAS RECORDED, not from the name d3d12
    (PAD-182): off WSL there is no forced driver to go back to, and exporting
    d3d12 there would hand llvmpipe's replacement a driver that cannot load.
    """
    text = src("watch.sh")
    body = text[text.index("pad_gl_gpu() {"):]
    body = body[:body.index("\n}\n")]
    assert "export GALLIUM_DRIVER=$PAD_GL_DRIVER" in body
    assert "unset LIBGL_ALWAYS_SOFTWARE" in body
    assert "PAD_GL_MODE=gpu" in body
    # ...and the no-forced-driver case really does unset it rather than leave
    # llvmpipe in the environment, which would be a silent software run.
    assert "unset GALLIUM_DRIVER" in body
    # The log has to say so too, for the reason the software switch does: a run
    # whose log names a driver it did not use cannot be compared with any other.
    assert "cfg GALLIUM_DRIVER=$PAD_GL_DRIVER (back on the GPU)" in body
    assert "cfg GALLIUM_DRIVER=(unset" in body


def test_the_headless_verdict_names_the_button_as_well_as_the_command():
    """This text is read in the app's log pane far more often than in a
    terminal, and the pane has the cure two buttons away.  pad_renderer_advice
    already names both, in this order."""
    text = src("watch.sh")
    body = text[text.index("THE RENDERER HAS NO WINDOW"):]
    body = body[:body.index("\nesac")]
    assert "'Restart WSL...' on the Emulate tab" in body
    assert line_of(body, "Restart WSL") < line_of(body, "wsl --shutdown")


# --------------------------------------------------------------------------
# The window that could never be painted, read out of padglhost.c.
# --------------------------------------------------------------------------

def test_a_headless_fallback_takes_its_window_back_down():
    """win_open() maps the window BEFORE eglInitialize, so by the time the
    surface fails it is on the desktop and in the taskbar with the game's name
    on it.  Nothing will ever draw into it - every path from here is gated on
    win_on, which just went to 0 - and the reporter of this ticket photographed
    its empty taskbar preview and rebooted the machine.  It also made watch.sh's
    "THE RENDERER HAS NO WINDOW" verdict false on the one screen the user is
    actually looking at."""
    host = src("padglhost.c")
    start = host.index('"falling back to headless')
    body = host[start:host.index("eglCreatePbufferSurface", start)]
    assert "win_on = 0" in body
    assert "XUnmapWindow(xdpy, xwin)" in body
    # UNMAP and not destroy: the id stays valid for every guard that asks "is
    # this our window", and main()'s teardown destroys it with the others while
    # the X connection is still healthy - which is what WSLg's mirror needs.
    assert "XDestroyWindow" not in body
    # XSync and not XFlush: the point is the round trip, so the compositor has
    # seen the unmap before this process spends the next half second in Mesa.
    assert "XSync(xdpy, 0)" in body
    assert "XFlush(" not in body


def test_the_second_display_still_unmaps_its_own():
    """The main window now follows the rule item 44 wrote for display 2, and
    this pins that rule at its source: if display 2 is ever changed to destroy,
    the comment the main window's fix leans on stops being true."""
    host = src("padglhost.c")
    start = host.index('its feed decodes but is not presented')
    body = host[start:start + 900]
    assert "XUnmapWindow(xdpy, xwin2)" in body


# --------------------------------------------------------------------------
# PAD-497: WSL'S GPU DRIVER REFUSED THE RENDERER, and the game went on in
# software with its videos stuttering.  David's log of every start that day:
#
#     libEGL warning: egl: failed to create dri2 screen
#     eglInitialize failed
#
# and the kernel's, for each one:
#
#     misc dxg: dxgk: dxgvmb_send_create_process: create_process failed -75
#
# The renderer's two lines are also what Mesa prints for other EGL failures, so
# the verdict rests on the kernel - and on a refusal that is NEW since watch.sh
# took its mark, because the ring buffer keeps old ones for hours.
# --------------------------------------------------------------------------

#: The renderer's log from David's run of 2026-10-09 21:43.
GPULOST_LOG = """\
[padglhost] keyboard -> switches via /mnt/wsl/paddata/spike2/spike2root/dump/padsw
[padglhost] window opened 1360x768 on DISPLAY=:0
libEGL warning: DRI3 error: Could not get DRI3 device
libEGL warning: Ensure your X server supports DRI3 to get accelerated rendering
libEGL warning: egl: failed to create dri2 screen
eglInitialize failed
"""

REFUSAL = ("[%s] misc dxg: dxgk: dxgvmb_send_create_process: "
           "create_process failed -75\n")
RELAY = ("[%s] WSL (984248 - Relay) ERROR: UtilAcceptVsock:244: Waiting for "
         "abnormally long accept(10)\n")

#: Mark the kernel log, let the "attempt" write its lines, then ask.
_KMSG_DRIVER = """#!/bin/bash
RIG=$(pwd); export RIG
PAD_HOME=$RIG; export PAD_HOME
. "$RIG/padpath.sh"
export PAD_KMSG_FILE=$RIG/kmsg
cp before kmsg
MARK=$(pad_gpu_refusal_mark)
echo "MARK=$MARK"
cp after kmsg
echo "VERDICT=$(pad_renderer_verdict "$RIG/hostlog" "$MARK")"
echo "NOMARK=$(pad_renderer_verdict "$RIG/hostlog")"
echo "ADVICE<<"
pad_renderer_advice "$(pad_renderer_verdict "$RIG/hostlog" "$MARK")"
echo ">>"
exit 0
"""


def _kmsg_verdict(tmp_path, before, after, hostlog=GPULOST_LOG):
    """The verdict on `hostlog` for an attempt that took the kernel log from
    `before` to `after`."""
    return _drive(tmp_path, hostlog, driver=_KMSG_DRIVER,
                  files=(("before", before), ("after", after)))


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_new_kernel_refusal_is_the_gpulost_verdict(tmp_path):
    """David's machine: refusals from earlier starts already in the buffer,
    and one more from this attempt."""
    before = RELAY % "687038.19" + REFUSAL % "701349.05"
    after = before + REFUSAL % "701357.45"
    facts = _kmsg_verdict(tmp_path, before, after)
    assert facts["VERDICT"] == "gpulost", facts
    # Without a mark the kernel is not asked: every older caller keeps its
    # answer.
    assert facts["NOMARK"] == "unknown"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_an_old_refusal_says_nothing_about_this_attempt(tmp_path):
    """The buffer kept David's refusals for hours.  An attempt that added none
    died of something else, and must not be told its GPU is gone."""
    before = REFUSAL % "701349.05" + RELAY % "701350.00"
    after = before + RELAY % "701357.00"
    assert _kmsg_verdict(tmp_path, before, after)["VERDICT"] == "unknown"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_refusal_counts_even_while_the_buffer_drops_old_ones(tmp_path):
    """WSL's relay floods the ring buffer, so old refusals fall off the far end
    while a new one lands: fewer of them than before, and still a new one."""
    before = REFUSAL % "701300.00" + REFUSAL % "701349.05"
    after = RELAY % "701350.00" + REFUSAL % "701357.45"
    assert _kmsg_verdict(tmp_path, before, after)["VERDICT"] == "gpulost"
    # ...and the far end falling off with nothing new is not a refusal.
    after = REFUSAL % "701349.05" + RELAY % "701350.00"
    assert _kmsg_verdict(tmp_path, before, after)["VERDICT"] == "unknown"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_kernel_log_that_cannot_be_read_is_no_evidence(tmp_path):
    """dmesg is root-only on Ubuntu: empty before, empty after, no verdict."""
    facts = _kmsg_verdict(tmp_path, "", "")
    assert facts["MARK"] == "0|"
    assert facts["VERDICT"] == "unknown"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_the_loader_fault_still_wins_over_a_refusal(tmp_path):
    """A stale library aborts the loader before Mesa ever reaches the GPU;
    that line is the more specific answer and keeps its own advice."""
    facts = _kmsg_verdict(tmp_path, "", REFUSAL % "701357.45",
                          hostlog=REPORTED_LOG)
    assert facts["VERDICT"] == "loader"


@pytest.mark.skipif(not BASH, reason="no bash")
def test_the_gpulost_advice_names_the_cost_and_the_cure(tmp_path):
    before = REFUSAL % "701349.05"
    after = before + REFUSAL % "701357.45"
    advice = _kmsg_verdict(tmp_path, before, after)["advice"]
    assert "LOST THE GRAPHICS CARD" in advice
    assert "create_process" in advice
    assert "stutter" in advice
    assert "'Restart" in advice and "WSL...' on the Emulate tab" in advice
    assert "wsl --shutdown" in advice


def test_the_mark_is_taken_before_the_gpu_attempt_and_handed_to_the_verdict():
    """A mark taken after the attempt would already hold its refusal, and the
    verdict could never see that refusal as new."""
    text = src("watch.sh")
    mark = line_of(text, "GPU_MARK=$(pad_gpu_refusal_mark)")
    assert mark < line_of(text, "if ! pad_gl_try; then")
    assert 'pad_renderer_verdict "$HOSTLOG" "$GPU_MARK"' in text


def test_the_fallback_says_what_software_costs():
    """PAD-497 measured it: 120-200% of a core against 7.5% on the GPU, and
    19 new pictures a second on screen.  "That costs less than it sounds" and
    "nothing else about the run changes" were not true on David's PC."""
    text = src("watch.sh")
    died = text[text.index('echo "[watch] the renderer died on startup:"'):]
    died = died[:died.index("        pad_gl_software\n")]
    retry = _retry_block()
    retry = retry[retry.index("UP BUT HAS NO WINDOW"):]
    retry = retry[:retry.index("    pad_gl_software\n")]
    for said in (died, retry):
        assert "costs less" not in said
        assert "nothing else about the run" not in said.lower()
        assert "videos stutter" in said


def test_the_fallback_file_is_written_only_for_a_run_that_lost_the_gpu():
    """status.sh shows the Emulate tab whatever this file says, so: cleared
    before every launch, written after a software retry came up (from either
    gate), never for software by request."""
    text = src("watch.sh")
    clear = line_of(text, 'rm -f "$HOSTLOG.fallback"')
    assert clear < line_of(text, '"${PAD_GL_SOFTWARE:-0}" = 1')
    assert clear < line_of(text, "if ! pad_gl_try; then")
    up_line = 'echo "[watch] the renderer is up in SOFTWARE (llvmpipe)."'
    died = text[text.index('echo "[watch] the renderer died on startup:"'):]
    assert line_of(died, 'echo "$GL_VERDICT" > "$HOSTLOG.fallback"') == \
        line_of(died, up_line) + 1
    retry = _retry_block()
    assert line_of(retry, 'echo surface > "$HOSTLOG.fallback"') == \
        line_of(retry, up_line) + 1
    by_request = text[text.index('"${PAD_GL_SOFTWARE:-0}" = 1'):]
    by_request = by_request[:by_request.index("\nfi\n")]
    assert ".fallback" not in by_request


def test_status_reports_the_fallback_and_only_while_running():
    """The tab reads gl_fallback; a stopped rig's stale file must not reach
    it, so the read sits after status.sh's not-running exit."""
    text = src("status.sh")
    assert line_of(text, 'echo "running=1"') < \
        line_of(text, "padglhost.log.fallback")
    assert 'echo "gl_fallback=$g"' in text


# --------------------------------------------------------------------------
# PAD-854: A RENDERER THAT DIES ON ITS DRIVER AFTER ITS WINDOW OPENED.
# --------------------------------------------------------------------------

#: The reporter's renderer log (Star Wars Pro 1.31, 2026-10-29), twice in a
#: row: the window opened, then d3d12 took long enough to fail that the old
#: ring-plus-0.3 s check had already called the renderer started.
LATE_DEATH_LOG = """\
[padglhost] window opened 1360x768 on DISPLAY=:0
libEGL warning: DRI3 error: Could not get DRI3 device
libEGL warning: Ensure your X server supports DRI3 to get accelerated rendering
Dropped Escape call with ulEscapeCode : 0x03007703
libEGL warning: egl: failed to create dri2 screen
eglInitialize failed
"""

#: A stand-in renderer: writes its log in two halves with a pause between, as
#: padglhost does around eglInitialize, and either dies or says ready.
_WAIT_DRIVER = """#!/bin/bash
RIG=$(pwd); export RIG
PAD_HOME=$RIG; export PAD_HOME
. "$RIG/padpath.sh"
: > "$RIG/log"
( echo '[padglhost] window opened 1360x768 on DISPLAY=:0' >> "$RIG/log"
  sleep 1.2
  if [ "$1" = die ]; then cat "$RIG/hostlog" >> "$RIG/log"; exit 1; fi
  echo '[padglhost] ready, waiting for the game' >> "$RIG/log"
  sleep 3 ) &
KID=$!
alive() { kill -0 "$KID" 2>/dev/null; }
START=$(date +%s%N)
pad_gl_wait_started "$RIG/log" "${2:-50}" alive; echo "RC=$?"
echo "MS=$(( ($(date +%s%N) - START) / 1000000 ))"
alive && echo "ALIVE=1" || echo "ALIVE=0"
kill "$KID" 2>/dev/null
exit 0
"""


def _wait(tmp_path, mode, tenths="50", pause="1.2"):
    driver = _WAIT_DRIVER.replace('"$1"', '"%s"' % mode).replace(
        '"${2:-50}"', tenths).replace("sleep 1.2", "sleep " + pause)
    return _drive(tmp_path, LATE_DEATH_LOG, driver)


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_renderer_that_dies_after_its_window_is_seen_dying(tmp_path):
    """The reported shape, timed for real: dead 1.2 s after its window, which
    is past the old 0.3 s check.  The wait must see the death and say so."""
    facts = _wait(tmp_path, "die")
    assert facts["RC"] == "1"
    assert facts["ALIVE"] == "0"
    assert 1000 <= int(facts["MS"]) < 4000


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_renderer_that_comes_up_is_released_on_its_ready_line(tmp_path):
    """A healthy start is released the moment it says ready - not after the
    whole bound."""
    facts = _wait(tmp_path, "ready")
    assert facts["RC"] == "0"
    assert facts["ALIVE"] == "1"
    assert int(facts["MS"]) < 4000


@pytest.mark.skipif(not BASH, reason="no bash")
def test_a_slow_live_renderer_is_left_to_the_callers_check(tmp_path):
    """Bounded: a renderer still alive and still not ready when the bound
    runs out is not called dead here; pad_gl_try's own liveness check is
    still what judges it."""
    # PAD-1411: ready only at 3 s, so a release at the 0.5 s bound is told from one on the ready line with room to
    # spare - at 1.2 s a slow macOS runner's bash start-up alone (1164 ms) crossed the old 1100 ms line
    # PAD-1991: ready only at 6 s - under a full parallel suite this box took 3588 ms to get past the 0.5 s bound
    facts = _wait(tmp_path, "ready", tenths="5", pause="6")
    assert facts["RC"] == "0"
    assert facts["ALIVE"] == "1"
    assert int(facts["MS"]) < 4500


def test_each_attempt_waits_for_the_driver_not_just_the_ring():
    """The order inside pad_gl_try: ring, THEN the driver's ready line, THEN
    the liveness verdict - so the death path, the software retry and the
    verdict see a renderer that died on eglInitialize."""
    text = src("watch.sh")
    body = text[text.index("pad_gl_try() {"):]
    body = body[:body.index("\n}\n")]
    assert line_of(body, '[ -s "$RING_HOST" ]') \
        < line_of(body, 'pad_gl_wait_started "$HOSTLOG"') \
        < line_of(body, "    pad_gl_alive")
    assert "pad_gl_alive() {" in text
    # The line the wait keys on is the one padglhost prints after the driver,
    # the context and the screen framebuffer are all up.
    host = src("padglhost.c")
    assert line_of(host, "eglInitialize(dpy") \
        < line_of(host, '"[padglhost] ready, waiting for the game')
