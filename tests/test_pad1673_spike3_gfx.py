"""PAD-1673: moving pictures on Spike 3's glass - the drawing route at the game's own drmModePageFlip.

A Spike 3 game (Godot 4 under Stern's glWindow) has no window surface and never calls eglSwapBuffers: it renders
into GBM buffers and shows them with drmModePageFlip. The runtime's drawing section is compiled here with its 64-bit
branch on, against PAD-1655's fake GL (tests/test_pad1655_gfx.py) and a fake libdrm / EGL: the buffer a flip shows is
read back (drmModeGetFB), exported (drmPrimeHandleToFD) and imported as an EGL image of ours behind a framebuffer of
ours, once per buffer; the stage is drawn into it upside down (a scanout buffer's row 0 is the glass's top), scaled
whole onto 1920 x 1080; every piece of the game's GL state, the read framebuffer too, is put back; glFinish comes
before the real flip; a second, smaller screen is left alone; with no GL context nothing is drawn; and when the mode
ends our images and framebuffers are let go. The rig half (Star Wars ELG 1.10 in tools/spike3_emu) is in
docs/plans/video_mode_spike3.md.
"""
import pytest

from pinball_decryptor.plugins.stern import gfx_set as G
from tests import test_pad1655_gfx as T

FAKES = r"""
/* ---- the Spike 3 side: libdrm, EGL and the framebuffer calls ---- */
static unsigned finishes, destroyed, ctx_on = 1, getfbs;
static flip_drm_fb fbs[3];
static flip_drm_fb *x_GetFB(int fd, unsigned fb)
{
    int i = fb == 101 ? 0 : fb == 102 ? 1 : 2;
    getfbs++;
    fbs[i].fb_id = fb; fbs[i].width = i == 2 ? 800 : 1920; fbs[i].height = i == 2 ? 480 : 1080;
    fbs[i].pitch = fbs[i].width * 4; fbs[i].bpp = 32; fbs[i].depth = 24; fbs[i].handle = fb - 100;
    return &fbs[i];
}
static void x_FreeFB(flip_drm_fb *f) { }
static int x_Prime(int fd, unsigned h, unsigned fl, int *out) { *out = 1000 + (int)h; return 0; }
static void *x_Ctx(void) { return ctx_on ? (void *)1 : 0; }
static void *x_Dpy(void) { return (void *)2; }
static void *x_CreateImage(void *d, void *c, unsigned target, void *b, const int *a)
{
    int i;
    printf("image target=0x%x", target);
    for (i = 0; a[i] != 0x3038; i += 2) printf(" %x=%d", a[i], a[i + 1]);
    printf("\n");
    return (void *)(unsigned long)(0x10000 + a[7]);
}
static unsigned x_DestroyImage(void *d, void *i) { destroyed++; return 1; }
static void x_ImageTex(unsigned t, void *img) { printf("imgtex tex=%d img=%lx\n", S.tex[S.unit - GX_TEXTURE0], (unsigned long)img); }
static void x_DelFbs(int n, const unsigned *f) { int i; for (i = 0; i < n; i++) printf("delfb %u\n", f[i]); }
static void x_Attach(unsigned t, unsigned a, unsigned tt, unsigned tex, int l) { printf("attach fb=%d tex=%u\n", S.fb, tex); }
static unsigned x_Status(unsigned t) { return 0x8CD5; }
static void x_Finish(void) { finishes++; printf("finish\n"); }
static int x_flip(int fd, unsigned crtc, unsigned fb, unsigned flags, void *data)
{ printf("flip crtc=%u fb=%u\n", crtc, fb); return 0; }
static unsigned cur_fb = 101, cur_crtc = 51;
static int close(int fd) { printf("close %d\n", fd); return 0; }
"""

