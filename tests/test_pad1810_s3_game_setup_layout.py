"""PAD-1810: the Spike 3 first-boot GAME SETUP screen is known by its layout too, not only its title's lettering."""
import pytest

np = pytest.importorskip("numpy")
Image = pytest.importorskip("PIL.Image")

from tests.test_pad1360_s3_guided_setup_title import P, frame  # noqa: E402


def setup_frame(path, title=True, line=True, qr=True):
    """A 1920x1080 GAME SETUP-like frame: dark red; a white title band whose lettering is NOT the measured one (a
    later title's own font); a 2 px white line down the middle; a QR-like black/white block right of it."""
    a = np.zeros((1080, 1920, 3), np.uint8)
    a[:, :] = (90, 0, 0)
    if title:
        rng = np.random.default_rng(7)
        for c in range(500, 1420, 6):
            a[40:40 + int(rng.integers(20, 140)), c:c + 4] = 255
    if line:
        a[281:1054, 959:961] = 255
    if qr:
        a[500:960, 1250:1710] = 255                      # the code's white card
        cells = np.random.default_rng(1).integers(0, 2, (21, 21)).astype(bool)
        for i in range(21):
            for j in range(21):
                if cells[i, j]:
                    y, x = 520 + i * 20, 1270 + j * 20
                    a[y:y + 20, x:x + 20] = 0
    Image.fromarray(a).save(path)
    return str(path)


def test_game_setup_lettered_another_way_is_seen_by_its_layout(tmp_path):
    f = setup_frame(tmp_path / "gs.png")
    a = np.asarray(Image.open(f).convert("RGB")).astype(np.int16)
    t = P.title_fingerprint(a)
    assert t is not None and sum(abs(v - g / 100.0) for v, g in zip(t[2], P.GAME_SETUP_TITLE)) / len(t[2]) >= 0.04
    assert P.game_setup_layout(a)
    assert P.is_game_setup(f) and not P.is_guided_setup(f)


def test_the_layout_needs_both_the_line_and_the_qr_code(tmp_path):
    assert not P.is_game_setup(setup_frame(tmp_path / "noline.png", line=False))
    assert not P.is_game_setup(setup_frame(tmp_path / "noqr.png", qr=False))


def test_a_white_block_in_the_middle_is_no_line(tmp_path):
    # Guided Setup's and the settings pages' white values sit across the centre (PAD-1360's frame)
    for name, kw in (("guided", {}), ("settings", {"fp": (30,) * 48, "x": (700, 1200)})):
        f = frame(str(tmp_path / (name + ".png")), **kw)
        a = np.asarray(Image.open(f).convert("RGB")).astype(np.int16)
        assert P._game_setup_line(a) < P.GAME_SETUP_LINE_ROWS
        assert not P.is_game_setup(f)


def test_the_measured_title_still_counts_alone(tmp_path):
    gs = frame(str(tmp_path / "gs.png"), fp=P.GAME_SETUP_TITLE, x=P.GAME_SETUP_TITLE_X, cyan=False, values=False)
    a = np.asarray(Image.open(gs).convert("RGB")).astype(np.int16)
    assert not P.game_setup_layout(a) and P.is_game_setup(gs)