MAIN = r"""
static const struct pm_mode mode = { .name = "T" };
int main(int argc, char **argv)
{
    int set, orb;
    struct pm_quad q = { 0 };
    gx.GetIntegerv = f_GetIntegerv; gx.IsEnabled = f_IsEnabled; gx.Enable = f_Enable; gx.Disable = f_Disable;
    gx.BlendFuncSeparate = f_BlendFuncSeparate; gx.BlendEquationSeparate = f_BlendEquationSeparate;
    gx.Viewport = f_Viewport; gx.UseProgram = f_UseProgram; gx.BindBuffer = f_BindBuffer; gx.GenBuffers = f_Gen;
    gx.BufferData = f_BufferData; gx.BindFramebuffer = f_BindFramebuffer; gx.VertexAttribPointer = f_VAP;
    gx.EnableVertexAttribArray = f_EVAA; gx.DrawArrays = f_DrawArrays; gx.CreateShader = f_CreateShader;
    gx.ShaderSource = f_ShaderSource; gx.CompileShader = f_CompileShader; gx.GetShaderiv = f_GetShaderiv;
    gx.CreateProgram = f_CreateProgram; gx.AttachShader = f_AttachShader; gx.BindAttribLocation = f_BindAttribLocation;
    gx.LinkProgram = f_LinkProgram; gx.GetProgramiv = f_GetProgramiv; gx.GetUniformLocation = f_GetUniformLocation;
    gx.Uniform4f = f_Uniform4f; gx.Uniform1i = f_Uniform1i; gx.Uniform1f = f_Uniform1f; gx.GenTextures = f_GenTextures;
    gx.DeleteTextures = f_DeleteTextures; gx.BindTexture = f_BindTexture; gx.ActiveTexture = f_ActiveTexture;
    gx.TexImage2D = f_TexImage2D; gx.TexParameteri = f_TexParameteri; gx.GenVertexArrays = f_Gen;
    gx.BindVertexArray = f_BindVertexArray; gx.GetBooleanv = f_GetBooleanv; gx.ColorMask = f_ColorMask;
    fx.GetFB = x_GetFB; fx.FreeFB = x_FreeFB; fx.PrimeHandleToFD = x_Prime; fx.CurrentContext = x_Ctx;
    fx.CurrentDisplay = x_Dpy; fx.CreateImage = x_CreateImage; fx.DestroyImage = x_DestroyImage;
    fx.ImageTargetTexture = x_ImageTex; fx.GenFramebuffers = f_Gen; fx.DeleteFramebuffers = x_DelFbs;
    fx.FramebufferTexture2D = x_Attach; fx.CheckFramebufferStatus = x_Status; fx.Finish = x_Finish;
    flip_next = x_flip;
    gfx_armed = 1;
    /* the game's state at its flip: its own framebuffers bound (draw 77, read 78), none of the rest ours */
    S.prog = 7; S.abuf = 3; S.fb = 77; S.rfb = 78; S.vp[2] = 1920; S.vp[3] = 1080; S.vao = 5; S.unit = GX_TEXTURE0 + 2;
    S.tex[0] = 11; S.tex[2] = 12; S.bf[0] = 1; S.bf[1] = GX_ONE_MINUS_SRC_ALPHA; S.bf[2] = 1; S.bf[3] = GX_ONE_MINUS_SRC_ALPHA;
    S.eq[0] = S.eq[1] = GX_FUNC_ADD; S.caps[0] = S.caps[2] = S.caps[3] = 1; S.mask[0] = S.mask[1] = S.mask[2] = S.mask[3] = 1;
    current = &mode;
    set = pm_gfx_load(argv[1]);
    orb = pm_gfx_picture(set, "orb");
    swap("idle");                                     /* the set goes to GL; no buffer looked at */
    printf("getfb %u\n", getfbs);
    pm_gfx_begin();
    q.pic = orb; q.alpha = 1; q.depth = 1;
    pm_gfx_quad(&q);
    pm_gfx_end();
    swap("draw101");
    printf("xf %.7f %.7f %.7f %.7f\n", xf[0], xf[1], xf[2], xf[3]);
    cur_fb = 102; swap("draw102");
    cur_fb = 101; swap("again101");
    printf("second screen\n");
    cur_crtc = 52; cur_fb = 103; swap("second");
    cur_crtc = 51;
    ctx_on = 0; cur_fb = 101; swap("noctx"); ctx_on = 1;
    fake_ms = 61000;
    running_ok = 0;                                   /* the mode ends */
    gfx_tick();
    swap("ended");
    printf("destroyed %u live %u bad %u\n", destroyed, live_tex, bad);
    return 0;
}
"""


def _harness():
    h = T.HARNESS
    h = h[:h.index("static const struct pm_mode mode = { .name = \"T\" };")]
    # the 64-bit branch of the section (pm_addr stays the host's: only the drawing is compiled here)
    h = "#undef PM_A64\n#define PM_A64 1\nextern void *dlsym(void *, const char *);\n" + h
    h = h.replace("extern int close(int);\n", "")
    # the read framebuffer: the fake GL keeps it as a real one does
    h = h.replace("static struct { int prog, abuf, fb, vp[4],", "static struct { int prog, abuf, fb, rfb, vp[4],")
    h = h.replace("    case GX_FRAMEBUFFER_BINDING: *v = S.fb; break;\n",
                  "    case GX_FRAMEBUFFER_BINDING: *v = S.fb; break;\n"
                  "    case GX_READ_FRAMEBUFFER_BINDING: *v = S.rfb; break;\n")
    h = h.replace("static void f_BindFramebuffer(unsigned t, unsigned f) { S.fb = f; }",
                  "static void f_BindFramebuffer(unsigned t, unsigned f)\n"
                  "{ if (t != GX_READ_FRAMEBUFFER) S.fb = f; if (t != GX_DRAW_FRAMEBUFFER) S.rfb = f; }")
    # a draw is ours when it goes into one of our framebuffers on the flipped buffers
    h = h.replace("S.abuf == (int)gx_buf && S.fb == 0,", "S.abuf == (int)gx_buf && S.fb >= 100 && S.fb == S.rfb,")
    h = h.replace("    gfx_swap(0, 0);\n", "    flip_wrap(9, cur_crtc, cur_fb, 0, 0);\n")
    section = T._section()
    # the fakes (the section's flip_drm_fb and fx, the fake GL's state) go before swap(), which flips
    h = h.replace("@SECTION@", "static int close(int fd);\n" + section)
    h = h.replace("static unsigned swaps_on;\n", FAKES + "static unsigned swaps_on;\n")
    # the music screen (PAD-2802) is not up: its stand-ins were in the part of the harness cut off above
    return h + "static int mvz_take(void) { return 0; }\nstatic void mvz_draw(void) { }\n" + MAIN


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    from tests import test_spike2_mode_roster as R
    tmp = tmp_path_factory.mktemp("gfx3")
    good = tmp / "t.padgfx"
    G.write(str(good), T._pictures(), [T._font()])
    out = R._host_run(tmp, _harness(), flags=("-I" + str(T.SDK), "-no-pie"), args=(str(good),))
    return out.splitlines()


def _between(out, a, b):
    i = out.index(a)
    j = out.index(b, i + 1)
    return out[i + 1:j]


def test_nothing_is_looked_up_until_there_is_something_to_draw(run):
    """Loading the set sends it to GL at the flip, but no buffer of the game's is read back or imported for that."""
    assert "getfb 1" in run                           # only the main screen's size, once
    assert not [l for l in run[:run.index("getfb 1")] if l.startswith(("image ", "attach ", "draw "))]
    assert "swap idle restored=1" in run


def test_each_buffer_is_imported_once_and_drawn_into(run):
    imgs = [l for l in run if l.startswith("image ")]
    # EGL_LINUX_DMA_BUF_EXT; width, height, XRGB8888, the exported fd, offset 0, pitch: the buffer as the game made it
    assert imgs == ["image target=0x3270 3057=1920 3056=1080 3271=875713112 3272=1001 3273=0 3274=7680",
                    "image target=0x3270 3057=1920 3056=1080 3271=875713112 3272=1002 3273=0 3274=7680"]
    assert "close 1001" in run and "close 1002" in run         # the image holds the buffer, not our fd
    attaches = [l for l in run if l.startswith("attach ")]
    assert len(attaches) == 2                         # 101 again: its framebuffer kept, nothing made anew
    ours = {l.split("fb=")[1].split()[0] for l in attaches}
    draws = [l for l in run if l.startswith("draw ")]
    assert draws and all(" ours=1 " in l and l.endswith("vp=1920,1080") for l in draws)
    assert len(ours) == 2


def test_the_games_state_is_put_back_and_ours_is_finished_before_the_flip(run):
    for tag in ("draw101", "draw102", "again101", "noctx", "ended"):
        assert "swap %s restored=1" % tag in run, tag
    # on every drawn flip: our draw, then glFinish, then the game's own flip of the same buffer
    i = run.index("swap idle restored=1")
    j = run.index("second screen")
    seq = [l for l in run[i:j] if l.startswith(("draw ", "finish", "flip "))]
    assert seq == ["draw " + seq[0][5:], "finish", "flip crtc=51 fb=101",
                   "draw " + seq[3][5:], "finish", "flip crtc=51 fb=102",
                   "draw " + seq[6][5:], "finish", "flip crtc=51 fb=101"]


def test_the_stage_goes_in_upside_down_scaled_whole_onto_1920_by_1080(run):
    xf = [float(v) for v in next(l for l in run if l.startswith("xf ")).split()[1:]]
    k = 1080 / 768                                    # min(1920 / 1360, 1080 / 768): no stretch, bars at the sides
    ox = (1920 - 1360 * k) / 2
    assert xf == pytest.approx([2 * k / 1920, 2 * k / 1080, 2 * ox / 1920 - 1, -1], abs=1e-6)
    assert xf[1] > 0                                  # stage y down = buffer row up = glass down


def test_a_second_smaller_screen_and_a_flip_without_context_are_left_alone(run):
    body = _between(run, "second screen", "swap second restored=1")
    assert body == ["flip crtc=52 fb=103"]
    body = _between(run, "swap second restored=1", "swap noctx restored=1")
    assert [l for l in body if not l.startswith("say ")] == ["flip crtc=51 fb=101"]
    assert any("no GL context" in l for l in run if l.startswith("say "))


def test_an_ended_mode_lets_the_games_buffers_go(run):
    body = _between(run, "swap noctx restored=1", "swap ended restored=1")
    assert sorted(l for l in body if l.startswith("delfb ")) == ["delfb %s" % n for n in sorted(
        l.split("fb=")[1].split()[0] for l in run if l.startswith("attach "))]
    assert body[-1] == "flip crtc=51 fb=101"
    last = run[-1].split()
    # both images gone, our two textures on them deleted (only the white texel stays, as on Spike 2), no bad GL call
    assert last[:2] == ["destroyed", "2"] and last[3] == "1" and last[5] == "0"
