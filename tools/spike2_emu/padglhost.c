/* padglhost.c - native x86-64 renderer for the emulated game.
 *
 * Creates the shared ring, then decodes the GL command stream the guest stub
 * (glbridge.c) writes into it and replays it on a real GLES context via EGL.
 * Run it BEFORE the game; it creates the ring and waits.
 *
 *   gcc -O2 -o padglhost padglhost.c -l:libEGL.so.1
 *   GALLIUM_DRIVER=d3d12 ./padglhost /dev/shm/padgl     # GPU  (measured 914 fps)
 *   ./padglhost /dev/shm/padgl                          # llvmpipe (214 fps)
 *
 * GLES entry points come from eglGetProcAddress so libgles2 need not be
 * installed, and the game's own `#version 300 es` shaders are replayed
 * VERBATIM. Forwarding calls rather than reimplementing them is the whole
 * point: there is no translation layer here to get subtly wrong.
 *
 * Guest FBO 0 means "the screen". The host's real FBO 0 is a tiny pbuffer, so
 * guest 0 is redirected to a texture-backed FBO of the display size, which is
 * also what makes glReadPixels for frame dumps possible.
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <fcntl.h>
#include <unistd.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <signal.h>
#include <dirent.h>
#include <errno.h>
#include <math.h>
#include <pthread.h>

#include "padgl.h"
#include "padvid.h"
#include "padvidhd.h"

typedef void *EGLDisplay, *EGLConfig, *EGLContext, *EGLSurface;
typedef int EGLint;
typedef unsigned int EGLenum, EGLBoolean;
extern EGLDisplay eglGetDisplay(void *);
extern EGLBoolean eglInitialize(EGLDisplay, EGLint *, EGLint *);
extern EGLBoolean eglChooseConfig(EGLDisplay, const EGLint *, EGLConfig *, EGLint, EGLint *);
extern EGLBoolean eglBindAPI(EGLenum);
extern EGLContext eglCreateContext(EGLDisplay, EGLConfig, EGLContext, const EGLint *);
extern EGLSurface eglCreatePbufferSurface(EGLDisplay, EGLConfig, const EGLint *);
extern EGLBoolean eglMakeCurrent(EGLDisplay, EGLSurface, EGLSurface, EGLContext);
extern void (*eglGetProcAddress(const char *))(void);
extern EGLint eglGetError(void);

static const unsigned char *(*p_glGetString)(unsigned);
static void (*p_glViewport)(int,int,int,int);
static void (*p_glScissor)(int,int,int,int);
static void (*p_glClearColor)(float,float,float,float);
static void (*p_glClear)(unsigned);
static void (*p_glEnable)(unsigned);
static void (*p_glDisable)(unsigned);
static void (*p_glBlendFunc)(unsigned,unsigned);
static void (*p_glBlendFuncSeparate)(unsigned,unsigned,unsigned,unsigned);
static void (*p_glBlendEquation)(unsigned);
static void (*p_glBlendEquationSeparate)(unsigned,unsigned);
static void (*p_glGenTextures)(int,unsigned*);
static void (*p_glDeleteTextures)(int,const unsigned*);
static unsigned char (*p_glIsTexture)(unsigned);           /* PAD-2547 */
static unsigned char (*p_glIsBuffer)(unsigned);
static void (*p_glBindTexture)(unsigned,unsigned);
static void (*p_glActiveTexture)(unsigned);
static void (*p_glTexImage2D)(unsigned,int,int,int,int,int,unsigned,unsigned,const void*);
static void (*p_glTexSubImage2D)(unsigned,int,int,int,int,int,unsigned,unsigned,const void*);
static void (*p_glCompressedTexImage2D)(unsigned,int,unsigned,int,int,int,int,const void*);
static void (*p_glCompressedTexSubImage2D)(unsigned,int,int,int,int,int,unsigned,int,const void*);
static void (*p_glTexParameteri)(unsigned,unsigned,int);
static void (*p_glGenBuffers)(int,unsigned*);
static void (*p_glDeleteBuffers)(int,const unsigned*);
static void (*p_glBindBuffer)(unsigned,unsigned);
static void (*p_glBufferData)(unsigned,long,const void*,unsigned);
static void (*p_glBufferSubData)(unsigned,long,long,const void*);
static void (*p_glGenVertexArrays)(int,unsigned*);
static void (*p_glBindVertexArray)(unsigned);
static void (*p_glVertexAttribPointer)(unsigned,int,unsigned,unsigned char,int,const void*);
static void (*p_glEnableVertexAttribArray)(unsigned);
static void (*p_glDisableVertexAttribArray)(unsigned);
static unsigned (*p_glCreateShader)(unsigned);
static void (*p_glShaderSource)(unsigned,int,const char*const*,const int*);
static void (*p_glCompileShader)(unsigned);
static void (*p_glGetShaderiv)(unsigned,unsigned,int*);
static void (*p_glGetShaderInfoLog)(unsigned,int,int*,char*);
static unsigned (*p_glCreateProgram)(void);
static void (*p_glAttachShader)(unsigned,unsigned);
static void (*p_glBindAttribLocation)(unsigned,unsigned,const char*);
static void (*p_glLinkProgram)(unsigned);
static void (*p_glGetProgramiv)(unsigned,unsigned,int*);
static void (*p_glGetProgramInfoLog)(unsigned,int,int*,char*);
static void (*p_glUseProgram)(unsigned);
static int  (*p_glGetUniformLocation)(unsigned,const char*);
static int  (*p_glGetAttribLocation)(unsigned,const char*);
static void (*p_glUniform1f)(int,float);
static void (*p_glUniform1i)(int,int);
static void (*p_glUniform2f)(int,float,float);
static void (*p_glUniform3f)(int,float,float,float);
static void (*p_glUniform4f)(int,float,float,float,float);
static void (*p_glUniform4fv)(int,int,const float*);
static void (*p_glUniformMatrix4fv)(int,int,unsigned char,const float*);
static void (*p_glGenFramebuffers)(int,unsigned*);
static void (*p_glBindFramebuffer)(unsigned,unsigned);
/* PAD-1090: PADGL_PRESENTTEX, Spike 3's frame boundary, blits a texture */
static void (*p_glBlitFramebuffer)(int,int,int,int,int,int,int,int,unsigned,unsigned);
static void (*p_glFramebufferTexture2D)(unsigned,unsigned,unsigned,unsigned,int);
static unsigned (*p_glCheckFramebufferStatus)(unsigned);
static void (*p_glDrawArrays)(unsigned,int,int);
static void (*p_glDrawElements)(unsigned,int,unsigned,const void*);
static void (*p_glReadPixels)(int,int,int,int,unsigned,unsigned,void*);
static void (*p_glFinish)(void);
static unsigned (*p_glGetError)(void);
static void (*p_glGetIntegerv)(unsigned,int*);
static void (*p_glGetVertexAttribiv)(unsigned,unsigned,int*);
/* PAD-358's GPU video conversion pass. */
static void (*p_glPixelStorei)(unsigned,int);
static void (*p_glColorMask)(unsigned char,unsigned char,unsigned char,unsigned char);
static void (*p_glBindSampler)(unsigned,unsigned);
/* Only the GL world journal's reset uses these four - live dispatch never
 * deletes shaders/programs/VAOs/FBOs (and defers buffer/texture deletes). */
static void (*p_glDeleteShader)(unsigned);
static void (*p_glDeleteProgram)(unsigned);
static void (*p_glDeleteVertexArrays)(int,const unsigned*);
static void (*p_glDeleteFramebuffers)(int,const unsigned*);

static void load_gl(void)
{
#define LOAD(n) do { *(void **)&p_##n = (void *)eglGetProcAddress(#n); \
        if (!p_##n) { fprintf(stderr, "padglhost: missing %s\n", #n); exit(1); } } while (0)
    LOAD(glGetString); LOAD(glViewport); LOAD(glScissor); LOAD(glClearColor);
    LOAD(glClear); LOAD(glEnable); LOAD(glDisable); LOAD(glBlendFunc);
    LOAD(glBlendFuncSeparate); LOAD(glBlendEquation); LOAD(glBlendEquationSeparate);
    LOAD(glGenTextures); LOAD(glDeleteTextures); LOAD(glIsTexture); LOAD(glIsBuffer); LOAD(glBindTexture);
    LOAD(glActiveTexture); LOAD(glTexImage2D); LOAD(glTexSubImage2D);
    LOAD(glCompressedTexImage2D); LOAD(glCompressedTexSubImage2D);
    LOAD(glTexParameteri);
    LOAD(glGenBuffers); LOAD(glDeleteBuffers); LOAD(glBindBuffer);
    LOAD(glBufferData); LOAD(glBufferSubData);
    LOAD(glGenVertexArrays); LOAD(glBindVertexArray); LOAD(glVertexAttribPointer);
    LOAD(glEnableVertexAttribArray); LOAD(glDisableVertexAttribArray);
    LOAD(glCreateShader); LOAD(glShaderSource); LOAD(glCompileShader);
    LOAD(glGetShaderiv); LOAD(glGetShaderInfoLog); LOAD(glCreateProgram);
    LOAD(glAttachShader); LOAD(glBindAttribLocation); LOAD(glLinkProgram);
    LOAD(glGetProgramiv); LOAD(glGetProgramInfoLog); LOAD(glUseProgram);
    LOAD(glGetUniformLocation); LOAD(glUniform1f); LOAD(glUniform1i);
    LOAD(glUniform2f); LOAD(glUniform3f); LOAD(glUniform4f); LOAD(glUniform4fv);
    LOAD(glUniformMatrix4fv); LOAD(glGenFramebuffers); LOAD(glBindFramebuffer);
    LOAD(glFramebufferTexture2D); LOAD(glCheckFramebufferStatus);
    LOAD(glBlitFramebuffer);
    LOAD(glDrawArrays); LOAD(glDrawElements); LOAD(glReadPixels);
    LOAD(glFinish); LOAD(glGetError); LOAD(glGetIntegerv);
    LOAD(glGetVertexAttribiv); LOAD(glGetAttribLocation);
    LOAD(glDeleteShader); LOAD(glDeleteProgram);
    LOAD(glDeleteVertexArrays); LOAD(glDeleteFramebuffers);
    LOAD(glPixelStorei); LOAD(glColorMask); LOAD(glBindSampler);
#undef LOAD
}

/* ---- guest name -> real GL name ---- */
#define MAXNAME 4096
#ifndef MAXPROG                  /* overridable; glbridge.c must agree (PAD-1090) */
#define MAXPROG 128
#endif
#define MAXUNI  32
static unsigned map_tex[MAXNAME], map_buf[MAXNAME], map_obj[MAXNAME];
/* ★ ITEM 51: which guest textures have STORAGE. A texture the game defines
 * only through glTexDirectVIVMap (star_wars maps its playfield-LCD
 * framebuffer this way, 1360x768, then renders INTO it through an FBO) has
 * no host-side storage at attach time, the FBO is INCOMPLETE, and GL
 * silently drops every draw of the LCD scene - real clip content in, zero
 * pixels out, no error the guest can see because the bridge's
 * glCheckFramebufferStatus answers a canned COMPLETE. FBOTEX allocates
 * storage for a storage-less attachment (probe: stage A readback err 0x506
 * = incomplete READ framebuffer, stage B a faithful composite of zeros). */
static unsigned char tex_stored[MAXNAME];
static unsigned map_vao[1024], map_fbo[256];
/* Graveyards for DELBUF and DELTEX - deleted host objects are PARKED, not
 * freed, and the guest-name mapping is KEPT, because immediate deletion
 * breaks restored save states two ways (see the PADGL_DELBUF case): the
 * bound VAO's attachment zeroes (the SIGSEGV), and a restored guest's
 * re-bind of a torn-down name lands on 0 - black textures and skipped
 * draws, the "incomplete scenes" a tester saw after a load.  Each entry is
 * (guest name, host object); when the FIFO wraps, the oldest is truly
 * deleted and its map entry scrubbed only if the guest has not re-genned
 * the name meanwhile.  Buffers are KB-scale so 4096 ride; textures are
 * MB-scale so 256 - a couple of scene teardowns' worth, which is the whole
 * window a restore can reach back into. */
#define GRAVE_N  4096
#define TGRAVE_N 256
static unsigned grave_buf_name[GRAVE_N], grave_buf_obj[GRAVE_N], grave_head;
static unsigned grave_tex_name[TGRAVE_N], grave_tex_obj[TGRAVE_N], tgrave_head;
/* Draw-guard state - see PADGL_DRAWARRAYS.  Per VAO: which attribs are
 * enabled, which were specified with a real ARRAY_BUFFER bound, and whether
 * an element buffer is attached.  A draw whose enabled attribs are not all
 * buffer-backed would make GL read CLIENT memory at the recorded offset
 * (the restored-guest SIGSEGV, worst on a cross-session load where none of
 * the guest's buffer names exist yet), so dispatch skips it instead. */
static unsigned cur_vao_g;                 /* guest name of the bound VAO   */
static unsigned cur_array_buf;             /* host object bound to 0x8892   */
static unsigned short vao_on[1024], vao_backed[1024];
static unsigned char  vao_elem[1024];
static unsigned draws_skipped;
static int  uni_loc[MAXPROG][MAXUNI];
static char uni_name[MAXPROG][MAXUNI][40];
static int  attr_loc[MAXPROG][PADGL_ATTR_PER_PROG];
static char attr_name[MAXPROG][PADGL_ATTR_PER_PROG][40];

/* Below the token base the value is a real index the shader fixed with a
 * layout qualifier; at or above it, it is (program, slot) to resolve by name. */
static int attr_resolve(unsigned tok)
{
    unsigned g, slot;
    if (tok < PADGL_ATTR_TOKEN_BASE) return (int)tok;
    tok -= PADGL_ATTR_TOKEN_BASE;
    g = tok / PADGL_ATTR_PER_PROG;
    slot = tok % PADGL_ATTR_PER_PROG;
    if (g >= MAXPROG || slot >= PADGL_ATTR_PER_PROG) return -1;
    return attr_loc[g][slot];
}

/* ---- PAD-1090, Spike 3: the GLES 3 calls Godot 4 uses (padgl.h, the ops
 * after PADGL_PRESENTTEX). Loaded on first use, so a Spike 2 run that never
 * sends them never looks them up. */
static void (*p_glDrawArraysInstanced)(unsigned,int,int,int);
static void (*p_glDrawElementsInstanced)(unsigned,int,unsigned,const void*,int);
static void (*p_glVertexAttribDivisor)(unsigned,unsigned);
static void (*p_glVertexAttribIPointer)(unsigned,int,unsigned,int,const void*);
static void (*p_glVertexAttrib4f)(unsigned,float,float,float,float);
static void (*p_glVertexAttribI4ui)(unsigned,unsigned,unsigned,unsigned,unsigned);
static unsigned (*p_glGetUniformBlockIndex)(unsigned,const char*);
static void (*p_glUniformBlockBinding)(unsigned,unsigned,unsigned);
static void (*p_glBindBufferBase)(unsigned,unsigned,unsigned);
static void (*p_glBindBufferRange)(unsigned,unsigned,unsigned,long,long);
static void (*p_glUniformNf[4])(int,int,const float*);
static void (*p_glUniformNi[4])(int,int,const int*);
static void (*p_glUniformNui[4])(int,int,const unsigned*);
static void (*p_glUniformMN[3])(int,int,unsigned char,const float*);
static void (*p_glDepthMask)(unsigned char);
static void (*p_glCullFace)(unsigned);
static void (*p_glFrontFace)(unsigned);
static void (*p_glDepthFunc)(unsigned);
static void (*p_glClearDepthf)(float);
static void (*p_glBlendColor)(float,float,float,float);
static void (*p_glTexImage3D)(unsigned,int,int,int,int,int,int,unsigned,unsigned,const void*);
static void (*p_glTexSubImage3D)(unsigned,int,int,int,int,int,int,int,unsigned,unsigned,const void*);
static void (*p_glGenerateMipmap)(unsigned);
static void (*p_glTexStorage2D)(unsigned,int,unsigned,int,int);
static int s3gl_loaded;

static void s3gl_load(void)
{
    static const char *nf[4] = { "glUniform1fv", "glUniform2fv", "glUniform3fv", "glUniform4fv" };
    static const char *ni[4] = { "glUniform1iv", "glUniform2iv", "glUniform3iv", "glUniform4iv" };
    static const char *nu[4] = { "glUniform1uiv", "glUniform2uiv", "glUniform3uiv", "glUniform4uiv" };
    static const char *nm[3] = { "glUniformMatrix2fv", "glUniformMatrix3fv", "glUniformMatrix4fv" };
    int i;
    if (s3gl_loaded) return;
    s3gl_loaded = 1;
#define LOAD3(n) (*(void **)&p_##n = (void *)eglGetProcAddress(#n))
    LOAD3(glDrawArraysInstanced); LOAD3(glDrawElementsInstanced);
    LOAD3(glVertexAttribDivisor); LOAD3(glVertexAttribIPointer);
    LOAD3(glVertexAttrib4f); LOAD3(glVertexAttribI4ui);
    LOAD3(glGetUniformBlockIndex); LOAD3(glUniformBlockBinding);
    LOAD3(glBindBufferBase); LOAD3(glBindBufferRange);
    LOAD3(glDepthMask); LOAD3(glCullFace); LOAD3(glFrontFace); LOAD3(glDepthFunc);
    LOAD3(glClearDepthf); LOAD3(glBlendColor);
    LOAD3(glTexImage3D); LOAD3(glTexSubImage3D); LOAD3(glGenerateMipmap);
    LOAD3(glTexStorage2D);
#undef LOAD3
    for (i = 0; i < 4; i++) {
        *(void **)&p_glUniformNf[i] = (void *)eglGetProcAddress(nf[i]);
        *(void **)&p_glUniformNi[i] = (void *)eglGetProcAddress(ni[i]);
        *(void **)&p_glUniformNui[i] = (void *)eglGetProcAddress(nu[i]);
    }
    for (i = 0; i < 3; i++)
        *(void **)&p_glUniformMN[i] = (void *)eglGetProcAddress(nm[i]);
}

static char *shader_src[MAXNAME];
static unsigned long shader_len[MAXNAME];

static padgl_hdr *hdr;
static unsigned char *ring;
static unsigned int ring_bytes;
static int fb_w = 1920, fb_h = 1080;
/* PAD-2526: PAD_GL_SCALE - the game's screen DRAWN bigger than the game thinks
 * it is, so that a 1080p or 4K copy of its videos (padvidhd.h) keeps its
 * detail. The guest is told fb_w x fb_h as ever and goes on naming viewports
 * and scissors in those pixels; what it draws lands in a target of
 * drw_w x drw_h, with those two scaled on the way in (guest_view). Everything
 * that reads the screen back reads drw_w x drw_h. At 1, the default, they are
 * the same numbers and nothing here does anything. */
static int drw_w = 1920, drw_h = 1080;
static double drw_scale = 1.0;
static unsigned fbo_screen, tex_screen;
static volatile int stop_now;
static long frames_done;
/* item 11: video frames uploaded, and how many carried a NEW ring offset. */
static long vid_uploads, vid_distinct;
static unsigned vid_last_off = 0xffffffffu;
/* item 11: where padglhost's per-frame time goes. */
static double conv_us, swap_us;
/* PAD-358: the time spent HANDING a video frame to GL - glTexImage2D of the
 * RGBA frame on the CPU path, the three plane uploads and the conversion
 * draw on the GPU path. This is where PAD-357's 190 ms memcpy hid, and the
 * one number the two paths can be compared on (conv is ~0 on the GPU). */
static double up_us;
static long vid_last_frame, vid_swaphist[6];
/* ★ ITEM 27, the star_wars black flicker: WHAT EACH SWAP ACTUALLY CARRIED.
 * The Windows-side capture measured 32.8% BLACK frames (236 runs, median 2
 * frames, evenly spread) while every delivery counter read clean and this
 * process drew a flat 60 fps - so the black is being DRAWN, and the question
 * is what the game put in each frame. Per swap: which padvid channels had a
 * video texture uploaded since the previous swap (a bitmask), and whether any
 * draw call happened at all. If the masks ALTERNATE between two channel sets,
 * the game is interleaving two scene compositions into one surface at 60 Hz,
 * and the darker scene is the flicker; if no-draw swaps dominate, it is
 * clear+swap. One histogram splits the theories in one run. */
static long swap_content_hist[16];       /* video-channel bitmask, ch0..ch3 */
static long swap_content_hi;             /* any channel >= 4 saw an upload  */
static long swap_nodraw, swap_total;
static unsigned swap_vidmask;            /* since the last SWAP */
static int swap_draws;
/* item 44: the same histogram per display. Before routing, the two scenes'
 * masks interleaved in ONE histogram (item 27's `2x60 4x60`); split, each
 * display's masks should be a single family, which is the no-flicker
 * evidence the item's acceptance asks for. */
static long swap2_content_hist[16];
static long swap2_content_hi;
static long swap2_nodraw, swap2_total;
/* item 44: the guest's CURRENT framebuffer name, shadowed at BINDFBO, so a
 * target switch knows whether guest FBO 0 is live and must be rebound to
 * the new display's texture right now. */
static unsigned cur_guest_fbo;
static int guest_vp[4], guest_sc[4];    /* PAD-2526, as the guest named them */
static unsigned guest_vp_set, guest_sc_set;
static unsigned short fbo_tex[256];     /* guest fbo -> its colour texture   */
static unsigned char tex_scaled[MAXNAME];   /* drawn drw_scale times bigger  */
/* PAD-2532: a Spike 3 game never draws into FBO 0. Its screen is a texture of
 * its own (PADGL_PRESENTTEX), so drawing bigger means making THAT bigger. Set
 * by s3run.sh; a Spike 2 run's own framebuffers keep the size the game gave. */
static int scale_targets;
static unsigned tex_native[MAXNAME][3];     /* ifmt, fmt, type of a scaled one */
static int gl_tick;             /* PAD_GL_TICK=1: draw the per-swap counter */
static double now_s(void);
static const char *dump_dir;
static int dump_every = 30, dump_max = 40, dumped;
static long unknown_ops;
static int  dbg;
/* Which frames PADGL_DEBUG=3 dumps op-by-op. Fixed at 60..62 originally, which
 * only ever showed the steady state; the splash lives in the first few frames,
 * so the window has to be movable to compare the two. */
static long seq_from = 60, seq_to = 62;
/* item 43: the interesting frame is one the run reaches MINUTES in, after a
 * menu walk whose frame number nobody can predict at launch - the env window
 * above cannot aim at it. Touching /tmp/padgl_dumpseq (checked once per SWAP,
 * one access() per frame) arms a one-frame op-by-op dump of the NEXT frame,
 * live, whatever PADGL_DEBUG said at start. The trigger file is unlinked as
 * it is consumed so each touch dumps exactly one frame. */
static int seq_trigger_armed;
/* ★ ITEM 43's MENU DETECTOR LIVED HERE AND IS GONE (item fixed 2026-08-12).
 * It classified every draw by shader program so the guest could be told "you
 * are in the service menu" - a clean signal, run-verified with no false
 * positives - built to feed a lie in the video shim that turned out to be
 * unnecessary. The band was glbridge.c sending the VIDEO's Vivante texture
 * registration for the MENU's texture; see the tombstone in gstvid.c. If a
 * future item wants a menu signal, it is in the history at ca0ab7c~1, about
 * forty lines. */
static unsigned cur_tex_unit_binding;
/* The MIN_FILTER the GAME set on each texture, 0 when it never set one.
 *
 * It used to be a bare "did the game set one" flag, which cannot tell LINEAR
 * from LINEAR_MIPMAP_LINEAR - and for the video path that distinction is the
 * whole ballgame. We upload level 0 and nothing else, so a MIPMAP filter can
 * never be satisfied here, while on the machine a Vivante DIRECT texture is
 * complete by construction and the same call is harmless. */
static unsigned short min_filter_val[MAXNAME];

/* ---- video: the other half of PADGL_TEXDIRECT ---------------------------
 *
 * The guest normally sends only a byte offset, because the frame is already in
 * the block padvidhost.py decodes into and this process can open it too. That
 * keeps 1.5 MB per frame out of the emulated guest AND out of the GL ring; the
 * inline form exists only as a fallback for a pointer that is not in the ring.
 */
static const unsigned char *vid_ring;
static const struct padvid_shm *vid_hdr;
static long vid_texdirect, vid_dropped;
static long vid_hdshown;                /* PAD-2526: uploads that used the bigger copy */
/* PAD-358's GPU conversion pass - see yuv_to_bound_tex(). */
static int vid_cpuconv;              /* PAD_VID_CPUCONV=1                  */
static int vid_gpucheck;             /* PAD_VID_GPUCHECK=<frames>          */
static int yuv_state;                /* 0 not built, 1 ready, -1 failed    */
static unsigned yuv_prog, yuv_vao, yuv_fbo, yuv_tex[3], yuv_tw[3], yuv_th[3];
/* The size the GPU pass last allocated on each guest texture: a frame of the
 * same size renders into the storage already there, a new size (or a texture
 * something else re-specified - see yuv_forget) allocates first. */
static unsigned short yuv_alloc_w[MAXNAME], yuv_alloc_h[MAXNAME];

static void yuv_forget(unsigned g) { g &= MAXNAME - 1; yuv_alloc_w[g] = yuv_alloc_h[g] = 0; }

/* ---- WHOSE FRAME DID WE JUST UPLOAD? -------------------------------------
 *
 * Item 6, settled offline 2026-08-06: the pink/green TV inset uploads 229,320
 * bytes that `framewidth.py` shows to be a 1360-WIDE raster (score 2.02 against
 * a shuffled control of 23.84; the 520 it was read at scores 22.34 against
 * 23.80, i.e. nothing). So the draw, the caps and the converter are all fine and
 * the inset is simply pointed at another stream's pixels.
 *
 * The offset the guest sends names the frame completely, so this side can say
 * which CHANNEL and which SLOT it landed in, and can compare the byte count the
 * guest asked to upload against what that channel says one of its frames is.
 * A mismatch there is the bug, stated in one line, instead of a picture to
 * argue about. Free per frame (two divides), so it is on unless turned off. */
static int vid_offlog = 1;
/* PAD_VID_NOSIZEGUARD=1 converts and uploads a mismatched frame anyway, so the
 * fix can be A/B'd on ONE build in ONE run. This rig has been fooled by
 * comparing two runs before, which is why every guard here gets an off switch
 * rather than a rebuild. */
static int vid_nosizeguard;
static struct { unsigned ch, w, h; } vid_off_said[16];
static int vid_off_said_n;

/* Returns 0 when the frame at `off` is NOT the frame the guest thinks it is. */
static int vid_note_offset(unsigned off, unsigned bytes, unsigned w, unsigned h)
{
    unsigned chan_span = (unsigned)PADVID_SLOTS * PADVID_SLOT_BYTES;
    unsigned ch = off / chan_span;
    unsigned rem = off % chan_span;
    unsigned slot = rem / PADVID_SLOT_BYTES;
    const struct padvid_chan *c;
    int i;
    if (!vid_hdr || ch >= PADVID_CHANNELS) return 1;
    c = &vid_hdr->ch[ch];
    /* The loud half: the guest is uploading a frame of one size out of a
     * channel that is serving another. This is item 6's whole fault if it
     * fires, so it is not rate-limited by anything but the pair being new. */
    if (c->frame_bytes && c->frame_bytes != bytes) {
        static unsigned said_ch[PADVID_CHANNELS], said_fb[PADVID_CHANNELS];
        if (said_ch[ch] != bytes || said_fb[ch] != c->frame_bytes) {
            said_ch[ch] = bytes; said_fb[ch] = c->frame_bytes;
            fprintf(stderr, "[padglhost] ** WRONG-SIZE VIDEO UPLOAD ** %ux%u "
                    "(%u bytes) read from ch%u slot%u, but ch%u is serving "
                    "%ux%u (%u bytes). The pixels belong to another stream.\n",
                    w, h, bytes, ch, slot, ch, c->width, c->height,
                    c->frame_bytes);
        }
        return 0;
    }
    if (!vid_offlog) return 1;
    /* The quiet half, once per (channel, size): "ch3 520x294 slot0" printed
     * beside padvid.log's own "ch3 serving 520x294" is the check that the two
     * sides agree, and a log that only prints the sick case cannot tell "never
     * happened" from "logging is off". */
    for (i = 0; i < vid_off_said_n; i++)
        if (vid_off_said[i].ch == ch && vid_off_said[i].w == w &&
            vid_off_said[i].h == h) return 1;
    if (vid_off_said_n == (int)(sizeof vid_off_said / sizeof vid_off_said[0])) return 1;
    vid_off_said[vid_off_said_n].ch = ch;
    vid_off_said[vid_off_said_n].w = w;
    vid_off_said[vid_off_said_n].h = h;
    vid_off_said_n++;
    fprintf(stderr, "[padglhost] video upload %ux%u from ch%u slot%u "
            "(ch%u serving %ux%u, write_idx=%u)\n",
            w, h, ch, slot, ch, c->width, c->height, c->write_idx);
    return 1;
}

/* PAD-617: VIDEO SHOWN OUT OF ORDER, counted where it is read. This process
 * reads a frame's pixels out of the ring when it gets to the upload command,
 * which is later than the moment the game named the slot - and the decoder
 * refills a slot as soon as the guest's read_idx frees it. The frame a slot
 * holds right now is the newest one written into it, so it can be inferred
 * from write_idx alone. Within one request (same req_gen) that number must
 * never go down; when it does, the screen just ran backwards, which is what a
 * tester described ("frames will even run back slightly"). A jump forward of
 * more than one frame is the other half of the same read - the frame from the
 * future that came before the run back. */
static long vid_back, vid_skip;
static struct { unsigned gen, f, have; } vid_order[PADVID_CHANNELS];

static void vid_order_note(unsigned off)
{
    unsigned chan_span = (unsigned)PADVID_SLOTS * PADVID_SLOT_BYTES;
    unsigned ch = off / chan_span;
    unsigned slot = (off % chan_span) / PADVID_SLOT_BYTES;
    const volatile struct padvid_chan *c;
    unsigned wi, gen, f;
    if (!vid_hdr || ch >= PADVID_CHANNELS) return;
    c = &vid_hdr->ch[ch];
    gen = c->req_gen;
    wi = c->write_idx;
    if (wi <= slot) return;                 /* the slot holds nothing yet */
    f = wi - 1 - ((wi - 1 - slot) % PADVID_SLOTS);
    if (vid_order[ch].have && vid_order[ch].gen == gen) {
        if (f < vid_order[ch].f) vid_back++;
        else if (f > vid_order[ch].f + 1) vid_skip++;
    }
    vid_order[ch].gen = gen;
    vid_order[ch].f = f;
    vid_order[ch].have = 1;
}

/* Every distinct size the game has asked to upload, and how often. Eight is
 * more than a run has ever needed: Godzilla uses two (1360x768 and the
 * 520x294 TV inset) and Jaws adds its RGBA surfaces. */
static struct { unsigned w, h, fmt; long n; } vid_geom[8];
static int vid_geom_n;
/* PAD_VID_NOMIPFIX=1 leaves a mipmap MIN_FILTER on the video texture alone.
 * It exists so the demotion can be measured as a BEFORE and an AFTER on one
 * build, on one run, instead of against a rebuild - this rig has been fooled
 * by comparing two runs before. */
static int vid_nomipfix;

/* PAD-359: RE-SPECIFY ONLY WHEN THE SHAPE CHANGES. Every video frame used to
 * go up through glTexImage2D, which redefines the texture's level 0 each
 * time - on Mesa's d3d12 driver (WSLg) that can mean a fresh resource per
 * frame. A frame the same size as the last one on the same texture object
 * only needs its pixels replaced, which is glTexSubImage2D.
 *
 * Tracked per guest texture name: the HOST object the last direct upload
 * defined level 0 on, and that level's size (the format is always RGBA
 * UNSIGNED_BYTE here, so size is the whole shape). texd_obj 0 = unknown,
 * re-specify. Anything else that can redefine the name's level 0 - a
 * TEXIMAGE or compressed upload at level 0, the FBO storage heal, GENTEX,
 * a world reset - clears it.
 *
 * PAD_VID_TEXFULL=1 puts back glTexImage2D on every frame, so the two can
 * be compared on one build ("upload ms/f" on the fps line). */
static unsigned texd_obj[MAXNAME];
static unsigned short texd_w[MAXNAME], texd_h[MAXNAME];
static int vid_texfull;
static long vid_texsub;

/* Frames still owed to the "a new video size just appeared" burst.
 *
 * HOW LONG THE BURST HAS TO BE, learned the expensive way 2026-08-05. It was
 * 20 frames, which sounds generous and is ONE THIRD OF A SECOND at 60 fps. The
 * first run that ever reproduced item 6's inset on demand fired the burst
 * correctly, wrote its 20 frames, and NOT ONE OF THEM CONTAINED THE INSET: the
 * stream starts several seconds before the scene puts the monitor on screen,
 * so the whole burst was spent on the frames before it appeared. The reproduction
 * was only caught at all because a desktop screenshot happened to be taken by
 * hand at the right moment.
 *
 * The burst exists precisely because this window is expensive to reach, so it
 * must outlast the gap between "the clip starts" and "the element draws". Ten
 * seconds, tunable, and the cost is bounded by the size of that one window. */
static int vid_burst;
static int vid_burst_frames = 600;      /* PAD_VID_BURST, in frames (~10 s) */

static void vid_geom_note(unsigned w, unsigned h, unsigned fmt, unsigned mf)
{
    int i;
    for (i = 0; i < vid_geom_n; i++)
        if (vid_geom[i].w == w && vid_geom[i].h == h && vid_geom[i].fmt == fmt) {
            vid_geom[i].n++;
            return;
        }
    if (vid_geom_n == (int)(sizeof vid_geom / sizeof vid_geom[0])) return;
    vid_geom[vid_geom_n].w = w; vid_geom[vid_geom_n].h = h;
    vid_geom[vid_geom_n].fmt = fmt; vid_geom[vid_geom_n].n = 1;
    /* The MIN_FILTER is on this line because it is the difference between a
     * video texture that samples level 0 and one that asks for a mip chain
     * nothing ever uploads - see the TEXDIRECT filter block for what that
     * looks like. 0 means the game set none and we supply the defaults. */
    fprintf(stderr, "[padglhost] first video frame at %ux%u fmt=0x%x "
            "min_filter=0x%x\n", w, h, fmt, mf);
    vid_geom_n++;
    if (vid_geom_n > 1) vid_burst = vid_burst_frames;  /* a size never seen before */
}

/* PAD_VID_SNAP=<w>x<h> (or "all") writes the first few RGBA frames of that size
 * to PPM, into PAD_VID_SNAP_DIR or /tmp.
 *
 * THIS IS THE CUT THAT SPLITS ITEM 6 IN HALF. The TV inset draws pink/green
 * stripes; the census above proves the size is right and vidcheck.py proves the
 * converter is right, which leaves two possibilities that look identical on
 * screen - the pixels handed to GL are already wrong, or they are right and the
 * DRAW is wrong. One snapshot decides it, and nothing else does: a screenshot
 * of the window shows the end of the chain, and the ring holds I420 rather than
 * what was uploaded. Off unless set, and capped, because this writes 600 KB a
 * frame from inside the command loop. */
static int vid_snap_w, vid_snap_h, vid_snap_all, vid_snap_max = 4, vid_snapped;
static const char *vid_snap_dir;

static void vid_snap(const unsigned char *rgba, unsigned w, unsigned h)
{
    char path[512];
    FILE *f;
    unsigned x, y;
    if (!vid_snap_all && ((int)w != vid_snap_w || (int)h != vid_snap_h)) return;
    if (vid_snapped >= vid_snap_max) return;
    snprintf(path, sizeof path, "%s/vid_%ux%u_%d.ppm",
             vid_snap_dir ? vid_snap_dir : "/tmp", w, h, vid_snapped);
    f = fopen(path, "wb");
    if (!f) return;
    vid_snapped++;
    fprintf(f, "P6\n%u %u\n255\n", w, h);
    for (y = 0; y < h; y++) {
        const unsigned char *p = rgba + (unsigned long)y * w * 4;
        for (x = 0; x < w; x++) fwrite(p + x * 4, 1, 3, f);
    }
    fclose(f);
    fprintf(stderr, "[padglhost] wrote %s\n", path);
}

/* PAD_VID_TESTPAT=<w>x<h> (or "all") REPLACES the decoded frame with a pattern
 * that encodes its own coordinates: red = x, green = y, plus a white grid every
 * 32 texels and a white row 0 / column 0 so orientation cannot be misread.
 *
 * WHY A PATTERN AND NOT ANOTHER SCREENSHOT. Item 6's inset is noise whose
 * content depends almost entirely on Y - rows repeat in exact pairs, columns
 * barely differ - which is a MAPPING fingerprint, not damaged pixels. Video
 * frames are hopeless for reading a mapping off: every guess about which texel
 * landed where is unfalsifiable against a picture of a man in a room. With
 * red=x and green=y, the drawn inset states the mapping directly - each pixel
 * says which texel it came from - so "the quad samples our texture wrongly",
 * "the quad samples a DIFFERENT texture" and "the pixels were already wrong"
 * stop looking alike.
 *
 * The frame is replaced AFTER conversion, so it also proves the upload path
 * itself: whatever the pattern does on screen, it went into glTexImage2D
 * exactly as written here. */
static int vid_pat_w, vid_pat_h, vid_pat_all;
static unsigned char *vid_pat_buf;
static unsigned long vid_pat_cap;

static const unsigned char *vid_testpat(const unsigned char *rgba, unsigned w, unsigned h)
{
    unsigned long need = (unsigned long)w * h * 4;
    unsigned x, y;
    if (!vid_pat_all && ((int)w != vid_pat_w || (int)h != vid_pat_h)) return rgba;
    if (need > vid_pat_cap) {
        unsigned char *n = realloc(vid_pat_buf, need);
        if (!n) return rgba;
        vid_pat_buf = n; vid_pat_cap = need;
    }
    for (y = 0; y < h; y++) {
        unsigned char *o = vid_pat_buf + (unsigned long)y * w * 4;
        for (x = 0; x < w; x++, o += 4) {
            int grid = (x % 32 == 0) || (y % 32 == 0);
            int edge = (x < 2) || (y < 2);
            o[0] = (unsigned char)(w > 1 ? x * 255 / (w - 1) : 0);
            o[1] = (unsigned char)(h > 1 ? y * 255 / (h - 1) : 0);
            o[2] = 0;
            if (grid) { o[0] = 255; o[1] = 255; o[2] = 255; }
            if (edge) { o[0] = 255; o[1] = 0; o[2] = 255; }
            o[3] = 255;
        }
    }
    return vid_pat_buf;
}

/* THE GEOMETRY CENSUS. `uploaded` climbing says frames are MOVING; it does not
 * say they are being read at the size they were decoded at, and that is the
 * whole of item 6 - a frame read at the wrong width is drawn, is counted as
 * uploaded, and looks like pink/green stripes on screen. Pairing this list
 * with padvid.log's "serving WxH" lines is the check: every size the host
 * DECODED should appear here, and nothing else should. */
static void vid_geom_dump(void)
{
    int i;
    for (i = 0; i < vid_geom_n; i++)
        fprintf(stderr, "[padglhost] video geometry %ux%u fmt=0x%x: %ld frames\n",
                vid_geom[i].w, vid_geom[i].h, vid_geom[i].fmt, vid_geom[i].n);
}

static void vid_open(void)
{
    static int tried;
    const char *path;
    int fd;
    void *p;
    if (vid_ring || tried) return;
    tried = 1;
    path = getenv("PAD_VID_SHM");
    if (!path || !*path) return;
    fd = open(path, O_RDONLY);
    if (fd < 0) { fprintf(stderr, "[padglhost] no video block at %s\n", path); return; }
    p = mmap(0, PADVID_BYTES, PROT_READ, MAP_SHARED, fd, 0);
    close(fd);
    if (p == MAP_FAILED) { fprintf(stderr, "[padglhost] video mmap failed\n"); return; }
    if (((const struct padvid_shm *)p)->magic != PADVID_MAGIC) {
        fprintf(stderr, "[padglhost] video block has the wrong magic\n");
        munmap(p, PADVID_BYTES);
        return;
    }
    if (((const struct padvid_shm *)p)->version != PADVID_VERSION) {
        fprintf(stderr, "[padglhost] video block is version %u, this build "
                "wants %u - restart padvidhost.py\n",
                ((const struct padvid_shm *)p)->version, PADVID_VERSION);
        munmap(p, PADVID_BYTES);
        return;
    }
    vid_hdr = (const struct padvid_shm *)p;
    vid_ring = (const unsigned char *)p + PADVID_HDR;
    fprintf(stderr, "[padglhost] video block attached: %s\n", path);
}

/* The I420 -> RGBA converter is in i420.h so that i420check.c can run THE SAME
 * CODE outside a live emulator, against a clip ffmpeg can also decode. A test
 * that runs a duplicate of it would prove nothing about the one that ships. */
#include "i420.h"

static void on_signal(int s) { (void)s; stop_now = 1; }
static double now_s(void)
{ struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t); return t.tv_sec + t.tv_nsec / 1e9; }

static void ring_get(unsigned long long at, void *dst, unsigned int n)
{
    unsigned int off = (unsigned int)(at % ring_bytes);
    unsigned int first = ring_bytes - off;
    if (n <= first) memcpy(dst, ring + off, n);
    else { memcpy(dst, ring + off, first);
           memcpy((unsigned char *)dst + first, ring, n - first); }
}

/* ---- live window (PAD_GL_WINDOW=1) --------------------------------------
 *
 * The host already renders the game at 60 fps into tex_screen; it just never
 * put it on a screen. This section adds a real X11 window and an EGL window
 * surface so the emulator can be WATCHED. Under WSLg an X11 window from this
 * distro is a normal window on the Windows desktop, so no extra plumbing is
 * needed on the Windows side.
 *
 * No dev packages are installed and there are no X11/EGL headers on this box,
 * so every entry point is hand-declared, exactly as the EGL ones above already
 * are, and the link uses -l:libX11.so.6 (plain -lX11 would fail: there is no
 * libX11.so dev symlink).
 *
 * TRAPS, all of them verified on this machine rather than assumed:
 *  - DefaultScreen()/RootWindow()/BlackPixel() are MACROS in Xlib.h. A build
 *    without headers must call the exported function forms XDefaultScreen(),
 *    XRootWindow(), XBlackPixel(), which really are exported by libX11.so.6.
 *  - eglCreateWindowSurface takes the X Window XID BY VALUE (unsigned long),
 *    not a pointer to it.
 *  - the EGL config must ask for EGL_WINDOW_BIT; the old config asked for
 *    EGL_PBUFFER_BIT only.
 *  - sizeof(XEvent) is 192 here, so events are read into an over-allocated
 *    buffer and only offsets confirmed on this box are read back out.
 */
typedef struct XDisplay XDisplay;
extern XDisplay *XOpenDisplay(const char *);
extern int XCloseDisplay(XDisplay *);
extern int XDefaultScreen(XDisplay *);
extern unsigned long XRootWindow(XDisplay *, int);
extern unsigned long XBlackPixel(XDisplay *, int);
extern unsigned long XCreateSimpleWindow(XDisplay *, unsigned long, int, int,
                                         unsigned int, unsigned int,
                                         unsigned int, unsigned long, unsigned long);
extern int XStoreName(XDisplay *, unsigned long, const char *);
extern int XSelectInput(XDisplay *, unsigned long, long);
extern int XMapWindow(XDisplay *, unsigned long);
extern int XDestroyWindow(XDisplay *, unsigned long);
extern int XUnmapWindow(XDisplay *, unsigned long);
extern unsigned long XInternAtom(XDisplay *, const char *, int);
extern int XSetWMProtocols(XDisplay *, unsigned long, unsigned long *, int);
extern int XPending(XDisplay *);
extern int XNextEvent(XDisplay *, void *);
extern int XFlush(XDisplay *);
extern int XSync(XDisplay *, int);
/* DisplayWidth()/DisplayHeight() are MACROS in Xlib.h, so a headerless build
 * calls the exported function forms - the same trap XDefaultScreen() and
 * XBlackPixel() above are hand-declared for. These are what the remembered
 * geometry is checked against; see winpos_reachable(). */
extern int XDisplayWidth(XDisplay *, int);
extern int XDisplayHeight(XDisplay *, int);

extern EGLSurface eglCreateWindowSurface(EGLDisplay, EGLConfig, unsigned long, const EGLint *);
extern EGLBoolean eglSwapBuffers(EGLDisplay, EGLSurface);
extern EGLBoolean eglSwapInterval(EGLDisplay, EGLint);
extern EGLBoolean eglQuerySurface(EGLDisplay, EGLSurface, EGLint, EGLint *);

/* The EGL display and the surface we present to. These were locals in main();
 * win_present() needs them, so they are file scope now. */
static EGLDisplay egl_dpy;
static EGLSurface egl_surf;

/* ★ ITEM 44: THE SECOND DISPLAY. A two-display title (star_wars's playfield
 * LCD, Stranger Things' projector) tells this process which display the ops
 * that follow belong to (PADGL_TARGET). Display 0 keeps every existing
 * global; the one other display a Spike 2 title has gets this parallel set,
 * created lazily on the first TARGET != 0 so single-display titles never
 * open a second window. One EGLContext serves both window surfaces - GL
 * objects and state live in the context; only guest FBO 0 resolves
 * per-target, through map_fbo[0]. egl_ctx and egl_cfg are stashed by main()
 * for the lazy creation; egl_cur tracks which surface is current so the two
 * present paths switch only when they must. */
static EGLContext egl_ctx;
static EGLConfig  egl_cfg;
static EGLSurface egl_cur;               /* surface currently bound, or 0    */
static EGLSurface egl_surf2;
static unsigned long xwin2;
static int win2_on;                      /* the second window exists         */
static int win2_w, win2_h;               /* its current drawable size        */
static int fb2_w, fb2_h;                 /* display-2 render size            */
/* ★ THE PANEL THE SECOND DISPLAY IS SHOWN ON, WHICH IS NOT THE SIZE THE GAME
 * RENDERS IT AT. Item 67 settled the render size and it must not move: the
 * game builds display 2's FBO, ortho and presenter quad from display 2's own
 * geometry while presenting it through DISPLAY 0's viewport, so the two have
 * to be equal or the picture is cropped - told 1280x800, mando_le's topper
 * lost 80 columns and 32 rows. That ruling is about what the GAME is told,
 * which is PAD_GL2_W/H, read here and in eglshim.c from the same two
 * variables precisely so the two sides cannot disagree.
 *
 * The WINDOW is a separate question, and it is peanuts' 2026-09-07 matrix: a
 * real cabinet scales that render onto a panel of its OWN size, and this
 * window was opening at the render size, so every second display came up as a
 * 1360x768 box whatever it really is - "the resolution of the second screen
 * (topper) should be 1280 x 800", "expected: 480 x 272", "368 x 214".
 * win2_present() already letterboxes fb2 into the window, so sizing the
 * window alone changes nothing the guest can see or the game can measure.
 * 0 = unset = the old behaviour, the render size. */
static int win2_want_w, win2_want_h;     /* the panel's size, host side only  */
/* ★ AND A PANEL CAN BE MOUNTED ON ITS SIDE. venom_le's topper is a PORTRAIT
 * panel: its timing record is the native landscape 800x480, the game renders
 * landscape, and the cabinet turns the glass a quarter turn CLOCKWISE. So the
 * window is the panel transposed - 480x800 - and the picture is turned into it.
 *
 * THIS ONE IS NOT DERIVABLE, and is not pretended to be. Nothing in a game
 * binary says which way round a panel is screwed to a cabinet; the game renders
 * the same landscape frame either way. It is REPORTED, and it is on record
 * twice: the original field report said "90 degrees clockwise", and a
 * photograph of the real Venom LE (2026-09-07) shows the topper carrying the
 * same service screen as the backbox, a quarter turn from it. Two independent
 * readings of one physical fact.
 *
 * The blast radius is a window. A wrong rotation is instantly visible and
 * costs nothing, which is why a reported number is acceptable here and would
 * NOT be for, say, silencing a node board. PAD_GL2_ROT overrides. */
static int win2_rot;                     /* 0, 90, 180, 270 - clockwise      */
/* ★ ITEM 67: IS DISPLAY 2 A PANEL VIEWED IN A REFLECTION? -1 = not yet read
 * off the game, 0 = no, 1 = yes: the [display 2] window then shows the
 * OPTICAL image, un-mirrored. Read from the quad the game's display-2
 * PRESENT draws with (d2_mirror_from_draw), or forced by PAD_GL2_MIRROR=0/1.
 *
 * The engine presents an FBO-backed display through one 96-byte buffer:
 * six (x, y, u, v) vertices of the unit square in a fixed order (mando_le
 * 1.44.0: template 0x602b18, builder 0x52eaac), and the builder takes two
 * flags: the first rewrites u to 1-x, the second v to 1-y. The second is
 * the ordinary FBO orientation correction (the display pass renders with a
 * y-down ortho into the texture); the FIRST is a left-right mirror of the
 * whole picture, and the game asks for it, as a constant, for display 2:
 * the holographic topper is a panel seen in a Pepper's-ghost reflection,
 * so the panel must carry the mirror image for the viewer to read it. This
 * window is a viewer, not the panel.
 *
 * The SAME builder makes quads for other sprites with other flags, and the
 * first one this renderer saw (u = x, uploaded before display 2 was even
 * targeted) answered a whole run wrongly. So every 96-byte upload is
 * CLASSIFIED by buffer name, each VAO remembers the array buffer its
 * attributes were pointed at, and the answer is taken from the buffer the
 * display-2 present draw (target 2, guest FBO 0, six vertices) uses. */
static int d2_mirror = -1;
static unsigned char  buf_quad[MAXNAME];   /* 0 other, 1 u = x, 2 u = 1-x   */
static unsigned short vao_abuf[1024];      /* guest array buffer per VAO     */
static unsigned       cur_array_buf_g;     /* guest name bound to ARRAY_BUFFER */
static int d2_quad_kind(const float *f)
{
    static const float tmpl[6][2] = {{0,1},{1,0},{0,0},{0,1},{1,1},{1,0}};
    int i, u_rev = 1, u_id = 1;
    for (i = 0; i < 6; i++) {
        if (f[i*4] != tmpl[i][0] || f[i*4+1] != tmpl[i][1]) return 0;
        if (f[i*4+2] != 1.f - tmpl[i][0]) u_rev = 0;
        if (f[i*4+2] != tmpl[i][0])       u_id = 0;
    }
    return u_rev ? 2 : u_id ? 1 : 0;
}
static void d2_mirror_from_draw(unsigned vao)
{
    unsigned b = vao ? (vao < 1024 ? vao_abuf[vao] : 0) : cur_array_buf_g;
    int k = (b && b < MAXNAME) ? buf_quad[b] : 0;
    if (!k) return;
    d2_mirror = (k == 2);
    fprintf(stderr, k == 2
            ? "[padglhost] display 2 is presented through a quad that maps u "
              "to 1-x (buffer %u): the game MIRRORS this display - a panel "
              "viewed in a reflection (item 67); the [display 2] window shows "
              "it un-mirrored (PAD_GL2_MIRROR=0/1 overrides)\n"
            : "[padglhost] display 2 is presented through a quad that maps u "
              "to x (buffer %u): drawn as-is, no mirror applied\n", b);
}
static unsigned tex_screen2, fbo_screen2;
static int cur_tgt;                      /* display index ops belong to now  */
static int tgt2_disp = -1;               /* which display index slot 2 holds */
static long frames2_done;
static int egl_use(EGLSurface s);        /* defined after win_present()      */

/* ★ ITEM 67: WHAT DOES THE SECOND DISPLAY DRAW, AND WAS THAT TEXTURE EVER
 * FILLED. mando_le's topper (display 2) swapped with draws on every frame and
 * the picture oracle read it black for a whole run, while the guest decoded
 * the topper's own 1280x800 clips and handed 30 frames/s to the game - and
 * the TEXDIRECT count never rose above the backbox channel's 30/s. So the
 * frames reach the game and never reach a texture, or reach one nothing on
 * display 2 samples. This names the texture each display-2 draw samples, its
 * storage size, and how many times each upload path has filled it - once per
 * (program, texture, guest fbo), and re-reported six times ~15 s apart so a
 * counter that GROWS names a live upload path and one that stays put names a
 * texture nothing feeds. Always on, bounded, prefixed "display" so the app
 * pane's filter carries it. */
static unsigned short d2t_w[MAXNAME], d2t_h[MAXNAME];
static unsigned long  d2t_img[MAXNAME], d2t_sub[MAXNAME], d2t_dir[MAXNAME];
static unsigned cur_prog_name;           /* the guest's current program name */
static struct { unsigned prog, tex, fbo; } d2d_seen[24];
static int  d2d_seen_n, d2d_lines, d2d_reports, d2u_lines;
static long d2d_next_report;

static void d2_draw_note(void)
{
    unsigned b = cur_tex_unit_binding & (MAXNAME - 1);
    int i;
    for (i = 0; i < d2d_seen_n; i++)
        if (d2d_seen[i].prog == cur_prog_name
                && d2d_seen[i].tex == cur_tex_unit_binding
                && d2d_seen[i].fbo == cur_guest_fbo)
            break;
    if (i == d2d_seen_n) {
        if (d2d_seen_n < (int)(sizeof d2d_seen / sizeof d2d_seen[0])) {
            d2d_seen[d2d_seen_n].prog = cur_prog_name;
            d2d_seen[d2d_seen_n].tex  = cur_tex_unit_binding;
            d2d_seen[d2d_seen_n].fbo  = cur_guest_fbo;
            d2d_seen_n++;
        }
        if (d2d_lines < 40) {
            d2d_lines++;
            fprintf(stderr, "[padglhost] display %d draw: prog %u tex %u "
                    "(%ux%u, filled img/sub/direct %lu/%lu/%lu) guest_fbo %u "
                    "frame %ld\n", cur_tgt, cur_prog_name, cur_tex_unit_binding,
                    d2t_w[b], d2t_h[b], d2t_img[b], d2t_sub[b], d2t_dir[b],
                    cur_guest_fbo, frames2_done);
        }
    }
    if (frames2_done >= d2d_next_report && d2d_reports < 6) {
        d2d_reports++;
        d2d_next_report = frames2_done + 900;      /* ~15 s at 60 swaps/s */
        for (i = 0; i < d2d_seen_n; i++) {
            unsigned t = d2d_seen[i].tex & (MAXNAME - 1);
            fprintf(stderr, "[padglhost] display 2 draw census at frame %ld: "
                    "prog %u tex %u (%ux%u) filled img/sub/direct "
                    "%lu/%lu/%lu guest_fbo %u\n", frames2_done,
                    d2d_seen[i].prog, d2d_seen[i].tex, d2t_w[t], d2t_h[t],
                    d2t_img[t], d2t_sub[t], d2t_dir[t], d2d_seen[i].fbo);
        }
    }
}

/* The upload half: any plain upload a topper-sized frame could travel by
 * (1000 px wide or more) says which display it landed under, twelve times. */
static void d2_upload_note(const char *how, unsigned w, unsigned h,
                           unsigned x, unsigned y, unsigned fmt)
{
    if (w < 1000 || d2u_lines >= 12) return;
    d2u_lines++;
    fprintf(stderr, "[padglhost] display %d upload: %s tex %u %ux%u at %u,%u "
            "fmt 0x%x frame %ld\n", cur_tgt, how, cur_tex_unit_binding,
            w, h, x, y, fmt, frames_done);
}

static int win_on;                       /* PAD_GL_WINDOW=1                  */
static XDisplay *xdpy;
static unsigned long xwin, wm_delete;
static int win_w, win_h;                 /* current drawable size            */
/* Set when PAD_GL_WIN_W/H named this run's size, i.e. when the size came
 * from display2.REPORTED_PANELS rather than from the rig's default. The
 * remembered-geometry restore in win_open() is the only thing that asks:
 * a size remembered before that fact was known predates it. */
static int win_reported_panel;
static int win_flip;                     /* 0 = correct here; see win_present() */
static int win_every = 1;                /* present every Nth frame          */
static void disp_open(unsigned long w);  /* PAD-811, the display setting     */

/* THE GAME'S OWN TASKBAR BUTTON. Under WSLg every X window is drawn by
 * msrdc.exe, and one with no WM_CLASS gets no app id, so Windows files it in
 * WSLg's own group and shows that group's icon - the Linux penguin - whatever
 * icon the window carries. Measured 2026-09-23: _NET_WM_ICON alone reached
 * the window and not its taskbar button; with a class too, the game's windows
 * get a button of their own wearing that icon. padicon.h is the backbox
 * picture installer/make_rig_icons.py draws (icons/gamewin.png); the small
 * penguin WSLg badges it with is WSLg's own. _NET_WM_ICON is CARDINAL/32, and
 * Xlib takes format-32 data as an array of C longs - 8 bytes each here - not
 * of 32-bit words, hence the widening copy. The game, the second display and
 * the legend all get both: one button for the game. */
#include "padicon.h"
extern int XChangeProperty(XDisplay *, unsigned long, unsigned long,
                           unsigned long, int, int, const unsigned char *, int);

static void win_brand(unsigned long w)
{
    enum { N = sizeof padicon_game / sizeof padicon_game[0] };
    static const char cls[] = "padglhost\0PAD-Spike2";  /* name\0class\0 */
    static unsigned long *icon;
    int i;
    if (!xdpy || !w) return;
    XChangeProperty(xdpy, w, XInternAtom(xdpy, "WM_CLASS", 0),
                    31 /* XA_STRING */, 8, 0 /* PropModeReplace */,
                    (const unsigned char *)cls, (int)sizeof cls);
    if (!icon) {
        icon = malloc(N * sizeof *icon);
        if (!icon) return;
        for (i = 0; i < N; i++) icon[i] = padicon_game[i];
    }
    XChangeProperty(xdpy, w, XInternAtom(xdpy, "_NET_WM_ICON", 0),
                    6 /* XA_CARDINAL */, 32, 0 /* PropModeReplace */,
                    (const unsigned char *)icon, N);
}

static unsigned blit_prog, blit_vao;
static int blit_tex_loc = -1;

static const char *BLIT_VS =
    "#version 300 es\n"
    "out vec2 v_uv;\n"
    "void main(){\n"
    "  float x = float(gl_VertexID & 1);\n"
    "  float y = float((gl_VertexID >> 1) & 1);\n"
    "  v_uv = vec2(x, y);\n"
    "  gl_Position = vec4(x * 2.0 - 1.0, y * 2.0 - 1.0, 0.0, 1.0);\n"
    "}\n";
/* The blit's "#version" line, then what goes before the rest: the Machine
 * screen's function (PAD_SCREEN_GLSL, below) or the macro that draws without
 * it. */
static const char *BLIT_FS_HEAD = "#version 300 es\n";
static const char *BLIT_FS_PLAIN = "#define PAD_SCR(c) (c)\n";
static const char *BLIT_FS_SCREEN =
    "precision highp float;\n"
    "#define PAD_SCR(c) mix(c, pad_cx(clamp(c, 0.0, 1.0)), u_scr)\n";
static const char *BLIT_FS =
    "precision mediump float;\n"
    "uniform sampler2D u_tex;\n"
    "uniform float u_flip;\n"
    "uniform float u_scr;\n"
    "uniform float u_mirror;\n"
    "uniform float u_rot;\n"
    "in vec2 v_uv;\n"
    "out vec4 o_col;\n"
    "void main(){\n"
    "  vec2 uv = vec2(mix(v_uv.x, 1.0 - v_uv.x, u_mirror),\n"
    "                 mix(v_uv.y, 1.0 - v_uv.y, u_flip));\n"
    /* A QUARTER TURN, and the sense is the one a person standing at the
     * machine would name: u_rot=90 puts on screen what a topper mounted 90
     * degrees CLOCKWISE shows.
     *
     * ★ MEASURED, NOT REASONED, and the first version had it backwards. The
     * quad's v runs bottom-up, so the mapping that turns the picture clockwise
     * on the glass is the one that reads anticlockwise as algebra - which is
     * exactly the trap. It was settled against a photograph of the real Venom
     * LE: on the machine the symbiote sits in the UPPER third with the pale
     * glow below it, and the first attempt put the symbiote low with the glow
     * on top - the same picture, 180 degrees out. These two are swapped from
     * that attempt. If this ever needs changing again, take a shot of the
     * [display 2] window and hold it against the photo; do not derive it. */
    "  if (u_rot > 225.0)      uv = vec2(uv.y, 1.0 - uv.x);\n"
    "  else if (u_rot > 135.0) uv = vec2(1.0 - uv.x, 1.0 - uv.y);\n"
    "  else if (u_rot > 45.0)  uv = vec2(1.0 - uv.y, uv.x);\n"
    "  o_col = vec4(PAD_SCR(texture(u_tex, uv).rgb), 1.0);\n"
    "}\n";

/* ---- keyboard -> switches, and the legend window ------------------------
 *
 * This process is the only one that can see a key press: it owns the X11
 * window, while the switches live in an ARM library inside the emulated game.
 * The two talk through a small shared file (padsw.h), the same host-path /
 * guest-path trick the GL ring already uses.
 *
 * Everything is declared by hand as elsewhere in this file - there are no X11
 * headers on this box. The XKeyEvent offsets were derived the same way the
 * ClientMessage one was and cross-check against it: type 0, serial 8,
 * send_event 16, display 24, window 32, root 40, subwindow 48, time 56, x 64,
 * y 68, x_root 72, y_root 76, state 80, KEYCODE 84.
 *
 * AUTO-REPEAT is the one real trap. X delivers a held key as an endless
 * Press/Release/Press/Release stream, so a naive handler releases the flipper
 * ~30 times a second while you are holding it down. The fix is the standard
 * peek: a KeyRelease immediately followed by a KeyPress of the same keycode at
 * the same timestamp is a repeat, not a release, so both are swallowed.
 */
#include "padsw.h"
#include "padhist.h"

typedef void *XGC;
extern XGC XCreateGC(XDisplay *, unsigned long, unsigned long, void *);
extern int XSetForeground(XDisplay *, XGC, unsigned long);
extern int XDrawString(XDisplay *, unsigned long, XGC, int, int, const char *, int);
extern int XFillRectangle(XDisplay *, unsigned long, XGC, int, int, unsigned, unsigned);
extern int XClearWindow(XDisplay *, unsigned long);
extern unsigned long XWhitePixel(XDisplay *, int);
extern unsigned long XLoadFont(XDisplay *, const char *);
extern int XSetFont(XDisplay *, XGC, unsigned long);
extern int XMoveWindow(XDisplay *, unsigned long, int, int);
extern int XRaiseWindow(XDisplay *, unsigned long);
extern int XGetGeometry(XDisplay *, unsigned long, unsigned long *, int *, int *,
                        unsigned *, unsigned *, unsigned *, unsigned *);
extern int XTranslateCoordinates(XDisplay *, unsigned long, unsigned long,
                                 int, int, int *, int *, unsigned long *);

extern int XPeekEvent(XDisplay *, void *);
extern unsigned long XLookupKeysym(void *, int);
extern void *XSetErrorHandler(void *);

/* WM_NORMAL_HINTS. This is correct X11 - create the window at the position
 * and say so in the size hints before mapping, USPosition being the flag WMs
 * treat as "the user chose this, respect it" - and under WSLg it does NOT
 * place the window: the compositor puts new RAIL toplevels wherever its own
 * policy says (measured: .pad_windows said 941,930 and the Controls window
 * opened at the default anyway). It is kept because it costs nothing and any
 * ordinary WM honors it; the mechanism that actually restores position under
 * WSLg is the delayed XMoveWindow in win_pump(). */
typedef struct {
    long flags;
    int x, y;
    int width, height;
    int min_width, min_height;
    int max_width, max_height;
    int width_inc, height_inc;
    struct { int x, y; } min_aspect, max_aspect;
    int base_width, base_height;
    int win_gravity;
} XSizeHints;
#define PAD_USPosition (1L << 0)
#define PAD_PPosition  (1L << 1)
extern void XSetWMNormalHints(XDisplay *, unsigned long, XSizeHints *);

static void win_place(unsigned long w, int x, int y)
{
    XSizeHints h;
    int i;
    for (i = 0; i < (int)sizeof h; i++) ((char *)&h)[i] = 0;
    h.flags = PAD_USPosition | PAD_PPosition;
    h.x = x; h.y = y;
    XSetWMNormalHints(xdpy, w, &h);
}

/* An X protocol error must never be fatal here: the default handler EXITS, so
 * one unavailable font name would otherwise take the emulator down with it. */
static int x_swallow_error(void *dpy, void *err) { (void)dpy; (void)err; return 0; }

struct keybind {
    unsigned long sym;
    const char   *key;      /* as shown in the legend */
    const char   *what;
    short         ids[7];   /* 0-terminated list of switch ids */
    int           toggle;   /* 1 = latching, for things you hold for minutes */
    int           live;     /* 0 = playfield; a SECTION MARKER, not "inert" */
    /* ★ ITEM 27/48/73: NULL want[0] marks a PLATFORM switch (service
     * buttons, start, coin, tilt, door), whose (node,bit) layout measured
     * identical on every title from 2017 to 2024. Their IDS are not
     * universal though - the id is the title's table index - so on a rigged
     * run binds_cabinet() re-resolves each platform row to the id its
     * (node,bit) has in the title's own list (item 73: compiled id 25 on
     * aerosmith was DIP 8, not Service Select). want[0] stays NULL through
     * that: it is also the marker that exempts these rows from the item-49
     * withhold gate. Non-NULL marks a playfield row. In the compiled table
     * those rows are GODZILLA PRO's and act only as the no-rig-env fallback
     * (item 27's candidate lists live in them); on a rigged run
     * binds_playfield() replaces them with rows derived from the title's
     * own switch list, where want[0] is simply the matched switch's name.
     * Item 27's reason stands either way: an id acted on must come from
     * THIS title's table - David's arrows on star_wars were pressing a
     * FORC(E) DROP TARGET, because Godzilla's 60 is that title's id for
     * it. */
    const char   *want[4];
};

/* Ids are the game own switch ids, straight out of its table (PAD_SW_MAP).
 *
 * `live` SPLITS THE LEGEND INTO TWO SECTIONS AND NOTHING ELSE. It once meant
 * "the game cannot see this yet" - the playfield switches come over the node
 * bus as command 0x11 and that was thought to be sent once per board per run -
 * and the legend text was corrected when they started working, but this comment
 * was not. Read as written it says the flipper keys do nothing, which is the
 * opposite of the truth and is exactly the wrong thing to hand the next person
 * debugging switch input.
 *
 * PROVEN WORKING 2026-08-05, by the game's own advertised behaviour rather than
 * by a log: attract says HOLD BOTH FLIPPER BUTTONS FOR MENU, and holding 59 and
 * 60 (both PLAYFIELD switches, both `live = 0` here) opened CHOOSE YOUR MODE OF
 * PLAY and closed it again on release. Screenshot-verified both ways.
 *
 * ★ ITEM 48: THE PLAYFIELD ROWS BELOW ARE THE FALLBACK, NOT THE LEGEND.
 * They are Godzilla Pro's, and on every other title they drew a menu full
 * of dead rows with another machine's name on one (David, 2026-08-14, on
 * Bond: "I don't think the 'godzilla target' belongs here or on any
 * machine"). On any rigged run binds_playfield() now REPLACES the whole
 * playfield tail with rows derived from the title's own switch list; the
 * compiled rows act only on a launch with NO rig env at all (the -1 case
 * below), where they are the only semantics this binary has. The CABINET
 * rows' compiled ids are godzilla's too (★ ITEM 73): their (node,bit)
 * layout IS identical on every title 2017-2024, but an id is a table INDEX
 * and drifts per generation, so binds_cabinet() re-resolves them by wire
 * from the same list. Until a list parses the compiled ids stand - Start
 * on a first run must keep working.
 *
 * The candidate names in the fallback rows are MEASURED, not guessed - the
 * derived switch lists on this disk agree on "LEFT/RIGHT FLIPPER BUTTON",
 * "SHOOTER LANE", "TROUGH 1..6", the slingshots and the outlanes (case
 * varies, the match is case-insensitive). */
#define MAXBINDS 64
static struct keybind binds[MAXBINDS] = {
    { 0xff0d, "Enter",  "Service Select",      { 25, 0 }, 0, 1, { 0 } },
    { 0xff8d, "KP Ent", "Service Select",      { 25, 0 }, 0, 1, { 0 } },
    { 0x003d, "=",      "Service Plus",        { 26, 0 }, 0, 1, { 0 } },
    { 0x002d, "-",      "Service Minus",       { 27, 0 }, 0, 1, { 0 } },
    { 0xff08, "Bksp",   "Service Back",        { 28, 0 }, 0, 1, { 0 } },
    { 0xff1b, "Esc",    "Service Back",        { 28, 0 }, 0, 1, { 0 } },
    { 0x0031, "1",      "Start Button",        { 36, 0 }, 0, 1, { 0 } },
    { 0x0035, "5",      "Left Coin",           { 39, 0 }, 0, 1, { 0 } },
    { 0x0020, "Space",  "Action Button",       { 34, 0 }, 0, 1, { 0 } },
    { 0x0074, "T",      "Tilt Pendulum",       { 38, 0 }, 0, 1, { 0 } },
    { 0x0063, "C",      "Coin Door Closed",    { 33, 0 }, 1, 1, { 0 } },
    { 0xff51, "Left",   "Left Flipper",        { 60, 0 }, 0, 0,
      { "LEFT FLIPPER BUTTON", "LEFT FLIPPER", 0 } },
    { 0xff53, "Right",  "Right Flipper",       { 59, 0 }, 0, 0,
      { "RIGHT FLIPPER BUTTON", "RIGHT FLIPPER", 0 } },
    { 0xff52, "Up",     "Upper Left Flipper",  { 61, 0 }, 0, 0,
      { "UP LEFT FLIPPER BUTTON", "UPPER LEFT FLIPPER BUTTON", 0 } },
    { 0x0066, "F",      "Shooter Lane",        { 62, 0 }, 0, 0,
      { "SHOOTER LANE", 0 } },
    { 0x0071, "Q",      "Skill Shot",          { 46, 0 }, 0, 0,
      { "SKILL SHOT", "SKILL SHOT 1", 0 } },
    { 0x0077, "W",      "Left Spinner",        { 47, 0 }, 0, 0,
      { "LEFT SPINNER", "LEFT SPINNER OPTO", "SPINNER", 0 } },
    { 0x0065, "E",      "Pop Bumper",          { 49, 0 }, 0, 0,
      { "POP BUMPER", 0 } },
    { 0x0072, "R",      "Godzilla Target",     { 76, 0 }, 0, 0,
      { "GODZILLA TARGET", 0 } },
    { 0x0061, "A",      "Left Slingshot",      { 64, 0 }, 0, 0,
      { "LEFT SLINGSHOT", 0 } },
    { 0x0073, "S",      "Right Slingshot",     { 63, 0 }, 0, 0,
      { "RIGHT SLINGSHOT", 0 } },
    { 0x0064, "D",      "Right Scoop",         { 53, 0 }, 0, 0,
      { "RIGHT SCOOP", 0 } },
    { 0x007a, "Z",      "Left Outlane",        { 55, 0 }, 0, 0,
      { "LEFT OUTLANE", 0 } },
    { 0x0078, "X",      "Right Outlane",       { 58, 0 }, 0, 0,
      { "RIGHT OUTLANE", 0 } },
    { 0x0067, "G",      "Right Spinner",       { 84, 0 }, 0, 0,
      { "RIGHT SPINNER", 0 } },
    { 0x0062, "B",      "6 balls in trough",   { 66, 67, 68, 69, 70, 71, 0 }, 1, 0,
      { "TROUGH 1", 0 } },   /* special-cased: fills TROUGH 1..6 */
};

/* The live row count. The array above has spare capacity because item 48's
 * generator rebuilds the playfield tail per title; every loop that used the
 * old compile-time NBINDS runs to nbinds instead. binds_init() counts the
 * compiled rows once, at the top of main(), before anything reads binds[]. */
static int nbinds;

static void binds_init(void)
{
    if (nbinds) return;
    while (nbinds < MAXBINDS && binds[nbinds].sym) nbinds++;
}

/* The key state, indexed like binds[]. Declared here rather than with the
 * other window statics because binds_playfield() below rebuilds the tail
 * they describe and must reset (and for the trough latch, carry) them. */
static unsigned char key_down[MAXBINDS];    /* momentary keys currently held */
static unsigned char key_latch[MAXBINDS];   /* toggles currently latched     */

/* The parsed switch list, kept at file scope because binds_playfield() reads
 * it after binds_resolve() fills it. sw_nm is UPPERCASED for matching; sw_disp
 * keeps the table's own case, because it becomes the legend label and the
 * legend must never disagree with the table about what a key presses.
 * ★ ITEM 73: node/bit are kept too - the cabinet rows resolve by them. */
static short sw_id[192];
static short sw_node[192];
static short sw_bit[192];
static char  sw_nm[192][44];
static char  sw_disp[192][44];

/* ★ ITEM 48: THE PLAYFIELD LEGEND IS DERIVED FROM THE TITLE'S OWN SWITCH
 * LIST. Two tables drive it, and they were chosen against the eight derived
 * switch lists on this disk (godzilla_pro, james_bond_60th_le, turtles_pro,
 * star_wars_le, jaws_le, john_wick_le, plus two all-'?' titles), not guessed:
 *
 * gen_fixed[] - the universal shots, on the keys they have always had:
 * flippers on the arrows, F shooter lane, A/S slingshots, Z/X outlanes.
 * Exact-name matches except the upper flippers, which vary too much for a
 * list (UP LEFT FLIP BUTTON / UP LEFT FLIPPER BUTTON / UP RIGHT FLIPPER
 * BUTTON) and get a piecewise match instead.
 *
 * gen_cats[] - everything else a Stern names recognisably, each category
 * with its own key(s) so a key means the same KIND of shot on every title.
 * Matching is an INCLUDE list on purpose: mech sensors (SHARK POSITION,
 * Angle Sensor, Car Front Opto, RAMP STOPPER CB) match no category and stay
 * unbound, which is what keeps the legend a list of shots rather than a dump
 * of the switch table. Within a category, switch-list order decides who gets
 * the key(s); the LABEL is the switch's own name, so a surprising winner
 * explains itself. A title with no match for a key simply does not use that
 * key - no row is ever dead, and no row is ever another game's. Category
 * ORDER is priority: CAPTIVE runs before TARGET so "Captive Ball Tgt" is a
 * captive ball, TARGET before RAMP so "LEFT RAMP LEFT TARGET" (a standup at
 * the ramp mouth) is a target, LANE last so it sweeps up return/top lanes
 * without eating "Left Lane Spinner". */
static const struct {
    unsigned long sym; const char *key; const char *nm[2];
} gen_fixed[] = {
    { 0xff51, "Left",  { "LEFT FLIPPER BUTTON",  "LEFT FLIPPER"  } },
    { 0xff53, "Right", { "RIGHT FLIPPER BUTTON", "RIGHT FLIPPER" } },
    { 0xff52, "Up",    { 0, 0 } },        /* upper LEFT flipper, piecewise  */
    { 0xff54, "Down",  { 0, 0 } },        /* upper RIGHT flipper, piecewise */
    { 0x0066, "F",     { "SHOOTER LANE", 0 } },
    { 0x0061, "A",     { "LEFT SLINGSHOT", 0 } },
    { 0x0073, "S",     { "RIGHT SLINGSHOT", 0 } },
    { 0x007a, "Z",     { "LEFT OUTLANE", 0 } },
    { 0x0078, "X",     { "RIGHT OUTLANE", 0 } },
};

static const struct {
    const char *pat[5];                   /* any-substring, 0-terminated */
    unsigned long sym[2]; const char *key[2]; int nk;
} gen_cats[] = {
    { { "SKILL SHOT", 0 },                     { 0x71, 0 },    { "Q", 0 },   1 },
    { { "SPINNER", 0 },                        { 0x77, 0x67 }, { "W", "G" }, 2 },
    { { "POP BUMPER", 0 },                     { 0x65, 0x75 }, { "E", "U" }, 2 },
    { { "SCOOP", 0 },                          { 0x64, 0 },    { "D", 0 },   1 },
    { { "ORBIT", 0 },                          { 0x69, 0x76 }, { "I", "V" }, 2 },
    { { "LOOP", 0 },                           { 0x6f, 0x70 }, { "O", "P" }, 2 },
    { { "EJECT", "VUK", 0 },                   { 0x6d, 0 },    { "M", 0 },   1 },
    { { "CAPTIVE", 0 },                        { 0x79, 0 },    { "Y", 0 },   1 },
    { { "TARGET", "TGT", "DROP", " BANK", 0 }, { 0x72, 0x6e }, { "R", "N" }, 2 },
    { { "RAMP", 0 },                           { 0x68, 0x6a }, { "H", "J" }, 2 },
    { { "LANE", 0 },                           { 0x6b, 0x6c }, { "K", "L" }, 2 },
};

static int binds_emit(int pos, unsigned long sym, const char *key, int k)
{
    if (pos >= MAXBINDS - 1) return pos;   /* keep room for the trough row */
    memset(&binds[pos], 0, sizeof binds[pos]);
    binds[pos].sym     = sym;
    binds[pos].key     = key;
    binds[pos].what    = sw_disp[k];
    binds[pos].ids[0]  = sw_id[k];
    binds[pos].want[0] = sw_nm[k];        /* non-NULL = non-platform row */
    fprintf(stderr, "[padglhost] key %-5s -> %d \"%s\"\n",
            key, sw_id[k], sw_nm[k]);
    return pos + 1;
}

/* Rebuild everything after the platform head from the n parsed switches.
 * Runs once per process in practice (binds_resolve() stops being called the
 * moment it returns 1) but is written to be idempotent, because a rebuild
 * that only works from the compiled state is a trap for the next caller. */
static void binds_playfield(int n)
{
    unsigned char claimed[192];
    struct keybind tr;
    int head, i, k, c, pos, tr_latch = -1;

    for (head = 0; head < nbinds && !binds[head].want[0]; head++) ;

    /* The trough latch is the one piece of key state in the tail (set by the
     * window-open latch, toggled by B); the rebuild moves its row, so carry
     * the state to wherever the row lands. */
    for (i = head; i < nbinds; i++)
        if (binds[i].toggle) tr_latch = key_latch[i];

    /* The trough template rides along from the current table - sym 'b' and
     * toggle identify it in both the compiled and a rebuilt tail. */
    memset(&tr, 0, sizeof tr);
    for (i = head; i < nbinds; i++)
        if (binds[i].sym == 0x0062 && binds[i].toggle) tr = binds[i];

    memset(claimed, 0, sizeof claimed);
    for (k = 0; k < n; k++)
        if (strstr(sw_nm[k], "TROUGH") || strstr(sw_nm[k], "EOS") ||
            strstr(sw_nm[k], "VIRTUAL"))
            claimed[k] = 1;

    pos = head;
    for (i = 0; i < (int)(sizeof gen_fixed / sizeof gen_fixed[0]); i++)
        for (k = 0; k < n; k++) {
            if (claimed[k]) continue;
            if (gen_fixed[i].nm[0]) {
                if (strcmp(sw_nm[k], gen_fixed[i].nm[0]) &&
                    (!gen_fixed[i].nm[1] ||
                     strcmp(sw_nm[k], gen_fixed[i].nm[1])))
                    continue;
            } else {
                /* The side can be abbreviated: beatles says "UP LT FLIPPER
                 * BUTTON" / "UP RT FLIPPER BUTTON". Safe as a substring only
                 * under the FLIP+BUTTON+UP/MID gate already applied here -
                 * "LT"/"RT" appear all over drop-target names, but none of
                 * those carry BUTTON. */
                const char *side =
                    gen_fixed[i].sym == 0xff52 ? "LEFT" : "RIGHT";
                const char *abbr =
                    gen_fixed[i].sym == 0xff52 ? "LT" : "RT";
                if (!strstr(sw_nm[k], "FLIP") || !strstr(sw_nm[k], "BUTTON") ||
                    (!strstr(sw_nm[k], side) && !strstr(sw_nm[k], abbr)) ||
                    (strncmp(sw_nm[k], "UP", 2) != 0 &&
                     strncmp(sw_nm[k], "MID", 3) != 0))
                    continue;
            }
            claimed[k] = 1;
            pos = binds_emit(pos, gen_fixed[i].sym, gen_fixed[i].key, k);
            break;
        }

    for (c = 0; c < (int)(sizeof gen_cats / sizeof gen_cats[0]); c++) {
        int used = 0;
        for (k = 0; k < n && used < gen_cats[c].nk; k++) {
            int p;
            if (claimed[k] || strstr(sw_nm[k], "BUTTON")) continue;
            for (p = 0; gen_cats[c].pat[p]; p++)
                if (strstr(sw_nm[k], gen_cats[c].pat[p])) break;
            if (!gen_cats[c].pat[p]) continue;
            claimed[k] = 1;
            pos = binds_emit(pos, gen_cats[c].sym[used],
                             gen_cats[c].key[used], k);
            used++;
        }
    }

    /* The trough row closes the list, resolved by its own names exactly as
     * item 27 always did. Zero matches (an all-'?' title, item 29's fault)
     * leaves it exported as '0' and drawn dim, same as before. */
    if (tr.sym) {
        char tn[12];
        int t, got = 0;
        memset(tr.ids, 0, sizeof tr.ids);
        for (t = 1; t <= 6; t++) {
            snprintf(tn, sizeof tn, "TROUGH %d", t);
            for (k = 0; k < n; k++)
                if (!strcmp(sw_nm[k], tn)) { tr.ids[got++] = sw_id[k]; break; }
        }
        fprintf(stderr, "[padglhost] bind %s -> %d trough switch(es)\n",
                tr.what, got);
        binds[pos] = tr;
        pos++;
    }

    for (i = head; i < MAXBINDS; i++) { key_down[i] = 0; key_latch[i] = 0; }
    if (tr.sym && tr_latch >= 0) key_latch[pos - 1] = (unsigned char)tr_latch;
    nbinds = pos;
    fprintf(stderr, "[padglhost] legend: %d playfield key(s) derived from "
            "%s's own switch list\n", pos - head - (tr.sym ? 1 : 0),
            getenv("PAD_GAME") ? getenv("PAD_GAME") : "?");
}

/* ★ ITEM 73: THE CABINET ROWS RESOLVE BY (node,bit), BECAUSE THE WIRES ARE
 * UNIVERSAL AND THE IDS ARE NOT. The header above this table used to argue
 * the cabinet ids never need re-resolving because their (node,bit) layout is
 * identical on every title 2017-2024. The layout half is true - all 29
 * derived switch lists on this disk agree on every wire below - but the id
 * an entry sits at is the title's own table INDEX, and that drifts: SERVICE
 * SELECT (node 0 bit 8) is id 25 on the godzilla generation, 26 on
 * aerosmith/avengers/foo_fighters/guardians/iron_maiden/jurassic_park/mando/
 * rush, 28 on batman, 190/193 on munsters/sword_of_rage. Since sw_publish()
 * hands the shim bare IDS and the shim maps them through the title's own
 * table, compiled id 25 pressed on aerosmith closed node 0 bit 7 = DIP 8
 * (David's report, 2026-08-23, three titles, symptom for symptom). hwshim's
 * item-27 note already counted this table among "the FOURTH copy of
 * Godzilla's numbers to be found holding a wrong switch".
 *
 * So: once the title's list parses, each platform row takes the id its
 * (node,bit) has THERE. Resolution is by wire and not by name because the
 * names drift too ("LOCKDOWN BUTTON" vs "Action Button", "(OPTIONAL)"
 * suffixes) and five titles' lists are all-'?' - their wires still resolve.
 * want[0] stays NULL: it is the PLATFORM MARKER that exempts these rows from
 * the item-49 withhold gate, and Start-on-a-first-run must keep working on
 * the compiled ids until the table lands (the 2 s poll then re-resolves and
 * re-exports). A wire missing from a list keeps its compiled id - today's
 * behaviour, stated in the log.
 * PAD-2217: START alone also has a whole-name fallback, used only when its
 * wire is missing.  The two Home Editions (jurassic_park_the_pin,
 * star_wars_elg) have no node 1 board; their "START BUTTON" sits on node 8
 * (bit 39 / bit 35).  Whole name, not a substring: 26 lists also carry a
 * "TOURNAMENT START BUTTON". */
static const struct { const char *what; short node, bit; const char *name; } cab_wire[] = {
    { "Service Select",   0,  8, NULL },
    { "Service Plus",     0,  9, NULL },
    { "Service Minus",    0, 10, NULL },
    { "Service Back",     0, 11, NULL },
    { "Start Button",     1, 11, "START BUTTON" },
    { "Left Coin",        1, 16, NULL },
    { "Action Button",    1,  2, NULL },   /* = LOCKDOWN BUTTON on older lists */
    { "Tilt Pendulum",    1, 14, NULL },
    { "Coin Door Closed", 0, 23, NULL },   /* the interlock the C toggle holds */
};

static void binds_cabinet(int n)
{
    int i, w, k;
    for (i = 0; i < nbinds; i++) {
        if (binds[i].want[0] || !binds[i].live) continue;
        for (w = 0; w < (int)(sizeof cab_wire / sizeof cab_wire[0]); w++)
            if (!strcmp(binds[i].what, cab_wire[w].what)) break;
        if (w == (int)(sizeof cab_wire / sizeof cab_wire[0])) continue;
        for (k = 0; k < n; k++)
            if (sw_node[k] == cab_wire[w].node &&
                sw_bit[k]  == cab_wire[w].bit) break;
        if (k == n && cab_wire[w].name) {
            for (k = 0; k < n; k++)
                if (!strcmp(sw_nm[k], cab_wire[w].name)) break;
            if (k < n)
                fprintf(stderr, "[padglhost] cabinet %-16s not at node %d bit %d: "
                        "\"%s\" at node %d bit %d, by name\n", binds[i].what,
                        cab_wire[w].node, cab_wire[w].bit, cab_wire[w].name,
                        sw_node[k], sw_bit[k]);
        }
        if (k == n) {
            fprintf(stderr, "[padglhost] cabinet %-16s (node %d bit %d) not "
                    "in this title's list: id stays %d\n", binds[i].what,
                    cab_wire[w].node, cab_wire[w].bit, binds[i].ids[0]);
            continue;
        }
        if (binds[i].ids[0] != sw_id[k])
            fprintf(stderr, "[padglhost] cabinet %-16s id %d -> %d "
                    "(node %d bit %d)\n", binds[i].what, binds[i].ids[0],
                    sw_id[k], cab_wire[w].node, cab_wire[w].bit);
        binds[i].ids[0] = sw_id[k];
        binds[i].ids[1] = 0;
    }
}

/* ★ ITEM 27: RESOLVE THE BINDS FROM THE TITLE'S OWN SWITCH LIST, the same
 * unblock plunge.py got (`6d19946`): the NAME is the portable identifier,
 * the id is not. Godzilla's 60/59 are its flipper buttons; star_wars puts
 * LEFT FLIPPER BUTTON at 59, RIGHT at 58, and a drop target at 60 - so the
 * arrow keys "seemed mapped to something else" because they were. This also
 * fixes the window-open latch for free: the 'B' trough row is resolved here
 * and key_latch simply latches whatever it now holds, so Jaws stops getting
 * six phantom closures on TROUGH JAM and five playfield switches (its trough
 * is 60..65, not Godzilla's 66..71).
 *
 * The list is $PAD_TABLES/$PAD_GAME/switch_list.txt, derived from the card
 * by mktables at run start; both variables ride the environment watch.sh
 * already passes. No file, or no rig env, means the compiled Godzilla ids
 * stand - the behaviour every run had before this function existed.
 *
 * ★ ITEM 49: RETURNS whether a usable table was parsed, and the compiled ids
 * are no longer ACTED ON while it has not. On a title's FIRST run this file
 * does not exist yet (mktables derives it from the run's own [sw] dump, a
 * minute in), and the window-open latch used to close Godzilla's 66..71
 * regardless - which on james_bond_60th are the right spinner, target C, the
 * shooter lane, both slingshots and the right flipper EOS. The game was
 * handed an EMPTY trough plus six phantom closures, and its LOCATING
 * PINBALLS ball search on Start was the machine being CORRECT about the
 * state we gave it (reproduced both ways on 2026-08-14: hide the table and
 * Start searches, restore it and the same launch starts a game).
 *
 * So: sw_publish() contributes non-platform rows only once this resolved,
 * and win_pump() keeps calling this until it does - the table lands DURING
 * the first run, the same arrival item 47 taught the playfield window to
 * watch for. Platform rows (Start, coin, service, door) are untouched by
 * the gate: their layout is identical on every title and Start-on-a-first-
 * run must keep working.
 *
 * Returns: 1 = resolved from the title's own table; 0 = the table is not
 * here (or not usable) YET, keep polling; -1 = NO RIG ENV AT ALL, in which
 * case the compiled ids are the only semantics this binary has and they
 * STAND, exactly as the header above promises - a bare `./padglhost
 * /dev/shm/padgl` debug launch must not lose its keyboard to a gate built
 * for titles that merely have not published their table yet. */
static int binds_resolved;      /* gate for sw_publish(); set by main/poll */

/* ★ WHICH FILE THE LAST SUCCESSFUL RESOLVE PARSED, so win_pump() can see it
 * CHANGE. A resolve used to be permanent, and mktables repairing a cached
 * all-`?` list (beatles) races the first poll here: parse the stale list
 * one second early and every flipper key stayed dead for the whole run,
 * with the repaired file sitting on disk the entire time. The mtim is
 * fstat()ed from the very fd that was parsed - mktables replaces the file
 * atomically, so the fd's identity is the parsed content's identity even if
 * the path is swapped mid-parse, and the swapped-in file then differs and
 * re-resolves on the next poll. */
static char binds_list_path[512];
static struct timespec binds_list_mtim;

static int binds_resolve(void)
{
    const char *tab = getenv("PAD_TABLES"), *game = getenv("PAD_GAME");
    char path[512], line[256];
    struct stat lst;
    FILE *f;
    int n = 0, k;

    binds_init();
    if (!tab || !*tab || !game || !*game) return -1;
    snprintf(path, sizeof path, "%s/%s/switch_list.txt", tab, game);
    f = fopen(path, "r");
    if (!f) {
        /* Quiet on purpose when polled: the first miss is logged by main()'s
         * caller context below; a 2 s poll repeating this line would flood
         * the log with a fact that has not changed. */
        return 0;
    }
    if (fstat(fileno(f), &lst) != 0)
        memset(&lst, 0, sizeof lst);
    while (n < (int)(sizeof sw_id / sizeof sw_id[0]) &&
           fgets(line, sizeof line, f)) {
        /* `id num node bit name...`; the name is the rest of the line. */
        char *p = line;
        long id, node, bit;
        if (line[0] == '#') continue;
        id = strtol(p, &p, 10);
        if (id <= 0 || id >= PADSW_MAX_ID) continue;
        strtol(p, &p, 10);                 /* num: the Switch Test number */
        node = strtol(p, &p, 10);
        bit  = strtol(p, &p, 10);
        while (*p == ' ' || *p == '\t') p++;
        for (k = 0; p[k] && p[k] != '\n' && p[k] != '\r' &&
                    k < (int)sizeof sw_nm[0] - 1; k++) {
            sw_disp[n][k] = p[k];
            sw_nm[n][k] = (char)(p[k] >= 'a' && p[k] <= 'z' ? p[k] - 32 : p[k]);
        }
        while (k > 0 && sw_nm[n][k - 1] == ' ') k--;   /* trailing pad */
        sw_nm[n][k] = 0;
        sw_disp[n][k] = 0;
        if (!k) continue;
        sw_id[n]   = (short)id;
        sw_node[n] = (short)node;
        sw_bit[n]  = (short)bit;
        n++;
    }
    fclose(f);
    if (!n) {
        /* Once, not per poll: a comment-only or truncated file that never
         * grows rows would otherwise print this every 2 s for the whole
         * run. And the old text ("key binds stay Godzilla's") is FALSE
         * under the item-49 gate - they are withheld, which is the point. */
        static int said_empty;
        if (!said_empty++)
            fprintf(stderr, "[padglhost] %s parsed to nothing; playfield "
                            "keys and the trough latch stay WITHHELD until "
                            "it has rows (truncated table? `mktables.py "
                            "--force` rebuilds it)\n", path);
        return 0;
    }

    /* ★ ITEM 73: the cabinet head takes the title's own ids first - by
     * wire, see cab_wire[] - so Enter is Service Select on every
     * generation, not only godzilla's. */
    binds_cabinet(n);

    /* ★ ITEM 48: no more per-row candidate matching against a compiled menu
     * - the playfield tail is REBUILT from what the title actually has. */
    binds_playfield(n);
    memcpy(binds_list_path, path, sizeof binds_list_path);
    binds_list_mtim = lst.st_mtim;
    return 1;
}

/* ★ ITEM 39: the Controls legend's CONTENT, exported for the playfield
 * window to draw. The legend window itself no longer opens by default (David:
 * "there are too many windows"); playfield.py renders the keys in a panel
 * beside the artwork instead, and this file is how it knows them WITHOUT a
 * second copy of binds[] - the table and its per-title resolution stay here,
 * the playfield only renders what this writes. That keeps the rig's "never
 * let two scripts define the same fact" rule intact: which key does what has
 * exactly one home, and it is still this file.
 *
 * Written into PAD_SW_SHM's own directory - the same dump/ the playfield
 * already reads padled and padsw from, so the reader needs no new path
 * plumbing. tmp+rename, because the playfield POLLS for this file (it may
 * open before the renderer) and must never parse half of one. Tab-separated
 * (a key can be "KP Ent"): key, flags (c=cabinet section, t=toggle, else -),
 * ids comma-joined ("0" = not on this title, drawn dim), label.
 *
 * ★ ITEM 48: the row-writing half is its own function so `--binds` can print
 * the same bytes to stdout - the desk instrument for judging a title's legend
 * without a run. */
static void binds_write(FILE *f)
{
    int i, k;
    fprintf(f, "# key\tflags\tids\tlabel  (padglhost binds[], resolved for "
               "%s; c=cabinet t=toggle, ids 0 = not on this title)\n",
            getenv("PAD_GAME") ? getenv("PAD_GAME") : "?");
    for (i = 0; i < nbinds; i++) {
        /* ★ ITEM 49/48: a row the sw_publish gate is WITHHOLDING
         * (non-platform, table not resolved yet) is not exported AT ALL.
         * Item 49 exported it as '0' (dim), but the dim rows were still the
         * compiled fallback's - so a first run of Bond spent its first
         * minute showing 'Godzilla Target  n/a', the very row item 48
         * exists to remove. The panel rebuilds when the file changes, so
         * the playfield section simply appears when the table lands. The
         * -1 no-rig case is unaffected: it sets binds_resolved, and the
         * compiled rows print with their ids as always. */
        if (!binds_resolved && binds[i].want[0]) continue;
        fprintf(f, "%s\t%s%s%s\t", binds[i].key,
                binds[i].live ? "c" : "", binds[i].toggle ? "t" : "",
                (binds[i].live || binds[i].toggle) ? "" : "-");
        if (!binds[i].ids[0]) fputc('0', f);
        else
            for (k = 0; k < 7 && binds[i].ids[k]; k++)
                fprintf(f, "%s%d", k ? "," : "", binds[i].ids[k]);
        fprintf(f, "\t%s\n", binds[i].what);
    }
}

static void binds_export(void)
{
    const char *shm = getenv("PAD_SW_SHM");
    char path[560], tmp[576];
    const char *slash;
    FILE *f;
    if (!shm || !*shm) return;
    slash = strrchr(shm, '/');
    if (!slash) return;
    snprintf(path, sizeof path, "%.*s/padbinds", (int)(slash - shm), shm);
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    f = fopen(tmp, "w");
    if (!f) return;
    binds_write(f);
    fclose(f);
    if (rename(tmp, path) == 0)
        fprintf(stderr, "[padglhost] key binds exported to %s\n", path);
}

static struct padsw_shm *swshm;
static unsigned long legend_win;
static XGC legend_gc;
static int legend_dirty = 1;

/* ---- WINDOW POSITIONS (AND THE GAME WINDOW'S SIZE), REMEMBERED ----------
 *
 * Both windows come back where they were left; the game window also comes
 * back at the SIZE it was left (David enlarges it every session). A line is
 * "key x y" or "key x y w h" - the two size fields arrived later, and a
 * 3-field line still parses, so an existing file keeps its positions. The
 * file is one line per window in the user's home, not in the rig directory,
 * because it is per-machine state rather than part of the rig.
 *
 * Size and position restore through DIFFERENT mechanisms, and the split is
 * load-bearing under WSLg:
 *   - SIZE requested at create time is honored. Easy half.
 *   - POSITION at create time is ignored (the compositor places new RAIL
 *     toplevels by its own policy), so it is replayed by a delayed
 *     XMoveWindow from win_pump() once placement has settled. See the
 *     comment there for the two proven-dead mechanisms this replaced.
 *
 * The position has to be read with XTranslateCoordinates against the root
 * rather than XGetGeometry alone: under a reparenting window manager - and
 * WSLg is one - XGetGeometry returns coordinates relative to the frame the WM
 * wrapped around the window, which is 0,0 however far across the screen the
 * window actually is. */
#define WINPOS_PATH_MAX 512
static char winpos_path[WINPOS_PATH_MAX];

/* The rig slot this renderer belongs to (PAD_SLOT, tools/spike2_emu/padpath.sh):
 * 0 for the ordinary rig and for every run from before slots existed. */
static int my_rig_slot(void)
{
    const char *s = getenv("PAD_SLOT");
    return s && *s ? atoi(s) : 0;
}

/* "[rig 2: item/48] " - who this run is for, at the front of every window
 * title (watch.sh sets PAD_TITLE_TAG from padpath.sh's pad_title_tag). Empty
 * for David's own runs from main, so those titles are exactly as before. */
/* The emulator the windows are named for (PAD-2186): "Spike 2" unless the rig
 * says otherwise - s3run.sh says "Spike 3". The window matchers (zorder.py,
 * padwinpos.py, screenrec.py) read either. */
static const char *emu_label(void)
{
    const char *e = getenv("PAD_EMU_LABEL");
    return (e && *e) ? e : "Spike 2";
}

/* The game the title names: PAD_GAME_TITLE when the rig's PAD_GAME is only a
 * directory name (Spike 3's is "game"), else PAD_GAME, else the emulator. */
static const char *title_game(void)
{
    const char *g = getenv("PAD_GAME_TITLE");
    if (!(g && *g))
        g = getenv("PAD_GAME");
    return (g && *g) ? g : emu_label();
}

static const char *title_tag(void)
{
    static char tag[96];
    const char *t = getenv("PAD_TITLE_TAG");
    if (!tag[0] && t && *t) snprintf(tag, sizeof tag, "%s ", t);
    return tag;
}

static const char *winpos_file(void)
{
    const char *home;
    int slot = my_rig_slot();
    if (winpos_path[0]) return winpos_path;
    home = getenv("HOME");
    /* One file per rig slot: two slots' game windows are two windows, and one
     * shared record would put the second exactly on top of the first. Slot 0
     * keeps the file it has always had. */
    if (slot > 0)
        snprintf(winpos_path, sizeof winpos_path, "%s/.pad_windows.rig%d",
                 home && *home ? home : "/tmp", slot);
    else
        snprintf(winpos_path, sizeof winpos_path, "%s/.pad_windows",
                 home && *home ? home : "/tmp");
    return winpos_path;
}

/* w/h may be NULL for a caller that only wants the position; they are left
 * untouched when the line has no size fields.
 *
 * fw/fh are the RENDER SIZE the remembered size was taken against, and they
 * come back 0 for a line written before that field existed. A remembered
 * window size only means anything beside the picture it was framing: see
 * win_open(), where a size taken at a render size this run is not using is
 * dropped rather than replayed. */
static int winpos_get(const char *key, int *x, int *y, int *w, int *h,
                      int *fw, int *fh)
{
    char line[160], k[64];
    FILE *f = fopen(winpos_file(), "r");
    int gx, gy, gw, gh, gfw, gfh, n, hit = 0;
    if (!f) return 0;
    while (fgets(line, sizeof line, f)) {
        gfw = gfh = 0;
        n = sscanf(line, "%63s %d %d %d %d %d %d", k, &gx, &gy, &gw, &gh,
                   &gfw, &gfh);
        if (n >= 3 && !strcmp(k, key)) {
            *x = gx; *y = gy;
            if (n >= 5 && w && h) { *w = gw; *h = gh; }
            if (fw && fh) {
                *fw = n >= 7 ? gfw : 0;
                *fh = n >= 7 ? gfh : 0;
            }
            hit = 1;
        }
    }
    fclose(f);
    return hit;
}

/* w,h of 0 writes a position-only line (the legend is fixed-size). Lines for
 * other keys are kept VERBATIM, not re-parsed and reformatted - reformatting
 * through a 3-field sscanf is exactly how a 5-field line would lose its size. */
static void winpos_put(const char *key, int x, int y, int w, int h)
{
    char line[160], k[64];
    char keep[8][160];
    int n = 0, i;
    FILE *f = fopen(winpos_file(), "r");
    if (f) {
        while (n < 8 && fgets(line, sizeof line, f))
            if (sscanf(line, "%63s", k) == 1 && strcmp(k, key))
                snprintf(keep[n++], sizeof keep[0], "%s", line);
        fclose(f);
    }
    f = fopen(winpos_file(), "w");
    if (!f) return;
    for (i = 0; i < n; i++) {
        fputs(keep[i], f);
        if (!strchr(keep[i], '\n')) fputc('\n', f);
    }
    /* The render size goes on the line WITH the window size, because it is
     * what makes that size readable later - a 1360x768 window is a sensible
     * frame for a 1360x768 render and much too big for an 800x480 one. Two
     * extra fields, so a line written here still parses everywhere that reads
     * five, and a five-field line from before this still parses here. */
    if (w > 0 && h > 0) fprintf(f, "%s %d %d %d %d %d %d\n", key, x, y, w, h,
                                fb_w, fb_h);
    else                fprintf(f, "%s %d %d\n", key, x, y);
    fclose(f);
}

/* IS A REMEMBERED RECTANGLE SOMEWHERE A USER COULD REACH IT?
 *
 * Nothing used to ask. winreset.sh's header says so in as many words - "the
 * remembered geometry is restored with no on-screen check anywhere ... a
 * window that is fully off every monitor cannot be dragged back" - and the
 * only cure was the Reset windows button, which a user has to know exists.
 *
 * MEASURED FIRST, because the answer decides how much this is allowed to do
 * (2026-08-13, real WSLg, the real renderer, ~/.pad_windows rigged by hand):
 *
 *     game 9000 9000    -> restore try 1..5: game at 6,27 ... never converges
 *     game -3000 -2000  -> restore try 1..6: game at 6,27, then GAVE UP
 *     game 86 59        -> restore converged after 2 check(s)
 *
 * So THIS compositor clamps an unreachable move and the window stays visible;
 * what an off-screen line actually costs here is the whole 6-try restore
 * window and six lines of noise. That is the common case and it is handled by
 * the refusal detector in win_pump() rather than here.
 *
 * This check is for the compositor that does NOT clamp, which is the case
 * winreset.sh was written for and the one that genuinely hides a window. It is
 * deliberately the WEAKEST test that still catches it: no intersection with
 * the root at all. A window half off an edge, or on a second monitor the X
 * root spans, intersects and is left exactly alone - guessing anything more
 * confident than that would move windows a user put where they wanted them,
 * and a multi-monitor root is precisely where a tighter rule would be wrong.
 *
 * A screen that measures 0 (no sensible answer from the server) returns 1:
 * "reachable" is the answer that changes nothing. */
static int winpos_reachable(int scr, int x, int y, int w, int h)
{
    int sw = XDisplayWidth(xdpy, scr), sh = XDisplayHeight(xdpy, scr);
    if (sw <= 0 || sh <= 0) return 1;
    if (w <= 0) w = 1;
    if (h <= 0) h = 1;
    return x < sw && y < sh && x + w > 0 && y + h > 0;
}

/* Absolute CLIENT position on the root, reparenting WM and all. Client space
 * is the right space to save even though XMoveWindow does not land there
 * directly: Weston places the VISIBLE frame corner at the requested
 * coordinate, so the client comes back shifted by the visible insets -
 * measured +6,+27 (border + title bar), identical for both windows. Saving
 * the frame instead is WORSE: the X frame window carries a 32 px shadow
 * margin (client sits at +38,+59 inside it), so frame coordinates are
 * shadow-polluted and WM-specific. The restore therefore aims in client
 * space and self-corrects from the measured miss - see the win_pump()
 * restore machine - which assumes nothing about insets at all. */
static int winpos_read(unsigned long w, int *x, int *y)
{
    unsigned long root_ret, child;
    int rx, ry;
    unsigned uw, uh, bw, depth;
    if (!w) return 0;
    if (!XGetGeometry(xdpy, w, &root_ret, &rx, &ry, &uw, &uh, &bw, &depth))
        return 0;
    if (!XTranslateCoordinates(xdpy, w, root_ret, 0, 0, x, y, &child)) return 0;
    return 1;
}

static void winpos_save_all(void)
{
    int x, y;
    if (!xdpy) return;
    /* win_w/win_h are the drawable (client-area) size, kept current by
     * eglQuerySurface every frame - the same units XCreateSimpleWindow takes,
     * so the saved size round-trips with no frame arithmetic. */
    if (xwin && winpos_read(xwin, &x, &y)) winpos_put("game", x, y, win_w, win_h);
    if (legend_win && winpos_read(legend_win, &x, &y)) winpos_put("legend", x, y, 0, 0);
}

/* The delayed position restore. Captured at create time, replayed by
 * win_pump() in two steps (move, then one corrective nudge); saves are gated
 * on the restore having FINISHED because the WM's initial placement also
 * produces ConfigureNotify, and saving those would overwrite the remembered
 * position with the default placement before the user ever saw it restored. */
static double win_mapped_s;              /* when both windows were mapped     */
static double restore_moved_s;           /* when the last restore step ran    */
static int restore_state;                /* 0 pending, 1 converging,
                                            2 settled - saves armed          */
static int restore_tries;
static int game_want_x, game_want_y, game_want_pos;
static int legend_want_x, legend_want_y, legend_want_pos;
static int game_aim_x, game_aim_y, game_settled;
static int legend_aim_x, legend_aim_y, legend_settled;
/* THE REFUSAL DETECTOR's memory: where each window was read LAST try, and
 * whether there is a last try to compare against. A compositor that clamps an
 * unreachable move reports the same position every time, and the corrective
 * nudge below adds the whole error again on each of them - measured on real
 * WSLg with `game 9000 9000`, the aim marched 17994 -> 26988 -> 35982 ->
 * 44976 -> 53970 while the window never left 6,27. Two identical readings say
 * the move is not being honored, which no amount of aiming can fix. */
static int game_seen_x, game_seen_y, game_seen;
static int legend_seen_x, legend_seen_y, legend_seen;
static int save_pending;                 /* a ConfigureNotify awaits saving   */

/* Recompute held[] from scratch and publish. Rebuilding rather than patching
 * incrementally means two keys bound to the same switch cannot leave it stuck
 * on when only one of them is released.
 *
 * THIS WRITES ONLY held[] AND gen, and that is now load-bearing rather than
 * incidental. The rebuild used to run over the ONE array the scripts also
 * wrote, so every key press erased whatever swpoke.py or plunge.py had put
 * there (REMAINING item 7). The scripts have their own array now - see the
 * three-region comment in padsw.h - and the guest merges the two by last edge
 * wins, so this function re-asserting a byte that has not moved is a no-op
 * downstream instead of a stomp. Do not "simplify" it back into one array.
 *
 * IT ALSO SAYS WHICH OF ITS THREE SELVES IT IS, in kbd_src, for the log replay
 * of REMAINING item 16. All three land in held[] and are identical there, and a
 * replay has to treat them completely differently: a key press is the thing
 * worth re-delivering, the window-open latch is state the NEXT run will latch
 * for itself, and PAD_SW_KEYSIM is a diagnostic that should never be replayed
 * at all. Set sw_src_tag before calling; it is not sticky by accident, the
 * callers below put it back. */
static unsigned sw_src_tag = 'k';

static void sw_publish(void)
{
    unsigned char h[PADSW_MAX_ID];
    int i, j;
    legend_dirty = 1;
    if (!swshm) return;
    memset(h, 0, sizeof h);
    for (i = 0; i < nbinds; i++) {
        /* ★ ITEM 49: until the title's own switch list has resolved, a
         * non-platform row still CARRIES Godzilla's compiled ids (the trough
         * re-resolve needs ids[1] intact to recognise the row), so it must
         * not CONTRIBUTE them - on another title they are six wrong switches
         * and an invisible empty trough. Platform rows are exempt: their
         * layout is identical on every title measured, and Start on a first
         * run has to work. */
        if (!binds_resolved && binds[i].want[0]) continue;
        if (!(binds[i].toggle ? key_latch[i] : key_down[i])) continue;
        for (j = 0; binds[i].ids[j]; j++)
            if (binds[i].ids[j] < PADSW_MAX_ID) h[binds[i].ids[j]] = 1;
    }
    memcpy(swshm->held, h, sizeof h);
    swshm->kbd_src = sw_src_tag;         /* BEFORE the bump: the shim reads the
                                            generation first, then the rest */
    __sync_synchronize();
    swshm->gen++;
}

/* ★ THE BOOT MENU'S BUTTONS, BY NAME - NOT THROUGH THE TITLE'S SWITCH LIST.
 *
 * A multi-image card runs its boot menu BEFORE the game, and on a title's
 * first run the switch list does not exist yet: the list is built from the
 * game's own run, about a minute in. Every key above goes through binds[], and
 * binds[] publishes a playfield row only once the list resolves (item 49 - a
 * flipper on Godzilla's compiled ids is a drop target on another title). So
 * the flipper keys were held back exactly when the menu wanted them, and the
 * menu, which had no id for them either, counted itself down and booted the
 * default image (beatles on a fresh runtime, 2026-09-19: not one `key:` line in
 * the menu's 30 s).
 *
 * These eight are the same wires on every title measured, so they need no id:
 * each key sets a BYTE OF ITS OWN in padsw.h's cab[] and the menu reads that.
 * Nothing in the game path reads cab[] (the shim's merge and its [sw] log run
 * over held[] alone), so this cannot press a switch on any title, which is what
 * lets it ignore the item-49 gate the playfield rows are under.
 *
 * INDEPENDENT OF binds[] ON PURPOSE: the same Left arrow is also a playfield
 * row that the title's list rebuilds, and this must not care which state that
 * row is in. The keys are the ones the compiled binds[] already gives the same
 * buttons (Enter = Service Select, 1 = Start, Space = Action...) and
 * keybinds.py's CABINET_KEYS is the playfield window's copy of this table - a
 * test holds the two together. Two keys can be one button (Enter/KP Enter,
 * Bksp/Esc), so the state is per KEY and the byte is the OR of its keys. */
static const struct { unsigned long sym; int cab; } cab_keys[] = {
    { 0xff51, PADSW_CAB_LEFT   },      /* Left arrow  */
    { 0xff53, PADSW_CAB_RIGHT  },      /* Right arrow */
    { 0x0031, PADSW_CAB_START  },      /* 1           */
    { 0x0020, PADSW_CAB_ACTION },      /* Space       */
    { 0xff0d, PADSW_CAB_SELECT },      /* Enter       */
    { 0xff8d, PADSW_CAB_SELECT },      /* KP Enter    */
    { 0x003d, PADSW_CAB_PLUS   },      /* =           */
    { 0x002d, PADSW_CAB_MINUS  },      /* -           */
    { 0xff08, PADSW_CAB_BACK   },      /* Backspace   */
    { 0xff1b, PADSW_CAB_BACK   },      /* Esc         */
};
#define NCAB_KEYS ((int)(sizeof cab_keys / sizeof cab_keys[0]))
static unsigned char cab_key_down[NCAB_KEYS];

/* Recompute cab[] from the key state and publish it. Rebuilt rather than
 * patched, for sw_publish()'s reason: two keys on one button cannot leave it
 * stuck when only one is released. */
static void cab_publish(void)
{
    unsigned char h[PADSW_CAB_N];
    int i;
    if (!swshm) return;
    memset(h, 0, sizeof h);
    for (i = 0; i < NCAB_KEYS; i++)
        if (cab_key_down[i]) h[cab_keys[i].cab] = 1;
    memcpy((void *)swshm->cab, h, sizeof h);
}

/* ---- PAD-204: THE PAUSE KEY FREEZES THE WHOLE GAME ----------------------
 *
 * "Hit Pause to freeze the game state, e.g. to look at an animation." Pause
 * (or F9, for keyboards without one) toggles. The freeze is SIGSTOP on the
 * guest - every `game` process, the name every rig tool finds it by - so all
 * of it stops at once: the game's threads, the video it pulls from padvidhost
 * (demand-driven, so the clips stop too) and the audio it feeds. A pause
 * inside the game's own logic would have to be taught per title; a stopped
 * process is the same freeze on all of them.
 *
 * THE CLOCK. A stopped process's clocks keep running, so on its own the
 * freeze held the picture and then the game leapt ahead to where it would
 * have been (and past a 10 s absolute deadline its dispatch watchdog exits 5,
 * PAD-200). So the frozen time is added to swshm->paused_ms BEFORE the
 * SIGCONT, and hwshim subtracts it from every clock the game reads and adds
 * it to every deadline the game hands the kernel: the game's time stood still
 * with it (padsw.h says more). Without the switch block there is nothing to
 * tell the shim, so there is no pause either.
 *
 * This process never leaves the game stopped behind it: pause_release() runs
 * on every clean stop, and a window close is one. */
static char win_title[160];
static int game_paused;
static double pause_t0;
/* swshm->pause_req as last acted on; set when the block is mapped, so presses
 * a previous session left in the counter are never replayed (pause_poll) */
static unsigned pause_req_seen;

/* Is <pid> in THIS renderer's rig slot? Read from its environment, the way
 * padslot.sh's pad_slot_of does: PAD_SLOT=N, absent means 0, and an
 * environment this account cannot read (another user's process) counts as
 * slot 0 - which a slot >= 1 renderer then leaves alone. Pausing used to stop
 * every `game` on the machine, which with two rigs up froze the other one. */
static int pid_in_my_slot(int pid)
{
    char path[64], buf[8192];
    FILE *f;
    size_t n, i;
    int slot = 0, mine = my_rig_slot();
    snprintf(path, sizeof path, "/proc/%d/environ", pid);
    if (!(f = fopen(path, "r"))) return mine == 0;
    n = fread(buf, 1, sizeof buf - 1, f);
    fclose(f);
    buf[n] = 0;
    for (i = 0; i < n; i += strlen(buf + i) + 1)
        if (!strncmp(buf + i, "PAD_SLOT=", 9)) { slot = atoi(buf + i + 9); break; }
    return slot == mine;
}

/* SIGSTOP or SIGCONT every process named `game` in this rig slot; how many
 * were signalled. */
static int pause_signal(int sig)
{
    DIR *d = opendir("/proc");
    struct dirent *e;
    int n = 0;
    if (!d) return 0;
    while ((e = readdir(d))) {
        char path[64], comm[32];
        FILE *f;
        int pid = atoi(e->d_name);
        if (pid <= 0 || pid == getpid()) continue;
        snprintf(path, sizeof path, "/proc/%d/comm", pid);
        if (!(f = fopen(path, "r"))) continue;
        if (fgets(comm, sizeof comm, f)) {
            comm[strcspn(comm, "\n")] = 0;
            if (!strcmp(comm, "game") && pid_in_my_slot(pid)) {
                if (kill(pid, sig) == 0) n++;
                else fprintf(stderr, "[pause] not allowed to signal the game"
                             " (pid %d runs as another user)\n", pid);
            }
        }
        fclose(f);
    }
    closedir(d);
    return n;
}

/* PAD-204 round 3: WHO MAY STOP THE GAME. On a run from the app the guest is
 * root and this process is the desktop user (watch.sh drops the helpers), so
 * the kill() above is refused and Pause did nothing on every real install.
 * watch.sh then leaves pausekeep.py running as root and says so with
 * PAD_PAUSE_KEEPER=1; the request goes through the switch block instead
 * (padsw.h, stop_*) and this waits for the keeper's answer - the number of
 * games it signalled - so the frozen-time clock still starts after the stop.
 * A keeper that never answers falls back to our own kill(), which is at least
 * no worse than before and says why in the log. */
static int pause_stop(int sig)
{
    const char *k = getenv("PAD_PAUSE_KEEPER");
    unsigned gen;
    int i;
    if (!k || strcmp(k, "1") != 0 || !swshm) return pause_signal(sig);
    swshm->stop_want = sig == SIGSTOP;
    __sync_synchronize();
    gen = ++swshm->stop_gen;
    for (i = 0; i < 200; i++) {                 /* 2 s; it answers in ~10 ms */
        __sync_synchronize();
        if (swshm->stop_ack == gen) return (int)swshm->stop_n;
        usleep(10000);
    }
    fprintf(stderr, "[pause] the root keeper did not answer; signalling the game directly\n");
    return pause_signal(sig);
}

static int lane_waiting;        /* a ball has sat in the shooter lane a while */

static void pause_title(void)
{
    char t[200];
    if (!xdpy || !xwin || !win_title[0]) return;
    if (game_paused) {
        snprintf(t, sizeof t, "PAUSED (press Pause to resume) - %s", win_title);
        XStoreName(xdpy, xwin, t);
    } else if (lane_waiting) {
        snprintf(t, sizeof t, "PRESS F TO LAUNCH THE BALL - %s", win_title);
        XStoreName(xdpy, xwin, t);
    } else {
        XStoreName(xdpy, xwin, win_title);
    }
}

/* PAD-2206: SAY THAT A BALL IS WAITING. A game with a ball in the shooter lane
 * sits on one screen until somebody launches it, and a player who only tried
 * the flippers reported that as a crash. Once the lane switch has been made for
 * LANE_WAIT_S (long enough for an auto plunger to have taken the ball) the
 * window's title names the key, and the log says it once per ball. The F row is
 * only ever the title's own SHOOTER LANE (gen_fixed), and letting F go opens
 * the lane the way plunge.py does. */
#define LANE_WAIT_S 4.0

static int lane_switch(void)
{
    int i;
    if (!binds_resolved) return 0;
    for (i = 0; i < nbinds; i++)
        if (binds[i].sym == 0x66 && binds[i].want[0]) return binds[i].ids[0];
    return 0;
}

static void lane_poll(double now)
{
    static double since;                /* 0 = no ball in the lane */
    int id = lane_switch(), waiting;
    if (!swshm || game_paused) return;
    if (id <= 0 || id >= PADSW_MAX_ID || !swshm->mrg[id]) since = 0;
    else if (since == 0) since = now;
    waiting = since != 0 && now - since >= LANE_WAIT_S;
    if (waiting == lane_waiting) return;
    lane_waiting = waiting;
    if (waiting)
        fprintf(stderr, "[padglhost] a ball is waiting in the shooter lane: "
                "press F in the game window, or Plunge in the playfield "
                "window, to launch it\n");
    pause_title();
}

static void pause_release(void)
{
    double held;
    if (!game_paused) return;
    held = now_s() - pause_t0;
    if (swshm) {
        /* The count first: the shim must see it the moment the game runs.
         * It is ALSO the game's clock now - hwshim subtracts it from every
         * clock the guest reads - so it errs SHORT: whole ms, less one. A
         * credit longer than the real gap would step the game's monotonic
         * clock BACKWARDS at resume; one this short steps it forward by
         * under 2 ms, which nothing can tell from a slow frame. */
        unsigned ms = (unsigned)(held * 1000.0);
        swshm->paused_ms += ms ? ms - 1 : 0;
        __sync_synchronize();
        swshm->paused = 0;
    }
    pause_stop(SIGCONT);
    game_paused = 0;
    fprintf(stderr, "[pause] resumed after %.1f s\n", held);
    pause_title();
}

static void pause_toggle(void)
{
    if (game_paused) { pause_release(); return; }
    if (!swshm) {
        fprintf(stderr, "[pause] no switch block, so the game cannot be paused safely\n");
        return;
    }
    swshm->paused = 1;
    __sync_synchronize();
    if (!pause_stop(SIGSTOP)) {
        swshm->paused = 0;
        fprintf(stderr, "[pause] no running game to pause\n");
        return;
    }
    /* AFTER the stop, not before: the frozen time starts when the game's last
     * clock read can have happened, which is what keeps the credit short */
    pause_t0 = now_s();
    game_paused = 1;
    fprintf(stderr, "[pause] game frozen; press Pause again to resume\n");
    pause_title();
}

/* The playfield window's Pause / F9 (swkeys.py bumps pause_req). Toggles once
 * per step not yet seen - an odd number of steps is one toggle, an even number
 * none. Runs from win_pump, which the idle poll keeps calling while the game
 * is frozen, so the resume press is seen too. */
static void pause_poll(void)
{
    unsigned req;
    if (!swshm) return;
    req = swshm->pause_req;
    if (req == pause_req_seen) return;
    if ((req - pause_req_seen) & 1u) {
        fprintf(stderr, "[pause] asked for from the playfield window\n");
        pause_toggle();
    }
    pause_req_seen = req;
}

/* One key edge. Called for EVERY key event, before the binds[] lookup. */
static int cab_has(unsigned long sym)
{
    int i;
    for (i = 0; i < NCAB_KEYS; i++) if (cab_keys[i].sym == sym) return 1;
    return 0;
}

static void cab_key(unsigned long sym, int press)
{
    int i, changed = 0;
    for (i = 0; i < NCAB_KEYS; i++)
        if (cab_keys[i].sym == sym && cab_key_down[i] != (unsigned char)press) {
            cab_key_down[i] = (unsigned char)press;
            changed = 1;
        }
    if (changed) cab_publish();
}

/* [key] - THE FIRST OF THE THREE TIMESTAMPS AN INPUT EDGE HAS.
 *
 * REMAINING item 17 (a keystroke sometimes does not register) asked for three
 * clocks per edge and two of them already existed: the guest's `[sw]` line, and
 * the shim's own view behind it. The missing one is here - the moment X says the
 * key moved, which is the only number that knows how long David actually held it.
 *
 * The three clocks CANNOT be aligned to each other and do not need to be. X time
 * is milliseconds since the X server started, `host` is this process's monotonic
 * clock, and the guest's `[sw]` runs on pad_ms(). Every question this item asks
 * is a DIFFERENCE within one clock:
 *
 *   xt(release) - xt(press)      how long the key was really down
 *   host(release) - host(press)  what padglhost delivered to the shared block
 *   [sw] -id  -  [sw] +id        what the guest was handed
 *
 * A keystroke that is 90 ms in the first, 90 ms in the second and absent from
 * the third is a guest-side minimum-width fault; one that is 90/8/8 is this
 * process serialising the pair; one that is 90 ms and never reaches the second
 * is the peek above eating it. Those are different bugs and they were previously
 * indistinguishable.
 *
 * On by default, unlike most traces here: key events are rare (a busy minute of
 * play is a few hundred lines) and this is the ONLY record that a human's hands
 * were on the machine at all - which is also what item 16 needs to tell a
 * keyboard edge from a scripted one. PAD_KEY_LOG=0 turns it off. */
static void key_log(int b, int press, unsigned long xt)
{
    static int on = -1;
    static double t0;
    int j;
    char ids[64];
    int n = 0;
    if (on == -1) {
        const char *e = getenv("PAD_KEY_LOG");
        on = !(e && *e == '0');
        t0 = now_s();
    }
    if (!on) return;
    ids[0] = 0;
    for (j = 0; binds[b].ids[j] && n < (int)sizeof ids - 8; j++)
        n += snprintf(ids + n, sizeof ids - n, "%s%d", j ? "," : "",
                      binds[b].ids[j]);
    fprintf(stderr, "[key] xt=%lu host=%.0f %-7s %-20s %s ids=%s\n",
            xt, (now_s() - t0) * 1000.0, binds[b].key, binds[b].what,
            binds[b].toggle ? (key_latch[b] ? "LATCH" : "unlatch")
                            : (press ? "DOWN " : "UP   "), ids);
}

/* ★ PAD-891: A KEY THAT WENT DOWN HERE AND CAME UP SOMEWHERE ELSE.
 *
 * X sends the KeyRelease to whichever window has the focus WHEN THE KEY
 * COMES UP. A key pressed in one of these windows and let go after the focus
 * moved on never comes back up here, so its switch stayed made for the rest
 * of the run. A Visual Pinball run does exactly that to a cabinet: the game
 * window takes the foreground as it opens, the controller hands it back to
 * the table (padcontroller _keep_player_front), and a button the player held
 * across the swap was held in the game for good. On Deadpool that was '=',
 * Service Plus, and the game's own auto-repeat ran the volume to the top
 * with nobody touching anything (reproduced: + without - in the [sw] log,
 * VOLUME 62, 63 on the screen). So losing the focus lets go of every key
 * this process holds. Latched rows (C, B) are the user's state, not a held
 * key, and stay as they are. */
static void keys_let_go(const char *why)
{
    int i, n = 0, cab = 0;
    for (i = 0; i < nbinds; i++)
        if (!binds[i].toggle && key_down[i]) {
            key_down[i] = 0;
            key_log(i, 0, 0);
            n++;
        }
    if (n) sw_publish();
    /* the boot menu's copy of the same keys (cab_key) */
    for (i = 0; i < NCAB_KEYS; i++)
        if (cab_key_down[i]) { cab_key_down[i] = 0; cab = 1; }
    if (cab) cab_publish();
    if (n || cab)
        fprintf(stderr, "[padglhost] %s: let go of %d held key(s)\n", why, n);
}

static void sw_shm_open(void)
{
    const char *path = getenv("PAD_SW_SHM");
    int fd;
    if (!path || !*path) return;
    fd = open(path, O_RDWR | O_CREAT, 0666);
    if (fd < 0) {
        fprintf(stderr, "[padglhost] switch shm %s: open failed\n", path);
        return;
    }
    if (ftruncate(fd, PADSW_BYTES) != 0) { close(fd); return; }
    swshm = mmap(0, PADSW_BYTES, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (swshm == MAP_FAILED) { swshm = 0; return; }
    /* ONLY WIPE A BLOCK NOBODY IS USING. This runs from win_open(), i.e. on the
     * game's first rendered frame - tens of seconds into the boot, by which
     * time swinit.py or an early helper may already have written the script
     * region. A blanket memset here would silently undo it, which is the same
     * class of bug as the one this item is about. A live block announces itself
     * with the magic, so honour it and clear only what this process owns. */
    if (swshm->magic != PADSW_MAGIC) memset(swshm, 0, PADSW_BYTES);
    else {
        memset((void *)swshm->held, 0, sizeof swshm->held);
        memset((void *)swshm->cab, 0, sizeof swshm->cab);   /* ours, like held[] */
        swshm->tap_gen = swshm->tap_id = swshm->tap_reads = 0;
    }
    swshm->magic = PADSW_MAGIC;
    pause_req_seen = swshm->pause_req;  /* PAD-204: old presses are not ours */
    swshm->stop_want = 0;               /* ...and no stale freeze request      */
    __sync_synchronize();
    swshm->gen = 1;
    fprintf(stderr, "[padglhost] keyboard -> switches via %s\n", path);
}

/* ---- PAD_SW_KEYSIM=<ms> - pretend a key event happened, every <ms> ms.
 *
 * This exists because the two-writers clobber above could not be MEASURED. A
 * key press is the trigger, and a key press cannot be injected from a script
 * here: SendInput into the WSLg window is rejected by UIPI, the same block that
 * defeats PrtScn and WM_CLOSE, and this WSL has no X tools. So the fault could
 * only ever be reproduced by David putting his hands on the keyboard, which is
 * not an instrument.
 *
 * It calls the SAME sw_publish() the key handler calls, with the SAME key
 * state, so it exercises the real path and not a model of it: with the old
 * single array a 3 s swpoke press was released at the first tick after it
 * started, and plunge.py's ball came straight back to the trough. Off unless
 * set; it is a diagnostic, not part of a normal run. */
static void sw_keysim(void)
{
    static int ms = -1;
    static double next_s;
    double t;
    if (ms == -1) {
        const char *e = getenv("PAD_SW_KEYSIM");
        ms = (e && *e) ? atoi(e) : 0;
        if (ms > 0)
            fprintf(stderr, "[padglhost] PAD_SW_KEYSIM: republishing the key "
                            "state every %d ms (diagnostic)\n", ms);
    }
    if (ms <= 0 || !swshm) return;
    t = now_s();
    if (t < next_s) return;
    next_s = t + ms / 1000.0;
    sw_src_tag = 'K';                    /* uppercase: simulated, never replay */
    sw_publish();
    sw_src_tag = 'k';
}

static void legend_open(int scr)
{
    unsigned long f;
    /* Beside the game by default, but back where it was left if it has been
     * moved before. Fixed-size, so position is the whole restore - and under
     * WSLg the create-time position is ignored, so the real restore is the
     * delayed XMoveWindow in win_pump(); the capture here just records where
     * it should go. */
    int lx = win_w + 16, ly = 0;
    legend_want_pos = winpos_get("legend", &lx, &ly, 0, 0, 0, 0);
    legend_want_x = lx; legend_want_y = ly;
    legend_win = XCreateSimpleWindow(xdpy, XRootWindow(xdpy, scr),
                                     lx, ly, 430,
                                     (unsigned)(nbinds * 20 + 124), 0,
                                     XBlackPixel(xdpy, scr), XBlackPixel(xdpy, scr));
    win_place(legend_win, lx, ly);
    {
        char lt[160];
        snprintf(lt, sizeof lt, "%sControls - %s emulator", title_tag(), emu_label());
        XStoreName(xdpy, legend_win, lt);
    }
    win_brand(legend_win);
    /* KeyPress | KeyRelease | Exposure | StructureNotify. Keys are selected on
     * this window too, so whichever of the two has focus can drive the game.
     * FocusChange (1<<21): losing the focus lets go of held keys (PAD-891). */
    XSelectInput(xdpy, legend_win, 1L | 2L | (1L << 15) | (1L << 17) | (1L << 21));
    XSetWMProtocols(xdpy, legend_win, &wm_delete, 1);
    XMapWindow(xdpy, legend_win);
    legend_gc = XCreateGC(xdpy, legend_win, 0, 0);
    /* Any of these may be absent; the error handler makes that harmless and the
     * server default font still draws. */
    if ((f = XLoadFont(xdpy, "9x15bold"))) XSetFont(xdpy, legend_gc, f);
    else if ((f = XLoadFont(xdpy, "9x15"))) XSetFont(xdpy, legend_gc, f);
    else if ((f = XLoadFont(xdpy, "fixed"))) XSetFont(xdpy, legend_gc, f);
}

static void legend_draw(int scr)
{
    unsigned long white = XWhitePixel(xdpy, scr);
    unsigned long black = XBlackPixel(xdpy, scr);
    int i, y;
    if (!legend_win || !legend_gc) return;
    XClearWindow(xdpy, legend_win);
    XSetForeground(xdpy, legend_gc, white);
    XDrawString(xdpy, legend_win, legend_gc, 12, 26, "KEYBOARD -> SWITCHES", 20);
    XDrawString(xdpy, legend_win, legend_gc, 12, 46,
                "click a window first. B and C latch.", 36);
    XDrawString(xdpy, legend_win, legend_gc, 12, 74, "CABINET - these work:", 21);
    for (i = 0; i < nbinds; i++) {
        int on = binds[i].toggle ? key_latch[i] : key_down[i];
        char line[96];
        int n;
        y = 94 + i * 20 + (binds[i].live ? 0 : 28);
        if (i && !binds[i].live && binds[i - 1].live) {
            XSetForeground(xdpy, legend_gc, white);
            XDrawString(xdpy, legend_win, legend_gc, 12, y - 20,
                        "PLAYFIELD - live, may stick:", 28);
        }
        n = snprintf(line, sizeof line, "%-7s %s%s", binds[i].key, binds[i].what,
                     (binds[i].want[0] && !binds[i].ids[0]) ? "  (n/a)" :
                     binds[i].toggle ? (on ? "  [ON]" : "  [off]") : "");
        if (n > (int)sizeof line - 1) n = (int)sizeof line - 1;
        if (on) {
            XSetForeground(xdpy, legend_gc, white);
            XFillRectangle(xdpy, legend_win, legend_gc, 6, y - 14, 418, 18);
            XSetForeground(xdpy, legend_gc, black);
        } else {
            XSetForeground(xdpy, legend_gc, white);
        }
        XDrawString(xdpy, legend_win, legend_gc, 12, y, line, n);
    }
    XFlush(xdpy);
    legend_dirty = 0;
}

/* Returns the bind index for a keysym, or -1. */
static int bind_for(unsigned long sym)
{
    int i;
    for (i = 0; i < nbinds; i++) if (binds[i].sym == sym) return i;
    return -1;
}

/* Opens the window. Called BEFORE eglGetDisplay so the EGL display can be the
 * X display, and before eglChooseConfig so the config can be window-capable.
 * Returns 0 and leaves win_on clear if anything fails, so a broken or absent
 * X server degrades to the old headless behaviour instead of killing the run. */
static int win_open(void)
{
    const char *t = getenv("PAD_GL_WINDOW");
    char *e;
    int scr;
    if (!t || t[0] != '1') return 0;
    if ((e = getenv("PAD_GL_FLIP")))     win_flip  = e[0] == '1';
    if ((e = getenv("PAD_GL2_MIRROR")))  d2_mirror = e[0] == '1';   /* item 67 */
    if ((e = getenv("PAD_GL_WIN_EVERY")) && atoi(e) > 0) win_every = atoi(e);

    xdpy = XOpenDisplay(0);
    if (!xdpy) {
        fprintf(stderr, "[padglhost] PAD_GL_WINDOW=1 but XOpenDisplay failed "
                        "(DISPLAY=%s); staying headless\n",
                getenv("DISPLAY") ? getenv("DISPLAY") : "(unset)");
        return 0;
    }
    scr  = XDefaultScreen(xdpy);
    win_w = fb_w; win_h = fb_h;
    {   /* ★ THE SMALL CABINETS' SCREEN (2026-09-07, corrected 2026-09-08). A
         * Home Edition, a 60th and a The Pin have ONE screen and it is
         * 800x480, not the 1360x768 backbox every other title has - reported
         * from three separate machines.
         *
         * This was first done here ALONE, as a window size over an unchanged
         * 1360x768 render, on the reasoning that had settled display 2. It did
         * not fix the reports, and the reason is in display2.py: these games
         * draw their scene at its authored size in the corner of whatever
         * framebuffer they are given, so shrinking the window shrank the same
         * wrong picture. watch.sh now sets PAD_GL_W/H from the same reported
         * fact, so fb_w/fb_h ARE the panel by the time this runs and the two
         * lines below normally change nothing.
         *
         * What they still do is mark this run as one whose size is a reported
         * panel rather than the rig's default, which the remembered-geometry
         * block below needs - see there.
         *
         * Bounded, and out of range falls back to the render size - a typo here
         * is otherwise a window nobody can find. */
        const char *ew = getenv("PAD_GL_WIN_W");
        const char *eh = getenv("PAD_GL_WIN_H");
        int w0 = ew ? atoi(ew) : 0, h0 = eh ? atoi(eh) : 0;
        if (w0 >= 160 && h0 >= 120 && w0 <= 7680 && h0 <= 4320) {
            win_w = w0; win_h = h0;
            win_reported_panel = 1;
            fprintf(stderr, "[padglhost] this cabinet's screen is %dx%d and "
                    "the game renders at %dx%d\n", w0, h0, fb_w, fb_h);
        }
    }
    {   /* Reopen where - and at the size - the window was last left. The SIZE
         * requested at create time is honored, so that half really happens
         * here; the POSITION is not (WSLg ignores it), so that half is only
         * captured here and replayed by the delayed XMoveWindow in win_pump().
         * The bounds keep a corrupt line from creating a 3x2 or a 30000-wide
         * window; out of bounds falls back to the framebuffer size. */
        int gx = 0, gy = 0, gw = 0, gh = 0, gfw = 0, gfh = 0;
        game_want_pos = winpos_get("game", &gx, &gy, &gw, &gh, &gfw, &gfh);
        game_want_x = gx; game_want_y = gy;
        /* ★ A SIZE REMEMBERED AROUND A DIFFERENT PICTURE IS NOT A PREFERENCE
         * (2026-09-08). This file is written on every run and read back on the
         * next one, so it outlives a change to what the window frames - and
         * the one-screen cabinets are exactly that change: every existing line
         * for them was saved around a 1360x768 render, and replaying it would
         * hand the panel fix a window nearly twice the size of the screen the
         * machine has. The reporter would see the same "window too large" he
         * has now, from a fix that had already landed.
         *
         * So the size is kept only when the line says which render it framed
         * and that is this run's. A line from before the field carries no
         * answer: it is trusted as before, EXCEPT on a title whose size is a
         * reported panel, where it is known to predate the panel. Everything
         * else keeps the size it was left at, and one run rewrites the line
         * with its render size so the question stops being open. */
        if (gw >= 160 && gh >= 120 && gw <= 7680 && gh <= 4320) {
            int matched = gfw ? (gfw == fb_w && gfh == fb_h)
                              : !win_reported_panel;
            if (matched) {
                win_w = gw; win_h = gh;
            } else {
                fprintf(stderr, "[padglhost] window: the remembered %dx%d was "
                        "sized around a %dx%d picture, not this run's %dx%d - "
                        "opening at the screen instead. Drag it where you want "
                        "it and that is what comes back.\n",
                        gw, gh, gfw, gfh, fb_w, fb_h);
            }
        }
        /* A REMEMBERED POSITION NOTHING COULD REACH IS NOT RESTORED. On a
         * compositor that honors it, obeying that line opens the game window
         * where no user can see or drag it - and it is sticky, because the
         * next run reads the same file back. Dropping it here means the
         * compositor's own placement stands (game_want_pos 0 also marks the
         * restore settled at once, so no XMoveWindow is ever issued), which is
         * exactly what Reset windows does - without the user having to know
         * that button exists. The SIZE is kept: it is bounded above and a
         * remembered size cannot hide a window. */
        if (game_want_pos && !winpos_reachable(scr, gx, gy, win_w, win_h)) {
            fprintf(stderr, "[padglhost] window: remembered position %d,%d is "
                    "off every screen (%dx%d); opening where the compositor "
                    "puts it instead. 'Reset windows' on the Emulate tab "
                    "clears it for good.\n",
                    gx, gy, XDisplayWidth(xdpy, scr), XDisplayHeight(xdpy, scr));
            game_want_pos = 0;
            gx = gy = 0;
            game_want_x = game_want_y = 0;
        }
        xwin = XCreateSimpleWindow(xdpy, XRootWindow(xdpy, scr), gx, gy,
                                   (unsigned)win_w, (unsigned)win_h, 0,
                                   XBlackPixel(xdpy, scr), XBlackPixel(xdpy, scr));
        win_place(xwin, gx, gy);
    }
    /* THE TITLE NAMES THE TITLE. It used to say "Godzilla Pro" whatever was
     * running, which is merely untidy until you are looking at a screenshot of
     * a TMNT boot with Godzilla in the title bar and trying to work out which
     * game you are debugging. PAD_GAME is the rig's name for the directory
     * under games/; watch.sh always sets it. */
    {
        snprintf(win_title, sizeof win_title, "%s%s - Stern %s emulator",
                 title_tag(), title_game(), emu_label());
        XStoreName(xdpy, xwin, win_title);
    }
    win_brand(xwin);
    disp_open(xwin);        /* PAD-811: borderless from the first map */
    /* StructureNotifyMask (1<<17) gives ConfigureNotify for resizes;
     * KeyPressMask (1) and KeyReleaseMask (2) are what make the keyboard work. */
    /* ButtonPress/ButtonRelease/Button1Motion (1<<2, 1<<3, 1<<8): PAD-811's
     * drag to move / resize a borderless window and double-click for full
     * screen (disp_button, disp_motion); PointerMotion (1<<6, PAD-845) for
     * the resize arrows over the edges (disp_hover); FocusChange (1<<21) so
     * losing the focus lets go of held keys (PAD-891, keys_let_go) */
    XSelectInput(xdpy, xwin, (1L << 17) | (1L << 2) | (1L << 3) | (1L << 6) | (1L << 8) | 1L | 2L |
                 (1L << 21));
    wm_delete = XInternAtom(xdpy, "WM_DELETE_WINDOW", 0);
    XSetWMProtocols(xdpy, xwin, &wm_delete, 1);
    XMapWindow(xdpy, xwin);
    XFlush(xdpy);
    win_on = 1;

    /* Keyboard -> switches. Both are optional: without PAD_SW_SHM the window
     * still works exactly as before, it just cannot press anything. */
    XSetErrorHandler((void *)x_swallow_error);
    sw_shm_open();
    /* The LATCHING switches start ON, because that is a machine at rest: the
     * coin door is shut - otherwise the game draws "* 48V DISABLED *" across
     * the top of the screen and will not fire a coil - and six balls are
     * sitting in the trough. Both are things you hold for minutes at a time,
     * which is why they are toggles at all. Press C or B for the other state. */
    {
        int i;
        for (i = 0; i < nbinds; i++) if (binds[i].toggle) key_latch[i] = 1;
    }
    sw_src_tag = 'w';                    /* not a key press - see sw_publish() */
    sw_publish();
    sw_src_tag = 'k';
    /* ★ ITEM 39: the legend window no longer opens BY DEFAULT - its content
     * is exported (binds_export) and drawn by the playfield window instead,
     * which is one window fewer on the desktop. PAD_GL_LEGEND=1 brings the
     * old window back with no rebuild, the same A/B convention as
     * PAD_GL_RAISE; every legend_* path is already guarded on legend_win, so
     * with it unset the restore, the raise and the redraw all no-op. What is
     * DELIBERATELY lost with it: the legend was a second keyboard target -
     * with it off, keys work in the game window only, and watch.sh says so. */
    if (getenv("PAD_GL_LEGEND") && getenv("PAD_GL_LEGEND")[0] == '1')
        legend_open(scr);
    /* Both windows are mapped by here; the delayed restore counts from now. */
    win_mapped_s = now_s();
    fprintf(stderr, "[padglhost] window opened %dx%d on DISPLAY=%s\n",
            win_w, win_h, getenv("DISPLAY") ? getenv("DISPLAY") : "?");
    return 1;
}

static unsigned blit_shader(unsigned type, const char *src)
{
    unsigned s = p_glCreateShader(type);
    int ok = 0;
    p_glShaderSource(s, 1, &src, 0);
    p_glCompileShader(s);
    p_glGetShaderiv(s, 0x8B81, &ok);          /* COMPILE_STATUS */
    if (!ok) {
        char log[1024];
        p_glGetShaderInfoLog(s, sizeof log, 0, log);
        fprintf(stderr, "[padglhost] blit shader failed:\n%s\n", log);
    }
    return s;
}

/* ★ PAD-408, THE MACHINE SCREEN. PAD_SCREEN_GLSL names a file holding
 * `highp vec3 pad_cx(highp vec3 c)` (core/colour_profile's Machine screen,
 * written by the Emulate tab's "Show it through the machine's screen" tick:
 * plugins/stern/shader_profile.py screen_glsl). The finished frame of the
 * backbox screen goes through it on its way to the window, so the PC shows
 * what the machine's own LCD will - on any card, PAD-built ones included,
 * with nothing on the card or in the game program changed. The topper
 * (display 2) is another screen and is drawn as it is (u_scr 0). */
static char *screen_glsl(void)
{
    const char *path = getenv("PAD_SCREEN_GLSL");
    FILE *f;
    char *buf;
    long n;
    if (!path || !*path) return 0;
    f = fopen(path, "rb");
    if (!f) {
        fprintf(stderr, "[padglhost] machine screen: can't open %s\n", path);
        return 0;
    }
    buf = malloc(1 << 16);
    n = buf ? (long)fread(buf, 1, (1 << 16) - 1, f) : 0;
    fclose(f);
    if (n <= 0) { free(buf); return 0; }
    buf[n] = 0;
    return buf;
}

static unsigned blit_link(const char *pre, const char *func)
{
    unsigned prog = p_glCreateProgram();
    char *fs;
    int ok = 0;
    size_t n = strlen(BLIT_FS_HEAD) + strlen(pre) + strlen(func)
               + strlen(BLIT_FS) + 2;
    fs = malloc(n);
    if (!fs) return 0;
    snprintf(fs, n, "%s%s%s\n%s", BLIT_FS_HEAD, pre, func, BLIT_FS);
    p_glAttachShader(prog, blit_shader(0x8B31, BLIT_VS));        /* VERTEX   */
    p_glAttachShader(prog, blit_shader(0x8B30, fs));             /* FRAGMENT */
    free(fs);
    p_glLinkProgram(prog);
    p_glGetProgramiv(prog, 0x8B82, &ok);                         /* LINK_STATUS */
    return ok ? prog : 0;
}

/* Builds the one program that copies tex_screen to the window. Must run with
 * the context already current. */
static void win_init_gl(void)
{
    char *scr;
    if (!win_on) return;
    blit_prog = 0;
    scr = screen_glsl();
    if (scr) {
        blit_prog = blit_link(BLIT_FS_SCREEN, scr);
        fprintf(stderr, blit_prog
                ? "[padglhost] machine screen: the game window is drawn "
                  "through it\n"
                : "[padglhost] machine screen: its shader did not build; "
                  "the game window is drawn without it\n");
        free(scr);
    }
    if (!blit_prog) blit_prog = blit_link(BLIT_FS_PLAIN, "");
    if (!blit_prog) { fprintf(stderr, "[padglhost] blit program link FAILED\n"); win_on = 0; return; }
    blit_tex_loc = p_glGetUniformLocation(blit_prog, "u_tex");
    p_glGenVertexArrays(1, &blit_vao);
}

/* X events. Closing the window sets stop_now, which is the same clean stop the
 * SIGINT handler uses, so the shutdown path is shared and already proven. */
/* ---- ITEM 22: bring both windows out over whatever was on top -------------
 *
 * MEASURED 2026-08-10 with tools/spike2_emu/zorder.py, on a live godzilla_pro
 * run with the PAD app foreground - which is the state you are in the instant
 * you press Start Emulator:
 *
 *     rank 2  PLAYFIELD  godzilla_pro - virtual playfield
 *     rank 3  CONTROLS   Controls - Spike 2 emulator
 *     rank 4  APP        Pinball Asset Decryptor
 *     rank 5  GAME       godzilla_pro - Stern Spike 2 emulator
 *
 * The game window lands ONE SLOT BELOW whatever held the top when it was
 * created; the Controls window, created microseconds later in the same
 * win_open(), lands above it. That is David's report exactly, and the item's
 * own guess about the cause was wrong: they are NOT mapped at different times
 * and the game window does NOT wait for the guest's first frame - win_open()
 * runs before eglGetDisplay and maps both. What differs is only that Windows
 * refuses to stack a window shown without activation above the ACTIVE one, so
 * the first window in loses and the second rides in on the proxy that is by
 * then already allowed up.
 *
 * RAISED FROM INSIDE X, never with SetWindowPos. A Windows-side raise on a
 * RAIL proxy is the same move that broke dragging (see the delayed-move
 * comment below) and is a standing non-negotiable in the old task queue.
 * XRaiseWindow asks the compositor, so both sides of the mirror agree - the
 * same reason the position restore moves from here rather than from Windows.
 *
 * Called once, at the END of the position restore rather than at map time, for
 * the reason the restore itself is delayed: the compositor does its own
 * placement first, and anything done before that has settled is undone by it.
 *
 * RESTACK ONLY - no XSetInputFocus. Raising is what David asked for ("bring
 * all the emulator windows out over the PAD application"); stealing the
 * keyboard as well is not, and a run that grabs focus back mid-boot would be a
 * worse bug than the one being fixed. Game raised LAST so it ends on top: it
 * is the one you look at.
 *
 * CALLED REPEATEDLY, ON A SCHEDULE, and the reason is measured rather than
 * defensive. A single raise at the end of the position restore (~3.5 s after
 * mapping) is NOT enough - David's own run carried `raised both windows` in
 * the log with the game window still behind the app.
 *
 * WHAT DECIDES IT IS HOW RECENTLY THE OTHER WINDOW WAS ACTIVATED, measured
 * with zorder.py 2026-08-10:
 *   - foreground window activated ~40 s before the run: the raise LANDS, all
 *     three emulator windows end up above it.
 *   - foreground window activated ~10 s before the run: the raise is REFUSED
 *     for the game window, which sits exactly one slot below it - the same
 *     place it lands at creation, and the same shape as the original fault.
 * The second case is David's: he presses Start Emulator, so the app has just
 * been activated. An early raise is spent against a fresh activation; a later
 * one is not. Retrying across the boot is what converts one into the other,
 * and it costs nothing because the whole schedule is over before the game has
 * a picture.
 *
 * DO NOT "fix" this with SetForegroundWindow. It is the same banned class as
 * SetWindowPos, it would be refused by the same lock, and the documented
 * remedy for that (attaching to the foreground thread's input queue) is
 * exactly the kind of behind-the-compositor's-back move that broke dragging.
 *
 * ---- THE A/B THAT SETTLED IT --------------------------------------------
 *
 * Measured with tools/spike2_emu/zorder.py. Identical recipe in both runs,
 * with the other window activated LESS THAN A SECOND before the launch - the
 * harshest case, and the one a real Start Emulator press creates - and exactly
 * one variable changed:
 *
 *   PAD_GL_RAISE=0   game window BELOW the other window, unchanged over 115 s
 *   PAD_GL_RAISE=1   game window ABOVE it from 8 s, stable over 115 s
 *
 * Two things were ruled out on the way and are worth not re-testing.
 *
 * eglSwapBuffers was suspected of re-asserting the stacking every frame,
 * because suppressing presents altogether (PAD_GL_WIN_EVERY huge) let a raise
 * stick where it otherwise had not. That is NOT the story: the run above has a
 * raise landing with swaps at full rate and the order then holding for two
 * minutes.
 *
 * And a raise issued at the FIRST present - ~0 s, before the compositor has
 * placed the window - is worse than useless. The build that carried one is the
 * build whose retries failed; removing it is what made the schedule work. Do
 * not add an "as early as possible" raise back.
 *
 * PAD_GL_RAISE=0 turns it off, so the A/B still costs no rebuild. */
static void win_raise_all(const char *why)
{
    const char *e = getenv("PAD_GL_RAISE");
    if (e && e[0] == '0') return;
    if (legend_win) XRaiseWindow(xdpy, legend_win);
    XRaiseWindow(xdpy, xwin);
    XFlush(xdpy);
    fprintf(stderr, "[padglhost] raised both windows above the desktop - %s "
                    "(item 22; PAD_GL_RAISE=0 to skip)\n", why);
}

/* ★ PAD-811: THE DISPLAY SETTING - borderless, and on the monitor the user
 * named, full screen or a rectangle, changed WHILE THE GAME RUNS. David,
 * 2026-10-29: "make the emulated display borderless ... simple to place on a
 * specified monitor. think virtual pinball and desktop ... on a cabinet it
 * should have its own designated monitor ... ideally on the fly".
 *
 * PAD_DISPLAY_CONF (watch.sh: display.conf on the rig board, visible runs
 * only) holds one line per window, written by the Windows side (the app's
 * Emulate tab, padvpx display), which alone knows the monitors:
 *
 *     game monitor=2 x=3840 y=0 w=1920 h=1080 fs=1 border=0
 *
 * x y w h are the target in X root coordinates, which under WSLg ARE Windows'
 * physical desktop pixels (measured: root 3840x2160 on a 3840x2160 screen,
 * a fullscreen window read back 0,0,3840,2160 from GetWindowRect). No line,
 * or no file: the window is free - opened where it was left, as before.
 *
 * What the compositor does with each piece, measured on WSLg 2026-10-29:
 *   - _MOTIF_WM_HINTS decorations 0 drops Weston's title bar and frame, but
 *     only for a window MAPPED with it: set on a live window it is ignored
 *     until an unmap/map, so a live border change remaps the window (the
 *     EGL surface survives it; the picture carried on).
 *   - _NET_WM_STATE_FULLSCREEN fills exactly the monitor the window is on,
 *     no shadow margin, so fs=1 first moves the window inside the target
 *     rectangle and then asks for full screen.
 *   - a plain move lands the CLIENT near, not at, the aim (insets differ by
 *     border state), so a rectangle is moved, read back and corrected, the
 *     same verify-and-retry the remembered-position restore uses above.
 * The file is checked twice a second; a change is applied at once, no
 * restart. Placement waits for the compositor's own first placement, like
 * the restore (2.5 s after mapping). */
extern int XSendEvent(XDisplay *, unsigned long, int, long, void *);
extern int XMoveResizeWindow(XDisplay *, unsigned long, int, int, unsigned, unsigned);

struct disp_set { int set, x, y, w, h, fs, border, rx, ry; };
static struct disp_set disp_want;
static int disp_placed;                  /* the wanted setting is applied     */
static int disp_cur_border = 1;          /* what the window HAS now           */
static int disp_cur_fs;
static int disp_fixups;                  /* rectangle corrections left        */
static double disp_check_s, disp_fix_s;
static struct timespec disp_mtim;

static const char *disp_path(void)
{
    const char *p = getenv("PAD_DISPLAY_CONF");
    return (p && *p) ? p : NULL;
}

/* The "game" line of the file, or set=0. Unknown keys are skipped, so a
 * newer writer's extra fields cannot break an older renderer. */
static struct disp_set disp_read(void)
{
    struct disp_set d = { 0, 0, 0, 0, 0, 0, 1, 0, 0 };
    const char *p = disp_path();
    char line[512];
    FILE *f;
    if (!p || !(f = fopen(p, "r"))) return d;
    while (fgets(line, sizeof line, f)) {
        char *tok, *save = NULL;
        if (strncmp(line, "game ", 5) != 0) continue;
        d.set = 1;
        for (tok = strtok_r(line + 5, " \t\r\n", &save); tok;
             tok = strtok_r(NULL, " \t\r\n", &save)) {
            char *eq = strchr(tok, '=');
            int v;
            if (!eq) continue;
            *eq = 0; v = atoi(eq + 1);
            if (!strcmp(tok, "x")) d.x = v;
            else if (!strcmp(tok, "y")) d.y = v;
            else if (!strcmp(tok, "w")) d.w = v;
            else if (!strcmp(tok, "h")) d.h = v;
            else if (!strcmp(tok, "fs")) d.fs = v != 0;
            else if (!strcmp(tok, "border")) d.border = v != 0;
            else if (!strcmp(tok, "rx")) d.rx = v;
            else if (!strcmp(tok, "ry")) d.ry = v;
        }
        break;
    }
    fclose(f);
    /* a rectangle no screen could hold is no setting: free, and say so */
    if (d.set && (d.w < 160 || d.h < 120 || d.w > 16384 || d.h > 16384)) {
        fprintf(stderr, "[padglhost] display: %s has a game line with no usable "
                "size (%dx%d); the window stays free\n", p, d.w, d.h);
        d.set = 0;
    }
    return d;
}

static void disp_border(unsigned long w, int border)
{
    /* MWM_HINTS_DECORATIONS (1<<1); decorations 0 = none, 1 = all. Format-32
     * data is an array of C longs (see win_brand). */
    long hints[5] = { 2, 0, border ? 1 : 0, 0, 0 };
    unsigned long a = XInternAtom(xdpy, "_MOTIF_WM_HINTS", 0);
    XChangeProperty(xdpy, w, a, a, 32, 0, (const unsigned char *)hints, 5);
}

static void disp_fullscreen(unsigned long w, int on)
{
    /* the EWMH request: a ClientMessage to the root, _NET_WM_STATE
     * add/remove _NET_WM_STATE_FULLSCREEN, source 1 (an application) */
    union { long l[24]; struct {
        int type; unsigned long serial; int send_event; void *display;
        unsigned long window, message_type; int format; long data[5];
    } c; } ev;
    memset(&ev, 0, sizeof ev);
    ev.c.type = 33;                               /* ClientMessage */
    ev.c.window = w;
    ev.c.message_type = XInternAtom(xdpy, "_NET_WM_STATE", 0);
    ev.c.format = 32;
    ev.c.data[0] = on ? 1 : 0;
    ev.c.data[1] = (long)XInternAtom(xdpy, "_NET_WM_STATE_FULLSCREEN", 0);
    ev.c.data[3] = 1;
    /* SubstructureRedirectMask | SubstructureNotifyMask */
    XSendEvent(xdpy, XRootWindow(xdpy, XDefaultScreen(xdpy)), 0,
               (1L << 20) | (1L << 19), &ev);
}

static void disp_set_border(int border)
{
    if (border == disp_cur_border) return;
    disp_border(xwin, border);
    XUnmapWindow(xdpy, xwin); XSync(xdpy, 0); XMapWindow(xdpy, xwin);
    disp_cur_border = border;
}

static void disp_apply(void)
{
    struct disp_set d = disp_want;
    if (!xwin) return;
    if (!d.set) {
        /* back to free: frame on, out of full screen, where it is */
        if (disp_cur_fs) { disp_fullscreen(xwin, 0); disp_cur_fs = 0; }
        disp_set_border(1);
        XFlush(xdpy);
        fprintf(stderr, "[padglhost] display: free (no setting)\n");
    } else {
        int left_fs = disp_cur_fs && !d.fs;
        disp_set_border(d.border);
        if (left_fs) { disp_fullscreen(xwin, 0); disp_cur_fs = 0; }
        /* into the target first: full screen fills the monitor the window
         * is ON, and a rectangle is the target itself */
        XMoveResizeWindow(xdpy, xwin, d.x, d.y, (unsigned)d.w, (unsigned)d.h);
        if (d.fs) { disp_fullscreen(xwin, 1); disp_cur_fs = 1; }
        XFlush(xdpy);
        disp_fixups = d.fs ? 0 : 4;
        /* leaving full screen, the window reads 0,0 for a moment before the
         * compositor restores it: checking at 0.7 s "corrected" that stale
         * spot and bounced the window once (measured 2026-10-29) */
        disp_fix_s = now_s() + (left_fs ? 2.0 : 0.7);
        fprintf(stderr, "[padglhost] display: %s at %d,%d %dx%d, %s\n",
                d.fs ? "full screen" : "window", d.x, d.y, d.w, d.h,
                d.border ? "with its frame" : "borderless");
    }
    disp_placed = 1;
}

/* At window creation, before it is mapped: the border has to be right from
 * the first map, and a setting replaces the remembered position. */
static void disp_open(unsigned long w)
{
    struct stat st;
    const char *p = disp_path();
    disp_want = disp_read();
    if (p && stat(p, &st) == 0) disp_mtim = st.st_mtim;
    if (!disp_want.set) return;
    disp_border(w, disp_want.border);
    disp_cur_border = disp_want.border;
    disp_placed = 0;             /* placement still owed: disp_poll does it */
    game_want_pos = 0;           /* the setting, not the remembered spot */
}

/* ★ MOVED AND RESIZED BY HAND (David, 2026-10-29: "i need to be able to move
 * and reposition the display and make it borderless and resize it with the
 * mouse cursor while it's up"). A borderless window has no title bar to drag,
 * so a left press inside it asks the compositor to MOVE it, and one within
 * DISP_EDGE px of an edge or corner to RESIZE from there (_NET_WM_MOVERESIZE,
 * the request a client-drawn title bar makes). The pointer's implicit grab
 * from the press is released first, or the compositor cannot take it. When
 * the window has been still for a second after, its place and size go back
 * into display.conf (disp_writeback), so the setting, the Emulate tab and the
 * next run all agree with where the user put it. */
#define DISP_EDGE 16
extern int XUngrabPointer(XDisplay *, unsigned long);
static double disp_cfg_s;                /* last ConfigureNotify of xwin      */
static int disp_dragged;                 /* a hand move/resize to write back  */

/* A press only REMEMBERS where it was; the move/resize starts when the
 * pointer then travels DISP_SLOP px with the button down (disp_motion), so a
 * click stays a click - and two of them within DISP_DCLICK_S, close together,
 * are a double-click: full screen on the monitor the window is on, and the
 * next double-click puts it back (David, 2026-10-29). That toggle is this
 * run's only; the saved setting is what the next run opens with. */
#define DISP_SLOP 4
#define DISP_DCLICK_S 0.4
static int disp_down, disp_down_x, disp_down_y, disp_down_xr, disp_down_yr;
static double disp_last_click_s;
static int disp_last_click_xr, disp_last_click_yr;
static void disp_press(int x, int y, int xr, int yr, unsigned long t);

static void disp_button(int x, int y, int xr, int yr)
{
    double t = now_s();
    if (t - disp_last_click_s < DISP_DCLICK_S &&
        abs(xr - disp_last_click_xr) < 8 && abs(yr - disp_last_click_yr) < 8) {
        disp_down = 0;
        disp_last_click_s = 0;
        if (!disp_cur_fs) {
            disp_fullscreen(xwin, 1); disp_cur_fs = 1;
            fprintf(stderr, "[padglhost] display: double-click, full screen\n");
        } else {
            disp_fullscreen(xwin, 0); disp_cur_fs = 0;
            fprintf(stderr, "[padglhost] display: double-click, back to the window\n");
        }
        XFlush(xdpy);
        return;
    }
    disp_last_click_s = t; disp_last_click_xr = xr; disp_last_click_yr = yr;
    disp_down = 1;
    disp_down_x = x; disp_down_y = y; disp_down_xr = xr; disp_down_yr = yr;
}

/* EWMH direction of a point in the window: 0 top-left 1 top 2 top-right
 * 3 right 4 bottom-right 5 bottom 6 bottom-left 7 left 8 move */
static long disp_dir(int x, int y)
{
    int l = x < DISP_EDGE, r = x >= win_w - DISP_EDGE;
    int top = y < DISP_EDGE, bot = y >= win_h - DISP_EDGE;
    return top ? (l ? 0 : r ? 2 : 1) : bot ? (l ? 6 : r ? 4 : 5) : l ? 7 : r ? 3 : 8;
}

/* ★ THE RESIZE ARROWS (PAD-845, David: "can we show the cursor for resizing
 * on the display too when we are at the border?"). Over the DISP_EDGE band
 * the pointer is the X font cursor for that edge or corner, the same band
 * disp_press resizes from; inside it, and whenever the window is not ours to
 * move (no setting, a border, full screen), the default arrow. Set only when
 * the band changes. */
extern unsigned long XCreateFontCursor(XDisplay *, unsigned int);
extern int XDefineCursor(XDisplay *, unsigned long, unsigned long);
static unsigned long disp_cursor[8];
static long disp_cursor_dir = 8;

static void disp_hover(int x, int y)
{
    /* XC_top_left_corner, top_side, top_right_corner, right_side,
     * bottom_right_corner, bottom_side, bottom_left_corner, left_side */
    static const unsigned shape[8] = { 134, 138, 136, 96, 14, 16, 12, 70 };
    long dir = (!disp_want.set || disp_cur_border || disp_cur_fs) ? 8 : disp_dir(x, y);
    if (dir == disp_cursor_dir) return;
    disp_cursor_dir = dir;
    if (dir < 8 && !disp_cursor[dir]) disp_cursor[dir] = XCreateFontCursor(xdpy, shape[dir]);
    XDefineCursor(xdpy, xwin, dir < 8 ? disp_cursor[dir] : 0);   /* 0: None, the default */
    XFlush(xdpy);
}

static void disp_motion(int xr, int yr, unsigned long t)
{
    if (!disp_down) return;
    if (abs(xr - disp_down_xr) < DISP_SLOP && abs(yr - disp_down_yr) < DISP_SLOP) return;
    disp_down = 0;
    disp_last_click_s = 0;               /* a drag is not half a double-click */
    disp_press(disp_down_x, disp_down_y, disp_down_xr, disp_down_yr, t);
}

static void disp_press(int x, int y, int xr, int yr, unsigned long t)
{
    union { long l[24]; struct {
        int type; unsigned long serial; int send_event; void *display;
        unsigned long window, message_type; int format; long data[5];
    } c; } ev;
    long dir = disp_dir(x, y);
    if (!disp_want.set || disp_cur_border || disp_cur_fs) return;
    XUngrabPointer(xdpy, t);
    memset(&ev, 0, sizeof ev);
    ev.c.type = 33;
    ev.c.window = xwin;
    ev.c.message_type = XInternAtom(xdpy, "_NET_WM_MOVERESIZE", 0);
    ev.c.format = 32;
    ev.c.data[0] = xr; ev.c.data[1] = yr; ev.c.data[2] = dir;
    ev.c.data[3] = 1;                    /* button 1 */
    ev.c.data[4] = 1;                    /* source: an application */
    XSendEvent(xdpy, XRootWindow(xdpy, XDefaultScreen(xdpy)), 0,
               (1L << 20) | (1L << 19), &ev);
    XFlush(xdpy);
    disp_dragged = 1;
    disp_fixups = 0;                     /* the user's place, not ours */
}

/* The game line again with this place and size: x y w h, and rx ry moved by
 * as much (the monitor's corner is x - rx). Every other line is kept. */
static void disp_writeback(void)
{
    const char *p = disp_path();
    char lines[16][512], tmp[1100], line[512];
    int n = 0, i, ax, ay;
    FILE *f;
    struct stat st;
    if (!p || !winpos_read(xwin, &ax, &ay)) return;
    if ((f = fopen(p, "r"))) {
        while (n < 16 && fgets(lines[n], sizeof lines[n], f)) n++;
        fclose(f);
    }
    snprintf(tmp, sizeof tmp, "%s.tmp", p);
    if (!(f = fopen(tmp, "w"))) return;
    for (i = 0; i < n; i++) {
        if (strncmp(lines[i], "game ", 5) == 0) {
            int mon = 1, border = disp_cur_border;
            char mode[32] = "window", *tok, *save = NULL;
            snprintf(line, sizeof line, "%s", lines[i] + 5);
            for (tok = strtok_r(line, " \t\r\n", &save); tok;
                 tok = strtok_r(NULL, " \t\r\n", &save)) {
                if (!strncmp(tok, "monitor=", 8)) mon = atoi(tok + 8);
            }
            fprintf(f, "game monitor=%d mode=%s border=%d rx=%d ry=%d x=%d y=%d "
                    "w=%d h=%d fs=0\n", mon, mode, border,
                    ax - (disp_want.x - disp_want.rx), ay - (disp_want.y - disp_want.ry),
                    ax, ay, win_w, win_h);
        } else {
            fputs(lines[i], f);
        }
    }
    fclose(f);
    rename(tmp, p);
    disp_want.rx = ax - (disp_want.x - disp_want.rx);
    disp_want.ry = ay - (disp_want.y - disp_want.ry);
    disp_want.x = ax; disp_want.y = ay; disp_want.w = win_w; disp_want.h = win_h;
    if (stat(p, &st) == 0) disp_mtim = st.st_mtim;   /* ours: not a change */
    fprintf(stderr, "[padglhost] display: moved by hand to %d,%d %dx%d; saved\n",
            ax, ay, win_w, win_h);
}

static void disp_poll(void)
{
    double t = now_s();
    const char *p = disp_path();
    if (!p || !xwin || t - win_mapped_s < 2.5) return;
    if (disp_dragged && t - disp_cfg_s > 1.0) {
        disp_dragged = 0;
        disp_writeback();
    }
    if (t >= disp_check_s) {
        struct stat st;
        int changed = 0;
        disp_check_s = t + 0.5;
        if (stat(p, &st) == 0) {
            changed = st.st_mtim.tv_sec != disp_mtim.tv_sec ||
                      st.st_mtim.tv_nsec != disp_mtim.tv_nsec;
            disp_mtim = st.st_mtim;
        } else if (disp_mtim.tv_sec) {
            changed = 1;                        /* the file went: free */
            disp_mtim.tv_sec = disp_mtim.tv_nsec = 0;
        }
        if (changed) disp_want = disp_read();
        if (changed || (!disp_placed && disp_want.set)) disp_apply();
    }
    /* a rectangle: read back, shift the aim by the miss (see the restore) */
    if (disp_fixups > 0 && t >= disp_fix_s) {
        int ax, ay;
        disp_fix_s = t + 1.0;
        disp_fixups--;
        if (winpos_read(xwin, &ax, &ay) &&
            (ax != disp_want.x || ay != disp_want.y)) {
            static int aim_x, aim_y;
            if (disp_fixups == 3) { aim_x = disp_want.x; aim_y = disp_want.y; }
            aim_x += disp_want.x - ax; aim_y += disp_want.y - ay;
            XMoveWindow(xdpy, xwin, aim_x, aim_y);
            XFlush(xdpy);
            fprintf(stderr, "[padglhost] display: window at %d,%d, want %d,%d "
                    "-> aim %d,%d\n", ax, ay, disp_want.x, disp_want.y, aim_x, aim_y);
        } else {
            disp_fixups = 0;
        }
    }
}

static void win_pump(void)
{
    /* sizeof(XEvent) is 192 on this LP64 build; 256 bytes is a safe
     * over-allocation. A union rather than casts because reading the same
     * bytes as int and as unsigned long through pointer casts is a
     * strict-aliasing violation that -O2 is entitled to miscompile. */
    union { long l[32]; unsigned long ul[32]; int i[64]; } ev;
    if (!win_on) return;
    sw_keysim();            /* diagnostic, off unless PAD_SW_KEYSIM is set */
    pause_poll();           /* PAD-204: Pause / F9 from the playfield window */

    /* ★ ITEM 49: WATCH FOR THE SWITCH LIST ARRIVING MID-RUN. On a title's
     * first run mktables derives it from this run's own [sw] dump about a
     * minute in - the same arrival item 47 taught the playfield window to
     * poll for. Until it lands, sw_publish() withholds every non-platform
     * row; the moment it does, resolve, re-export for the playfield's key
     * panel (it polls padbinds), and publish once as 'w' so the trough
     * latch set at win_open finally reaches the game - on the title's OWN
     * ids. A 2 s stat is nothing next to the wasted first run this
     * replaces. Own timestamp, because win_pump runs per frame AND from the
     * idle loop. */
    {
        static double binds_next_s;
        double t = now_s();
        if (t >= binds_next_s) {
            binds_next_s = t + 2.0;
            if (!binds_resolved) {
                if (binds_resolve() == 1) {
                    binds_resolved = 1;
                    binds_export();
                    sw_src_tag = 'w';
                    sw_publish();
                    sw_src_tag = 'k';
                    fprintf(stderr, "[padglhost] switch list arrived; binds "
                            "resolved, trough latched on this title's own "
                            "ids\n");
                }
            } else if (binds_list_path[0]) {
                /* ★ RESOLVED IS NO LONGER FOREVER: mktables can REPAIR the
                 * list after this poll first parses it - a cached all-`?`
                 * table gets its names filled from the device table about a
                 * second into the run, and losing that race used to cost the
                 * whole run its flipper keys (beatles' guided setup,
                 * 2026-08-27). binds_playfield() is idempotent and carries
                 * the trough latch by design, so re-resolving is the same
                 * act as resolving late; the 'w' republish is the same one
                 * the arrival branch above has always done. A change that
                 * parses to nothing leaves the resolved state standing (and
                 * the recorded mtim unchanged, so a later good write still
                 * re-resolves). */
                struct stat st;
                if (stat(binds_list_path, &st) == 0 &&
                    (st.st_mtim.tv_sec != binds_list_mtim.tv_sec ||
                     st.st_mtim.tv_nsec != binds_list_mtim.tv_nsec) &&
                    binds_resolve() == 1) {
                    binds_export();
                    sw_src_tag = 'w';
                    sw_publish();
                    sw_src_tag = 'k';
                    fprintf(stderr, "[padglhost] switch list CHANGED on "
                            "disk; binds re-resolved on the new table\n");
                }
            }
        }
    }

    /* THE DELAYED MOVE - the one position-restore mechanism that works under
     * WSLg, after two proven-dead ones (2026-08-05):
     *   - create-at-position + USPosition hints: correct X11, ignored - the
     *     compositor places new RAIL toplevels by its own policy.
     *   - Windows-side SetWindowPos: "works", then breaks dragging. It moves
     *     the msrdc proxy behind the compositor's back, the two sides of the
     *     RAIL mirror disagree, and the stale server position is reasserted
     *     against every user drag ("it won't let me move the two emulator
     *     windows anymore"). NEVER bring that back.
     * Moving from HERE, on the X side, 2.5 s after mapping, the COMPOSITOR
     * performs the move after its initial placement has settled, so both
     * sides of the mirror stay in agreement and a later user drag still
     * works. That drag is the honest test for anything touched in this area:
     * read-back plus screenshot once PASSED while dragging was broken.
     *
     * VERIFY AND RETRY, because a single move does not reliably land where
     * it aims: Weston puts the VISIBLE frame corner at the requested
     * coordinate, so the client ends up shifted by the visible insets
     * (measured +6,+27 on both windows) - and its inset adjustment is
     * ASYNCHRONOUS, so a single blind corrective nudge raced it and stuck in
     * one run out of two. Instead: once a second, read where the client
     * actually is; if off target, shift the aim by the measured error and
     * move again; a window that reads exactly right is settled. Capped at 6
     * tries so a user who grabs a window mid-restore is fought for seconds,
     * not forever, and each try is logged so the next placement surprise
     * explains itself. Only after convergence (or the cap) does one forced
     * save record the settled truth and arm the event-driven saves - saving
     * earlier recorded the pre-nudge spot and re-armed next run's drift. */
    if (restore_state == 0 && now_s() - win_mapped_s > 2.5) {
        restore_state = 1;
        restore_moved_s = now_s();
        game_aim_x = game_want_x;     game_aim_y = game_want_y;
        legend_aim_x = legend_want_x; legend_aim_y = legend_want_y;
        game_settled   = !game_want_pos;
        legend_settled = !legend_want_pos || !legend_win;
        if (!game_settled)   XMoveWindow(xdpy, xwin, game_aim_x, game_aim_y);
        if (!legend_settled) XMoveWindow(xdpy, legend_win, legend_aim_x, legend_aim_y);
        if (!game_settled || !legend_settled) XFlush(xdpy);
    } else if (restore_state == 1 && now_s() - restore_moved_s > 1.0) {
        int ax, ay, moved = 0;
        restore_moved_s = now_s();
        restore_tries++;
        if (!game_settled && winpos_read(xwin, &ax, &ay)) {
            if (ax == game_want_x && ay == game_want_y) game_settled = 1;
            else if (game_seen && ax == game_seen_x && ay == game_seen_y) {
                /* Moved twice, did not budge: the compositor is refusing, not
                 * missing. Stop rather than aim again - see game_seen. */
                fprintf(stderr, "[padglhost] window: the compositor will not "
                        "put the game window at %d,%d - it stayed at %d,%d "
                        "after %d tries. Leaving it there. ('Reset windows' "
                        "on the Emulate tab forgets the remembered spot.)\n",
                        game_want_x, game_want_y, ax, ay, restore_tries);
                game_settled = 1;
            } else {
                game_seen = 1; game_seen_x = ax; game_seen_y = ay;
                game_aim_x += game_want_x - ax;
                game_aim_y += game_want_y - ay;
                fprintf(stderr, "[padglhost] restore try %d: game at %d,%d "
                        "want %d,%d -> aim %d,%d\n", restore_tries, ax, ay,
                        game_want_x, game_want_y, game_aim_x, game_aim_y);
                XMoveWindow(xdpy, xwin, game_aim_x, game_aim_y);
                moved = 1;
            }
        }
        if (!legend_settled && winpos_read(legend_win, &ax, &ay)) {
            if (ax == legend_want_x && ay == legend_want_y) legend_settled = 1;
            else if (legend_seen && ax == legend_seen_x && ay == legend_seen_y) {
                fprintf(stderr, "[padglhost] window: the compositor will not "
                        "put the legend window at %d,%d - it stayed at %d,%d "
                        "after %d tries. Leaving it there.\n",
                        legend_want_x, legend_want_y, ax, ay, restore_tries);
                legend_settled = 1;
            } else {
                legend_seen = 1; legend_seen_x = ax; legend_seen_y = ay;
                legend_aim_x += legend_want_x - ax;
                legend_aim_y += legend_want_y - ay;
                fprintf(stderr, "[padglhost] restore try %d: legend at %d,%d "
                        "want %d,%d -> aim %d,%d\n", restore_tries, ax, ay,
                        legend_want_x, legend_want_y, legend_aim_x, legend_aim_y);
                XMoveWindow(xdpy, legend_win, legend_aim_x, legend_aim_y);
                moved = 1;
            }
        }
        if (moved) XFlush(xdpy);
        if ((game_settled && legend_settled) || restore_tries >= 6) {
            restore_state = 2;
            fprintf(stderr, "[padglhost] restore %s after %d check(s)\n",
                    game_settled && legend_settled ? "converged" : "GAVE UP",
                    restore_tries);
            winpos_save_all();
            /* item 22, the first of several - see win_raise_all(). This one is
             * early and on its own it LOSES against a freshly activated app;
             * the retries below are what make it stick. */
            win_raise_all("position restore settled");
        }
    }

    disp_poll();            /* PAD-811: the display setting, live */
    lane_poll(now_s());     /* PAD-2206: a ball waiting to be launched */

    /* ITEM 22: retry the raise across the boot. The schedule is deliberately
     * over by 30 s, which is before the game has a picture on any run measured
     * here (~15-20 s to the first picture, and the raise wants to have won by
     * then), and deliberately not endless - a run that re-raised itself for
     * ever would fight a user who has clicked away on purpose, which is a
     * worse bug than the one being fixed. */
    {
        static const double retry_at[] = { 8.0, 16.0, 24.0, 32.0, 40.0,
                                           50.0, 60.0, 75.0, 90.0 };
        static unsigned retry_n;
        if (retry_n < sizeof retry_at / sizeof retry_at[0] &&
            now_s() - win_mapped_s > retry_at[retry_n]) {
            retry_n++;
            win_raise_all("boot retry");
        }
    }

    while (XPending(xdpy) > 0) {
        XNextEvent(xdpy, &ev);
        switch (ev.i[0]) {
        case 33:                       /* ClientMessage */
            /* data.l[0] is at byte 56 = index 7, verified on this box. */
            if (ev.ul[7] == wm_delete) {
                /* item 44: closing the SECOND display's window hides that
                 * window and nothing else - a viewer someone dismissed must
                 * not end the run. Keyed on xwin2, NOT win2_on: the id
                 * outlives every failure path on purpose, so a late event
                 * for a window already degraded cannot fall through to the
                 * run-stopping branch below. The window field is ul[4],
                 * same slot ConfigureNotify uses. */
                if (xwin2 && ev.ul[4] == xwin2) {
                    if (win2_on) {
                        fprintf(stderr, "[padglhost] display-2 window "
                                "closed; hidden, the run continues\n");
                        XUnmapWindow(xdpy, xwin2);
                        win2_on = 0;
                    }
                    break;
                }
                fprintf(stderr, "[padglhost] window closed; stopping\n");
                /* The last position save was up to 1 s ago (the throttle), so
                 * the final resting spot of a drag could be lost. This runs
                 * BEFORE watch.sh starts killing anything, so unlike a save
                 * at exit it actually lands on disk. Gated like the
                 * ConfigureNotify save: a close before the restore settles
                 * must not clobber the remembered spot with the WM's own
                 * placement. */
                if (restore_state == 2) winpos_save_all();
                stop_now = 1;
            }
            break;
        case 17:                       /* DestroyNotify */
            /* Belt and braces: a window manager that tears the window down
             * without going through WM_DELETE_WINDOW would otherwise leave the
             * host rendering into a dead surface forever, which is exactly the
             * orphan-at-full-CPU state this rig has to avoid. Note UnmapNotify
             * is deliberately NOT treated as a close - that also fires on
             * minimise, and minimising should not kill the emulator. */
            if (xwin2 && ev.ul[4] == xwin2) {   /* item 44: only its own;
                                                 * keyed on the id, which
                                                 * failure paths keep */
                fprintf(stderr, "[padglhost] display-2 window destroyed; "
                        "the run continues\n");
                win2_on = 0;
                xwin2 = 0;
                break;
            }
            fprintf(stderr, "[padglhost] window destroyed; stopping\n");
            stop_now = 1;
            break;
        case 22:                       /* ConfigureNotify: width/height ints at 56/60 */
            /* The GAME window drives the drawable size; the legend window
             * resizing must not be mistaken for it. */
            if (ev.ul[4] == xwin) { win_w = ev.i[14]; win_h = ev.i[15]; disp_cfg_s = now_s(); }
            else if (xwin2 && ev.ul[4] == xwin2) {
                win2_w = ev.i[14]; win2_h = ev.i[15];
                break;             /* item 44: not the game window; no save */
            }
            /* SAVE FROM HERE, not at exit. Saving on shutdown does not
             * survive contact with watch.sh, which SIGINTs and then SIGKILLs
             * a second later - measured: the file was never written. A window
             * move always produces this event. The save itself is DEFERRED
             * (flag, flushed below): saving inline under a 1 s throttle let
             * the LAST event of a drag be swallowed, leaving the file up to a
             * second behind the window's resting spot with nothing left to
             * re-save it. */
            save_pending = 1;
            break;
        case 4:                        /* ButtonPress: x y x_root y_root at
                                          ints 16-19, button at 21, time ul[7] */
            if (ev.ul[4] == xwin && ev.i[21] == 1)
                disp_button(ev.i[16], ev.i[17], ev.i[18], ev.i[19]);
            break;
        case 5:                        /* ButtonRelease */
            if (ev.ul[4] == xwin && ev.i[21] == 1) disp_down = 0;
            break;
        case 6:                        /* MotionNotify: x y at ints 16-17,
                                          x_root y_root at 18-19 */
            if (ev.ul[4] == xwin) {
                disp_hover(ev.i[16], ev.i[17]);
                disp_motion(ev.i[18], ev.i[19], ev.ul[7]);
            }
            break;
        case 12:                       /* Expose */
            legend_dirty = 1;
            break;
        case 10:                       /* FocusOut: detail at int 11; the
                                          focus moving into a child of ours
                                          (NotifyInferior, 2) keeps the keys */
            if (ev.i[11] != 2) keys_let_go("focus left the window");
            break;
        case 2:                        /* KeyPress   */
        case 3: {                      /* KeyRelease */
            int press = ev.i[0] == 2;
            unsigned kc = (unsigned)ev.i[21];
            unsigned long t = ev.ul[7];
            int b;
            /* Auto-repeat arrives as Release immediately followed by Press of
             * the same key at the same timestamp. Swallow both: the key is
             * still down, and treating it as a release makes a held flipper
             * flutter 30 times a second. */
            if (!press && XPending(xdpy) > 0) {
                union { long l[32]; unsigned long ul[32]; int i[64]; } nx;
                XPeekEvent(xdpy, &nx);
                if (nx.i[0] == 2 && (unsigned)nx.i[21] == kc && nx.ul[7] == t) {
                    XNextEvent(xdpy, &nx);
                    break;
                }
            }
            {
                unsigned long sym = XLookupKeysym(&ev, 0);
                /* PAD-1693: a layout whose digit row types symbols unshifted
                 * (AZERTY: & e-acute " ' () has the digit one level up. Take
                 * it when the unshifted keysym does nothing here, so 1 Start
                 * and 5 coin work without Shift as on the page. Level 0 and 1
                 * ignore the modifier state, so press and release agree. */
                if (bind_for(sym) < 0 && !cab_has(sym)) {
                    unsigned long up = XLookupKeysym(&ev, 1);
                    if (up >= 0x30 && up <= 0x39) sym = up;
                }
                /* PAD-204: Pause / F9 freeze and resume; they press nothing */
                if (sym == 0xff13 || sym == 0xffc6) {
                    if (press) pause_toggle();
                    break;
                }
                /* PAD-2547: F8 takes the game back ten seconds (padrewind.c) */
                if (sym == 0xffc5) {
                    if (press && swshm) swshm->rw_key++;
                    break;
                }
                /* the boot menu's buttons first: they do not depend on the
                 * title's table, and a key with no binds[] row must still
                 * reach them (the `break` below) */
                cab_key(sym, press);
                b = bind_for(sym);
            }
            if (b < 0) break;
            if (binds[b].toggle) {
                if (press) { key_latch[b] = !key_latch[b]; sw_publish(); key_log(b, press, t); }
            } else if (key_down[b] != (unsigned char)press) {
                key_down[b] = (unsigned char)press;
                sw_publish();
                key_log(b, press, t);
            }
            break;
        }
        default: break;
        }
    }
    /* The deferred save. win_pump runs from the idle poll as well as per
     * frame, so this fires ~1 s after the LAST ConfigureNotify even if no
     * further event ever arrives - the drag's resting spot always lands on
     * disk. Not armed until the restore has settled: the WM's initial
     * placement also raises the flag, and saving it would overwrite the
     * remembered position with the default before it was ever restored. */
    if (restore_state == 2 && save_pending) {
        static double last_saved;
        double now = now_s();
        if (now - last_saved > 1.0) {
            last_saved = now; save_pending = 0; winpos_save_all();
        }
    }
    if (legend_dirty) legend_draw(XDefaultScreen(xdpy));
}

/* Copies the finished frame to the window, letterboxed to preserve the game's
 * aspect ratio.
 *
 * Everything this touches is saved and restored, because the guest's GL state
 * machine keeps running straight after the swap and would otherwise find its
 * program, texture, VAO, viewport and enables silently changed. The existing
 * dump path gets away with re-binding the framebuffer only because the guest
 * re-binds one every frame anyway; a blit is not that forgiving.
 *
 * Y FLIP: none is needed, and the reason is worth writing down because the
 * plausible-sounding argument for flipping is wrong. tex_screen holds the frame
 * in ordinary GL orientation - texel row 0 is the BOTTOM of the picture - so
 * sampling V straight from the quad's Y is already right. The PNG dumps look
 * the right way up not because the framebuffer is Y-down but because write_png
 * flips them itself, at `row = rgba + (h - 1 - i) * w * 4`. Reasoning from "the
 * PNGs come out correct" to "the texture must be Y-down" skips that line and
 * produces an upside-down window, which is exactly what the first version did.
 * PAD_GL_FLIP=1 forces the flip back on if a future backend changes this. */
static void win_present(void)
{
    int prog = 0, fbo = 0, vp[4] = {0,0,0,0}, tex0 = 0, vao = 0, act = 0;
    int blend = 0, depth = 0, scis = 0, cull = 0;
    int dw, dh, dx, dy;

    if (!win_on) return;
    win_pump();
    if (win_every > 1 && (frames_done % win_every)) return;

    /* Ask EGL how big the drawable actually is, rather than trusting that a
     * ConfigureNotify arrived. Under WSLg the window is a RAIL proxy on the
     * Windows side and resize events do not always reach the X client, which
     * showed up as the picture staying 1360x768 in the corner of a window that
     * had grown. eglQuerySurface is authoritative, costs nothing, and needs no
     * event delivery at all. ConfigureNotify is still handled as a fallback for
     * the case where the surface query is not supported. */
    {
        EGLint qw = 0, qh = 0;
        if (eglQuerySurface(egl_dpy, egl_surf, 0x3057, &qw) &&    /* EGL_WIDTH  */
            eglQuerySurface(egl_dpy, egl_surf, 0x3056, &qh) &&    /* EGL_HEIGHT */
            qw > 0 && qh > 0) {
            win_w = qw; win_h = qh;
        }
    }

    /* item 44: FBO 0 = THIS window's backbuffer only while its surface is
     * current. Before the state save, so a failed switch leaves nothing
     * half-restored - and no-op on every single-display run, where the
     * surface is never anything else. */
    if (!egl_use(egl_surf)) return;

    p_glGetIntegerv(0x8B8D, &prog);    /* CURRENT_PROGRAM      */
    p_glGetIntegerv(0x8CA6, &fbo);     /* FRAMEBUFFER_BINDING  */
    p_glGetIntegerv(0x0BA2, vp);       /* VIEWPORT             */
    p_glGetIntegerv(0x85B5, &vao);     /* VERTEX_ARRAY_BINDING */
    p_glGetIntegerv(0x84E0, &act);     /* ACTIVE_TEXTURE       */
    p_glGetIntegerv(0x0BE2, &blend);   /* BLEND                */
    p_glGetIntegerv(0x0B71, &depth);   /* DEPTH_TEST           */
    p_glGetIntegerv(0x0C11, &scis);    /* SCISSOR_TEST         */
    p_glGetIntegerv(0x0B44, &cull);    /* CULL_FACE            */
    p_glActiveTexture(0x84C0);         /* TEXTURE0 - then read ITS binding */
    p_glGetIntegerv(0x8069, &tex0);    /* TEXTURE_BINDING_2D   */

    /* Letterbox: fit fb_w x fb_h inside win_w x win_h without distorting. */
    dw = win_w; dh = (int)((long)win_w * fb_h / (fb_w ? fb_w : 1));
    if (dh > win_h) { dh = win_h; dw = (int)((long)win_h * fb_w / (fb_h ? fb_h : 1)); }
    dx = (win_w - dw) / 2; dy = (win_h - dh) / 2;

    p_glBindFramebuffer(0x8D40, 0);    /* the real window                    */
    p_glDisable(0x0BE2); p_glDisable(0x0B71);
    p_glDisable(0x0C11); p_glDisable(0x0B44);
    p_glViewport(0, 0, win_w, win_h);
    p_glClearColor(0.f, 0.f, 0.f, 1.f);
    p_glClear(0x4000);                 /* COLOR_BUFFER_BIT                   */
    p_glViewport(dx, dy, dw, dh);
    p_glUseProgram(blit_prog);
    p_glBindVertexArray(blit_vao);
    p_glBindTexture(0x0DE1, tex_screen);
    if (blit_tex_loc >= 0) p_glUniform1i(blit_tex_loc, 0);
    {   int fl = p_glGetUniformLocation(blit_prog, "u_flip");
        if (fl >= 0) p_glUniform1f(fl, win_flip ? 1.f : 0.f);
        fl = p_glGetUniformLocation(blit_prog, "u_mirror");
        if (fl >= 0) p_glUniform1f(fl, 0.f);
        /* The two windows share one program, so this must be cleared here or
         * the game window inherits the topper's quarter turn. */
        fl = p_glGetUniformLocation(blit_prog, "u_rot");
        if (fl >= 0) p_glUniform1f(fl, 0.f);          /* the backbox: never */
        fl = p_glGetUniformLocation(blit_prog, "u_scr");   /* PAD-408 */
        if (fl >= 0) p_glUniform1f(fl, 1.f); }
    p_glDrawArrays(0x0005, 0, 4);      /* TRIANGLE_STRIP                     */
    /* ★ ITEM 11's PER-SWAP TICK, PAD_GL_TICK=1.
     *
     * THE ONE THING THAT CAN TELL AN UNEVEN PRESENT FROM AN UNEVEN GRABBER.
     * A 60 fps capture measured 18.4% of frames on screen for ONE refresh and
     * 33.1% for THREE OR MORE, while this process gave every video frame
     * exactly two swaps - which says the WSLg/RAIL hop presents unevenly. But
     * gdigrab is not vsync-locked and could manufacture part of that, so the
     * conclusion cannot be trusted until the swaps themselves are visible IN
     * the capture. Eight blocks, black or white, are the low byte of the swap
     * counter: decode them per captured frame and a missing counter value is a
     * swap that never reached the desktop, while a value seen twice is the
     * grabber sampling twice. Neither can be inferred from content alone.
     *
     * Scissor+clear rather than a shader: no program, no VAO, no state to
     * restore beyond the scissor enable, and it runs after the blit so it
     * cannot disturb the picture the guest drew. Binary blocks rather than a
     * grey level because mjpeg quantises levels and does not touch black
     * against white. */
    if (gl_tick) {
        unsigned v = (unsigned)frames_done & 0xff;
        int i;
        p_glEnable(0x0C11);                     /* GL_SCISSOR_TEST */
        for (i = 0; i < 8; i++) {
            float c = (v >> i) & 1 ? 1.f : 0.f;
            p_glScissor(4 + i * 20, 4, 16, 16);
            p_glClearColor(c, c, c, 1.f);
            p_glClear(0x4000);                  /* COLOR_BUFFER_BIT */
        }
        p_glDisable(0x0C11);
    }
    {   /* item 11: how long the swap BLOCKS. At 60 Hz a healthy swap parks
         * here until vsync, so a big number is normal - what matters is the
         * total, against the 16.7 ms budget, next to the convert cost. */
        double t = now_s();
        eglSwapBuffers(egl_dpy, egl_surf);
        swap_us += (now_s() - t) * 1e6;
    }

    p_glBindTexture(0x0DE1, (unsigned)tex0);
    p_glActiveTexture((unsigned)act);
    p_glBindVertexArray((unsigned)vao);
    p_glUseProgram((unsigned)prog);
    p_glBindFramebuffer(0x8D40, (unsigned)fbo);
    p_glViewport(vp[0], vp[1], vp[2], vp[3]);
    if (blend) p_glEnable(0x0BE2);
    if (depth) p_glEnable(0x0B71);
    if (scis)  p_glEnable(0x0C11);
    if (cull)  p_glEnable(0x0B44);
}

/* ★ ITEM 44: THE SECOND DISPLAY'S WINDOW AND PRESENT PATH.
 *
 * One EGLContext serves both window surfaces: GL objects and state live in
 * the context, so nothing the guest built needs duplicating - only guest
 * FBO 0 resolves per display, through map_fbo[0], and only the blit needs
 * to know which window it is copying to. Binding the context to the other
 * surface is the one EGL call the switch costs, and egl_use() pays it only
 * when the target actually changes.
 *
 * Everything here degrades legend-style: one attempt, failure clears only
 * its own state, the run and the primary window carry on untouched. */
/* Returns 1 with the surface current, 0 with the current surface UNCHANGED.
 * The review's finding: a caller that ignores the failure goes on to bind
 * real FBO 0 - or set a swap interval - on whichever surface is still
 * current, which is how a failed display-2 switch was one line away from
 * turning vsync off on the PRIMARY window. Every caller checks now. */
static int egl_use(EGLSurface s)
{
    if (!s) return 0;
    if (egl_cur == s) return 1;
    if (!eglMakeCurrent(egl_dpy, s, s, egl_ctx)) {
        static int said;
        if (!said++)
            fprintf(stderr, "[padglhost] display: eglMakeCurrent across "
                    "window surfaces failed 0x%x; the second display's "
                    "window will stay black\n", eglGetError());
        return 0;
    }
    egl_cur = s;
    return 1;
}

static void win2_open(int disp)
{
    int scr;
    {   /* ★ THE TOPPER CAN BE ABSENT, and on a real machine often is - it is an
         * accessory on most of these titles, and a cabinet without one also
         * loses the modes that need it. PAD_TOPPER=0 (watch.sh turns it into
         * this) means the window never opens. The GUEST is untouched: the game
         * still targets the display and still composes its scene, exactly as it
         * would with the panel unplugged, and nothing here pretends otherwise -
         * this is a window that is not shown, not a display that is not there. */
        const char *off = getenv("PAD_GL2_OFF");
        if (off && *off && *off != '0') {
            fprintf(stderr, "[padglhost] display %d: its window is off "
                    "(PAD_GL2_OFF) - the game still composes it\n", disp);
            return;
        }
    }
    if (!win_on || !xdpy) {
        fprintf(stderr, "[padglhost] display %d: headless run, its feed "
                "decodes but is not presented\n", disp);
        return;
    }
    scr = XDefaultScreen(xdpy);
    /* THE PANEL'S SIZE IF THE TITLE DECLARED ONE, else the render size, which
     * is what this always used. See win2_want_w above for why the two are
     * different questions and why only this one is safe to move. */
    if (win2_want_w > 0 && win2_want_h > 0) {
        win2_w = win2_want_w; win2_h = win2_want_h;
    } else {
        win2_w = fb2_w; win2_h = fb2_h;
    }
    /* A QUARTER TURN MAKES A PORTRAIT WINDOW OF A LANDSCAPE PANEL. The panel's
     * own record is its native, unrotated size; the cabinet decides which way
     * up it hangs, so the window is the transpose. */
    if (win2_rot == 90 || win2_rot == 270) {
        int t = win2_w; win2_w = win2_h; win2_h = t;
    }
    /* Beside the game window by default. No remembered position in v1: the
     * delayed-restore state machine in win_pump() is per-window-pair
     * hardcoded and this window is fine wherever the compositor puts it. */
    xwin2 = XCreateSimpleWindow(xdpy, XRootWindow(xdpy, scr),
                                win_w + 16, 0,
                                (unsigned)win2_w, (unsigned)win2_h, 0,
                                XBlackPixel(xdpy, scr), XBlackPixel(xdpy, scr));
    {   /* "[display N]" between game and suffix: zorder.py and padwinpos.py
         * key on it, ahead of their generic "- Stern Spike 2 emulator"
         * needles, so the second window cannot steal the game window's slot. */
        static char title[160];
        snprintf(title, sizeof title, "%s%s [display %d] - Stern %s "
                 "emulator", title_tag(), title_game(), disp, emu_label());
        XStoreName(xdpy, xwin2, title);
    }
    win_brand(xwin2);
    /* Keys selected here too, legend-style: whichever window has focus can
     * drive the game. StructureNotify for resize, FocusChange for
     * keys_let_go (PAD-891). */
    XSelectInput(xdpy, xwin2, (1L << 17) | 1L | 2L | (1L << 21));
    XSetWMProtocols(xdpy, xwin2, &wm_delete, 1);
    XMapWindow(xdpy, xwin2);
    /* MEASURED, and it is why this window is not created the way the main
     * one is: creating the EGL surface microseconds after XMapWindow left a
     * window whose swaps SUCCEEDED into a swapchain nothing ever composited
     * - backbuffer read back fully lit, eglSwapBuffers true, err 0x0, and
     * the desktop window black, David's eyes confirming PrintWindow. The
     * main window never hits this because its surface is created after the
     * whole eglInitialize/eglChooseConfig sequence, long after the window
     * is realized. XSync drains the map round-trip, and the settle gives
     * WSLg's XWayland/RAIL plumbing time to realize the window before the
     * surface binds to it. */
    XSync(xdpy, 0);
    usleep(250000);
    egl_surf2 = eglCreateWindowSurface(egl_dpy, egl_cfg, xwin2, 0);
    if (!egl_surf2) {
        fprintf(stderr, "[padglhost] display %d: eglCreateWindowSurface "
                "failed 0x%x; its feed decodes but is not presented\n",
                disp, eglGetError());
        /* UNMAP, do not destroy, and KEEP the xwin2 id: XDestroyWindow here
         * queues a DestroyNotify that arrives after this id was zeroed, so
         * win_pump's "is it the second window" guard could not match and the
         * pre-existing handler stopped the WHOLE run - the review caught the
         * exact degrade path this function exists to survive. The unmapped
         * window is destroyed with the others at teardown. */
        XUnmapWindow(xdpy, xwin2);
        XFlush(xdpy);
        return;
    }
    /* win2_w/win2_h were set from the panel above, before the window was
     * created at that size; ConfigureNotify and eglQuerySurface keep them
     * true from here on. */
    /* Vsync OFF for this surface, deliberately asymmetric: the main window's
     * swap already paces the drain loop at 60 Hz, and a second vsync'd swap
     * in the same thread could park the whole pipeline for a second refresh
     * per frame pair. GATED on the switch actually landing: eglSwapInterval
     * applies to the CURRENT draw surface, so issuing it after a failed
     * switch would silently strip the primary window's vsync instead.
     * PAD_GL2_VSYNC=1 keeps the default interval - the A/B for a mirror
     * that ignores interval-0 presents. */
    if (egl_use(egl_surf2)) {
        if (!(getenv("PAD_GL2_VSYNC") && getenv("PAD_GL2_VSYNC")[0] == '1'))
            eglSwapInterval(egl_dpy, 0);
        egl_use(egl_surf);
    }
    win2_on = 1;
    /* BOTH NUMBERS, because they are no longer the same one. This printed
     * fb2_w x fb2_h and called it "window opened", which was true only while
     * the window was the render size - it read 1360x768 over a window that
     * had just been created at mando_le's 1280x800 panel. The render size is
     * what the game was told; the window is what the panel is. */
    if (win2_w != fb2_w || win2_h != fb2_h)
        fprintf(stderr, "[padglhost] display %d window opened %dx%d - the "
                "panel; the game's %dx%d render is scaled into it\n",
                disp, win2_w, win2_h, fb2_w, fb2_h);
    else
        fprintf(stderr, "[padglhost] display %d window opened %dx%d\n",
                disp, win2_w, win2_h);
}

/* The display-2 twin of main()'s tex_screen/fbo_screen block. Runs inside
 * the guest's command stream, so the bindings it disturbs are saved and
 * restored the way win_present() does. Returns 1 if the render target
 * exists; 0 leaves the guest routed at the primary texture, the exact
 * pre-item-44 behaviour. */
static int tgt2_create(void)
{
    int prev_fbo = 0, prev_tex = 0;
    if (fbo_screen2) return 1;
    p_glGetIntegerv(0x8CA6, &prev_fbo);      /* FRAMEBUFFER_BINDING */
    p_glGetIntegerv(0x8069, &prev_tex);      /* TEXTURE_BINDING_2D  */
    p_glGenTextures(1, &tex_screen2);
    p_glBindTexture(0x0DE1, tex_screen2);
    p_glTexImage2D(0x0DE1, 0, 0x1908, fb2_w, fb2_h, 0, 0x1908, 0x1401, 0);
    p_glTexParameteri(0x0DE1, 0x2801, 0x2601);
    p_glTexParameteri(0x0DE1, 0x2800, 0x2601);
    p_glGenFramebuffers(1, &fbo_screen2);
    p_glBindFramebuffer(0x8D40, fbo_screen2);
    p_glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, tex_screen2, 0);
    if (p_glCheckFramebufferStatus(0x8D40) != 0x8CD5) {
        fprintf(stderr, "[padglhost] display-2 framebuffer incomplete; its "
                "feed stays on the primary texture\n");
        fbo_screen2 = 0;
    }
    p_glBindFramebuffer(0x8D40, (unsigned)prev_fbo);
    p_glBindTexture(0x0DE1, (unsigned)prev_tex);
    return fbo_screen2 != 0;
}

/* win_present()'s twin for the second window: same save/blit/restore
 * discipline, no gl_tick (that instrument belongs to the primary), no
 * win_pump (the primary's present already pumps the one X connection),
 * and its swap time deliberately kept OUT of swap_us so item 11's
 * per-frame number stays the primary's. */
static void win2_present(void)
{
    int prog = 0, fbo = 0, vp[4] = {0,0,0,0}, tex0 = 0, vao = 0, act = 0;
    int blend = 0, depth = 0, scis = 0, cull = 0;
    int dw, dh, dx, dy;

    /* fbo_screen2 in the gate as well as win2_on: with the render target
     * failed, tex_screen2 has no writer and blitting it presents undefined
     * texture contents forever - the review's finding. No target, no
     * present. */
    if (!win2_on || !fbo_screen2) return;
    if (win_every > 1 && (frames2_done % win_every)) return;

    {   EGLint qw = 0, qh = 0;
        if (eglQuerySurface(egl_dpy, egl_surf2, 0x3057, &qw) &&
            eglQuerySurface(egl_dpy, egl_surf2, 0x3056, &qh) &&
            qw > 0 && qh > 0) {
            win2_w = qw; win2_h = qh;
        }
    }

    /* BEFORE the state save: a failed switch must leave nothing to restore,
     * and binding real FBO 0 with the wrong surface current would paint
     * display 2's texture into the PRIMARY window mid-frame. */
    if (!egl_use(egl_surf2)) return;

    p_glGetIntegerv(0x8B8D, &prog);
    p_glGetIntegerv(0x8CA6, &fbo);
    p_glGetIntegerv(0x0BA2, vp);
    p_glGetIntegerv(0x85B5, &vao);
    p_glGetIntegerv(0x84E0, &act);
    p_glGetIntegerv(0x0BE2, &blend);
    p_glGetIntegerv(0x0B71, &depth);
    p_glGetIntegerv(0x0C11, &scis);
    p_glGetIntegerv(0x0B44, &cull);
    p_glActiveTexture(0x84C0);
    p_glGetIntegerv(0x8069, &tex0);

    {   /* Fit the picture AS IT WILL BE SEEN: a quarter turn swaps which of
         * its sides is the wide one, so the aspect the letterbox works from is
         * the rotated one. Getting this wrong does not crop - it just wastes
         * the window, which is exactly what a portrait topper showing a
         * letterboxed landscape strip looks like. */
        int sw = fb2_w, sh = fb2_h;
        if (win2_rot == 90 || win2_rot == 270) { sw = fb2_h; sh = fb2_w; }
        dw = win2_w; dh = (int)((long)win2_w * sh / (sw ? sw : 1));
        if (dh > win2_h) { dh = win2_h; dw = (int)((long)win2_h * sw / (sh ? sh : 1)); }
        dx = (win2_w - dw) / 2; dy = (win2_h - dh) / 2;
    }

    egl_use(egl_surf2);
    p_glBindFramebuffer(0x8D40, 0);
    p_glDisable(0x0BE2); p_glDisable(0x0B71);
    p_glDisable(0x0C11); p_glDisable(0x0B44);
    p_glViewport(0, 0, win2_w, win2_h);
    p_glClearColor(0.f, 0.f, 0.f, 1.f);
    p_glClear(0x4000);
    p_glViewport(dx, dy, dw, dh);
    p_glUseProgram(blit_prog);
    p_glBindVertexArray(blit_vao);
    p_glBindTexture(0x0DE1, tex_screen2);
    if (blit_tex_loc >= 0) p_glUniform1i(blit_tex_loc, 0);
    {   int fl = p_glGetUniformLocation(blit_prog, "u_flip");
        if (fl >= 0) p_glUniform1f(fl, win_flip ? 1.f : 0.f);
        fl = p_glGetUniformLocation(blit_prog, "u_mirror");
        if (fl >= 0) p_glUniform1f(fl, d2_mirror > 0 ? 1.f : 0.f); /* item 67 */
        fl = p_glGetUniformLocation(blit_prog, "u_rot");
        if (fl >= 0) p_glUniform1f(fl, (float)win2_rot);
        fl = p_glGetUniformLocation(blit_prog, "u_scr");   /* the topper: never */
        if (fl >= 0) p_glUniform1f(fl, 0.f); }
    p_glDrawArrays(0x0005, 0, 4);
    /* The d2 window went black while its FBO measured fully lit, with no
     * EGL call reporting failure - so this path checks what nothing else
     * can see: whether the blit reached the WINDOW's backbuffer, and what
     * the swap says. Once per ~5 s, and it stops after the first success. */
    {
        static double probe_next;
        static int probe_done;
        double now = now_s();
        if (!probe_done && now >= probe_next) {
            unsigned char px[64];
            int e;
            probe_next = now + 5.0;
            memset(px, 0, sizeof px);
            p_glFinish();
            p_glReadPixels(win2_w / 2 - 2, win2_h / 2 - 2, 4, 4,
                           0x1908, 0x1401, px);
            e = (int)p_glGetError();
            {
                int i, lit = 0;
                for (i = 0; i < 16; i++)
                    if (px[i*4] | px[i*4+1] | px[i*4+2]) lit++;
                if (!eglSwapBuffers(egl_dpy, egl_surf2)) {
                    fprintf(stderr, "[padglhost] display probe: d2 SWAP "
                            "FAILED 0x%x (backbuffer centre %d/16 lit, "
                            "err 0x%x)\n", eglGetError(), lit, e);
                } else {
                    fprintf(stderr, "[padglhost] display probe: d2 swap ok, "
                            "backbuffer centre %d/16 lit before it, "
                            "err 0x%x\n", lit, e);
                    if (lit) probe_done = 1;
                }
            }
        } else {
            eglSwapBuffers(egl_dpy, egl_surf2);
        }
    }

    p_glBindTexture(0x0DE1, (unsigned)tex0);
    p_glActiveTexture((unsigned)act);
    p_glBindVertexArray((unsigned)vao);
    p_glUseProgram((unsigned)prog);
    p_glBindFramebuffer(0x8D40, (unsigned)fbo);
    p_glViewport(vp[0], vp[1], vp[2], vp[3]);
    if (blend) p_glEnable(0x0BE2);
    if (depth) p_glEnable(0x0B71);
    if (scis)  p_glEnable(0x0C11);
    if (cull)  p_glEnable(0x0B44);
}

/* ---- PNG out: stored deflate, so no zlib dependency ---- */
static unsigned crc_tab[256]; static int crc_ready;
static unsigned crc32_buf(unsigned c, const unsigned char *p, unsigned long n)
{
    unsigned long i;
    if (!crc_ready) { unsigned k, j; for (k = 0; k < 256; k++) { unsigned v = k;
        for (j = 0; j < 8; j++) v = (v & 1) ? (0xEDB88320u ^ (v >> 1)) : (v >> 1);
        crc_tab[k] = v; } crc_ready = 1; }
    for (i = 0; i < n; i++) c = crc_tab[(c ^ p[i]) & 0xFF] ^ (c >> 8);
    return c;
}
static void be32(unsigned char *d, unsigned v)
{ d[0]=(unsigned char)(v>>24); d[1]=(unsigned char)(v>>16); d[2]=(unsigned char)(v>>8); d[3]=(unsigned char)v; }
static void png_chunk(FILE *f, const char *tag, const unsigned char *data, unsigned n)
{
    unsigned char h[8], c[4]; unsigned v;
    be32(h, n); memcpy(h + 4, tag, 4);
    fwrite(h, 1, 8, f);
    if (n) fwrite(data, 1, n, f);
    v = crc32_buf(0xFFFFFFFFu, h + 4, 4);
    if (n) v = crc32_buf(v, data, n);
    be32(c, v ^ 0xFFFFFFFFu); fwrite(c, 1, 4, f);
}
static void write_png(const char *path, const unsigned char *rgba, int w, int h)
{
    static const unsigned char sig[8] = {137,80,78,71,13,10,26,10};
    unsigned char ihdr[13], *raw, *z;
    unsigned long rawlen = (unsigned long)h * (w * 3 + 1), o = 0, i;
    unsigned a = 1, b = 0;
    FILE *f = fopen(path, "wb");
    if (!f) return;
    fwrite(sig, 1, 8, f);
    be32(ihdr, (unsigned)w); be32(ihdr + 4, (unsigned)h);
    ihdr[8]=8; ihdr[9]=2; ihdr[10]=0; ihdr[11]=0; ihdr[12]=0;
    png_chunk(f, "IHDR", ihdr, 13);
    raw = malloc(rawlen);
    if (!raw) { fclose(f); return; }
    /* GL reads bottom-up; PNG is top-down. */
    for (i = 0; i < (unsigned long)h; i++) {
        const unsigned char *row = rgba + (unsigned long)(h - 1 - i) * w * 4;
        int x; raw[o++] = 0;
        for (x = 0; x < w; x++) { raw[o++]=row[x*4]; raw[o++]=row[x*4+1]; raw[o++]=row[x*4+2]; }
    }
    for (i = 0; i < rawlen; i++) { a = (a + raw[i]) % 65521; b = (b + a) % 65521; }
    z = malloc(2 + ((rawlen + 65534) / 65535) * 5 + rawlen + 4);
    if (!z) { free(raw); fclose(f); return; }
    o = 0; z[o++] = 0x78; z[o++] = 0x01;
    for (i = 0; i < rawlen; ) {
        unsigned long n = rawlen - i; int last;
        if (n > 65535) n = 65535;
        last = (i + n >= rawlen);
        z[o++] = (unsigned char)last;
        z[o++] = (unsigned char)(n & 0xFF); z[o++] = (unsigned char)(n >> 8);
        z[o++] = (unsigned char)(~n & 0xFF); z[o++] = (unsigned char)((~n >> 8) & 0xFF);
        memcpy(z + o, raw + i, n); o += n; i += n;
    }
    be32(z + o, (b << 16) | a); o += 4;
    png_chunk(f, "IDAT", z, (unsigned)o);
    png_chunk(f, "IEND", 0, 0);
    fclose(f); free(z); free(raw);
}

/* ==== THE GL WORLD JOURNAL (item 13: cross-session save states) ==========
 *
 * A criu checkpoint restores the GUEST, but the GL world the guest spent its
 * session uploading - textures, buffers, shaders, VAOs - lives HERE, and dies
 * with the session.  A same-session load finds it resident (the graveyards
 * keep even deleted names alive); a CROSS-session load finds a renderer that
 * has never heard of any of it, and the picture is the draw guard skipping
 * ~2100 draws/s until the game happens to rebuild each scene.  Save states
 * exist to compare alternate assets across sessions, so that gap is the
 * feature.
 *
 * So the renderer keeps a journal: the defining payload of every live object,
 * maintained as commands stream through dispatch() (jgl_note).  On request
 * (dump/glstate.req, from savestate.sh) it serialises that world - AS PADGL
 * WIRE COMMANDS, the one format this process already executes - into
 * dump/glstate.bin, which savestate.sh copies into the slot.  On a load,
 * restorestate.sh stages the slot's journal as dump/glreplay.bin and touches
 * dump/glreplay.req while the guest is dead; the reply resets this world to
 * nothing and feeds the journal back through dispatch(), which rebuilds the
 * name maps, the draw-guard masks and the min-filter shadows exactly as a
 * live guest would have.  The request file may carry the save-time ring head;
 * after the replay the ring counters are preset to it, so the rewind resync
 * never has to guess and no restored command is dropped.
 *
 * NOT journaled: video pixels (PADGL_TEXDIRECT re-streams within a frame of
 * resume - only the texture object and its params are kept), and clears/
 * draws/swaps (transient).  Content is compacted, not logged: BUFSUBDATA and
 * TEXSUBIMAGE are applied into shadow copies, and uniforms keep the LATEST
 * value per (program, slot), so a buffer streamed for an hour costs one
 * buffer.  Deletes are IGNORED here on purpose, mirroring the graveyards: a
 * restored guest may still reference the name.
 */
#define JLEVELS 12
#define JPARAMS 12
#define JOVER   8
#define JATT    4
#define JBAL    8
struct jlevel {
    unsigned char *data;      /* pixels; for compressed, the WHOLE payload  */
    unsigned len;
    unsigned meta[7];         /* TEXIMAGE's leading u32s, verbatim          */
    unsigned char have, compressed;
};
struct jtex {
    unsigned char exists, isvid, over_lost, par_n, over_n, vd_have;
    struct jlevel lv[JLEVELS];
    unsigned par_pn[JPARAMS], par_v[JPARAMS];
    unsigned char *over[JOVER];   /* raw TEXSUBIMAGE fallbacks (rare), and  */
    unsigned over_len[JOVER];     /* every TEXCOMPRESSEDSUB: a compressed   */
    unsigned char over_op[JOVER]; /* level is held as one opaque blob, so a */
                                  /* block patch replays AFTER it, as-is    */
    unsigned vdh[6];              /* last VIDSHM TEXDIRECT header: replayed  */
};                                /* so a load shows the save-time frame     */
struct jbuf {
    unsigned char exists;
    unsigned usage, size;
    unsigned char *data;      /* current content; 0 = allocated, no upload  */
};
struct jvattr {
    unsigned char have, on;
    unsigned buf;             /* guest ARRAY_BUFFER name at spec time       */
    unsigned pl[6];           /* the VERTEXATTRIB payload, verbatim         */
};
struct jvao {
    unsigned char exists;
    unsigned elem;            /* guest ELEMENT_ARRAY name, 0 = none         */
    struct jvattr at[16];
};
struct jprog {
    unsigned char linked, att_n, bal_n;
    unsigned att[JATT];
    unsigned char bal[JBAL][72];  /* raw BINDATTRIBLOC payloads             */
    unsigned bal_len[JBAL];
};
struct jfbo {
    unsigned char exists, have[4];
    unsigned pl[4][5];        /* raw FBOTEX payloads by attachment slot     */
};
struct jglob { unsigned char have; unsigned op, len; unsigned char pl[16]; };

static struct jtex  jtex[MAXNAME];
static struct jbuf  jbuf[MAXNAME];
static unsigned char jobj_kind[MAXNAME];        /* 1 = shader, 2 = program  */
static unsigned     jshader_type[MAXNAME];
static struct jprog jprog[MAXPROG];
static struct { unsigned char have; unsigned len; unsigned char pl[76]; }
                    juni_v[MAXPROG][MAXUNI];
static struct jvao  jvao[1024];
static struct jfbo  jfbo[256];
static struct jglob jg_view, jg_scis, jg_ccol, jg_blend, jg_beq;
static struct jglob jg_tgt;      /* item 44: last PADGL_TARGET, so a restored
                                  * two-display stream resumes routed at the
                                  * display it was saved on */
static struct { unsigned cap; unsigned char on, used; } jcap[24];
static unsigned junit_tex[16];
static unsigned char junit_have[16];
/* jgl keeps its OWN binding trackers rather than borrowing dispatch's:
 * jgl_note runs before the switch, so dispatch's shadows are one command
 * stale at that point, and self-contained is one less coupling anyway. */
static unsigned jcur_unit, jcur_tex, jcur_vao, jcur_abuf, jcur_fbo, jcur_prog;
static unsigned char jcur_prog_have;
static char jdir[512];                          /* the ring's directory     */

static void dispatch(unsigned op, const unsigned char *pl, unsigned len);

/* Bytes per pixel of an uncompressed (format, type) pair, 0 = don't know. */
static unsigned jbpp(unsigned fmt, unsigned type)
{
    if (type == 0x8363u || type == 0x8033u || type == 0x8034u) return 2;
    if (type != 0x1401u) return 0;
    switch (fmt) {
    case 0x1908u: return 4;                        /* RGBA                  */
    case 0x1907u: return 3;                        /* RGB                   */
    case 0x190Au: return 2;                        /* LUMINANCE_ALPHA       */
    case 0x1906u: case 0x1909u: return 1;          /* ALPHA / LUMINANCE     */
    }
    return 0;
}

/* PIXELS AND VERTICES ARE COUNTED, NOT COPIED (PAD-2547). A rewind mark keeps
 * what an object was by copying its journal record, a few hundred bytes; the
 * content behind it is shared until somebody writes INTO it (jb_own). */
#define JB_HDR 16
static unsigned char *jb_new(size_t n)
{
    unsigned char *p = malloc(n + JB_HDR);
    if (!p) return 0;
    *(int *)p = 1;
    return p + JB_HDR;
}
static void jb_free(void *q)
{
    unsigned char *p = q;
    if (p && --*(int *)(p - JB_HDR) == 0) free(p - JB_HDR);
}
static void jb_ref(void *q) { if (q) ++*(int *)((unsigned char *)q - JB_HDR); }
static int jb_own(unsigned char **q, size_t n)
{
    unsigned char *c;
    if (*(int *)(*q - JB_HDR) == 1) return 1;
    c = jb_new(n);
    if (!c) return 0;
    memcpy(c, *q, n);
    jb_free(*q);
    *q = c;
    return 1;
}

/* ---- REWIND'S UNDO LOG (PAD-2547; the other half is padrewind.c). ---------
 *
 * The game goes back ten seconds as the same process, so it goes on believing
 * the GL world is the one it had then. Rebuilding that world from the journal,
 * as a loaded save state does, takes seconds and blinks; ten seconds of play
 * change only a few hundred objects out of thousands. So from each MARK on, the
 * first change to an object keeps what it was (ju_touch, from jgl_note, before
 * the change), and an undo puts just those back, newest mark to oldest.
 *
 * The host's own objects mostly survive to be put back as they were: deletes
 * are deferred (the graveyards) and GEN of a used name leaves the old object
 * standing. Only one the graveyard has already dropped is made again. What a
 * draw into a framebuffer put in a texture is not in the log; the game draws
 * those every frame. */
enum { JK_TEX, JK_BUF, JK_VAO, JK_FBO, JK_OBJ, JK_UNI, JK_N };
static const unsigned ju_max[JK_N] = { MAXNAME, MAXNAME, 1024, 256, MAXNAME, MAXPROG };
struct jobjrec { unsigned char kind; unsigned type; struct jprog prog; };
static const size_t ju_size[JK_N] = { sizeof(struct jtex), sizeof(struct jbuf),
    sizeof(struct jvao), sizeof(struct jfbo), sizeof(struct jobjrec),
    sizeof juni_v[0] };
struct ju_host {                /* dispatch's own notes on the object         */
    unsigned obj, texd;
    unsigned short mfv, yw, yh, on, backed, abuf, ftex;
    unsigned char stored, scaled, elem, quad;
    int dw, dh;
};
struct jpre {
    unsigned char kind, gen, mod;   /* gen: made anew in this stretch. mod: its */
    unsigned name;                  /* content was written before that          */
    struct ju_host h;
    void *img;
};
struct jworld {                 /* everything there is only one of            */
    struct jglob view, scis, ccol, blend, beq, tgt;
    unsigned char cap[sizeof jcap], unit_have[16], prog_have;
    unsigned unit_tex[16], unit, tex, vao, abuf, fbo, prog, dtex;
};
struct jmark { unsigned id; struct jpre *p; int n, cap; struct jworld w; };
#define JU_MARKS 48
static struct jmark ju_mark[JU_MARKS];
static int ju_n, ju_quiet;
static unsigned ju_epoch = 1, ju_stamp[JK_N][MAXNAME], ju_idx[JK_N][MAXNAME];
static void jtex_reset(struct jtex *t);
static void jbuf_reset(struct jbuf *b);

static void ju_host_get(int kind, unsigned i, struct ju_host *h)
{
    memset(h, 0, sizeof *h);
    switch (kind) {
    case JK_TEX:
        h->obj = map_tex[i]; h->texd = texd_obj[i]; h->mfv = min_filter_val[i];
        h->yw = yuv_alloc_w[i]; h->yh = yuv_alloc_h[i];
        h->stored = tex_stored[i]; h->scaled = tex_scaled[i];
        h->dw = d2t_w[i]; h->dh = d2t_h[i];
        break;
    case JK_BUF: h->obj = map_buf[i]; h->quad = buf_quad[i]; break;
    case JK_VAO:
        h->obj = map_vao[i]; h->on = vao_on[i]; h->backed = vao_backed[i];
        h->elem = vao_elem[i]; h->abuf = vao_abuf[i];
        break;
    case JK_FBO: h->obj = map_fbo[i]; h->ftex = fbo_tex[i]; break;
    case JK_OBJ: h->obj = map_obj[i]; break;
    }
}

static void ju_host_put(int kind, unsigned i, const struct ju_host *h)
{
    switch (kind) {
    case JK_TEX:
        map_tex[i] = h->obj; texd_obj[i] = h->texd; min_filter_val[i] = h->mfv;
        yuv_alloc_w[i] = h->yw; yuv_alloc_h[i] = h->yh;
        tex_stored[i] = h->stored; tex_scaled[i] = h->scaled;
        d2t_w[i] = h->dw; d2t_h[i] = h->dh;
        break;
    case JK_BUF: map_buf[i] = h->obj; buf_quad[i] = h->quad; break;
    case JK_VAO:
        map_vao[i] = h->obj; vao_on[i] = h->on; vao_backed[i] = h->backed;
        vao_elem[i] = h->elem; vao_abuf[i] = h->abuf;
        break;
    case JK_FBO: map_fbo[i] = h->obj; fbo_tex[i] = h->ftex; break;
    case JK_OBJ: map_obj[i] = h->obj; break;
    }
}

static void ju_free_img(struct jpre *e)
{
    if (!e->img) return;
    if (e->kind == JK_TEX) jtex_reset(e->img);
    else if (e->kind == JK_BUF) jbuf_reset(e->img);
    free(e->img); e->img = 0;
}

static void ju_free_mark(struct jmark *m)
{
    int i;
    for (i = 0; i < m->n; i++) ju_free_img(&m->p[i]);
    free(m->p); m->p = 0; m->n = m->cap = 0;
}

static void ju_drop_all(void)
{
    while (ju_n) ju_free_mark(&ju_mark[--ju_n]);
    ju_epoch++;
}

/* Object `name` is about to change: keep what it is, once per mark. */
static void ju_touch(int kind, unsigned name, int gen, int mod)
{
    struct jmark *m; struct jpre *e; int i;
    if (!ju_n || ju_quiet || name >= ju_max[kind]) return;
    m = &ju_mark[ju_n - 1];
    if (ju_stamp[kind][name] != ju_epoch) {
        if (m->n == m->cap) {
            int c = m->cap ? m->cap * 2 : 256;
            struct jpre *q = realloc(m->p, sizeof *q * (size_t)c);
            if (!q) return;
            m->p = q; m->cap = c;
        }
        e = &m->p[m->n];
        memset(e, 0, sizeof *e);
        e->kind = (unsigned char)kind; e->name = name;
        e->img = malloc(ju_size[kind]);
        if (!e->img) return;
        ju_host_get(kind, name, &e->h);
        switch (kind) {
        case JK_TEX: {
            struct jtex *t = e->img;
            *t = jtex[name];
            for (i = 0; i < JLEVELS; i++) jb_ref(t->lv[i].data);
            for (i = 0; i < t->over_n; i++) jb_ref(t->over[i]);
            break;
        }
        case JK_BUF: *(struct jbuf *)e->img = jbuf[name]; jb_ref(jbuf[name].data); break;
        case JK_VAO: *(struct jvao *)e->img = jvao[name]; break;
        case JK_FBO: *(struct jfbo *)e->img = jfbo[name]; break;
        case JK_UNI: memcpy(e->img, juni_v[name], sizeof juni_v[0]); break;
        case JK_OBJ: {
            struct jobjrec *o = e->img;
            memset(o, 0, sizeof *o);
            o->kind = jobj_kind[name]; o->type = jshader_type[name];
            if (name < MAXPROG) o->prog = jprog[name];
            break;
        }
        }
        ju_stamp[kind][name] = ju_epoch;
        ju_idx[kind][name] = (unsigned)m->n++;
    }
    e = &m->p[ju_idx[kind][name]];
    if (gen) e->gen = 1;
    else if (mod && !e->gen) e->mod = 1;
}

/* Which object this command changes. */
static void ju_note(unsigned op, const unsigned char *pl, unsigned len)
{
    const unsigned *u = (const unsigned *)pl;
    (void)len;
    switch (op) {
    case PADGL_GENTEX:   ju_touch(JK_TEX, u[0], 1, 0); break;
    case PADGL_DELTEX:   ju_touch(JK_TEX, u[0], 0, 0); break;
    case PADGL_TEXPARAM: if (jcur_tex) ju_touch(JK_TEX, jcur_tex, 0, 0); break;
    case PADGL_TEXIMAGE: case PADGL_TEXSUBIMAGE: case PADGL_TEXCOMPRESSED:
    case PADGL_TEXCOMPRESSEDSUB: case PADGL_TEXDIRECT:
        if (jcur_tex) ju_touch(JK_TEX, jcur_tex, 0, 1);
        break;
    case PADGL_GENBUF:   ju_touch(JK_BUF, u[0], 1, 0); break;
    case PADGL_DELBUF:   ju_touch(JK_BUF, u[0], 0, 0); break;
    case PADGL_BUFDATA: case PADGL_BUFSUBDATA: {
        unsigned n = u[0] == 0x8892u ? jcur_abuf
                   : u[0] == 0x8893u && jcur_vao < 1024 ? jvao[jcur_vao].elem : 0;
        if (n) ju_touch(JK_BUF, n, 0, 1);
        break;
    }
    case PADGL_BINDBUF:
        if (u[0] == 0x8893u) ju_touch(JK_VAO, jcur_vao, 0, 1);
        break;
    case PADGL_GENVAO:   ju_touch(JK_VAO, u[0], 1, 0); break;
    case PADGL_VERTEXATTRIB: case PADGL_ENABLEATTRIB: case PADGL_DISABLEATTRIB:
        ju_touch(JK_VAO, jcur_vao, 0, 1);
        break;
    case PADGL_GENFBO:   if (u[0]) ju_touch(JK_FBO, u[0], 1, 0); break;
    case PADGL_FBOTEX:
        if (jcur_fbo) ju_touch(JK_FBO, jcur_fbo, 0, 1);
        break;
    case PADGL_CREATESHADER: case PADGL_CREATEPROGRAM:
        ju_touch(JK_OBJ, u[0], 1, 0);
        ju_touch(JK_UNI, u[0], 1, 0);
        break;
    case PADGL_ATTACHSHADER: case PADGL_BINDATTRIBLOC: case PADGL_LINKPROGRAM:
        ju_touch(JK_OBJ, u[0], 0, 1);
        break;
    case PADGL_UNIFORM:  ju_touch(JK_UNI, u[0], 0, 1); break;
    default: break;
    }
}

static void jtex_reset(struct jtex *t)
{
    int i;
    for (i = 0; i < JLEVELS; i++) jb_free(t->lv[i].data);
    for (i = 0; i < t->over_n; i++) jb_free(t->over[i]);
    memset(t, 0, sizeof *t);
}
static void jbuf_reset(struct jbuf *b) { jb_free(b->data); memset(b, 0, sizeof *b); }

static void jtex_param_set(struct jtex *t, unsigned pn, unsigned v)
{
    int i;
    t->exists = 1;
    for (i = 0; i < t->par_n; i++)
        if (t->par_pn[i] == pn) { t->par_v[i] = v; return; }
    if (t->par_n < JPARAMS) { t->par_pn[t->par_n] = pn;
                              t->par_v[t->par_n] = v; t->par_n++; }
}

/* Called by dispatch where it FORCES a texture parameter itself (the
 * completeness defaults and the mipmap demote).  Those are direct GL calls,
 * invisible to jgl_note's wire recording - but they are part of the world,
 * and a replay that omits them reconstructs different sampling state than
 * the live session had (the wrap modes were the tell: live, the default
 * block is suppressed by a game-set MIN_FILTER arriving before the upload;
 * on replay the recorded params used to arrive AFTER, the block fired, and
 * CLAMP_TO_EDGE replaced the GL_REPEAT the game relied on). */
static void jgl_force_param(unsigned name, unsigned pn, unsigned v)
{
    if (ju_quiet) return;                                    /* PAD-2547 */
    if (name && name < MAXNAME) { ju_touch(JK_TEX, name, 0, 0);
                                  jtex_param_set(&jtex[name], pn, v); }
}

static void jgl_note(unsigned op, const unsigned char *pl, unsigned len)
{
    const unsigned *u = (const unsigned *)pl;
    if (ju_quiet) return;       /* an undo's own commands: already in here */
    if (ju_n) ju_note(op, pl, len);                          /* PAD-2547 */
    switch (op) {
    case PADGL_VIEWPORT:
        if (len <= 16) { jg_view.have = 1; jg_view.op = op; jg_view.len = len;
                         memcpy(jg_view.pl, pl, len); }
        break;
    case PADGL_SCISSOR:
        if (len <= 16) { jg_scis.have = 1; jg_scis.op = op; jg_scis.len = len;
                         memcpy(jg_scis.pl, pl, len); }
        break;
    case PADGL_TARGET:
        if (len <= 16) { jg_tgt.have = 1; jg_tgt.op = op; jg_tgt.len = len;
                         memcpy(jg_tgt.pl, pl, len); }
        break;
    case PADGL_CLEARCOLOR:
        if (len <= 16) { jg_ccol.have = 1; jg_ccol.op = op; jg_ccol.len = len;
                         memcpy(jg_ccol.pl, pl, len); }
        break;
    case PADGL_BLENDFUNC: case PADGL_BLENDFUNCSEP:
        if (len <= 16) { jg_blend.have = 1; jg_blend.op = op; jg_blend.len = len;
                         memcpy(jg_blend.pl, pl, len); }
        break;
    case PADGL_BLENDEQ: case PADGL_BLENDEQSEP:
        if (len <= 16) { jg_beq.have = 1; jg_beq.op = op; jg_beq.len = len;
                         memcpy(jg_beq.pl, pl, len); }
        break;
    case PADGL_ENABLE: case PADGL_DISABLE: {
        int i; unsigned char on = (op == PADGL_ENABLE);
        for (i = 0; i < 24; i++) {
            if (!jcap[i].used) { jcap[i].used = 1; jcap[i].cap = u[0];
                                 jcap[i].on = on; break; }
            if (jcap[i].cap == u[0]) { jcap[i].on = on; break; }
        }
        break;
    }
    case PADGL_ACTIVETEX:
        if (u[0] >= 0x84C0u && u[0] < 0x84D0u) jcur_unit = u[0] - 0x84C0u;
        break;
    case PADGL_BINDTEX:
        jcur_tex = u[1];
        if (jcur_unit < 16) { junit_tex[jcur_unit] = u[1];
                              junit_have[jcur_unit] = 1; }
        break;
    case PADGL_GENTEX:
        if (u[0] < MAXNAME) { jtex_reset(&jtex[u[0]]); jtex[u[0]].exists = 1; }
        break;
    case PADGL_TEXPARAM:
        if (jcur_tex == 0 || jcur_tex >= MAXNAME || len < 12) break;
        jtex_param_set(&jtex[jcur_tex], u[1], u[2]);
        break;
    case PADGL_TEXIMAGE: {
        struct jtex *t; struct jlevel *L; unsigned lvl, n; int i;
        if (jcur_tex == 0 || jcur_tex >= MAXNAME || len < 28) break;
        lvl = u[0]; n = u[6];
        if (lvl >= JLEVELS) break;
        t = &jtex[jcur_tex]; t->exists = 1;
        if (t->isvid) break;             /* a video texture stays one       */
        L = &t->lv[lvl];
        jb_free(L->data); memset(L, 0, sizeof *L);
        /* n <= len - 28, never len >= 28 + n: the sum wraps for a corrupt
         * count near UINT_MAX and the guard would pass (same below). */
        if (n && n <= len - 28) {
            L->data = jb_new(n);
            if (L->data) { memcpy(L->data, pl + 28, n); L->len = n; }
        }
        memcpy(L->meta, u, 28);
        L->have = 1;
        /* A fresh base image invalidates the fallback subimages (in
         * practice they only ever target the level being replaced). */
        for (i = 0; i < t->over_n; i++) jb_free(t->over[i]);
        t->over_n = 0; t->over_lost = 0;
        break;
    }
    case PADGL_TEXSUBIMAGE: {
        struct jtex *t; struct jlevel *L = 0;
        unsigned lvl, x, y, w, h, n, sb, db = 0, dw = 0, dh = 0, r;
        if (jcur_tex == 0 || jcur_tex >= MAXNAME || len < 32) break;
        t = &jtex[jcur_tex];
        if (t->isvid) break;
        lvl = u[0]; x = u[1]; y = u[2]; w = u[3]; h = u[4]; n = u[7];
        if (lvl < JLEVELS) L = &t->lv[lvl];
        sb = jbpp(u[5], u[6]);
        if (L && L->have && !L->compressed) {
            db = jbpp(L->meta[4], L->meta[5]);
            dw = L->meta[2]; dh = L->meta[3];
        }
        if (L && L->data && sb && sb == db
            && x <= dw && w <= dw - x && y <= dh && h <= dh - y
            && (unsigned long)w * h * sb <= n && n <= len - 32
            /* the DESTINATION allocation must really hold dw*dh texels -
             * meta dims and L->len agree for every wire-produced record,
             * but a corrupt journal can disagree and this row loop is the
             * one heap WRITE in the parse path */
            && (unsigned long)dw * dh * db <= L->len) {
            if (!jb_own(&L->data, L->len)) break;
            for (r = 0; r < h; r++)
                memcpy(L->data + ((unsigned long)(y + r) * dw + x) * db,
                       pl + 32 + (unsigned long)r * w * sb,
                       (unsigned long)w * sb);
        } else if (t->over_n < JOVER) {
            unsigned char *c = jb_new(len);
            if (c) { memcpy(c, pl, len);
                     t->over[t->over_n] = c;
                     t->over_len[t->over_n] = len;
                     t->over_op[t->over_n] = PADGL_TEXSUBIMAGE; t->over_n++; }
        } else if (!t->over_lost) {
            t->over_lost = 1;
            fprintf(stderr, "[padglhost] journal: texture %u has more "
                    "unappliable subimages than fit - its journaled pixels "
                    "may be stale\n", jcur_tex);
        }
        break;
    }
    case PADGL_TEXCOMPRESSEDSUB: {
        /* A block patch on a level this journal holds only as the opaque
         * blob TEXCOMPRESSED delivered: kept whole as an overlay and replayed
         * after the level, exactly like an unappliable TEXSUBIMAGE. */
        struct jtex *t;
        if (jcur_tex == 0 || jcur_tex >= MAXNAME || len < 28) break;
        t = &jtex[jcur_tex];
        if (t->isvid) break;
        if (t->over_n < JOVER) {
            unsigned char *c = jb_new(len);
            if (c) { memcpy(c, pl, len);
                     t->over[t->over_n] = c;
                     t->over_len[t->over_n] = len;
                     t->over_op[t->over_n] = PADGL_TEXCOMPRESSEDSUB; t->over_n++; }
        } else if (!t->over_lost) {
            t->over_lost = 1;
            fprintf(stderr, "[padglhost] journal: texture %u has more "
                    "unappliable subimages than fit - its journaled pixels "
                    "may be stale\n", jcur_tex);
        }
        break;
    }
    case PADGL_TEXCOMPRESSED: {
        struct jtex *t; struct jlevel *L; unsigned lvl;
        if (jcur_tex == 0 || jcur_tex >= MAXNAME || len < 20) break;
        lvl = u[0];
        if (lvl >= JLEVELS) break;
        t = &jtex[jcur_tex]; t->exists = 1;
        if (t->isvid) break;
        L = &t->lv[lvl];
        jb_free(L->data); memset(L, 0, sizeof *L);
        L->data = jb_new(len);
        if (L->data) { memcpy(L->data, pl, len); L->len = len;
                       L->have = 1; L->compressed = 1; }
        break;
    }
    case PADGL_TEXDIRECT: {
        struct jtex *t; int i;
        if (jcur_tex == 0 || jcur_tex >= MAXNAME) break;
        t = &jtex[jcur_tex]; t->exists = 1;
        if (!t->isvid) {
            t->isvid = 1;      /* frames re-stream; drop any stored pixels  */
            for (i = 0; i < JLEVELS; i++) {
                jb_free(t->lv[i].data);
                memset(&t->lv[i], 0, sizeof t->lv[i]);
            }
            for (i = 0; i < t->over_n; i++) jb_free(t->over[i]);
            t->over_n = 0;
        }
        /* Keep the LAST ring-referencing header.  Serialized, it makes a
         * load show the save-time video frame immediately instead of black
         * until the next upload - restorestate rewinds the padvid ring to
         * the save before the replay, so the offset resolves correctly. */
        if (len >= 24 && u[3] == PADGL_SRC_VIDSHM) {
            memcpy(t->vdh, u, 24);
            t->vd_have = 1;
        }
        break;
    }
    case PADGL_GENBUF:
        if (u[0] < MAXNAME) { jbuf_reset(&jbuf[u[0]]); jbuf[u[0]].exists = 1; }
        break;
    case PADGL_BINDBUF:
        if (u[0] == 0x8892u) jcur_abuf = u[1];
        else if (u[0] == 0x8893u && jcur_vao < 1024) jvao[jcur_vao].elem = u[1];
        break;
    case PADGL_BUFDATA: case PADGL_BUFSUBDATA: {
        unsigned name = u[0] == 0x8892u ? jcur_abuf
                      : u[0] == 0x8893u && jcur_vao < 1024 ? jvao[jcur_vao].elem
                      : 0;
        struct jbuf *b;
        if (!name || name >= MAXNAME || len < 12) break;
        b = &jbuf[name];
        if (op == PADGL_BUFDATA) {
            if (u[2] > (64u << 20)) break;   /* real VBOs are KB; a corrupt
                                              * size must not become a 4 GB
                                              * shadow allocation */
            b->exists = 1;
            jb_free(b->data); b->data = 0;
            b->usage = u[1]; b->size = u[2];
            if (u[2] && u[2] <= len - 12) {
                b->data = jb_new(u[2]);
                if (b->data) memcpy(b->data, pl + 12, u[2]);
            }
        } else {
            if (!b->exists || u[1] > b->size || u[2] > b->size - u[1]
                || u[2] > len - 12) break;
            if (!b->data) { b->data = jb_new(b->size); if (!b->data) break;
                           memset(b->data, 0, b->size); }
            if (!jb_own(&b->data, b->size)) break;
            memcpy(b->data + u[1], pl + 12, u[2]);
        }
        break;
    }
    case PADGL_GENVAO:
        if (u[0] < 1024) { memset(&jvao[u[0]], 0, sizeof jvao[0]);
                           jvao[u[0]].exists = 1; }
        break;
    case PADGL_BINDVAO:
        jcur_vao = u[0] < 1024 ? u[0] : 0;
        break;
    case PADGL_VERTEXATTRIB: {
        int idx = attr_resolve(u[0]);
        if (idx >= 0 && idx < 16 && jcur_vao < 1024 && len >= 24) {
            struct jvattr *a = &jvao[jcur_vao].at[idx];
            unsigned char on = a->on;      /* enable state survives respec  */
            memcpy(a->pl, u, 24);
            a->buf = jcur_abuf; a->have = 1; a->on = on;
        }
        break;
    }
    case PADGL_ENABLEATTRIB: case PADGL_DISABLEATTRIB: {
        int idx = attr_resolve(u[0]);
        if (idx >= 0 && idx < 16 && jcur_vao < 1024)
            jvao[jcur_vao].at[idx].on = (op == PADGL_ENABLEATTRIB);
        break;
    }
    case PADGL_CREATESHADER:
        if (u[0] < MAXNAME) { jobj_kind[u[0]] = 1; jshader_type[u[0]] = u[1]; }
        break;
    case PADGL_CREATEPROGRAM:
        if (u[0] < MAXNAME) {
            jobj_kind[u[0]] = 2;
            if (u[0] < MAXPROG) {
                memset(&jprog[u[0]], 0, sizeof jprog[0]);
                memset(juni_v[u[0]], 0, sizeof juni_v[0]);
            }
        }
        break;
    case PADGL_ATTACHSHADER:
        if (u[0] < MAXPROG && jprog[u[0]].att_n < JATT)
            jprog[u[0]].att[jprog[u[0]].att_n++] = u[1];
        break;
    case PADGL_BINDATTRIBLOC:
        if (u[0] < MAXPROG && jprog[u[0]].bal_n < JBAL && len <= 72) {
            struct jprog *p = &jprog[u[0]];
            memcpy(p->bal[p->bal_n], pl, len);
            p->bal_len[p->bal_n] = len; p->bal_n++;
        }
        break;
    case PADGL_LINKPROGRAM:
        if (u[0] < MAXPROG) jprog[u[0]].linked = 1;
        break;
    case PADGL_USEPROGRAM:
        jcur_prog = u[0]; jcur_prog_have = 1;
        break;
    case PADGL_UNIFORM:
        if (u[0] < MAXPROG && u[1] < MAXUNI && len <= 76) {
            juni_v[u[0]][u[1]].have = 1;
            juni_v[u[0]][u[1]].len = len;
            memcpy(juni_v[u[0]][u[1]].pl, pl, len);
        }
        break;
    case PADGL_GENFBO:
        if (u[0] < 256) { memset(&jfbo[u[0]], 0, sizeof jfbo[0]);
                          jfbo[u[0]].exists = 1; }
        break;
    case PADGL_BINDFBO:
        jcur_fbo = u[1] < 256 ? u[1] : 0;
        break;
    case PADGL_FBOTEX: {
        int s = u[1] == 0x8CE0u ? 0 : u[1] == 0x8D00u ? 1
              : u[1] == 0x8D20u ? 2 : 3;
        if (jcur_fbo < 256 && len >= 20) {
            memcpy(jfbo[jcur_fbo].pl[s], u, 20);
            jfbo[jcur_fbo].have[s] = 1;
        }
        break;
    }
    default: break;                 /* draws, clears, swaps: transient      */
    }
}

/* One wire record: [op][len][payload], padded to 8 like the ring. */
static void jput(FILE *f, unsigned op, const void *a, unsigned alen,
                 const void *b, unsigned blen)
{
    static const unsigned char zpad[8];
    padgl_cmd c; unsigned pad;
    c.op = op; c.len = alen + blen;
    fwrite(&c, 1, sizeof c, f);
    if (alen) fwrite(a, 1, alen, f);
    if (blen) fwrite(b, 1, blen, f);
    pad = (8u - (c.len & 7u)) & 7u;
    if (pad) fwrite(zpad, 1, pad, f);
}

static unsigned long jemit_buf(FILE *f, unsigned i, int gen)
{
    unsigned long bbytes = 0;
    unsigned m[3];
    m[0] = i;
    if (gen) jput(f, PADGL_GENBUF, m, 4, 0, 0);
    if (jbuf[i].size) {
        m[0] = 0x8892u; m[1] = i;
        jput(f, PADGL_BINDBUF, m, 8, 0, 0);
        m[0] = 0x8892u; m[1] = jbuf[i].usage; m[2] = jbuf[i].size;
        jput(f, PADGL_BUFDATA, m, 12, jbuf[i].data,
             jbuf[i].data ? jbuf[i].size : 0);
        if (jbuf[i].data) bbytes += jbuf[i].size;
    }
    return bbytes;
}

/* gen: 1 made anew, 0 the object stands and its content is to be written again,
 * -1 only its parameters are. */
static unsigned long jemit_tex(FILE *f, unsigned i, int gen)
{
    unsigned long tbytes = 0; unsigned k;
    struct jtex *t = &jtex[i];
    unsigned m[2];
    m[0] = i;
    if (gen > 0) jput(f, PADGL_GENTEX, m, 4, 0, 0);
    m[0] = 0x0DE1u; m[1] = i;
    jput(f, PADGL_BINDTEX, m, 8, 0, 0);
    /* MIN_FILTER FIRST, before any level upload.  dispatch's
     * TEXIMAGE case forces completeness defaults (incl. CLAMP
     * wraps) when a level 0 arrives with no MIN_FILTER on record;
     * live, a game-set MIN_FILTER arriving before the upload
     * suppresses that.  The journal records the forced values too
     * (jgl_force_param), so whichever way the live session got its
     * MIN_FILTER, replaying it first reproduces the suppression
     * and the remaining params then land exactly as live. */
    for (k = 0; k < t->par_n; k++)
        if (t->par_pn[k] == 0x2801u) {
            unsigned q[3];
            q[0] = 0x0DE1u; q[1] = t->par_pn[k]; q[2] = t->par_v[k];
            jput(f, PADGL_TEXPARAM, q, 12, 0, 0);
            break;
        }
    if (!t->isvid && gen >= 0) {
        for (k = 0; k < JLEVELS; k++) {
            struct jlevel *L = &t->lv[k];
            if (!L->have) continue;
            if (L->compressed) {
                jput(f, PADGL_TEXCOMPRESSED, L->data, L->len, 0, 0);
                tbytes += L->len;
            } else {
                unsigned mm[7];
                memcpy(mm, L->meta, 28);
                if (!L->data) mm[6] = 0;   /* honest: no pixels held */
                jput(f, PADGL_TEXIMAGE, mm, 28, L->data,
                     L->data ? mm[6] : 0);
                tbytes += L->data ? mm[6] : 0;
            }
        }
        for (k = 0; k < t->over_n; k++)
            jput(f, t->over_op[k] ? t->over_op[k] : PADGL_TEXSUBIMAGE,
                 t->over[k], t->over_len[k], 0, 0);
    }
    for (k = 0; k < t->par_n; k++) {
        unsigned q[3];
        q[0] = 0x0DE1u; q[1] = t->par_pn[k]; q[2] = t->par_v[k];
        jput(f, PADGL_TEXPARAM, q, 12, 0, 0);
    }
    if (t->isvid && t->vd_have && gen >= 0)
        jput(f, PADGL_TEXDIRECT, t->vdh, 24, 0, 0);
    return tbytes;
}

static void jemit_vao(FILE *f, unsigned i, int gen)
{
    struct jvao *v = &jvao[i];
    unsigned m[2], k;
    if (gen && i && v->exists) { m[0] = i; jput(f, PADGL_GENVAO, m, 4, 0, 0); }
    m[0] = i; jput(f, PADGL_BINDVAO, m, 4, 0, 0);
    for (k = 0; k < 16; k++) {
        struct jvattr *a = &v->at[k];
        /* An attribute whose buffer this journal does not hold is left
         * unspecified AND unenabled: the draw guard then lets the draw
         * through with the attribute disabled (a constant), instead of
         * skipping every draw of the VAO forever. */
        if (!a->have || !a->buf || a->buf >= MAXNAME
            || !jbuf[a->buf].exists) continue;
        m[0] = 0x8892u; m[1] = a->buf;
        jput(f, PADGL_BINDBUF, m, 8, 0, 0);
        jput(f, PADGL_VERTEXATTRIB, a->pl, 24, 0, 0);
        if (a->on) jput(f, PADGL_ENABLEATTRIB, &a->pl[0], 4, 0, 0);
    }
    if (v->elem && v->elem < MAXNAME && jbuf[v->elem].exists) {
        m[0] = 0x8893u; m[1] = v->elem;
        jput(f, PADGL_BINDBUF, m, 8, 0, 0);
    }
}

static void jemit_fbo(FILE *f, unsigned i, int gen)
{
    unsigned m[2]; int s;
    m[0] = i; if (gen) jput(f, PADGL_GENFBO, m, 4, 0, 0);
    m[0] = 0x8D40u; m[1] = i;
    jput(f, PADGL_BINDFBO, m, 8, 0, 0);
    for (s = 0; s < 4; s++)
        if (jfbo[i].have[s])
            jput(f, PADGL_FBOTEX, jfbo[i].pl[s], 20, 0, 0);
}

static void jemit_uni(FILE *f, unsigned i)
{
    unsigned m[1], k; int any = 0;
    if (jobj_kind[i] != 2 || !jprog[i].linked) return;
    for (k = 0; k < MAXUNI; k++) if (juni_v[i][k].have) { any = 1; break; }
    if (!any) return;
    m[0] = i; jput(f, PADGL_USEPROGRAM, m, 4, 0, 0);
    for (k = 0; k < MAXUNI; k++)
        if (juni_v[i][k].have)
            jput(f, PADGL_UNIFORM, juni_v[i][k].pl, juni_v[i][k].len, 0, 0);
}

/* The global tail: everything there is only one of. */
static void jemit_tail(FILE *f)
{
    unsigned i;
    if (jg_view.have)  jput(f, jg_view.op,  jg_view.pl,  jg_view.len,  0, 0);
    if (jg_scis.have)  jput(f, jg_scis.op,  jg_scis.pl,  jg_scis.len,  0, 0);
    if (jg_ccol.have)  jput(f, jg_ccol.op,  jg_ccol.pl,  jg_ccol.len,  0, 0);
    if (jg_blend.have) jput(f, jg_blend.op, jg_blend.pl, jg_blend.len, 0, 0);
    if (jg_beq.have)   jput(f, jg_beq.op,   jg_beq.pl,   jg_beq.len,   0, 0);
    if (jg_tgt.have)   jput(f, jg_tgt.op,   jg_tgt.pl,   jg_tgt.len,   0, 0);
    for (i = 0; i < 24; i++)
        if (jcap[i].used) {
            unsigned m[1]; m[0] = jcap[i].cap;
            jput(f, jcap[i].on ? PADGL_ENABLE : PADGL_DISABLE, m, 4, 0, 0);
        }
    for (i = 0; i < 16; i++)
        if (junit_have[i]) {
            unsigned m[2];
            m[0] = 0x84C0u + i;
            jput(f, PADGL_ACTIVETEX, m, 4, 0, 0);
            m[0] = 0x0DE1u; m[1] = junit_tex[i];
            jput(f, PADGL_BINDTEX, m, 8, 0, 0);
        }
    {
        unsigned m[2];
        m[0] = 0x84C0u + jcur_unit;
        jput(f, PADGL_ACTIVETEX, m, 4, 0, 0);
        if (jcur_prog_have) { m[0] = jcur_prog;
                              jput(f, PADGL_USEPROGRAM, m, 4, 0, 0); }
        m[0] = jcur_vao; jput(f, PADGL_BINDVAO, m, 4, 0, 0);
        m[0] = 0x8892u; m[1] = jcur_abuf;
        jput(f, PADGL_BINDBUF, m, 8, 0, 0);
        m[0] = 0x8D40u; m[1] = jcur_fbo;
        jput(f, PADGL_BINDFBO, m, 8, 0, 0);
    }
}

/* Serialize the journal in dependency order: shaders, programs (whose
 * REGATTRIB/REGUNIFORM make VERTEXATTRIB tokens and UNIFORM slots resolve),
 * buffers, textures, VAOs (rebinding each attribute's recorded buffer, which
 * is what rebuilds the draw-guard masks on replay), FBOs, uniform values
 * (each program USEd first - the wire relies on current-program), then the
 * global tail: latest viewport/scissor/clear/blend, cap states, per-unit
 * texture bindings, and the current bindings the guest's shadows assume. */
static int jgl_serialize(const char *path)
{
    FILE *f = fopen(path, "wb");
    unsigned i, k, hdr4[4] = { 0x314c4a50u /* "PJL1" */, 0, 0, 0 };
    unsigned ns = 0, np = 0, nb = 0, nt = 0, nv = 0, nf = 0, nphigh = 0;
    unsigned long tbytes = 0, bbytes = 0;
    double t0 = now_s();
    if (!f) return -1;
    fwrite(hdr4, 1, 16, f);
    for (i = 0; i < MAXNAME; i++)
        if (jobj_kind[i] == 1 && shader_src[i] && shader_len[i]) {
            unsigned m[2];
            m[0] = i; m[1] = jshader_type[i];
            jput(f, PADGL_CREATESHADER, m, 8, 0, 0);
            m[1] = (unsigned)shader_len[i];
            jput(f, PADGL_SHADERSOURCE, m, 8, shader_src[i], m[1]);
            jput(f, PADGL_COMPILESHADER, m, 4, 0, 0);
            ns++;
        }
    for (i = 0; i < MAXPROG; i++)
        if (jobj_kind[i] == 2) {
            struct jprog *p = &jprog[i];
            unsigned m[2]; m[0] = i;
            jput(f, PADGL_CREATEPROGRAM, m, 4, 0, 0);
            for (k = 0; k < p->att_n; k++) {
                m[1] = p->att[k];
                jput(f, PADGL_ATTACHSHADER, m, 8, 0, 0);
            }
            for (k = 0; k < p->bal_n; k++)
                jput(f, PADGL_BINDATTRIBLOC, p->bal[k], p->bal_len[k], 0, 0);
            if (p->linked) {
                jput(f, PADGL_LINKPROGRAM, m, 4, 0, 0);
                for (k = 0; k < PADGL_ATTR_PER_PROG; k++)
                    if (attr_name[i][k][0]) {
                        m[1] = k;
                        jput(f, PADGL_REGATTRIB, m, 8, attr_name[i][k],
                             (unsigned)strlen(attr_name[i][k]));
                    }
                for (k = 0; k < MAXUNI; k++)
                    if (uni_name[i][k][0]) {
                        m[1] = k;
                        jput(f, PADGL_REGUNIFORM, m, 8, uni_name[i][k],
                             (unsigned)strlen(uni_name[i][k]));
                    }
            }
            np++;
        }
    for (i = MAXPROG; i < MAXNAME; i++) if (jobj_kind[i] == 2) nphigh++;
    if (nphigh)
        fprintf(stderr, "[padglhost] journal: %u programs named >= %u NOT "
                "journaled\n", nphigh, MAXPROG);
    for (i = 1; i < MAXNAME; i++)
        if (jbuf[i].exists) { bbytes += jemit_buf(f, i, 1); nb++; }
    for (i = 1; i < MAXNAME; i++)
        if (jtex[i].exists) { tbytes += jemit_tex(f, i, 1); nt++; }
    for (i = 0; i < 1024; i++) {
        struct jvao *v = &jvao[i];
        int any = v->exists || v->elem;
        for (k = 0; k < 16; k++) if (v->at[k].have) any = 1;
        if (any) { jemit_vao(f, i, 1); nv++; }
    }
    for (i = 1; i < 256; i++)
        if (jfbo[i].exists) { jemit_fbo(f, i, 1); nf++; }
    for (i = 0; i < MAXPROG; i++) jemit_uni(f, i);
    jemit_tail(f);
    i = ferror(f) ? 1u : 0u;
    fclose(f);
    fprintf(stderr, "[padglhost] GL world journal: %u tex (%.1f MB), %u buf "
            "(%.1f MB), %u shaders, %u programs, %u vaos, %u fbos in %.0f ms%s\n",
            nt, tbytes / 1048576.0, nb, bbytes / 1048576.0, ns, np, nv, nf,
            (now_s() - t0) * 1000.0, i ? " - WRITE FAILED" : "");
    return i ? -1 : 0;
}

/* Tear the whole world down to process-start state: every host object, every
 * name map, the graveyards, dispatch's shadows AND the journal itself (the
 * replay rebuilds it through jgl_note, so a later save from the restored
 * session carries a full journal again).  The screen FBO is the one survivor
 * - it is the host's, not the guest's. */
static void jgl_reset_world(void)
{
    unsigned i;
    ju_drop_all();              /* PAD-2547: the marks are of the old world */
    for (i = 0; i < GRAVE_N; i++)
        if (grave_buf_obj[i]) p_glDeleteBuffers(1, &grave_buf_obj[i]);
    for (i = 0; i < TGRAVE_N; i++)
        if (grave_tex_obj[i]) p_glDeleteTextures(1, &grave_tex_obj[i]);
    memset(grave_buf_name, 0, sizeof grave_buf_name);
    memset(grave_buf_obj, 0, sizeof grave_buf_obj); grave_head = 0;
    memset(grave_tex_name, 0, sizeof grave_tex_name);
    memset(grave_tex_obj, 0, sizeof grave_tex_obj); tgrave_head = 0;
    for (i = 0; i < MAXNAME; i++) {
        /* Deleting an already-deleted (graveyarded) object again is a GL
         * no-op, so the overlap with the graveyards above is harmless. */
        if (map_tex[i]) { p_glDeleteTextures(1, &map_tex[i]); map_tex[i] = 0; }
        if (map_buf[i]) { p_glDeleteBuffers(1, &map_buf[i]); map_buf[i] = 0; }
        if (map_obj[i]) {
            if (jobj_kind[i] == 1) p_glDeleteShader(map_obj[i]);
            else if (jobj_kind[i] == 2) p_glDeleteProgram(map_obj[i]);
            map_obj[i] = 0;
        }
        free(shader_src[i]); shader_src[i] = 0; shader_len[i] = 0;
        jtex_reset(&jtex[i]); jbuf_reset(&jbuf[i]);
    }
    for (i = 0; i < 1024; i++)
        if (map_vao[i]) { p_glDeleteVertexArrays(1, &map_vao[i]); map_vao[i] = 0; }
    for (i = 1; i < 256; i++)
        if (map_fbo[i]) { p_glDeleteFramebuffers(1, &map_fbo[i]); map_fbo[i] = 0; }
    map_fbo[0] = fbo_screen; map_vao[0] = 0;
    /* item 44: the routing state is a dispatch shadow like the rest. A
     * journal with no TARGET record (saved before the title first targeted
     * a second display, or pre-item-44) re-establishes nothing, so without
     * this reset a replay inherited the DEAD stream's cur_tgt and routed
     * every restored swap to the absent second display - primary window
     * frozen on its pre-restore frame. The window itself stays; only the
     * routing resets. */
    cur_tgt = 0; cur_guest_fbo = 0;
    guest_vp_set = guest_sc_set = 0;                          /* PAD-2526 */
    memset(fbo_tex, 0, sizeof fbo_tex);
    memset(tex_scaled, 0, sizeof tex_scaled);
    /* item 51: the world's textures were just deleted, so no guest texture
     * has storage until the replay re-defines it - stale flags here would
     * skip the FBOTEX storage heal on the replayed stream. */
    memset(tex_stored, 0, sizeof tex_stored);
    memset(texd_obj, 0, sizeof texd_obj);                     /* PAD-359 */
    /* PAD-358: and none holds GPU-converted video storage either. */
    memset(yuv_alloc_w, 0, sizeof yuv_alloc_w);
    memset(yuv_alloc_h, 0, sizeof yuv_alloc_h);
    memset(vao_on, 0, sizeof vao_on);
    memset(vao_backed, 0, sizeof vao_backed);
    memset(vao_elem, 0, sizeof vao_elem);
    cur_vao_g = 0; cur_array_buf = 0;
    memset(min_filter_val, 0, sizeof min_filter_val);
    cur_tex_unit_binding = 0;
    memset(uni_loc, 0, sizeof uni_loc); memset(uni_name, 0, sizeof uni_name);
    memset(attr_loc, 0, sizeof attr_loc); memset(attr_name, 0, sizeof attr_name);
    memset(jobj_kind, 0, sizeof jobj_kind);
    memset(jshader_type, 0, sizeof jshader_type);
    memset(jprog, 0, sizeof jprog); memset(juni_v, 0, sizeof juni_v);
    memset(jvao, 0, sizeof jvao); memset(jfbo, 0, sizeof jfbo);
    memset(&jg_view, 0, sizeof jg_view); memset(&jg_scis, 0, sizeof jg_scis);
    memset(&jg_ccol, 0, sizeof jg_ccol); memset(&jg_blend, 0, sizeof jg_blend);
    memset(&jg_beq, 0, sizeof jg_beq); memset(&jg_tgt, 0, sizeof jg_tgt);
    memset(jcap, 0, sizeof jcap);
    memset(junit_tex, 0, sizeof junit_tex);
    memset(junit_have, 0, sizeof junit_have);
    jcur_unit = jcur_tex = jcur_vao = jcur_abuf = jcur_fbo = jcur_prog = 0;
    jcur_prog_have = 0;
    p_glBindVertexArray(0);
    p_glBindBuffer(0x8892u, 0); p_glBindBuffer(0x8893u, 0);
    p_glUseProgram(0);
    p_glActiveTexture(0x84C0u);
    p_glBindTexture(0x0DE1u, 0);
    p_glBindFramebuffer(0x8D40u, fbo_screen);
}

/* Replay-side record validation.  The live ring's producer is trusted
 * (glbridge always emits self-consistent lengths), but a journal FILE can be
 * truncated or corrupted, and dispatch's handlers read embedded counts
 * without cross-checking them against len.  Every count check SUBTRACTS from
 * len (the minimum is established first), so nothing here can wrap. */
static int jgl_rec_ok(unsigned op, const unsigned char *pl, unsigned len)
{
    static const unsigned char need[PADGL_OP_MAX] = {
        [PADGL_VIEWPORT] = 16, [PADGL_CLEARCOLOR] = 16, [PADGL_CLEAR] = 4,
        [PADGL_ENABLE] = 4, [PADGL_DISABLE] = 4, [PADGL_BLENDFUNC] = 8,
        [PADGL_BLENDFUNCSEP] = 16, [PADGL_BLENDEQ] = 4, [PADGL_BLENDEQSEP] = 8,
        [PADGL_SCISSOR] = 16,
        [PADGL_GENTEX] = 4, [PADGL_BINDTEX] = 8, [PADGL_ACTIVETEX] = 4,
        [PADGL_TEXIMAGE] = 28, [PADGL_TEXSUBIMAGE] = 32,
        [PADGL_TEXCOMPRESSED] = 20, [PADGL_TEXPARAM] = 12, [PADGL_DELTEX] = 4,
        [PADGL_TEXCOMPRESSEDSUB] = 28,
        [PADGL_GENBUF] = 4, [PADGL_BINDBUF] = 8, [PADGL_BUFDATA] = 12,
        [PADGL_BUFSUBDATA] = 12, [PADGL_DELBUF] = 4,
        [PADGL_GENVAO] = 4, [PADGL_BINDVAO] = 4, [PADGL_VERTEXATTRIB] = 24,
        [PADGL_ENABLEATTRIB] = 4, [PADGL_DISABLEATTRIB] = 4,
        [PADGL_CREATESHADER] = 8, [PADGL_SHADERSOURCE] = 8,
        [PADGL_COMPILESHADER] = 4, [PADGL_CREATEPROGRAM] = 4,
        [PADGL_ATTACHSHADER] = 8, [PADGL_BINDATTRIBLOC] = 8,
        [PADGL_LINKPROGRAM] = 4, [PADGL_USEPROGRAM] = 4,
        [PADGL_UNIFORM] = 12, [PADGL_REGUNIFORM] = 8,
        [PADGL_GENFBO] = 4, [PADGL_BINDFBO] = 8, [PADGL_FBOTEX] = 20,
        [PADGL_DRAWARRAYS] = 12, [PADGL_DRAWELEMENTS] = 16,
        [PADGL_REGATTRIB] = 8, [PADGL_TEXDIRECT] = 24, [PADGL_TARGET] = 4,
    };
    const unsigned *u = (const unsigned *)pl;
    if (op >= PADGL_OP_MAX || len < need[op]) return 0;
    switch (op) {
    case PADGL_TEXIMAGE:      return u[6] <= len - 28;
    case PADGL_TEXSUBIMAGE:   return u[7] <= len - 32;
    case PADGL_TEXCOMPRESSED: return u[4] <= len - 20;
    case PADGL_TEXCOMPRESSEDSUB: return u[6] <= len - 28;
    case PADGL_BUFDATA:       return len == 12 || u[2] <= len - 12;
    case PADGL_BUFSUBDATA:    return u[2] <= len - 12;
    case PADGL_SHADERSOURCE:  return u[1] <= len - 8;
    case PADGL_TEXDIRECT:     return u[3] != PADGL_SRC_INLINE
                                  || u[5] <= len - 24;
    case PADGL_UNIFORM: {
        static const unsigned char ksz[] = { 4, 8, 12, 16, 4, 16, 64 };
        return u[2] <= PADGL_UM4FV && (unsigned)ksz[u[2]] <= len - 12;
    }
    }
    return 1;
}

static int jgl_replay(const char *path)
{
    FILE *f = fopen(path, "rb");
    unsigned char *buf; long n; unsigned long off = 16; long nrec = 0;
    unsigned magic; int err = 0;
    double t0 = now_s();
    if (!f) {
        fprintf(stderr, "[padglhost] journal replay: cannot open %s\n", path);
        return -1;
    }
    fseek(f, 0, SEEK_END); n = ftell(f); fseek(f, 0, SEEK_SET);
    buf = n >= 16 ? malloc((size_t)n) : 0;
    if (!buf || fread(buf, 1, (size_t)n, f) != (size_t)n) {
        fclose(f); free(buf);
        fprintf(stderr, "[padglhost] journal replay: cannot read %s\n", path);
        return -1;
    }
    fclose(f);
    memcpy(&magic, buf, 4);
    if (magic != 0x314c4a50u) {
        free(buf);
        fprintf(stderr, "[padglhost] journal replay: bad magic in %s - "
                "refusing, the world is untouched\n", path);
        return -1;
    }
    jgl_reset_world();
    while (off + 8 <= (unsigned long)n) {
        padgl_cmd c; unsigned long need;
        memcpy(&c, buf + off, 8);
        /* widen BEFORE the add: a garbled len near UINT_MAX wraps the
         * 32-bit sum to <= 8 and would slip past the bounds check */
        need = 8ul + (((unsigned long)c.len + 7ul) & ~7ul);
        if (c.op >= PADGL_OP_MAX || off + need > (unsigned long)n
            || !jgl_rec_ok(c.op, buf + off + 8, c.len)) {
            fprintf(stderr, "[padglhost] journal replay: truncated/garbled "
                    "at byte %lu - stopping, the world is PARTIAL\n", off);
            err = 1;
            break;
        }
        if (c.op != PADGL_SWAP && c.op != PADGL_DRAWARRAYS
            && c.op != PADGL_DRAWELEMENTS)
            dispatch(c.op, buf + off + 8, c.len);
        off += need; nrec++;
    }
    free(buf);
    fprintf(stderr, "[padglhost] GL world journal replayed: %ld commands in "
            "%.0f ms - the save's scene world is resident (err 0x%x)\n",
            nrec, (now_s() - t0) * 1000.0, p_glGetError());
    return err ? -1 : 0;
}

/* Whether a frame is half-built (any command since the last SWAP).  The
 * idle-site screenshot uses it: "ring drained" is not "frame boundary" -
 * the emulated guest interleaves game logic between GL calls, so the ring
 * is briefly empty mid-frame and a shot taken there is a partial picture. */
static unsigned char jgl_in_frame;

/* ---- PAD-2469: a steady picture stream for a video of the game ----
 *
 * clipcap.py writes `glstream.req` beside the ring: one line, "<fifo> <fps>",
 * and the game's speed after it when that is not 1 (PAD-2709, below).
 * While that file is there, the guest screen goes down the FIFO as raw RGBA,
 * bottom row first, at a CONSTANT rate: a still screen repeats its last frame,
 * so frame N is always N/fps seconds after the `t0` in `glstream.json`
 * (CLOCK_MONOTONIC). Taking the request away ends the stream.
 *
 * Two threads on purpose. The GL thread only reads the pixels back, once per
 * tick at most (gs_want). The writer owns the clock and the pipe, so an encoder
 * that falls behind costs repeated frames and never stalls the game. Three
 * buffers, swapped by pointer, so neither side copies or waits for the other.
 *
 * A GAME AT SPEED k (PAD-2709) is recorded at fps * k frames a real second, and
 * every real ms a picture spends on its way here is k ms of the video. So at
 * speed no picture is asked for: each one is read back and kept in a small ring
 * with the moment the game swapped it (PADGL_SWAP's stamp), and frame N is the
 * newest one swapped by t0 + N / (fps * k). It is written GS_BEHIND later, when
 * that picture has had time to come through. */
#define GS_RING   12
#define GS_BEHIND 0.060
static struct { unsigned char *px; double at; } gs_ring[GS_RING];
static int gs_first, gs_count;                  /* under gs_mu: the oldest, and how many */
static double gs_speed = 1, gs_swap_at;               /* gs_swap_at: this swap's stamp, 0 without one */
/* when the game drew the picture now shown, in now_s()'s time: *us*, its stamp (SWAP, PRESENTTEX), or 0 */
static void gs_stamp(const unsigned *us)
{
    gs_swap_at = 0;
    if (us) {
        double t = now_s();
        unsigned ago = (unsigned)(long long)(t * 1e6) - *us;
        if (ago < 1000000u) gs_swap_at = t - ago / 1e6;
    }
}
static long gs_full;                            /* pictures that found no room */
static pthread_mutex_t gs_mu = PTHREAD_MUTEX_INITIALIZER;
static pthread_t gs_thread;
static int gs_on, gs_stop, gs_want, gs_fresh, gs_have, gs_dead;
static int gs_w, gs_h, gs_fps;
static unsigned char *gs_back, *gs_mid, *gs_front;
static char gs_fifo[420], gs_json[560];
static double gs_read_us, gs_read_max;
static long gs_reads;

static void gs_info(double t0)
{
    char tmp[580];
    FILE *f;
    snprintf(tmp, sizeof tmp, "%s.tmp", gs_json);
    f = fopen(tmp, "w");
    if (!f) return;
    fprintf(f, "{\"w\": %d, \"h\": %d, \"fps\": %d, \"t0\": %.6f}\n",
            gs_w, gs_h, gs_fps, t0);
    fclose(f);
    chmod(tmp, 0666);
    rename(tmp, gs_json);
}

static int gs_stopping(void) { return __atomic_load_n(&gs_stop, __ATOMIC_ACQUIRE); }

/* At speed: move on to the newest picture swapped by `at`. True for a new one. */
static int gs_pick(double at)
{
    int moved = 0;
    pthread_mutex_lock(&gs_mu);
    while (gs_count > 1 && gs_ring[(gs_first + 1) % GS_RING].at <= at) {
        gs_first = (gs_first + 1) % GS_RING; gs_count--; moved = 1;
    }
    gs_front = gs_ring[gs_first].px;
    pthread_mutex_unlock(&gs_mu);
    return moved;
}

static void *gs_writer(void *arg)
{
    sigset_t no;
    int fd = -1;
    size_t size = (size_t)gs_w * gs_h * 4;
    long sent = 0, repeats = 0;
    double t0;
    const double rate = gs_fps * gs_speed, behind = gs_speed > 1 ? GS_BEHIND : 0.0;
    (void)arg;
    sigemptyset(&no);
    sigaddset(&no, SIGPIPE);                    /* a dead encoder is EPIPE, not a dead renderer */
    pthread_sigmask(SIG_BLOCK, &no, NULL);
    gs_info(0.0);                               /* the size, so the encoder can be started */
    while (!gs_stopping()) {                    /* non-blocking open: a stop must always get through */
        fd = open(gs_fifo, O_WRONLY | O_NONBLOCK);
        if (fd >= 0) break;
        usleep(20000);
    }
    if (fd < 0) goto out;
    fcntl(fd, F_SETFL, fcntl(fd, F_GETFL) & ~O_NONBLOCK);
    fcntl(fd, 1031 /* F_SETPIPE_SZ */, 1 << 20);
    t0 = now_s();
    gs_info(t0);
    while (!gs_stopping()) {
        double late = now_s() - t0 - behind;
        long due = late < 0 ? 0 : (long)(late * rate) + 1;
        int fresh;
        if (sent >= due) {
            double wait = t0 + behind + (double)sent / rate - now_s();
            if (wait > 0) usleep((useconds_t)(wait * 1e6) + 1);
            continue;
        }
        if (gs_speed > 1) fresh = gs_pick(t0 + (double)sent / rate);
        else {
            pthread_mutex_lock(&gs_mu);
            fresh = gs_fresh;
            if (fresh) {
                unsigned char *t = gs_front;
                gs_front = gs_mid; gs_mid = t;
                gs_fresh = 0;
            }
            pthread_mutex_unlock(&gs_mu);
            __atomic_store_n(&gs_want, 1, __ATOMIC_RELEASE);
        }
        if (!fresh) repeats++;
        {
            size_t at = 0;
            while (at < size) {
                ssize_t n = write(fd, gs_front + at, size - at);
                if (n < 0 && errno == EINTR) continue;
                if (n <= 0) {
                    fprintf(stderr, "[padglhost] stream: the encoder went away "
                            "(%s)\n", strerror(errno));
                    goto done;
                }
                at += (size_t)n;
            }
        }
        sent++;
    }
done:
    close(fd);
    fprintf(stderr, "[padglhost] stream: %ld frames at %d fps x%g (%ld repeated), "
            "%ld read back in %.2f ms each, worst %.2f ms, %ld without room\n", sent, gs_fps,
            gs_speed, repeats, gs_reads, gs_reads ? gs_read_us / gs_reads / 1000.0 : 0.0,
            gs_read_max / 1000.0, gs_full);
out:
    __atomic_store_n(&gs_dead, 1, __ATOMIC_RELEASE);
    return NULL;
}

/* The stream's size: the screen as it is DRAWN (PAD-2526's drw_w x drw_h), but
 * no more than 1920 across once that is bigger than the game's own. The video is
 * 1920x1080, and raw 4K would be 1 GB a second down the pipe. */
static void gs_size(int *w, int *h)
{
    int big = drw_w > drw_h ? drw_w : drw_h, most = fb_w > fb_h ? fb_w : fb_h;
    if (most < 1920) most = 1920;
    *w = drw_w; *h = drw_h;
    if (big > most && p_glBlitFramebuffer) {
        *w = (int)((double)drw_w * most / big / 2.0 + 0.5) * 2;
        *h = (int)((double)drw_h * most / big / 2.0 + 0.5) * 2;
    }
}

/* The drawn screen shrunk to to_w x to_h on the GPU, left bound for reading.
 * The caller puts the framebuffer bindings back; the scissor cuts a blit too,
 * so it is off for this one. */
#define GS_STREAM 0
#define GS_THUMB  1
#define GS_HIST   2
static void gs_shrink(int who, int to_w, int to_h)
{
    static unsigned fbos[3], texs[3];           /* one each: they differ in size */
    static int tws[3], ths[3];
    unsigned fbo = fbos[who], tex = texs[who];
    int cut = 0, was = 0;
    if (!fbo) { p_glGenFramebuffers(1, &fbo); fbos[who] = fbo; }
    p_glBindFramebuffer(0x8D40u, fbo);
    if (tws[who] != to_w || ths[who] != to_h) {
        p_glGetIntegerv(0x8069, &was);              /* TEXTURE_BINDING_2D */
        if (!tex) { p_glGenTextures(1, &tex); texs[who] = tex; }
        p_glBindTexture(0x0DE1, tex);
        p_glTexImage2D(0x0DE1, 0, 0x1908, to_w, to_h, 0, 0x1908, 0x1401, 0);
        p_glTexParameteri(0x0DE1, 0x2801, 0x2601);
        p_glTexParameteri(0x0DE1, 0x2800, 0x2601);
        p_glFramebufferTexture2D(0x8D40u, 0x8CE0, 0x0DE1, tex, 0);
        p_glBindTexture(0x0DE1, (unsigned)was);
        tws[who] = to_w; ths[who] = to_h;
    }
    p_glGetIntegerv(0x0C11, &cut);                  /* SCISSOR_TEST */
    if (cut) p_glDisable(0x0C11);
    p_glBindFramebuffer(0x8CA8, fbo_screen);
    p_glBlitFramebuffer(0, 0, drw_w, drw_h, 0, 0, to_w, to_h, 0x4000, 0x2601);
    if (cut) p_glEnable(0x0C11);
    p_glBindFramebuffer(0x8CA8, fbo);
}

/* GL thread: hand the finished screen over when the writer has asked for one. */
static void gs_frame(void)
{
    int prev = 0, prev_read = 0, w, h;
    double t, us;
    unsigned char *b;
    const int fast = gs_speed > 1;
    if (!gs_on || gs_stopping()) return;
    if (!fast && !__atomic_load_n(&gs_want, __ATOMIC_ACQUIRE)) return;
    gs_size(&w, &h);
    if (gs_w != w || gs_h != h) return;         /* resized under us: the last frame stands */
    t = now_s();
    if (fast) {                                 /* the slot after the newest is this thread's alone */
        int slot = -1;
        const double at = gs_swap_at > 0 ? gs_swap_at : t;
        int near = 0;
        pthread_mutex_lock(&gs_mu);
        if (gs_count < GS_RING) slot = (gs_first + gs_count) % GS_RING;
        if (gs_count >= 3)                      /* PAD-2803: a Spike 3 game draws up to twice what the video shows */
            near = at - gs_ring[(gs_first + gs_count - 1) % GS_RING].at < 0.6 / (gs_fps * gs_speed);
        pthread_mutex_unlock(&gs_mu);
        if (near) return;
        if (slot < 0) { gs_full++; return; }    /* the encoder is far behind */
        gs_ring[slot].at = at;
        gs_back = gs_ring[slot].px;
    }
    p_glGetIntegerv(0x8CA6, &prev);
    p_glGetIntegerv(0x8CAA, &prev_read);
    if (gs_w != drw_w || gs_h != drw_h) gs_shrink(GS_STREAM, gs_w, gs_h);
    else p_glBindFramebuffer(0x8D40u, fbo_screen);
    p_glReadPixels(0, 0, gs_w, gs_h, 0x1908, 0x1401, gs_back);
    p_glBindFramebuffer(0x8D40u, (unsigned)prev);
    p_glBindFramebuffer(0x8CA8, (unsigned)prev_read);
    us = (now_s() - t) * 1e6;
    gs_read_us += us; gs_reads++;
    if (us > gs_read_max) gs_read_max = us;
    pthread_mutex_lock(&gs_mu);
    if (fast) gs_count++;
    else {
        b = gs_mid; gs_mid = gs_back; gs_back = b;
        gs_fresh = 1;
    }
    pthread_mutex_unlock(&gs_mu);
    __atomic_store_n(&gs_want, 0, __ATOMIC_RELEASE);
    if (!gs_have) {
        gs_have = 1;
        if (pthread_create(&gs_thread, NULL, gs_writer, NULL)) {
            fprintf(stderr, "[padglhost] stream: no writer thread\n");
            gs_have = 0;
            gs_dead = 1;
        }
    }
}

static void gs_free(void)
{
    int i;
    if (gs_speed > 1) {
        for (i = 0; i < GS_RING; i++) { free(gs_ring[i].px); gs_ring[i].px = NULL; }
        gs_first = gs_count = 0;
    } else { free(gs_back); free(gs_mid); free(gs_front); }
    gs_back = gs_mid = gs_front = NULL;
}

static int gs_alloc(size_t size)
{
    int i, ok = 1;
    gs_back = gs_mid = gs_front = NULL;
    gs_first = gs_count = 0;
    if (gs_speed > 1) {
        for (i = 0; i < GS_RING; i++) ok &= !!(gs_ring[i].px = malloc(size));
    } else {
        gs_back = malloc(size); gs_mid = malloc(size); gs_front = malloc(size);
        ok = gs_back && gs_mid && gs_front;
    }
    if (!ok) gs_free();
    return ok;
}

static void gs_end(void)
{
    __atomic_store_n(&gs_stop, 1, __ATOMIC_RELEASE);
    if (gs_have) pthread_join(gs_thread, NULL);
    gs_free();
    gs_on = gs_have = gs_want = 0;
    unlink(gs_json);
}

/* Look at the request about ten times a second. `between` = no frame is half drawn. */
static void gs_poll(int between)
{
    static double next;
    static int spent;                           /* the encoder died: wait for the request to go */
    char req[560];
    double now = now_s();
    if (!jdir[0]) return;
    if (gs_on && !gs_have && between) gs_frame();   /* a screen that was already still */
    if (now < next) return;
    next = now + 0.1;
    snprintf(req, sizeof req, "%s/glstream.req", jdir);
    if (access(req, F_OK) != 0) {
        spent = 0;
        if (gs_on) gs_end();
        return;
    }
    if (gs_on) {
        if (__atomic_load_n(&gs_dead, __ATOMIC_ACQUIRE)) { gs_end(); spent = 1; }
        return;
    }
    if (!spent) {
        FILE *f = fopen(req, "r");
        int n;
        if (!f) return;
        gs_speed = 1;
        n = fscanf(f, "%419s %d %lf", gs_fifo, &gs_fps, &gs_speed);
        fclose(f);
        if (n < 2 || gs_fps < 1 || gs_fps > 120 || !(gs_speed >= 1 && gs_speed <= 8)) {
            fprintf(stderr, "[padglhost] stream: cannot read %s\n", req);
            spent = 1;
            return;
        }
        gs_size(&gs_w, &gs_h);
        if (!gs_alloc((size_t)gs_w * gs_h * 4)) { spent = 1; return; }
        snprintf(gs_json, sizeof gs_json, "%s/glstream.json", jdir);
        gs_stop = gs_dead = gs_have = gs_fresh = 0;
        gs_read_us = gs_read_max = 0; gs_reads = gs_full = 0;
        gs_want = gs_on = 1;
        fprintf(stderr, "[padglhost] stream: %dx%d at %d fps x%g to %s\n",
                gs_w, gs_h, gs_fps, gs_speed, gs_fifo);
    }
}

/* ---- SMALL PICTURES OF THE SCREEN (PAD-2723) -------------------------------
 *
 * One for a save state (glthumb.req -> glthumb.png), and one every half second
 * for the rewind (padhist.h). The GPU shrinks the screen to twice the size and
 * the rest is averaged here: one step from 1366 wide to 240 drops whole strokes
 * of the text. Neither may cost the game a frame, so the time is measured. */

/* The drawn screen `wide` across (or `wide` high, when it stands upright) into
 * px, RGBA, bottom row first. 0 when it cannot be done here. */
static int small_size(int wide, int *w, int *h)
{
    int big = drw_w > drw_h ? drw_w : drw_h;
    if (!p_glBlitFramebuffer || big < 2 * wide) return 0;
    *w = (int)((double)drw_w * wide / big / 2.0 + 0.5) * 2;
    *h = (int)((double)drw_h * wide / big / 2.0 + 0.5) * 2;
    return *w > 0 && *h > 0;
}

static int small_read(int who, int w, int h, unsigned char *px)
{
    static unsigned char *two;
    static size_t room;
    size_t need = (size_t)w * h * 16;
    int prev = 0, prev_read = 0, x, y, c;
    if (room < need) {
        free(two);
        two = malloc(need);
        room = two ? need : 0;
        if (!two) return 0;
    }
    p_glGetIntegerv(0x8CA6, &prev);
    p_glGetIntegerv(0x8CAA, &prev_read);
    gs_shrink(who, w * 2, h * 2);
    p_glReadPixels(0, 0, w * 2, h * 2, 0x1908, 0x1401, two);
    p_glBindFramebuffer(0x8D40u, (unsigned)prev);
    p_glBindFramebuffer(0x8CA8, (unsigned)prev_read);
    for (y = 0; y < h; y++) {
        const unsigned char *a = two + (size_t)y * w * 16, *b = a + (size_t)w * 8;
        for (x = 0; x < w; x++, a += 8, b += 8, px += 4) {
            for (c = 0; c < 3; c++) px[c] = (unsigned char)((a[c] + a[c + 4] + b[c] + b[c + 4] + 2) >> 2);
            px[3] = 255;
        }
    }
    return 1;
}

static void thumb_write(void)
{
    char out[560], tmp[560];
    unsigned char *px;
    int w, h;
    if (!small_size(320, &w, &h) || !(px = malloc((size_t)w * h * 4))) return;
    if (small_read(GS_THUMB, w, h, px)) {
        snprintf(tmp, sizeof tmp, "%s/glthumb.png.tmp", jdir);
        snprintf(out, sizeof out, "%s/glthumb.png", jdir);
        write_png(tmp, px, w, h);
        rename(tmp, out);
    }
    free(px);
}

static struct padhist *ph;
static unsigned char *ph_px;
static int ph_dead;
static size_t ph_bytes;

static void ph_open(void)
{
    char path[560];
    int w, h, fd;
    ph_dead = 1;                                /* one try: no room is no pictures */
    if (!jdir[0] || !small_size(PADHIST_WIDE, &w, &h)) return;
    ph_px = malloc((size_t)w * h * 4);
    if (!ph_px) return;
    snprintf(path, sizeof path, "%s/padhist", jdir);
    unlink(path);
    fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) return;
    ph_bytes = sizeof *ph + (size_t)PADHIST_CAP * w * h * 3;
    /* the blocks now, not at the first write: a full disk kills a process that
     * writes into a mapping with nothing behind it */
    if (posix_fallocate(fd, 0, (off_t)ph_bytes) == 0) {
        void *m = mmap(0, ph_bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
        if (m != MAP_FAILED) ph = m;
    }
    close(fd);
    if (!ph) { unlink(path); return; }
    ph->version = PADHIST_VER;
    ph->w = (unsigned)w; ph->h = (unsigned)h; ph->cap = PADHIST_CAP;
    __sync_synchronize();
    ph->magic = PADHIST_MAGIC;
    ph_dead = 0;
}

static void ph_end(void)
{
    char path[560];
    if (!jdir[0]) return;
    snprintf(path, sizeof path, "%s/padhist", jdir);
    unlink(path);
}

/* At a frame boundary: a rewind forgets the time it took back, and half a second
 * of play adds a picture. */
static void ph_poll(void)
{
    static double said, sum, worst;
    static long n;
    double t, at;
    unsigned head;
    int w, h, x, y;
    if (!swshm || !swshm->rw_on || swshm->paused || swshm->rw_busy) return;
    if (!ph) { if (ph_dead) return; ph_open(); if (!ph) return; }
    t = now_s();
    at = t * 1e3 - (double)swshm->paused_ms;
    head = ph->head;
    while (head && ph->head - head < PADHIST_CAP - 1
           && ph->stamp[(head - 1) % PADHIST_CAP] > at) head--;
    if (head != ph->head) {
        ph->cut_from = ph->head; ph->cut_to = head;
        __sync_synchronize();
        ph->head = head;
        __sync_synchronize();
        ph->cut_n++;
    }
    if (head && at - ph->stamp[(head - 1) % PADHIST_CAP] < PADHIST_EVERY) return;
    w = (int)ph->w; h = (int)ph->h;
    if (!small_read(GS_HIST, w, h, ph_px)) return;
    for (y = 0; y < h; y++) {
        unsigned char *to = (unsigned char *)(ph + 1)
            + ((size_t)(head % PADHIST_CAP) * h + y) * w * 3;
        const unsigned char *a = ph_px + (size_t)(h - 1 - y) * w * 4;
        for (x = 0; x < w; x++, a += 4, to += 3) { to[0] = a[0]; to[1] = a[1]; to[2] = a[2]; }
    }
    ph->stamp[head % PADHIST_CAP] = at;
    __sync_synchronize();
    ph->head = head + 1;
    at = (now_s() - t) * 1e3;
    sum += at; n++;
    if (at > worst) worst = at;
    if (t - said > 60.0) {
        if (said > 0)
            fprintf(stderr, "[padglhost] rewind pictures: %ld at %.2f ms each, worst %.2f ms\n",
                    n, sum / n, worst);
        said = t; sum = worst = 0; n = 0;
    }
}

/* ---- the rewind undo log's other half: marks, and the undo (PAD-2547) ---- */

static void ju_world_get(struct jworld *w)
{
    w->view = jg_view; w->scis = jg_scis; w->ccol = jg_ccol;
    w->blend = jg_blend; w->beq = jg_beq; w->tgt = jg_tgt;
    memcpy(w->cap, jcap, sizeof jcap);
    memcpy(w->unit_tex, junit_tex, sizeof junit_tex);
    memcpy(w->unit_have, junit_have, sizeof junit_have);
    w->unit = jcur_unit; w->tex = jcur_tex; w->vao = jcur_vao; w->abuf = jcur_abuf;
    w->fbo = jcur_fbo; w->prog = jcur_prog; w->prog_have = jcur_prog_have;
    w->dtex = cur_tex_unit_binding;
}

static void ju_world_put(const struct jworld *w)
{
    jg_view = w->view; jg_scis = w->scis; jg_ccol = w->ccol;
    jg_blend = w->blend; jg_beq = w->beq; jg_tgt = w->tgt;
    memcpy(jcap, w->cap, sizeof jcap);
    memcpy(junit_tex, w->unit_tex, sizeof junit_tex);
    memcpy(junit_have, w->unit_have, sizeof junit_have);
    jcur_unit = w->unit; jcur_tex = w->tex; jcur_vao = w->vao; jcur_abuf = w->abuf;
    jcur_fbo = w->fbo; jcur_prog = w->prog; jcur_prog_have = w->prog_have;
}

static void ju_take(unsigned id)
{
    struct jmark *m;
    if (ju_n && id <= ju_mark[ju_n - 1].id) ju_drop_all();   /* a new game */
    if (ju_n == JU_MARKS) {
        ju_free_mark(&ju_mark[0]);
        memmove(ju_mark, ju_mark + 1, sizeof ju_mark[0] * (JU_MARKS - 1));
        ju_n--;
    }
    m = &ju_mark[ju_n++];
    memset(m, 0, sizeof *m);
    m->id = id;
    ju_world_get(&m->w);
    ju_epoch++;
}

/* Is host object `o` waiting in a graveyard? take: get it out of there. */
static int ju_grave(int kind, unsigned o, int take)
{
    unsigned i, n = kind == JK_TEX ? TGRAVE_N : GRAVE_N;
    unsigned *obj = kind == JK_TEX ? grave_tex_obj : grave_buf_obj;
    int hit = 0;
    for (i = 0; o && i < n; i++)
        if (obj[i] == o) { hit = 1; if (take) obj[i] = 0; }
    return hit;
}

/* Object back to what the pre-image says. Returns 1 when the host object is gone
 * and has to be made again. */
static int ju_put_back(struct jpre *e)
{
    unsigned i = e->name, want = e->h.obj, cur;
    struct ju_host now; int again = 0, s;
    ju_host_get(e->kind, i, &now);
    cur = now.obj;
    switch (e->kind) {
    case JK_TEX:
        if (want && want != cur && !p_glIsTexture(want)) again = 1;
        if (cur && cur != want && !ju_grave(JK_TEX, cur, 0)) p_glDeleteTextures(1, &cur);
        ju_grave(JK_TEX, want, 1);
        jtex_reset(&jtex[i]); jtex[i] = *(struct jtex *)e->img;
        break;
    case JK_BUF:
        if (want && want != cur && !p_glIsBuffer(want)) again = 1;
        if (cur && cur != want && !ju_grave(JK_BUF, cur, 0)) p_glDeleteBuffers(1, &cur);
        ju_grave(JK_BUF, want, 1);
        jbuf_reset(&jbuf[i]); jbuf[i] = *(struct jbuf *)e->img;
        break;
    case JK_VAO:
        if (cur && cur != want) p_glDeleteVertexArrays(1, &cur);
        jvao[i] = *(struct jvao *)e->img;
        break;
    case JK_FBO: {
        struct jfbo *o = e->img;
        if (cur && cur != want) p_glDeleteFramebuffers(1, &cur);
        else if (cur) {
            p_glBindFramebuffer(0x8D40u, cur);
            for (s = 0; s < 4; s++)
                if (jfbo[i].have[s] && !o->have[s])
                    p_glFramebufferTexture2D(0x8D40u, jfbo[i].pl[s][1],
                                             jfbo[i].pl[s][2], 0, 0);
        }
        jfbo[i] = *o;
        break;
    }
    case JK_OBJ: {
        struct jobjrec *o = e->img;
        jobj_kind[i] = o->kind; jshader_type[i] = o->type;
        if (i < MAXPROG) jprog[i] = o->prog;
        break;
    }
    case JK_UNI: memcpy(juni_v[i], e->img, sizeof juni_v[0]); break;
    }
    free(e->img); e->img = 0;             /* its blobs live on in the journal */
    if (again) { memset(&e->h, 0, sizeof e->h); }
    if (e->kind != JK_UNI) ju_host_put(e->kind, i, &e->h);
    return again;
}

static int ju_undo(unsigned id)
{
    static unsigned char fbo_do[256], vao_do[1024];
    struct { struct jpre *e; unsigned char gen, mod, again; } *l = 0;
    int k, i, j, n = 0, cap = 0, again = 0, was = jgl_in_frame;
    unsigned v; char *mem = 0; size_t mlen = 0, at = 0;
    unsigned char now_cap[sizeof jcap]; FILE *f;
    double t0 = now_s();
    for (k = ju_n - 1; k >= 0 && ju_mark[k].id != id; k--) ;
    if (k < 0) return 0;
    f = open_memstream(&mem, &mlen);
    if (!f) return 0;
    /* One line per object: what it was at the mark (its OLDEST pre-image), and
     * whether that very object's content was written since. */
    ju_epoch++;
    for (i = k; i < ju_n; i++)
        for (j = 0; j < ju_mark[i].n; j++) {
            struct jpre *e = &ju_mark[i].p[j]; unsigned x;
            if (ju_stamp[e->kind][e->name] != ju_epoch) {
                if (n == cap) {
                    void *q = realloc(l, sizeof *l * (size_t)(cap = cap ? cap * 2 : 1024));
                    if (!q) { free(l); fclose(f); free(mem); ju_epoch++; return 0; }
                    l = q;
                }
                memset(&l[n], 0, sizeof *l);
                l[n].e = e;
                ju_stamp[e->kind][e->name] = ju_epoch;
                ju_idx[e->kind][e->name] = (unsigned)n++;
            }
            x = ju_idx[e->kind][e->name];
            if (!l[x].gen) l[x].mod |= e->mod;
            l[x].gen |= e->gen;
        }
    ju_quiet = 1;
    memset(fbo_do, 0, sizeof fbo_do); memset(vao_do, 0, sizeof vao_do);
    p_glBindVertexArray(0);
    for (i = 0; i < n; i++) {
        struct jpre *e = l[i].e;
        l[i].again = (unsigned char)ju_put_back(e);
        again += l[i].again;
        if (e->kind == JK_VAO) vao_do[e->name] = 1;
        if (e->kind == JK_FBO) fbo_do[e->name] = 1;
    }
    /* A new object has to be hung where the old one was. */
    if (again)
        for (i = 0; i < n; i++) {
            unsigned nm = l[i].e->name; int s;
            if (!l[i].again) continue;
            if (l[i].e->kind == JK_TEX) {
                for (v = 1; v < 256; v++)
                    for (s = 0; s < 4; s++)
                        if (jfbo[v].have[s] && jfbo[v].pl[s][3] == nm) fbo_do[v] = 1;
            } else
                for (v = 0; v < 1024; v++) {
                    if (jvao[v].elem == nm) vao_do[v] = 1;
                    for (s = 0; s < 16; s++)
                        if (jvao[v].at[s].have && jvao[v].at[s].buf == nm) vao_do[v] = 1;
                }
        }
    memcpy(now_cap, jcap, sizeof jcap);
    ju_world_put(&ju_mark[k].w);

    p_glActiveTexture(0x84C0u);
    for (i = 0; i < n; i++)
        if (l[i].e->kind == JK_BUF && jbuf[l[i].e->name].exists
            && (l[i].again || l[i].mod))
            jemit_buf(f, l[i].e->name, l[i].again);
    for (i = 0; i < n; i++)
        if (l[i].e->kind == JK_TEX && jtex[l[i].e->name].exists
            && map_tex[l[i].e->name] + l[i].again)
            jemit_tex(f, l[i].e->name, l[i].again ? 1 : l[i].mod ? 0 : -1);
    for (v = 0; v < 1024; v++) {
        if (!vao_do[v] || (v && !map_vao[v])) continue;
        p_glBindVertexArray(map_vao[v]);
        for (i = 0; i < 16; i++) p_glDisableVertexAttribArray((unsigned)i);
        p_glBindBuffer(0x8893u, 0);
        vao_on[v] = vao_backed[v] = 0; vao_elem[v] = 0;
        jemit_vao(f, v, 0);
    }
    for (v = 1; v < 256; v++)
        if (fbo_do[v] && jfbo[v].exists && map_fbo[v]) jemit_fbo(f, v, 0);
    for (i = 0; i < n; i++)
        if (l[i].e->kind == JK_UNI) jemit_uni(f, l[i].e->name);
    /* A switch nobody had touched at the mark was off. */
    {
        static unsigned char cp[sizeof jcap];
        memcpy(cp, now_cap, sizeof cp);
        for (i = 0; i < 24; i++) {
            unsigned c[1]; int used, o;
            memcpy(c, cp + (size_t)i * sizeof jcap[0], 4);
            o = cp[(size_t)i * sizeof jcap[0] + 4];
            used = cp[(size_t)i * sizeof jcap[0] + 5];
            for (j = 0; j < 24; j++) if (jcap[j].used && jcap[j].cap == c[0]) used = 0;
            if (used && o && c[0] != 0x0BD0u) jput(f, PADGL_DISABLE, c, 4, 0, 0);
        }
    }
    if (!jg_tgt.have && cur_tgt) { v = 0; jput(f, PADGL_TARGET, &v, 4, 0, 0); }
    jemit_tail(f);
    fclose(f);
    while (at + sizeof(padgl_cmd) <= mlen) {
        padgl_cmd *c = (padgl_cmd *)(mem + at);
        dispatch(c->op, (unsigned char *)(c + 1), c->len);
        at += sizeof *c + ((c->len + 7u) & ~7u);
    }
    free(mem);
    cur_tex_unit_binding = ju_mark[k].w.dtex;
    ju_quiet = 0; jgl_in_frame = was;
    while (ju_n > k + 1) ju_free_mark(&ju_mark[--ju_n]);
    ju_free_mark(&ju_mark[k]);
    ju_epoch++;
    fprintf(stderr, "[padglhost] rewind: %d objects put back (%d made again, %.1f MB) "
            "in %.0f ms\n", n, again, mlen / 1048576.0, (now_s() - t0) * 1000.0);
    free(l);
    return 1;
}

/* padrewind.c's requests, from the top of the ring loop. Returns 1 when the
 * counters moved and have to be read again. */
static int ju_poll(unsigned long long tail)
{
    int d = 0;
    if (!hdr->rw_host) hdr->rw_host = 1;    /* a loaded save's header may not know */
    if (hdr->rw_mark != hdr->rw_mark_ack && tail >= hdr->rw_mark_pos) {
        ju_take(hdr->rw_mark);
        __sync_synchronize();
        hdr->rw_mark_ack = hdr->rw_mark;
    }
    while (d < ju_n && ju_mark[d].id < hdr->rw_oldest) ju_free_mark(&ju_mark[d++]);
    if (d) { ju_n -= d; memmove(ju_mark, ju_mark + d, sizeof ju_mark[0] * (size_t)ju_n);
             if (!ju_n) ju_epoch++; }
    if (hdr->rw_undo == hdr->rw_undo_ack) return 0;
    /* The game is frozen: whatever is left in the ring is of a time that is
     * being undone, so it is dropped with it. */
    hdr->rw_undo_ok = (unsigned)ju_undo(hdr->rw_undo_mark);
    hdr->head = hdr->tail = hdr->rw_undo_head;
    hdr->frame_seq = hdr->frame_ack = hdr->rw_undo_frame;
    __sync_synchronize();
    hdr->rw_undo_ack = hdr->rw_undo;
    return 1;
}

/* The request files, polled beside the ring.  `idle` means the ring is
 * drained.  A REPLAY is only honoured then, because restorestate.sh issues
 * it with the guest DEAD (the drain finishes first by construction), and a
 * reset mid-stream of a LIVE guest would tear the world out from under it.
 * `quiet` means the ring has been idle a long while (a dead or parked
 * guest) - the one case a mid-frame flag must not block the shot forever.
 *
 * NO ring-counter preset happens here, deliberately.  An earlier version
 * preset head/tail to the save-time head so the restored guest's first
 * commands could not be dropped - but glbridge's reserve() re-reads
 * hdr->head fresh on every command, so a guest frozen OUTSIDE emit()
 * simply adopts the drained counters with zero loss and the preset bought
 * nothing; while a guest frozen INSIDE emit() republishes its own
 * (later) head absolutely, which lands AHEAD of any preset and silently
 * defeats the rewound-counters resync - the renderer then parses stale
 * ring bytes as commands, the exact crash class item 13 buried.  Leaving
 * the counters alone keeps both cases on the documented recovery. */
static void jgl_poll(int idle, int quiet)
{
    char req[560], out[560], tmp[560];
    if (!jdir[0]) return;
    gs_poll(!idle || !jgl_in_frame);
    snprintf(req, sizeof req, "%s/glshot.req", jdir);
    if (access(req, F_OK) == 0 && (!idle || !jgl_in_frame || quiet)) {
        /* The picture oracle: the guest screen FBO, on demand, as PNG.
         * PrintWindow and every X-side grabber failed against WSLg RAIL
         * windows; reading the pixels HERE is the one place they must
         * exist.  Save and restore the FBO binding - the guest's own
         * binding must survive the shot. */
        unsigned char *px = malloc((size_t)drw_w * drw_h * 4);
        int prev = 0;
        if (px) {
            p_glGetIntegerv(0x8CA6, &prev);
            snprintf(out, sizeof out, "%s/glshot.png", jdir);
            p_glBindFramebuffer(0x8D40u, fbo_screen);
            p_glFinish();
            p_glReadPixels(0, 0, drw_w, drw_h, 0x1908, 0x1401, px);
            p_glBindFramebuffer(0x8D40u, (unsigned)prev);
            write_png(out, px, drw_w, drw_h);
            free(px);
            fprintf(stderr, "[padglhost] wrote %s (on request)\n", out);
        }
        unlink(req);
    }
    snprintf(req, sizeof req, "%s/glthumb.req", jdir);
    if (access(req, F_OK) == 0 && (!idle || !jgl_in_frame || quiet)) {
        thumb_write();
        unlink(req);
    }
    if (!idle) ph_poll();
    snprintf(req, sizeof req, "%s/glstate.req", jdir);
    if (access(req, F_OK) == 0) {
        snprintf(tmp, sizeof tmp, "%s/glstate.bin.tmp", jdir);
        snprintf(out, sizeof out, "%s/glstate.bin", jdir);
        if (jgl_serialize(tmp) == 0) rename(tmp, out);
        else unlink(tmp);
        unlink(req);
    }
    if (!idle) return;
    snprintf(req, sizeof req, "%s/glreplay.req", jdir);
    if (access(req, F_OK) == 0) {
        int ok;
        /* CLAIM the request before the slow work: the req vanishing tells
         * restorestate.sh "the renderer has it", and the ok-file tells it
         * "the world is rebuilt".  Two signals, so its timeout can tell a
         * renderer that never looked from one that is mid-replay - the
         * latter must be WAITED for, not raced by criu restore. */
        unlink(req);
        snprintf(out, sizeof out, "%s/glreplay.bin", jdir);
        ok = jgl_replay(out) == 0;
        if (ph) ph->head = 0;           /* a load: the minute before it is another game's */
        if (ok) {
            snprintf(tmp, sizeof tmp, "%s/glreplay.ok", jdir);
            { FILE *okf = fopen(tmp, "w"); if (okf) fclose(okf); }
        }
        unlink(out);
    }
}

/* ---- THE PICTURE ORACLE, ALWAYS ON ----------------------------------------
 *
 * WHAT IT ANSWERS, AND WHY NOTHING ELSE COULD. A user reported a BLACK GAME
 * WINDOW on 2026-08-12 (PAD-63) and sent a log in which every instrument this
 * rig owns read healthy: the card mounted, the guest booted, the node bus went
 * quiet, auto-advance reached attract mode, ffmpeg decoded his clips, the guest
 * was handed 30.0 frames/s, and THIS process reported 40.9 fps with 28.4 video
 * uploads/s and a real 15.36 ms/f swap - so win_present() ran, the blit ran and
 * eglSwapBuffers was called for every one of 4210 frames. The log could not
 * distinguish the only two things it can be:
 *
 *   * the picture is BLACK WHERE IT IS DRAWN - the guest's draws are landing
 *     somewhere other than fbo_screen, or the frame really is empty. Then the
 *     window is innocent and a WSL restart is a waste of a session.
 *   * the picture is FINE HERE and is lost between eglSwapBuffers and the
 *     Windows desktop - WSLg's RAIL mirror, REMAINING item 38. Then the cure
 *     is the restart and nothing in the emulator needs touching.
 *
 * Those want opposite work, and the difference is one glReadPixels of the FBO
 * that every draw ends up in. The measurement already existed - present()'s
 * PADGL_DEBUG block below has read this exact percentage since item 27 - but it
 * was gated on an env var nobody sets, capped at frame 400 (~10 s in, while the
 * screen is legitimately still black during boot) and printed to a log the app
 * never showed. An oracle that only answers when you already knew to ask is not
 * an oracle.
 *
 * WHAT IT COSTS. The same readback the debug path below has always done, on one
 * frame in two to three hundred rather than one in forty: once every
 * PAD_GL_PICCHECK seconds, default 5. PAD_GL_PICCHECK=0 switches it off.
 *
 * WHAT IT PRINTS, AND WHY SO LITTLE. Four lines at most per run, all of them
 * starting `[padglhost] picture:` so watch.sh's event filter can carry them to
 * the app's log pane with one pattern: the first picture, a picture that goes
 * away, one that comes back, and the contradiction that names the fault outright
 * - video frames uploading into a screen that stays empty. A number every five
 * seconds would be noise; a state CHANGE is the whole content.
 *
 * ANY LIT PIXEL IS A PICTURE. The question is "is anything at all being drawn",
 * and one non-black pixel already answers it, so there is no threshold here to
 * get wrong. The COUNT goes in the line rather than a percentage, so a
 * one-pixel answer reads as the nonsense it would be instead of rounding to a
 * confident 0%. */
static double pic_every = 5.0;   /* PAD_GL_PICCHECK seconds; 0 = off        */
static double pic_next;          /* next check, in now_s() terms            */
static int    pic_lit;           /* the last answer                         */
static int    pic_ever;          /* have we ever had a picture              */
static int    pic_said;          /* the contradiction line, printed once    */

/* Non-black pixels in fbo_screen, or -1 if it could not be read.
 *
 * THE COUNT AND NOT A PERCENTAGE, because the caller's question is "is anything
 * lit at all" and a percentage answers it wrong: a dark scene with a small logo
 * in it rounds to 0% and would be reported as a black screen, which is the one
 * mistake this whole oracle exists to avoid making.
 *
 * SAVES AND RESTORES THE FBO BINDING, like jgl_poll's on-demand shot: this runs
 * in the middle of the guest's command stream and its binding must survive. */
static long fbo_nonblack_px(unsigned fbo, int w, int h)
{
    unsigned char *px;
    long i, n = (long)w * h, lit = 0;
    int prev = 0;
    if (n <= 0) return -1;
    px = malloc((size_t)n * 4);
    if (!px) return -1;
    p_glGetIntegerv(0x8CA6, &prev);          /* FRAMEBUFFER_BINDING */
    p_glBindFramebuffer(0x8D40, fbo);
    p_glFinish();
    p_glReadPixels(0, 0, w, h, 0x1908, 0x1401, px);         /* RGBA, UBYTE */
    p_glBindFramebuffer(0x8D40, (unsigned)prev);
    for (i = 0; i < n; i++)
        if (px[i*4] | px[i*4+1] | px[i*4+2]) lit++;
    free(px);
    return lit;
}

static long screen_nonblack_px(void)
{
    return fbo_nonblack_px(fbo_screen, drw_w, drw_h);
}

static void pic_check(void)
{
    double now;
    long lit, n = (long)drw_w * drw_h;
    if (pic_every <= 0.0) return;
    now = now_s();
    if (now < pic_next) return;
    pic_next = now + pic_every;
    lit = screen_nonblack_px();
    if (lit < 0) return;
    if (lit > 0) {
        if (!pic_ever)
            fprintf(stderr, "[padglhost] picture: FIRST at frame %ld "
                    "(%ld of %ld pixels are not black)\n", frames_done, lit, n);
        else if (!pic_lit)
            fprintf(stderr, "[padglhost] picture: back at frame %ld "
                    "(%ld of %ld pixels)\n", frames_done, lit, n);
        pic_ever = pic_lit = 1;
        return;
    }
    if (pic_lit) {
        pic_lit = 0;
        fprintf(stderr, "[padglhost] picture: GONE BLACK at frame %ld - the "
                "renderer is still drawing and what it draws is now empty, so "
                "this is the game, not the window\n", frames_done);
        return;
    }
    /* NO TIMEOUT HERE, ON PURPOSE. "Still black after N seconds" needs a number
     * that is right for every title's boot, and a boot legitimately IS black -
     * this user's reached its first clip 74 s in. The contradiction needs no
     * such number: video frames uploading into a screen with nothing in it
     * cannot be a slow boot whatever the clock says. */
    if (!pic_ever && !pic_said && vid_distinct > 0) {
        pic_said = 1;
        fprintf(stderr, "[padglhost] picture: STILL BLACK after %ld video "
                "frames - the game is drawing and the screen it draws into is "
                "empty, so a black window here is NOT WSLg's mirror\n",
                vid_distinct);
    }
}

/* ★ ITEM 44: the same oracle for the second display, keeping the exact
 * "picture:" prefix the app pane's awk filter matches, with "d2" inside the
 * line. Its contradiction gate cannot use vid_distinct (that counts every
 * channel), so it uses its own presented-frame count: 300 swaps of a scene
 * that stayed all-black is a statement about the scene, not the boot. */
static double pic2_next;
static int    pic2_lit, pic2_ever, pic2_said;

static void pic2_check(void)
{
    double now;
    long lit, n = (long)fb2_w * fb2_h;
    if (pic_every <= 0.0 || !fbo_screen2) return;
    now = now_s();
    if (now < pic2_next) return;
    pic2_next = now + pic_every;
    lit = fbo_nonblack_px(fbo_screen2, fb2_w, fb2_h);
    if (lit < 0) return;
    if (lit > 0) {
        if (!pic2_ever)
            fprintf(stderr, "[padglhost] picture: d2 FIRST at frame %ld "
                    "(%ld of %ld pixels are not black)\n",
                    frames2_done, lit, n);
        else if (!pic2_lit)
            fprintf(stderr, "[padglhost] picture: d2 back at frame %ld "
                    "(%ld of %ld pixels)\n", frames2_done, lit, n);
        pic2_ever = pic2_lit = 1;
        return;
    }
    if (pic2_lit) {
        pic2_lit = 0;
        fprintf(stderr, "[padglhost] picture: d2 GONE BLACK at frame %ld\n",
                frames2_done);
        return;
    }
    if (!pic2_ever && !pic2_said && frames2_done > 300) {
        pic2_said = 1;
        fprintf(stderr, "[padglhost] picture: d2 STILL BLACK after %ld "
                "presented frames - the game is composing this display's "
                "scene and the scene is empty\n", frames2_done);
    }
}

/* item 44's first sighting of a second display, shared by PADGL_TARGET
 * (Spike 2) and PADGL_PRESENTTEX's display word (Spike 3, PAD-1199): size
 * its render target and panel from the env, open its window, create the
 * target. Runs once; tgt2_disp says which display index holds the slot. */
static void disp2_setup(int d)
{
    tgt2_disp = d;
    fb2_w = fb_w; fb2_h = fb_h;
    {   /* BOTH or NEITHER, matching the guest's
         * fbGetDisplayGeometry exactly: with only one set, the
         * host would size the texture the game was never told
         * about, and the scene and its target would disagree on
         * one axis. */
        const char *ew = getenv("PAD_GL2_W");
        const char *eh = getenv("PAD_GL2_H");
        int w2 = ew ? atoi(ew) : 0, h2 = eh ? atoi(eh) : 0;
        if (w2 > 0 && h2 > 0) { fb2_w = w2; fb2_h = h2; }
    }
    {   /* THE PANEL, host side only - watch.sh reads it out of
         * the title's own framebuffer timing record. BOTH or
         * NEITHER for the same reason as above: one axis from the
         * panel and one from the render size is a shape neither
         * machine nor game ever has. Bounded because this is a
         * window size and a typo here is a window nobody can
         * find; out of range falls back to the render size. */
        const char *er = getenv("PAD_GL2_ROT");
        int r = er ? atoi(er) : 0;
        r = ((r % 360) + 360) % 360;
        win2_rot = (r % 90) ? 0 : r;   /* only quarter turns */
    }
    {
        const char *ew = getenv("PAD_GL2_WIN_W");
        const char *eh = getenv("PAD_GL2_WIN_H");
        int w2 = ew ? atoi(ew) : 0, h2 = eh ? atoi(eh) : 0;
        if (w2 >= 160 && h2 >= 120 && w2 <= 7680 && h2 <= 4320) {
            win2_want_w = w2; win2_want_h = h2;
        } else if (w2 || h2) {
            fprintf(stderr, "[padglhost] display %d: ignoring "
                    "PAD_GL2_WIN_%s=%dx%d - out of range; its "
                    "window opens at the render size\n",
                    d, (w2 && h2) ? "W/H" : "W or H", w2, h2);
        }
    }
    fprintf(stderr, "[padglhost] display %d targeted by the "
            "guest; routing it to its own %dx%d texture and "
            "window\n", d, fb2_w, fb2_h);
    if (win2_want_w > 0)
        fprintf(stderr, "[padglhost] display %d: its panel is "
                "%dx%d, so the window opens at that and the "
                "%dx%d render is scaled into it\n",
                d, win2_want_w, win2_want_h, fb2_w, fb2_h);
    win2_open(d);
    if (!tgt2_create() && win2_on) {
        /* Window up, render target failed: hide the window
         * rather than let it swap a texture nothing can ever
         * render into (the review's finding - undefined
         * contents, oracle silent). The unmap makes the degrade
         * VISIBLE on the desktop as well as in the log. */
        fprintf(stderr, "[padglhost] display %d: render target "
                "failed, hiding its window; its feed decodes "
                "but is not presented\n", d);
        XUnmapWindow(xdpy, xwin2);
        XFlush(xdpy);
        win2_on = 0;
    }
}

/* PAD-1199: what display 2 shows, for a headless run (PAD_GL_DUMP), on the
 * same schedule as the main screen's frames - ONE file, display2.png,
 * overwritten, so it never grows a run's frames dir and never reads as a
 * main-screen frame_*.png to the tools that walk those. */
static void dump2(void)
{
    static long dumped2;
    unsigned char *px;
    char path[600];
    int prev = 0;
    if (!dump_dir || !fbo_screen2 || fb2_w <= 0 || fb2_h <= 0) return;
    if (frames2_done % dump_every) return;
    if (dumped2 >= dump_max) return;
    px = malloc((size_t)fb2_w * fb2_h * 4);
    if (!px) return;
    dumped2++;
    p_glGetIntegerv(0x8CA6, &prev);
    p_glBindFramebuffer(0x8D40, fbo_screen2);
    p_glReadPixels(0, 0, fb2_w, fb2_h, 0x1908, 0x1401, px);
    p_glBindFramebuffer(0x8D40, (unsigned)prev);
    snprintf(path, sizeof path, "%s/display2.png", dump_dir);
    write_png(path, px, fb2_w, fb2_h);
    free(px);
    if (dumped2 == 1)
        fprintf(stderr, "[padglhost] display 2: writing %s\n", path);
}

static void present2(void)
{
    frames2_done++;
    win2_present();
    pic2_check();
    dump2();
}

static void present(void)
{
    frames_done++;
    /* item 43: the live sequence-dump trigger - see seq_trigger_armed. One
     * access() per frame; the touch aims the PADGL_DEBUG=3 window at the NEXT
     * frame, whatever the env said at start. */
    if (access("/tmp/padgl_dumpseq", F_OK) == 0) {
        unlink("/tmp/padgl_dumpseq");
        seq_from = frames_done + 1;
        seq_to = frames_done + 2;
        seq_trigger_armed = 1;
        fprintf(stderr, "[padglhost] sequence dump armed for frame %ld\n",
                seq_from);
    }
    /* Straight after the frame counter and BEFORE every early return below.
     * The dump path bails out on !dump_dir, on dump_every and on dump_max, so
     * anything placed further down would render only every Nth frame and then
     * stop forever - which for a live window means a picture that freezes. */
    gs_frame();                 /* PAD-2469: before the window has a say in it */
    win_present();
    /* AFTER the present, so what is measured is the frame that just went to the
     * window rather than one being built. See the oracle's header. */
    pic_check();
    /* "the draws arrived with correct state" and "the target has pixels in it"
     * are separate claims. Check the second directly. */
    if (dbg && frames_done <= 400 && (frames_done % 40) == 0) {
        unsigned char *px = malloc((size_t)drw_w * drw_h * 4);
        if (px) {
            long i, n = (long)drw_w * drw_h, lit = 0;
            p_glBindFramebuffer(0x8D40, fbo_screen);
            p_glFinish();
            p_glReadPixels(0, 0, drw_w, drw_h, 0x1908, 0x1401, px);
            for (i = 0; i < n; i++)
                if (px[i*4] | px[i*4+1] | px[i*4+2]) lit++;
            fprintf(stderr, "[padglhost] frame %ld: screen fbo %ld%% non-black (err 0x%x)\n",
                    frames_done, n ? lit * 100 / n : 0, p_glGetError());
            free(px);
        }
    }
    if (!dump_dir) return;
    /* A NEW VIDEO SIZE FORCES A BURST OF FRAMES, whatever the schedule says.
     *
     * Item 6's TV inset is up for a few seconds, once, in a scene that took
     * about twenty scripted attempts to reach. A dump every N frames can miss
     * that window entirely, and missing it costs a whole run - so the moment a
     * size the run has never seen starts uploading, grab the next few screens
     * unconditionally. It costs nothing on a run where no new size appears. */
    if (vid_burst > 0) { vid_burst--; goto do_dump; }
    if (frames_done % dump_every) return;
    if (dumped >= dump_max) return;
do_dump:;
    dumped++;
    {
        /* PAD-2532: on Spike 3 the rig reads these to know what is on the
         * screen (s3press.py, by position), several a second: they keep the
         * game's own size however big it is drawn. */
        int own = scale_targets && drw_scale > 1.0 && p_glBlitFramebuffer;
        int w = own ? fb_w : drw_w, h = own ? fb_h : drw_h;
        unsigned char *px = malloc((size_t)w * h * 4);
        char path[600];
        if (!px) return;
        if (own) {
            int draw = 0, rd = 0;
            p_glGetIntegerv(0x8CA6, &draw); p_glGetIntegerv(0x8CAA, &rd);
            gs_shrink(GS_STREAM, w, h);
            p_glReadPixels(0, 0, w, h, 0x1908, 0x1401, px);
            p_glBindFramebuffer(0x8D40u, (unsigned)draw);
            p_glBindFramebuffer(0x8CA8, (unsigned)rd);
        } else {
            p_glBindFramebuffer(0x8D40, fbo_screen);
            p_glReadPixels(0, 0, w, h, 0x1908, 0x1401, px);
        }
        snprintf(path, sizeof path, "%s/frame_%04ld.png", dump_dir, frames_done);
        write_png(path, px, w, h);
        free(px);
        fprintf(stderr, "[padglhost] wrote %s\n", path);
    }
}

static void check_shader(unsigned real, unsigned guest)
{
    int ok = 0;
    p_glGetShaderiv(real, 0x8B81, &ok);
    if (!ok) {
        char log[2048];
        p_glGetShaderInfoLog(real, sizeof log, 0, log);
        fprintf(stderr, "[padglhost] shader %u FAILED to compile:\n%s\n", guest, log);
    }
}

/* Op histogram + first-draw detail. A bridge that runs at full speed while
 * drawing nothing is exactly the failure mode worth being able to localise:
 * either the draws never arrive, or they arrive and the state is wrong. */
static long op_count[PADGL_OP_MAX];

static void dump_op_histogram(void)
{
    static const char *nm[PADGL_OP_MAX] = {0};
    int i;
    nm[PADGL_SWAP]="SWAP"; nm[PADGL_CLEAR]="CLEAR"; nm[PADGL_VIEWPORT]="VIEWPORT";
    nm[PADGL_TEXIMAGE]="TEXIMAGE"; nm[PADGL_BUFDATA]="BUFDATA";
    nm[PADGL_DRAWARRAYS]="DRAWARRAYS"; nm[PADGL_DRAWELEMENTS]="DRAWELEMENTS";
    nm[PADGL_USEPROGRAM]="USEPROGRAM"; nm[PADGL_LINKPROGRAM]="LINKPROGRAM";
    nm[PADGL_UNIFORM]="UNIFORM"; nm[PADGL_REGUNIFORM]="REGUNIFORM";
    nm[PADGL_BINDFBO]="BINDFBO"; nm[PADGL_BINDTEX]="BINDTEX";
    nm[PADGL_VERTEXATTRIB]="VERTEXATTRIB"; nm[PADGL_ENABLEATTRIB]="ENABLEATTRIB";
    nm[PADGL_BINDVAO]="BINDVAO"; nm[PADGL_COMPILESHADER]="COMPILESHADER";
    nm[PADGL_TEXDIRECT]="TEXDIRECT"; nm[PADGL_PRESENTTEX]="PRESENTTEX";
    fprintf(stderr, "[padglhost] ops:");
    for (i = 0; i < PADGL_OP_MAX; i++)
        if (op_count[i]) fprintf(stderr, " %s=%ld", nm[i] ? nm[i] : "?", op_count[i]);
    fprintf(stderr, "\n");
    /* TEXDIRECT is the video path. Report the drops separately: a climbing
     * TEXDIRECT with a climbing dropped count is not video, it is video being
     * thrown away, and the two look identical in the histogram above. */
    if (vid_texdirect || vid_dropped)
        fprintf(stderr, "[padglhost] video frames uploaded=%ld dropped=%ld\n",
                vid_texdirect, vid_dropped);
    vid_geom_dump();
}

/* PAD_GL_DRAWLOG=1 - what rectangle the game actually DREW.
 *
 * Item 43: a turtles service-menu page draws its backdrop video in a
 * full-width band of 1360x340 on a 1360x768 surface - EXACTLY 4:1, centred to
 * within a pixel - with the menu text missing. Item 42's PAD_GL_VPLOG settled
 * that the guest sets ONE viewport, 0,0 1360x768, and only ever scissors
 * "off", so nothing is CLIPPING the picture and the band has to be drawn
 * geometry. vp_say cannot go further by construction: a viewport says where
 * drawing is ALLOWED to land and says nothing about where it went.
 *
 * The band is also not this renderer's letterbox. win_present() draws one quad
 * of the whole framebuffer, so it cannot produce a band INSIDE the picture -
 * and the measured band sits centred within a content area that matches the
 * full framebuffer exactly. Whatever makes it is on the guest's side of the
 * ring, which is what this prints.
 *
 * Two ways a full-surface quad becomes a band, and they need telling apart:
 * the VERTICES shrank, or a TRANSFORM squashed them. So this prints both - the
 * bounding box of the position attribute, and the bound program's mat4/vec4
 * uniforms, which is where a 2D scale or offset is passed. A quad that reads
 * -1..1 in y under a uniform with sy 0.44 is a different bug from one whose
 * vertices arrive at +-0.44 already.
 *
 * It costs no new plumbing: the vertex data, the attribute layout and the
 * latest uniform values are all mirrored already, for the save-state journal
 * (jvao / jbuf / juni_v). This only reads them.
 *
 * DEDUPED on (program, fbo, count, rounded box) for vp_say's reason - these
 * are per-frame calls, and an undeduped log at 50 fps buries the run in its
 * own noise. A screen that starts drawing a band says so in one new line.
 * PAD_GL_DRAWLOG_MAX caps the lines outright (default 200).
 */
static int drawlog = -1;
static int drawlog_said, drawlog_cap = 200;
static struct { unsigned prog, count, fbo; int bx[4]; } dl_seen[96];
static int dl_seen_n;

static float dl_f(const unsigned char *p)
{
    float f;
    memcpy(&f, p, sizeof f);      /* the mirror is malloc'd, offsets are the
                                   * guest's: do not assume alignment */
    return f;
}

/* Name of the attribute bound to location `loc` in guest program `g`, if the
 * guest registered one by name. "" is normal, not a fault: a shader that fixed
 * its locations with a layout qualifier never sends a REGATTRIB. */
static const char *dl_attr_name(unsigned g, int loc)
{
    int k;
    if (g >= MAXPROG) return "";
    for (k = 0; k < PADGL_ATTR_PER_PROG; k++)
        if (attr_loc[g][k] == loc && attr_name[g][k][0]) return attr_name[g][k];
    return "";
}

/* idx_data == 0 is DRAWARRAYS (vertex i is first+i); otherwise the indices are
 * read from the mirrored element buffer, so an indexed quad reports the same
 * box a direct one would. */
static void draw_say(unsigned count, unsigned first,
                     const unsigned char *idx_data, unsigned idx_size,
                     unsigned idx_type, unsigned idx_off)
{
    const struct jvattr *a = 0;
    const struct jbuf *b;
    unsigned stride, off, i, n, comps, isz;
    int loc = -1, k, j;
    float x0 = 0, x1 = 0, y0 = 0, y1 = 0;
    int box[4];
    const char *nm;

    if (drawlog < 0) {
        const char *e = getenv("PAD_GL_DRAWLOG");
        drawlog = e && e[0] != '0';
        if ((e = getenv("PAD_GL_DRAWLOG_MAX")) && atoi(e) > 0)
            drawlog_cap = atoi(e);
    }
    if (!drawlog || drawlog_said >= drawlog_cap || jcur_vao >= 1024) return;

    /* The position attribute is the lowest ENABLED float attribute with a
     * mirrored buffer behind it. Lowest rather than location 0 on purpose: a
     * shader that fixed its own locations need not put position at 0. */
    for (k = 0; k < 16; k++) {
        const struct jvattr *c = &jvao[jcur_vao].at[k];
        if (!c->have || !c->on) continue;
        if (c->pl[2] != 0x1406u) continue;          /* GL_FLOAT only         */
        if (c->pl[1] < 2) continue;                 /* need an x and a y     */
        if (c->buf >= MAXNAME || !jbuf[c->buf].data) continue;
        a = c; loc = k; break;
    }
    if (!a) return;

    b = &jbuf[a->buf];
    comps  = a->pl[1];
    stride = a->pl[4] ? a->pl[4] : comps * 4u;
    off    = a->pl[5];
    isz    = idx_type == 0x1401u ? 1u : idx_type == 0x1405u ? 4u : 2u;
    n = count > 4096u ? 4096u : count;
    if (!n) return;

    for (i = 0; i < n; i++) {
        unsigned vert, o;
        float x, y;
        if (idx_data) {
            unsigned io = idx_off + isz * i;
            if (io + isz > idx_size) return;        /* short: say nothing    */
            if (isz == 1) vert = idx_data[io];
            else if (isz == 2) { unsigned short s;
                                 memcpy(&s, idx_data + io, 2); vert = s; }
            else { unsigned v; memcpy(&v, idx_data + io, 4); vert = v; }
        } else {
            vert = first + i;
        }
        o = off + stride * vert;
        if (o + 8u > b->size) return;               /* short: say nothing    */
        x = dl_f(b->data + o);
        y = dl_f(b->data + o + 4);
        if (!i) {
            x0 = x1 = x;
            y0 = y1 = y;
        } else {
            if (x < x0) x0 = x;
            if (x > x1) x1 = x;
            if (y < y0) y0 = y;
            if (y > y1) y1 = y;
        }
    }

    box[0] = (int)(x0 * 100.f); box[1] = (int)(y0 * 100.f);
    box[2] = (int)(x1 * 100.f); box[3] = (int)(y1 * 100.f);
    for (j = 0; j < dl_seen_n; j++)
        if (dl_seen[j].prog == jcur_prog && dl_seen[j].count == count
                && dl_seen[j].fbo == jcur_fbo
                && dl_seen[j].bx[0] == box[0] && dl_seen[j].bx[1] == box[1]
                && dl_seen[j].bx[2] == box[2] && dl_seen[j].bx[3] == box[3])
            return;
    if (dl_seen_n < (int)(sizeof dl_seen / sizeof dl_seen[0])) {
        dl_seen[dl_seen_n].prog  = jcur_prog;
        dl_seen[dl_seen_n].count = count;
        dl_seen[dl_seen_n].fbo   = jcur_fbo;
        memcpy(dl_seen[dl_seen_n].bx, box, sizeof box);
        dl_seen_n++;
    }
    drawlog_said++;

    nm = dl_attr_name(jcur_prog, loc);
    fprintf(stderr, "[gl] draw prog=%u fbo=%u n=%u %s attr%d%s%s "
                    "x %.3f..%.3f y %.3f..%.3f  (w %.3f h %.3f  h/w %.4f)"
                    "  frame %ld\n",
            jcur_prog, jcur_fbo, count, idx_data ? "elem" : "arr", loc,
            nm[0] ? " " : "", nm, x0, x1, y0, y1,
            x1 - x0, y1 - y0,
            (x1 - x0) != 0.f ? (y1 - y0) / (x1 - x0) : 0.f, frames_done);

    /* The transform half. Without it a squashed quad and a squashing matrix
     * print the same first line, which is the whole distinction this exists
     * to make. */
    if (jcur_prog < MAXPROG) {
        unsigned s;
        for (s = 0; s < MAXUNI; s++) {
            const unsigned char *p = juni_v[jcur_prog][s].pl;
            unsigned kind, ln = juni_v[jcur_prog][s].len;
            if (!juni_v[jcur_prog][s].have || ln < 12) continue;
            kind = ((const unsigned *)p)[2];
            if (kind == PADGL_UM4FV && ln >= 12 + 64)
                fprintf(stderr, "[gl]      u '%s' mat4  sx %.4f sy %.4f  "
                                "tx %.4f ty %.4f\n",
                        uni_name[jcur_prog][s], dl_f(p + 12),
                        dl_f(p + 12 + 5 * 4), dl_f(p + 12 + 12 * 4),
                        dl_f(p + 12 + 13 * 4));
            else if ((kind == PADGL_U4F || kind == PADGL_U4FV) && ln >= 12 + 16)
                fprintf(stderr, "[gl]      u '%s' vec4  %.4f %.4f %.4f %.4f\n",
                        uni_name[jcur_prog][s], dl_f(p + 12), dl_f(p + 16),
                        dl_f(p + 20), dl_f(p + 24));
        }
    }
}

/* ---- PAD-358: I420 -> RGBA ON THE GPU ------------------------------------
 *
 * Merlin1896's point 3 on PAD-357: the CPU path converts every 1360x768 video
 * frame to RGBA (i420_to_rgba, ~5 ms on an i5-3570K) and then uploads 4.2 MB,
 * which on Mesa d3d12 is a memcpy into a GPU-mapped upload buffer - the cost
 * PAD-357 measured at ~190 ms a frame before its GLIBC_TUNABLES fix. Uploading
 * the three planes as they are is 1.6 MB, and the conversion becomes one
 * full-frame draw.
 *
 * The game samples the direct texture through ITS OWN shaders, which expect
 * RGBA, so the planes are not what the game binds: they go into three private
 * R8 textures and a private FBO renders I420_GPU_FS INTO the game's texture.
 * The game's texture ends up holding exactly the bytes the CPU path would have
 * uploaded (see i420.h), with no shader of the game's touched.
 *
 * Everything the pass changes is the GUEST's state, mid-stream, so it is all
 * read back first and put back after - the win_present() discipline, plus the
 * things a conversion pass can trip over that a present cannot: the
 * pixel-unpack state (alignment 1 for a 260-wide chroma row), a sampler object
 * on the units borrowed for the planes, and the colour write mask.
 *
 * The CPU path stays, and is used when:
 *   - PAD_VID_CPUCONV=1 (the A/B switch, same convention as every guard here);
 *   - a debug tap needs the RGBA bytes on the CPU (PAD_VID_TESTPAT,
 *     PAD_VID_SNAP, PADGL_DEBUG's lit count) - they read the converted frame;
 *   - the frame has an odd width or height (truncated chroma planes);
 *   - the pass failed to build or its FBO is incomplete - said once, and the
 *     run carries on converting on the CPU.
 * Jaws LE's plain GL_RGBA direct surfaces never come here at all. */
static int yuv_build(void)
{
    int ok = 0, i, prev_tex = 0, prev_prog = 0;
    if (yuv_state) return yuv_state > 0;
    yuv_state = -1;
    yuv_prog = p_glCreateProgram();
    p_glAttachShader(yuv_prog, blit_shader(0x8B31, I420_GPU_VS));
    p_glAttachShader(yuv_prog, blit_shader(0x8B30, I420_GPU_FS));
    p_glLinkProgram(yuv_prog);
    p_glGetProgramiv(yuv_prog, 0x8B82, &ok);                 /* LINK_STATUS */
    if (!ok) {
        fprintf(stderr, "[padglhost] GPU video conversion: program link "
                "FAILED - converting on the CPU\n");
        return 0;
    }
    p_glGetIntegerv(0x8B8D, &prev_prog);
    p_glUseProgram(yuv_prog);
    p_glUniform1i(p_glGetUniformLocation(yuv_prog, "u_y"), 0);
    p_glUniform1i(p_glGetUniformLocation(yuv_prog, "u_u"), 1);
    p_glUniform1i(p_glGetUniformLocation(yuv_prog, "u_v"), 2);
    p_glUseProgram((unsigned)prev_prog);
    p_glGenVertexArrays(1, &yuv_vao);
    p_glGenFramebuffers(1, &yuv_fbo);
    p_glGenTextures(3, yuv_tex);
    p_glGetIntegerv(0x8069, &prev_tex);                       /* TEXTURE_BINDING_2D */
    for (i = 0; i < 3; i++) {
        p_glBindTexture(0x0DE1, yuv_tex[i]);
        /* texelFetch ignores filtering but NOT completeness: a texture whose
         * MIN_FILTER still wants mipmaps fetches zero. */
        p_glTexParameteri(0x0DE1, 0x2801, 0x2600);           /* MIN NEAREST */
        p_glTexParameteri(0x0DE1, 0x2800, 0x2600);           /* MAG NEAREST */
        p_glTexParameteri(0x0DE1, 0x2802, 0x812F);
        p_glTexParameteri(0x0DE1, 0x2803, 0x812F);
    }
    p_glBindTexture(0x0DE1, (unsigned)prev_tex);
    yuv_state = 1;
    fprintf(stderr, "[padglhost] GPU video conversion ready: I420 frames "
            "upload as three planes and convert in a shader "
            "(PAD_VID_CPUCONV=1 converts on the CPU instead)\n");
    return 1;
}

/* Converts the I420 frame at `yuv` into the texture bound on the ACTIVE unit
 * (the guest's direct texture, guest name g). Returns 1 when the texture holds
 * the frame; 0 leaves the guest's state as it was and the caller converts on
 * the CPU. */
static int yuv_to_bound_tex(const unsigned char *yuv, unsigned w, unsigned h, unsigned g)
{
    int act = 0, target = 0, prog = 0, dfbo = 0, rfbo = 0, vao = 0;
    int vp[4] = {0, 0, 0, 0}, cmask[4] = {1, 1, 1, 1};
    int blend = 0, depth = 0, scis = 0, cull = 0, stencil = 0, discard = 0;
    int align = 4, rowlen = 0, skipr = 0, skipp = 0, pbo = 0;
    int unit_tex[3], unit_smp[3], i;
    unsigned pw[3], ph[3], st;
    const unsigned char *plane[3];

    if (!yuv_build()) return 0;
    p_glGetIntegerv(0x84E0, &act);                    /* ACTIVE_TEXTURE      */
    p_glGetIntegerv(0x8069, &target);                 /* its TEXTURE_2D      */
    if (!target) return 0;

    pw[0] = w; ph[0] = h; pw[1] = pw[2] = w / 2; ph[1] = ph[2] = h / 2;
    plane[0] = yuv;
    plane[1] = yuv + (unsigned long)w * h;
    plane[2] = plane[1] + (unsigned long)(w / 2) * (h / 2);

    /* -- save -- */
    p_glGetIntegerv(0x8B8D, &prog);                   /* CURRENT_PROGRAM     */
    p_glGetIntegerv(0x8CA6, &dfbo);                   /* DRAW_FRAMEBUFFER    */
    p_glGetIntegerv(0x8CAA, &rfbo);                   /* READ_FRAMEBUFFER    */
    p_glGetIntegerv(0x85B5, &vao);                    /* VERTEX_ARRAY        */
    p_glGetIntegerv(0x0BA2, vp);                      /* VIEWPORT            */
    p_glGetIntegerv(0x0BE2, &blend);
    p_glGetIntegerv(0x0B71, &depth);
    p_glGetIntegerv(0x0C11, &scis);
    p_glGetIntegerv(0x0B44, &cull);
    p_glGetIntegerv(0x0B90, &stencil);
    p_glGetIntegerv(0x8C89, &discard);                /* RASTERIZER_DISCARD  */
    p_glGetIntegerv(0x0C23, cmask);                   /* COLOR_WRITEMASK     */
    p_glGetIntegerv(0x0CF5, &align);                  /* UNPACK_ALIGNMENT    */
    p_glGetIntegerv(0x0CF2, &rowlen);                 /* UNPACK_ROW_LENGTH   */
    p_glGetIntegerv(0x0CF3, &skipr);                  /* UNPACK_SKIP_ROWS    */
    p_glGetIntegerv(0x0CF4, &skipp);                  /* UNPACK_SKIP_PIXELS  */
    p_glGetIntegerv(0x88EF, &pbo);                    /* PIXEL_UNPACK_BUFFER */
    for (i = 0; i < 3; i++) {
        p_glActiveTexture(0x84C0 + i);
        unit_tex[i] = unit_smp[i] = 0;
        p_glGetIntegerv(0x8069, &unit_tex[i]);
        p_glGetIntegerv(0x8919, &unit_smp[i]);        /* SAMPLER_BINDING     */
    }

    /* -- the target's storage, only when its size is new -- */
    p_glActiveTexture((unsigned)act);
    if (yuv_alloc_w[g & (MAXNAME-1)] != w || yuv_alloc_h[g & (MAXNAME-1)] != h) {
        p_glTexImage2D(0x0DE1, 0, 0x1908, (int)w, (int)h, 0, 0x1908, 0x1401, 0);
        yuv_alloc_w[g & (MAXNAME-1)] = (unsigned short)w;
        yuv_alloc_h[g & (MAXNAME-1)] = (unsigned short)h;
    }

    /* -- the planes -- */
    if (pbo) p_glBindBuffer(0x88EF, 0);
    p_glPixelStorei(0x0CF5, 1);
    if (rowlen) p_glPixelStorei(0x0CF2, 0);
    if (skipr)  p_glPixelStorei(0x0CF3, 0);
    if (skipp)  p_glPixelStorei(0x0CF4, 0);
    for (i = 0; i < 3; i++) {
        p_glActiveTexture(0x84C0 + i);
        p_glBindTexture(0x0DE1, yuv_tex[i]);
        if (unit_smp[i]) p_glBindSampler((unsigned)i, 0);
        if (yuv_tw[i] != pw[i] || yuv_th[i] != ph[i]) {
            p_glTexImage2D(0x0DE1, 0, 0x8229 /*R8*/, (int)pw[i], (int)ph[i], 0,
                           0x1903 /*RED*/, 0x1401, plane[i]);
            yuv_tw[i] = pw[i]; yuv_th[i] = ph[i];
        } else {
            p_glTexSubImage2D(0x0DE1, 0, 0, 0, (int)pw[i], (int)ph[i],
                              0x1903, 0x1401, plane[i]);
        }
    }

    /* -- the draw -- */
    p_glBindFramebuffer(0x8D40, yuv_fbo);
    p_glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, (unsigned)target, 0);
    st = p_glCheckFramebufferStatus(0x8D40);
    if (st == 0x8CD5) {                               /* COMPLETE            */
        p_glDisable(0x0BE2); p_glDisable(0x0B71); p_glDisable(0x0C11);
        p_glDisable(0x0B44); p_glDisable(0x0B90); p_glDisable(0x8C89);
        p_glColorMask(1, 1, 1, 1);
        p_glViewport(0, 0, (int)w, (int)h);
        p_glUseProgram(yuv_prog);
        p_glBindVertexArray(yuv_vao);
        p_glDrawArrays(0x0005, 0, 4);                 /* TRIANGLE_STRIP      */
        /* PAD_VID_GPUCHECK=<n>: the proof, on the real path. Read the first
         * n converted frames back and compare them byte for byte with what
         * the CPU converter makes of the same planes. Debug only: it stalls
         * the pipeline and runs the CPU converter it exists to replace. */
        if (vid_gpucheck > 0) {
            static unsigned char *rb;
            static unsigned long rb_cap;
            unsigned long n = (unsigned long)w * h * 4, k, diff = 0;
            const unsigned char *ref = i420_to_rgba(yuv, w, h);
            int maxd = 0;
            if (n > rb_cap) { free(rb); rb = malloc(n); rb_cap = rb ? n : 0; }
            if (rb && ref) {
                int pack = 4;
                p_glGetIntegerv(0x0D05, &pack);       /* PACK_ALIGNMENT      */
                p_glPixelStorei(0x0D05, 4);           /* rows are w*4 bytes  */
                p_glReadPixels(0, 0, (int)w, (int)h, 0x1908, 0x1401, rb);
                p_glPixelStorei(0x0D05, pack);
                for (k = 0; k < n; k++)
                    if (rb[k] != ref[k]) {
                        int d = rb[k] > ref[k] ? rb[k] - ref[k] : ref[k] - rb[k];
                        diff++;
                        if (d > maxd) maxd = d;
                    }
                fprintf(stderr, "[padglhost] GPU video check %ux%u: %lu of %lu "
                        "bytes differ from the CPU converter (max delta %d)%s\n",
                        w, h, diff, n, maxd, diff ? "" : " - identical");
            }
            vid_gpucheck--;
        }
    } else {
        fprintf(stderr, "[padglhost] GPU video conversion: framebuffer on the "
                "video texture is incomplete (0x%x) - converting on the CPU "
                "from now on\n", st);
        yuv_state = -1;
    }
    p_glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, 0, 0);

    /* -- restore -- */
    p_glBindFramebuffer(0x8CA9, (unsigned)dfbo);
    p_glBindFramebuffer(0x8CA8, (unsigned)rfbo);
    p_glUseProgram((unsigned)prog);
    p_glBindVertexArray((unsigned)vao);
    p_glViewport(vp[0], vp[1], vp[2], vp[3]);
    if (blend)   p_glEnable(0x0BE2);
    if (depth)   p_glEnable(0x0B71);
    if (scis)    p_glEnable(0x0C11);
    if (cull)    p_glEnable(0x0B44);
    if (stencil) p_glEnable(0x0B90);
    if (discard) p_glEnable(0x8C89);
    p_glColorMask((unsigned char)cmask[0], (unsigned char)cmask[1],
                  (unsigned char)cmask[2], (unsigned char)cmask[3]);
    p_glPixelStorei(0x0CF5, align);
    if (rowlen) p_glPixelStorei(0x0CF2, rowlen);
    if (skipr)  p_glPixelStorei(0x0CF3, skipr);
    if (skipp)  p_glPixelStorei(0x0CF4, skipp);
    if (pbo) p_glBindBuffer(0x88EF, (unsigned)pbo);
    for (i = 0; i < 3; i++) {
        p_glActiveTexture(0x84C0 + i);
        p_glBindTexture(0x0DE1, (unsigned)unit_tex[i]);
        if (unit_smp[i]) p_glBindSampler((unsigned)i, (unsigned)unit_smp[i]);
    }
    p_glActiveTexture((unsigned)act);
    p_glBindTexture(0x0DE1, (unsigned)target);
    if (yuv_state < 0) { yuv_forget(g); return 0; }
    return 1;
}

/* PAD-2526: is what the guest draws into right now the bigger target? The main
 * screen, or a framebuffer of its own whose picture was made bigger with it. */
static int target_scaled(void)
{
    if (drw_scale <= 1.0) return 0;
    if (!cur_guest_fbo) return map_fbo[0] == fbo_screen;
    return cur_guest_fbo < 256 && tex_scaled[fbo_tex[cur_guest_fbo] & (MAXNAME-1)];
}

/* A guest rectangle in the target's own pixels. EDGES are scaled, not sizes,
 * so two rectangles that touched still touch, and the whole screen is exactly
 * the whole target. */
static void scale_rect(const int *g, int *o)
{
    double sx = (double)drw_w / fb_w, sy = (double)drw_h / fb_h;
    int x1 = (int)floor((g[0] + (double)g[2]) * sx + 0.5);
    int y1 = (int)floor((g[1] + (double)g[3]) * sy + 0.5);
    o[0] = (int)floor(g[0] * sx + 0.5);
    o[1] = (int)floor(g[1] * sy + 0.5);
    o[2] = x1 - o[0]; o[3] = y1 - o[1];
}

/* The guest's viewport and scissor, on the target it is drawing into. Called
 * when it names one, and when the target under them changes. */
static void guest_view(int vp, int sc)
{
    int o[4];
    int big = target_scaled();
    if (vp && guest_vp_set) {
        if (big) scale_rect(guest_vp, o); else memcpy(o, guest_vp, sizeof o);
        p_glViewport(o[0], o[1], o[2], o[3]);
    }
    if (sc && guest_sc_set) {
        if (big) scale_rect(guest_sc, o); else memcpy(o, guest_sc, sizeof o);
        p_glScissor(o[0], o[1], o[2], o[3]);
    }
}

/* PAD-2532: is this storage, given no pixels, a screen the game will draw? */
static int target_sized(unsigned level, unsigned w, unsigned h, int pixels)
{
    return scale_targets && drw_scale > 1.0 && !level && !pixels &&
           (int)w == fb_w && (int)h == fb_h;
}

/* Guest texture g is now (1) or is no longer (0) stored at the drawn size. If
 * it is what the guest draws into, its viewport follows. */
static void tex_set_scaled(unsigned g, int on)
{
    unsigned b = g & (MAXNAME - 1);
    if (tex_scaled[b] == on) return;
    tex_scaled[b] = (unsigned char)on;
    if (cur_guest_fbo && cur_guest_fbo < 256 && fbo_tex[cur_guest_fbo] == b)
        guest_view(1, 1);
}

/* The bound texture is about to get pixels in the guest's own coordinates:
 * give a scaled one its own size back first. */
static void tex_unscale_bound(void)
{
    unsigned b = cur_tex_unit_binding & (MAXNAME - 1);
    if (!tex_scaled[b]) return;
    p_glTexImage2D(0x0DE1, 0, (int)tex_native[b][0], fb_w, fb_h, 0,
                   tex_native[b][1], tex_native[b][2], 0);
    tex_set_scaled(b, 0);
}

/* The bigger copy of the ring frame at `off`, or 0 when this frame has none
 * ready (padvidhd.h). */
static const unsigned char *vid_hd(unsigned off, unsigned *w, unsigned *h)
{
    static const volatile struct padvidhd_shm *hd;
    static int tries;
    unsigned ch = off / (PADVID_SLOTS * PADVID_SLOT_BYTES);
    unsigned slot = off / PADVID_SLOT_BYTES % PADVID_SLOTS, id;
    if (drw_scale <= 1.0 || ch >= PADVID_CHANNELS) return 0;
    if (!hd) {
        const char *path = getenv("PAD_VID_HD_SHM");
        struct stat st;
        void *p;
        int fd;
        if (!path || !*path || tries > 600 || tries++ % 60) return 0;
        fd = open(path, O_RDONLY);
        if (fd < 0) return 0;
        p = fstat(fd, &st) || (unsigned long)st.st_size < PADVIDHD_BYTES ? MAP_FAILED
            : mmap(0, PADVIDHD_BYTES, PROT_READ, MAP_SHARED, fd, 0);
        close(fd);
        if (p == MAP_FAILED) return 0;
        if (((struct padvidhd_shm *)p)->magic != PADVIDHD_MAGIC ||
            ((struct padvidhd_shm *)p)->version != PADVIDHD_VERSION) {
            munmap(p, PADVIDHD_BYTES);
            return 0;
        }
        hd = p;
        fprintf(stderr, "[padglhost] sharper videos: frames attached: %s\n", path);
    }
    id = hd->nat[ch][slot];
    if (!id || hd->hd[ch][slot] != id) return 0;
    *w = hd->w[ch][slot]; *h = hd->h[ch][slot];
    if (!*w || !*h || *w > PADVIDHD_MAX_W || *h > PADVIDHD_MAX_H || ((*w | *h) & 1)) return 0;
    return (const unsigned char *)hd + PADVIDHD_HDR +
           ((unsigned long)ch * PADVID_SLOTS + slot) * PADVIDHD_SLOT_BYTES;
}

static void dispatch(unsigned op, const unsigned char *pl, unsigned len)
{
    const unsigned *u = (const unsigned *)pl;
    const float *fv = (const float *)pl;
    if (op < PADGL_OP_MAX) op_count[op]++;
    /* The GL world journal shadows every state-defining command - including
     * replayed ones, which is how a replay repopulates the journal so the
     * NEXT save from a restored session still carries the full world. */
    jgl_note(op, pl, len);
    jgl_in_frame = (op != PADGL_SWAP);
    /* PADGL_DEBUG=3: log every op of one whole frame, in order. State probes
     * answer "is X right"; only the sequence answers "what actually happens".
     * seq_trigger_armed is item 43's live trigger - same dump, aimed at run
     * time by touching /tmp/padgl_dumpseq instead of at launch by env. */
    if ((dbg == 3 || seq_trigger_armed)
            && frames_done >= seq_from && frames_done < seq_to) {
        static const char *n[PADGL_OP_MAX] = {0};
        if (!n[PADGL_SWAP]) {
            n[PADGL_SWAP]="SWAP"; n[PADGL_CLEAR]="CLEAR"; n[PADGL_CLEARCOLOR]="CLEARCOLOR";
            n[PADGL_VIEWPORT]="VIEWPORT"; n[PADGL_SCISSOR]="SCISSOR";
            n[PADGL_ENABLE]="ENABLE"; n[PADGL_DISABLE]="DISABLE";
            n[PADGL_BLENDFUNC]="BLENDFUNC"; n[PADGL_BINDTEX]="BINDTEX";
            n[PADGL_ACTIVETEX]="ACTIVETEX"; n[PADGL_TEXPARAM]="TEXPARAM";
            n[PADGL_BINDBUF]="BINDBUF"; n[PADGL_BUFDATA]="BUFDATA";
            n[PADGL_BINDVAO]="BINDVAO"; n[PADGL_VERTEXATTRIB]="VERTEXATTRIB";
            n[PADGL_ENABLEATTRIB]="ENABLEATTRIB"; n[PADGL_DISABLEATTRIB]="DISABLEATTRIB";
            n[PADGL_USEPROGRAM]="USEPROGRAM"; n[PADGL_UNIFORM]="UNIFORM";
            n[PADGL_BINDFBO]="BINDFBO"; n[PADGL_FBOTEX]="FBOTEX";
            n[PADGL_DRAWARRAYS]="DRAWARRAYS"; n[PADGL_DRAWELEMENTS]="DRAWELEMENTS";
            n[PADGL_TEXIMAGE]="TEXIMAGE"; n[PADGL_TEXDIRECT]="TEXDIRECT";
        }
        fprintf(stderr, "[seq] %-14s %u %u %u %u\n",
                op < PADGL_OP_MAX && n[op] ? n[op] : "?",
                len >= 4 ? u[0] : 0, len >= 8 ? u[1] : 0,
                len >= 12 ? u[2] : 0, len >= 16 ? u[3] : 0);
    }
    if (dbg && (op == PADGL_DRAWARRAYS || op == PADGL_DRAWELEMENTS)) {
        static int shown;
        if (shown < 8) {
            /* Ask the real GL what state the draw is actually going to use.
             * "the draws arrive and GL is happy" and "the draws land where we
             * read back from" are different claims. */
            int cur_prog = 0, cur_fbo = 0, vp[4] = {0,0,0,0}, tex2d = 0, vao = 0;
            shown++;
            p_glGetIntegerv(0x8B8D, &cur_prog);   /* CURRENT_PROGRAM      */
            p_glGetIntegerv(0x8CA6, &cur_fbo);    /* FRAMEBUFFER_BINDING  */
            p_glGetIntegerv(0x0BA2, vp);          /* VIEWPORT             */
            p_glGetIntegerv(0x8069, &tex2d);      /* TEXTURE_BINDING_2D   */
            p_glGetIntegerv(0x85B5, &vao);        /* VERTEX_ARRAY_BINDING */
            fprintf(stderr,
                    "[padglhost] draw mode=%u count=%u | prog=%d fbo=%d (screen=%u) "
                    "vp=%d,%d %dx%d tex=%d vao=%d err=0x%x\n",
                    u[0], op == PADGL_DRAWARRAYS ? u[2] : u[1],
                    cur_prog, cur_fbo, fbo_screen, vp[0], vp[1], vp[2], vp[3],
                    tex2d, vao, p_glGetError());
            {   /* The last unchecked link: does the draw actually have vertex
                 * data wired to attribute 0? */
                int k;
                for (k = 0; k < 3; k++) {
                    int en = 0, sz = 0, ty = 0, st = 0, bb = 0;
                    p_glGetVertexAttribiv(k, 0x8622, &en);
                    p_glGetVertexAttribiv(k, 0x8623, &sz);
                    p_glGetVertexAttribiv(k, 0x8625, &ty);
                    p_glGetVertexAttribiv(k, 0x8624, &st);
                    p_glGetVertexAttribiv(k, 0x889F, &bb);
                    if (en || bb)
                        fprintf(stderr, "[padglhost]   attr%d enabled=%d size=%d "
                                "type=0x%x stride=%d buffer=%d\n", k, en, sz, ty, st, bb);
                }
            }
        }
    }
    switch (op) {
    case PADGL_PRESENTTEX: {    /* PAD-1090, Spike 3: the frame is the guest
                                 * texture the page-flipped GBM bo stands for
                                 * (padgl.h). Blit it into the screen fbo,
                                 * leave the game's own framebuffer bindings
                                 * as they were, then everything SWAP does. A
                                 * KMS buffer's row 0 is the TOP of the screen,
                                 * GL's is the bottom, hence the flip -
                                 * PAD_S3_FLIPY=0 turns it off. */
        static unsigned rfbo;
        static int flipy = -1;
        int keep_draw = 0, keep_read = 0;
        unsigned t = u[0] < MAXNAME ? map_tex[u[0]] : 0;
        int w = (int)u[1], h = (int)u[2];
        int big = t && tex_scaled[u[0]];                      /* PAD-2532 */
        /* PAD-1199: the fourth word is the screen (0 = main). A second screen
         * (Fallout's Pip-Boy) goes to display 2's own texture and window -
         * the one PADGL_TARGET opens - instead of taking turns with the
         * main screen in the main window. */
        int d = len >= 16 ? (int)u[3] : 0;
        unsigned dst = fbo_screen;
        int dw = drw_w, dh = drw_h;
        if (d) {
            if (tgt2_disp < 0) disp2_setup(d);
            dst = fbo_screen2; dw = fb2_w; dh = fb2_h;
        }
        if (flipy < 0) { const char *e = getenv("PAD_S3_FLIPY"); flipy = !(e && e[0] == '0'); }
        if (big) {                                            /* PAD-2532 */
            w = (int)((double)w * drw_w / fb_w + 0.5);
            h = (int)((double)h * drw_h / fb_h + 0.5);
        }
        if (d && !dst) {
            /* display 2's target failed (logged when it did): drop its
             * frames rather than mix them into the main window */
        } else if (t && p_glBlitFramebuffer && w > 0 && h > 0) {
            if (!rfbo) p_glGenFramebuffers(1, &rfbo);
            p_glGetIntegerv(0x8CA6, &keep_draw);       /* DRAW_FRAMEBUFFER_BINDING */
            p_glGetIntegerv(0x8CAA, &keep_read);       /* READ_FRAMEBUFFER_BINDING */
            p_glBindFramebuffer(0x8CA8, rfbo);         /* READ_FRAMEBUFFER */
            p_glFramebufferTexture2D(0x8CA8, 0x8CE0, 0x0DE1, t, 0);
            p_glBindFramebuffer(0x8CA9, dst);          /* DRAW_FRAMEBUFFER */
            p_glBlitFramebuffer(0, 0, w, h, 0, flipy ? dh : 0, dw, flipy ? 0 : dh,
                                0x4000, 0x2601);       /* COLOR, LINEAR */
            p_glBindFramebuffer(0x8CA8, (unsigned)keep_read);
            p_glBindFramebuffer(0x8CA9, (unsigned)keep_draw);
        } else {
            static int said;
            if (said++ < 4)
                fprintf(stderr, "[padglhost] PRESENTTEX: guest texture %u has no host "
                        "texture (or no glBlitFramebuffer) - frame not shown\n", u[0]);
        }
        gs_stamp(len >= 20 ? u + 4 : 0);                      /* PAD-2803 */
        if (d) { present2(); swap2_total++; }
        else   { present();  swap_total++; hdr->main_shown++; }
        hdr->frame_ack++;
        swap_vidmask = 0; swap_draws = 0;
        jgl_poll(0, 0);
        break;
    }
    /* ---- PAD-1090, Spike 3: the rest of GLES 3 (padgl.h) ---------------- */
    case PADGL_DRAWARRAYSINST:
        s3gl_load();
        if (p_glDrawArraysInstanced) p_glDrawArraysInstanced(u[0], (int)u[1], (int)u[2], (int)u[3]);
        break;
    case PADGL_DRAWELEMSINST:
        s3gl_load();
        if (p_glDrawElementsInstanced)
            p_glDrawElementsInstanced(u[0], (int)u[1], u[2], (const void *)(unsigned long)u[3], (int)u[4]);
        break;
    case PADGL_ATTRIBDIVISOR: {
        int idx = attr_resolve(u[0]);
        s3gl_load();
        if (idx >= 0 && p_glVertexAttribDivisor) p_glVertexAttribDivisor((unsigned)idx, u[1]);
        break;
    }
    case PADGL_VERTEXATTRIBI: {
        int idx = attr_resolve(u[0]);
        s3gl_load();
        if (idx >= 0 && p_glVertexAttribIPointer) {
            if (idx < 16) {
                if (cur_array_buf) vao_backed[cur_vao_g] |=  (unsigned short)(1u << idx);
                else               vao_backed[cur_vao_g] &= (unsigned short)~(1u << idx);
            }
            p_glVertexAttribIPointer((unsigned)idx, (int)u[1], u[2], (int)u[3],
                                     (const void *)(unsigned long)u[4]);
        }
        break;
    }
    case PADGL_VERTEXATTRIBC: {
        int idx = attr_resolve(u[0]);
        const float *f = (const float *)(pl + 8);
        s3gl_load();
        if (idx < 0 || len < 24) break;
        if (u[1] == 0 && p_glVertexAttrib4f) p_glVertexAttrib4f((unsigned)idx, f[0], f[1], f[2], f[3]);
        else if (u[1] == 1 && p_glVertexAttribI4ui) p_glVertexAttribI4ui((unsigned)idx, u[2], u[3], u[4], u[5]);
        break;
    }
    case PADGL_UBOBINDING: {
        unsigned g = u[0], n = len > 8 ? len - 8 : 0, idx;
        char name[96];
        s3gl_load();
        if (g >= MAXNAME || !map_obj[g] || !p_glGetUniformBlockIndex || !p_glUniformBlockBinding) break;
        if (n > sizeof name - 1) n = sizeof name - 1;
        memcpy(name, pl + 8, n); name[n] = 0;
        idx = p_glGetUniformBlockIndex(map_obj[g], name);
        if (idx != 0xFFFFFFFFu) p_glUniformBlockBinding(map_obj[g], idx, u[1]);
        else {
            static int said;
            if (said++ < 8) fprintf(stderr, "[padglhost] program %u has no uniform block '%s'\n", g, name);
        }
        break;
    }
    case PADGL_BINDBUFBASE:
        s3gl_load();
        if (p_glBindBufferBase) p_glBindBufferBase(u[0], u[1], u[2] < MAXNAME ? map_buf[u[2]] : 0);
        break;
    case PADGL_BINDBUFRANGE:
        s3gl_load();
        if (p_glBindBufferRange)
            p_glBindBufferRange(u[0], u[1], u[2] < MAXNAME ? map_buf[u[2]] : 0, (long)u[3], (long)u[4]);
        break;
    case PADGL_UNIFORMN: {
        unsigned g = u[0], slot = u[1], kind = u[2];
        int cnt = (int)u[3], loc;
        const void *d = pl + 16;
        s3gl_load();
        if (g >= MAXPROG || slot >= MAXUNI || cnt <= 0) break;
        loc = uni_loc[g][slot];
        if (loc < 0) break;
        if (kind <= PADGL_UN_4FV && p_glUniformNf[kind])
            p_glUniformNf[kind](loc, cnt, (const float *)d);
        else if (kind >= PADGL_UN_1IV && kind <= PADGL_UN_4IV && p_glUniformNi[kind - PADGL_UN_1IV])
            p_glUniformNi[kind - PADGL_UN_1IV](loc, cnt, (const int *)d);
        else if (kind >= PADGL_UN_1UIV && kind <= PADGL_UN_4UIV && p_glUniformNui[kind - PADGL_UN_1UIV])
            p_glUniformNui[kind - PADGL_UN_1UIV](loc, cnt, (const unsigned *)d);
        else if (kind >= PADGL_UN_M2FV && kind <= PADGL_UN_M4FV && p_glUniformMN[kind - PADGL_UN_M2FV])
            p_glUniformMN[kind - PADGL_UN_M2FV](loc, cnt, 0, (const float *)d);
        break;
    }
    case PADGL_COLORMASK:
        p_glColorMask((unsigned char)u[0], (unsigned char)u[1], (unsigned char)u[2], (unsigned char)u[3]);
        break;
    case PADGL_DEPTHMASK:
        s3gl_load();
        if (p_glDepthMask) p_glDepthMask((unsigned char)u[0]);
        break;
    case PADGL_PIXELSTORE:      p_glPixelStorei(u[0], (int)u[1]); break;
    case PADGL_STATE1:
        s3gl_load();
        switch (u[0]) {
        case PADGL_S1_CULLFACE:   if (p_glCullFace)  p_glCullFace(u[1]);  break;
        case PADGL_S1_FRONTFACE:  if (p_glFrontFace) p_glFrontFace(u[1]); break;
        case PADGL_S1_DEPTHFUNC:  if (p_glDepthFunc) p_glDepthFunc(u[1]); break;
        case PADGL_S1_CLEARDEPTH: if (p_glClearDepthf) { float f; memcpy(&f, &u[1], 4); p_glClearDepthf(f); } break;
        }
        break;
    case PADGL_BLENDCOLOR: {
        const float *f = (const float *)pl;
        s3gl_load();
        if (p_glBlendColor && len >= 16) p_glBlendColor(f[0], f[1], f[2], f[3]);
        break;
    }
    case PADGL_TEXIMAGE3D:
        s3gl_load();
        if (p_glTexImage3D && len >= 32)
            p_glTexImage3D(u[0], (int)u[1], (int)u[2], (int)u[3], (int)u[4], (int)u[5], 0,
                           u[6], u[7], len > 32 ? pl + 32 : 0);
        break;
    case PADGL_TEXSUBIMAGE3D:
        s3gl_load();
        if (p_glTexSubImage3D && len > 40)
            p_glTexSubImage3D(u[0], (int)u[1], (int)u[2], (int)u[3], (int)u[4], (int)u[5],
                              (int)u[6], (int)u[7], u[8], u[9], pl + 40);
        break;
    case PADGL_GENMIPMAP:
        s3gl_load();
        if (p_glGenerateMipmap) p_glGenerateMipmap(u[0]);
        break;
    case PADGL_TEXSTORAGE2D:
        s3gl_load();
        if (p_glTexStorage2D) p_glTexStorage2D(u[0], (int)u[1], u[2], (int)u[3], (int)u[4]);
        if (u[0] == 0x0DE1u) tex_set_scaled(cur_tex_unit_binding, 0);   /* PAD-2532 */
        break;
    case PADGL_SWAP:            /* item 44: the swap belongs to whichever
                                 * display the ops since the last TARGET drew.
                                 * frame_ack counts BOTH - the guest's
                                 * in-flight throttle counts every swap. */
                                gs_stamp(len >= 8 ? u + 1 : 0);
                                if (cur_tgt) present2();
                                else { present(); hdr->main_shown++; }
                                hdr->frame_ack++;
                                /* item 27: what did this frame carry? */
                                if (cur_tgt) {
                                    swap2_total++;
                                    swap2_content_hist[swap_vidmask & 15]++;
                                    if (swap_vidmask >> 4) swap2_content_hi++;
                                    if (!swap_draws) swap2_nodraw++;
                                } else {
                                    swap_total++;
                                    swap_content_hist[swap_vidmask & 15]++;
                                    if (swap_vidmask >> 4) swap_content_hi++;
                                    if (!swap_draws) swap_nodraw++;
                                }
                                swap_vidmask = 0; swap_draws = 0;
                                /* frame boundary: a journal request answered
                                 * here is a frame-consistent snapshot */
                                jgl_poll(0, 0); break;
    case PADGL_TARGET: {        /* item 44: route guest FBO 0 to this
                                 * display's texture; window and texture are
                                 * created on the first sighting. Any nonzero
                                 * index shares the one secondary slot - a
                                 * Spike 2 cabinet has at most two displays,
                                 * and a third would need its own item. */
        int d = (int)u[0];
        if (d != 0) {
            if (tgt2_disp < 0) {
                disp2_setup(d);
            } else if (d != tgt2_disp) {
                static int said;
                if (!said++)
                    fprintf(stderr, "[padglhost] display %d ALSO targeted - "
                            "only one secondary display is supported; "
                            "folding it into display %d's window\n",
                            d, tgt2_disp);
            }
        }
        /* cur_tgt tracks the GUEST's intent even when the secondary target
         * failed to create: the swap still routes to present2(), which
         * no-ops, so a failed second display degrades to item 27's suppress
         * behaviour (the primary's own full pass overwrites the shared
         * texture) instead of interleaving two scenes into one window. */
        cur_tgt = d;
        map_fbo[0] = (d && fbo_screen2) ? fbo_screen2 : fbo_screen;
        /* If the guest is sitting on FBO 0 right now, the switch must land
         * immediately - the next draws are the other scene's. */
        if (cur_guest_fbo == 0)
            p_glBindFramebuffer(0x8D40, map_fbo[0]);
        if (drw_scale > 1.0) guest_view(1, 1);               /* PAD-2526 */
        break;
    }
    case PADGL_VIEWPORT:        memcpy(guest_vp, u, sizeof guest_vp); guest_vp_set = 1;
                                guest_view(1, 0); break;
    case PADGL_SCISSOR:         memcpy(guest_sc, u, sizeof guest_sc); guest_sc_set = 1;
                                guest_view(0, 1); break;
    case PADGL_CLEARCOLOR:
        /* PADGL_DEBUG=2 forces a loud clear colour. If the readback then shows
         * blue, the render target and the readback are fine and the problem is
         * the draws; if it stays black, the target we read is not the target
         * being drawn into. This splits the two halves in one run. */
        if (dbg == 2) p_glClearColor(0.0f, 0.25f, 1.0f, 1.0f);
        else p_glClearColor(fv[0],fv[1],fv[2],fv[3]);
        break;
    case PADGL_CLEAR:           p_glClear(u[0]); break;
    case PADGL_ENABLE:          p_glEnable(u[0]); break;
    case PADGL_DISABLE:         p_glDisable(u[0]); break;
    case PADGL_BLENDFUNC:       p_glBlendFunc(u[0],u[1]); break;
    case PADGL_BLENDFUNCSEP:    p_glBlendFuncSeparate(u[0],u[1],u[2],u[3]); break;
    case PADGL_BLENDEQ:         p_glBlendEquation(u[0]); break;
    case PADGL_BLENDEQSEP:      p_glBlendEquationSeparate(u[0],u[1]); break;

    case PADGL_GENTEX:
        if (u[0] < MAXNAME) { p_glGenTextures(1, &map_tex[u[0]]);
                              texd_obj[u[0]] = 0;            /* PAD-359 */
                              tex_scaled[u[0]] = 0;          /* PAD-2532 */
                              yuv_forget(u[0]); }
        break;
    case PADGL_DELTEX:          /* deferred, name kept - see the graveyards */
        if (u[0] < MAXNAME && map_tex[u[0]]) {
            unsigned on = grave_tex_name[tgrave_head], oo = grave_tex_obj[tgrave_head];
            if (oo) {
                if (on < MAXNAME && map_tex[on] == oo) map_tex[on] = 0;
                p_glDeleteTextures(1, &oo);
            }
            grave_tex_name[tgrave_head] = u[0];
            grave_tex_obj[tgrave_head]  = map_tex[u[0]];
            tgrave_head = (tgrave_head + 1) % TGRAVE_N;
        }
        break;
    case PADGL_BINDTEX:
        cur_tex_unit_binding = u[1];
        p_glBindTexture(u[0], u[1] < MAXNAME ? map_tex[u[1]] : 0);
        break;
    case PADGL_ACTIVETEX:       p_glActiveTexture(u[0]); break;
    case PADGL_TEXPARAM:
        if (u[1] == 0x2801)
            min_filter_val[cur_tex_unit_binding & (MAXNAME-1)] = (unsigned short)u[2];
        if (dbg) { static int shown; if (shown < 6) { shown++;
            fprintf(stderr, "[padglhost] texparam target=0x%x pname=0x%x val=0x%x\n",
                    u[0], u[1], u[2]); } }
        p_glTexParameteri(u[0],u[1],(int)u[2]);
        break;
    case PADGL_TEXIMAGE:
        if (dbg) {
            static int shown;
            if (shown < 6) {
                unsigned long i, n = u[6], lit = 0;
                const unsigned char *px = pl + 28;
                shown++;
                for (i = 0; i + 3 < n; i += 4)
                    if (px[i] | px[i+1] | px[i+2]) lit++;
                fprintf(stderr, "[padglhost] teximage %ux%u fmt=0x%x %u bytes, "
                        "%lu%% non-black\n", u[2], u[3], u[4], u[6],
                        n ? lit * 400 / n : 0);
            }
        }
        {   /* PAD-2532: a Spike 3 game's screen is stored at the drawn size */
            int big = target_sized(u[0], u[2], u[3], u[6] != 0);
            p_glTexImage2D(0x0DE1,(int)u[0],(int)u[1], big ? drw_w : (int)u[2],
                           big ? drw_h : (int)u[3], 0, u[4], u[5],
                           u[6] ? pl + 28 : 0);
            if (u[0] == 0) {
                unsigned b = cur_tex_unit_binding & (MAXNAME - 1);
                tex_native[b][0] = u[1]; tex_native[b][1] = u[4]; tex_native[b][2] = u[5];
                tex_set_scaled(b, big);
            }
        }
        if (u[0] == 0) yuv_forget(cur_tex_unit_binding);   /* PAD-358 */
        {   /* item 67 */
            unsigned b = cur_tex_unit_binding & (MAXNAME - 1);
            if (u[0] == 0) { d2t_w[b] = (unsigned short)u[2];
                             d2t_h[b] = (unsigned short)u[3]; }
            if (u[6]) d2t_img[b]++;
            d2_upload_note(u[6] ? "teximage" : "teximage(storage only)",
                           u[2], u[3], 0, 0, u[4]);
        }
        if (u[0] == 0) {                     /* level 0 defines storage */
            tex_stored[cur_tex_unit_binding & (MAXNAME-1)] = 1;
            texd_obj[cur_tex_unit_binding & (MAXNAME-1)] = 0;   /* PAD-359 */
        }
        /* GLES samples BLACK from a texture that has only level 0 while
         * MIN_FILTER is still its default NEAREST_MIPMAP_LINEAR - the texture
         * is "incomplete". The Vivante driver on the machine is laxer, and the
         * software rasteriser ignored filters entirely, so this only shows up
         * here. Supply a non-mipmap default; any TEXPARAM the game sends later
         * arrives after this in the stream and still wins. */
        if (u[0] == 0 && !min_filter_val[cur_tex_unit_binding & (MAXNAME-1)]) {
            p_glTexParameteri(0x0DE1, 0x2801, 0x2601);   /* MIN_FILTER LINEAR */
            p_glTexParameteri(0x0DE1, 0x2800, 0x2601);   /* MAG_FILTER LINEAR */
            p_glTexParameteri(0x0DE1, 0x2802, 0x812F);   /* WRAP_S CLAMP_TO_EDGE */
            p_glTexParameteri(0x0DE1, 0x2803, 0x812F);   /* WRAP_T CLAMP_TO_EDGE */
            /* journal the forced values too - direct GL calls are invisible
             * to jgl_note, and a replay must land on the same final state */
            jgl_force_param(cur_tex_unit_binding, 0x2801, 0x2601);
            jgl_force_param(cur_tex_unit_binding, 0x2800, 0x2601);
            jgl_force_param(cur_tex_unit_binding, 0x2802, 0x812F);
            jgl_force_param(cur_tex_unit_binding, 0x2803, 0x812F);
        }
        break;
    case PADGL_TEXDIRECT: {
        /* u[0..5] = w, h, fmt, src, arg, len */
        unsigned w = u[0], h = u[1], fmt = u[2], src = u[3];
        const unsigned char *yuv = 0, *rgba;
        tex_stored[cur_tex_unit_binding & (MAXNAME-1)] = 1;   /* item 51 */
        tex_unscale_bound();                                  /* PAD-2532 */
        {   /* item 67 */
            unsigned b = cur_tex_unit_binding & (MAXNAME - 1);
            d2t_dir[b]++;
            d2t_w[b] = (unsigned short)w; d2t_h[b] = (unsigned short)h;
        }
        /* ITEM 11's STAGE COUNTER. David's screen recording measured 22.7%
         * repeated frames against a 0.0% pristine control while every guest
         * and host counter read clean, so the question is WHICH STAGE stops
         * advancing. This counts uploads that carry a DISTINCT ring offset -
         * the game re-uploading the same frame is the game not having a new
         * one, which is a different fault from the host not producing one.
         * Reported per second beside the fps line. */
        vid_uploads++;
        /* item 27: note which channel this frame's video came from, for the
         * per-swap content mask. The offset names the channel by construction
         * (the guest addresses frames by distance from the ring base). */
        if (src == PADGL_SRC_VIDSHM) {
            unsigned swch = u[4] / (PADVID_SLOTS * PADVID_SLOT_BYTES);
            swap_vidmask |= 1u << (swch > 31 ? 31 : swch);
        }
        if (src == PADGL_SRC_VIDSHM && u[4] != vid_last_off) {
            /* ★ SWAPS PER VIDEO FRAME - the hold, measured where it is SEEN.
             * The renderer swaps 60/s and video arrives 30/s, so every video
             * frame should occupy exactly TWO swaps. Three or four IS the
             * on-screen hold, counted rather than inferred, and directly
             * comparable with dupcensus.py's holds/s off a screen capture.
             * Everything upstream of here has now been measured clean, so if
             * this is clean too then only presentation is left. */
            long sw = frames_done - vid_last_frame;
            vid_last_frame = frames_done;
            if (vid_distinct) {          /* skip the first, it has no gap */
                if (sw < 1) sw = 1;
                if (sw > 5) sw = 5;
                vid_swaphist[sw]++;
            }
            vid_last_off = u[4];
            vid_distinct++;
        }
        if (len < 24 || !w || !h) { vid_dropped++; break; }
        if (src == PADGL_SRC_VIDSHM) {
            vid_open();
            /* The offset spans ALL channels' rings - the guest names a frame
             * by its distance from the ring base, whichever channel it is in. */
            if (vid_ring && (unsigned long)u[4] + u[5] <=
                    (unsigned long)PADVID_RING_BYTES) {
                yuv = vid_ring + u[4];
                /* The host is the only side that can see BOTH the geometry the
                 * guest is uploading at and what the channel is actually
                 * serving, so it is the right place for the last check. The
                 * guest's own check in gstvid.c should mean this never fires;
                 * it fires anyway if the game holds a pointer we never handed
                 * it. Dropping shows the previous frame, which beats stripes. */
                if (!vid_note_offset(u[4], u[5], w, h) && !vid_nosizeguard) {
                    vid_dropped++;
                    break;
                }
                vid_order_note(u[4]);              /* PAD-617 */
            }
        } else if (len >= 24 + u[5]) {
            yuv = pl + 24;
        }
        if (!yuv) { vid_dropped++; break; }
        /* THE DIRECT TEXTURE PATH IS NOT A VIDEO PATH. It was written for
         * Godzilla Pro, which only ever uses it for I420 video frames, so
         * anything else was refused as "not I420". Jaws LE uses the same
         * extension for plain GL_RGBA surfaces, which need no conversion at
         * all - they are already in the layout the texture wants. */
        if (fmt == 0x1908u) {                        /* GL_RGBA */
            rgba = yuv;
        } else if (fmt == PADGL_VIV_I420 && !vid_cpuconv && yuv_state >= 0 &&
                   !(w & 1) && !(h & 1) && !vid_pat_all && !vid_pat_w &&
                   !vid_snap_all && !vid_snap_w && !dbg) {
            /* PAD-358: convert on the GPU, straight into the bound texture.
             * Same bookkeeping as the CPU path below, minus the upload. */
            double t = now_s();
            /* PAD-359: the pass may re-specify level 0 at a new size (even
             * when it then gives up), so the CPU path's record of this
             * texture's shape is stale - its next frame here re-specifies. */
            texd_obj[cur_tex_unit_binding & (MAXNAME-1)] = 0;
            {   /* PAD-2526: the same frame, bigger, when there is one */
                unsigned bw = 0, bh = 0;
                const unsigned char *big = src == PADGL_SRC_VIDSHM
                                         ? vid_hd(u[4], &bw, &bh) : 0;
                if (big && yuv_to_bound_tex(big, bw, bh, cur_tex_unit_binding)) {
                    vid_hdshown++;
                    up_us += (now_s() - t) * 1e6;
                    vid_texdirect++;
                    vid_geom_note(w, h, fmt, min_filter_val[cur_tex_unit_binding & (MAXNAME-1)]);
                    goto direct_filters;
                }
            }
            if (yuv_to_bound_tex(yuv, w, h, cur_tex_unit_binding)) {
                up_us += (now_s() - t) * 1e6;
                vid_texdirect++;
                vid_geom_note(w, h, fmt, min_filter_val[cur_tex_unit_binding & (MAXNAME-1)]);
                goto direct_filters;
            }
            {   double t2 = now_s();               /* the pass gave up: CPU */
                rgba = i420_to_rgba(yuv, w, h);
                conv_us += (now_s() - t2) * 1e6; }
        } else if (fmt == PADGL_VIV_I420) {
            {   double t = now_s();
                rgba = i420_to_rgba(yuv, w, h);
                conv_us += (now_s() - t) * 1e6; }
        } else {
            static int moaned;
            if (!moaned) { moaned = 1;
                fprintf(stderr, "[padglhost] texdirect format 0x%x has no "
                        "converter here\n", fmt); }
            vid_dropped++;
            break;
        }
        if (!rgba) { vid_dropped++; break; }
        vid_texdirect++;
        vid_geom_note(w, h, fmt, min_filter_val[cur_tex_unit_binding & (MAXNAME-1)]);
        if (vid_pat_all || vid_pat_w) rgba = vid_testpat(rgba, w, h);
        if (vid_snap_all || vid_snap_w) vid_snap(rgba, w, h);
        if (dbg) {
            static int shown;
            if (shown < 6) {
                unsigned long i, n = (unsigned long)w * h * 4, lit = 0;
                shown++;
                for (i = 0; i + 3 < n; i += 4)
                    if (rgba[i] | rgba[i+1] | rgba[i+2]) lit++;
                fprintf(stderr, "[padglhost] texdirect %ux%u src=%u %lu%% non-black\n",
                        w, h, src, n ? lit * 400 / n : 0);
            }
        }
        {   /* PAD-359: replace the pixels when the shape is unchanged.
             * The object is checked against what GL actually has bound, so
             * a binding this process mis-tracked (another texture unit, a
             * name past MAXNAME) re-specifies instead of writing a
             * sub-image into the wrong texture. */
            unsigned b = cur_tex_unit_binding & (MAXNAME - 1);
            unsigned obj = cur_tex_unit_binding < MAXNAME
                         ? map_tex[cur_tex_unit_binding] : 0;
            int bound = 0;
            double t = now_s();
            if (obj) p_glGetIntegerv(0x8069 /*TEXTURE_BINDING_2D*/, &bound);
            if (!vid_texfull && obj && (unsigned)bound == obj
                    && texd_obj[b] == obj && texd_w[b] == w && texd_h[b] == h) {
                p_glTexSubImage2D(0x0DE1, 0, 0, 0, (int)w, (int)h,
                                  0x1908, 0x1401, rgba);
                vid_texsub++;
            } else {
                p_glTexImage2D(0x0DE1, 0, 0x1908 /*RGBA*/, (int)w, (int)h, 0,
                               0x1908, 0x1401 /*UNSIGNED_BYTE*/, rgba);
                texd_obj[b] = (obj && (unsigned)bound == obj) ? obj : 0;
                texd_w[b] = (unsigned short)w; texd_h[b] = (unsigned short)h;
            }
            up_us += (now_s() - t) * 1e6;
        }
        yuv_forget(cur_tex_unit_binding);
    direct_filters:
        /* Same completeness trap as PADGL_TEXIMAGE, and worse here, in TWO
         * ways that both end in the same place: a texture that only ever gets
         * level 0 while the sampler wants a mip chain.
         *
         * 1. The game usually sets NO filter at all on a direct texture,
         *    because on the machine the Vivante driver gives it usable
         *    defaults. Left alone, GLES's own default is
         *    NEAREST_MIPMAP_LINEAR and the video samples BLACK.
         *
         * 2. And when the game DOES set one, it can set a MIPMAP mode - which
         *    is free on the machine and unsatisfiable here. What that looks
         *    like is not black: a minified quad picks an LOD above 0 and
         *    samples a level that was never uploaded. For a 520x294 video
         *    that level is 260x147, so every texel covers 2x2 output pixels
         *    and the drawn rows come out IN EXACT PAIRS - which is precisely
         *    the fingerprint measured on the pink/green TV inset (item 6),
         *    together with a magenta-green row signal autocorrelating 0.94 at
         *    lag 10 and columns varying a quarter as much as rows.
         *    It also explains why the full-screen background video is fine at
         *    the very same 520x294: stretched UP to 1360x768 it is
         *    MAGNIFIED, LOD stays at or below 0, and the missing levels are
         *    never touched.
         *
         * So: supply the defaults when the game set nothing, and DEMOTE a
         * mipmap filter to LINEAR when it set one. Only mipmap modes are
         * touched - a deliberate NEAREST or LINEAR is left exactly as asked. */
        {
            unsigned mf = min_filter_val[cur_tex_unit_binding & (MAXNAME-1)];
            if (!mf) {
                p_glTexParameteri(0x0DE1, 0x2801, 0x2601);   /* MIN LINEAR       */
                p_glTexParameteri(0x0DE1, 0x2800, 0x2601);   /* MAG LINEAR       */
                p_glTexParameteri(0x0DE1, 0x2802, 0x812F);   /* WRAP_S CLAMP     */
                p_glTexParameteri(0x0DE1, 0x2803, 0x812F);   /* WRAP_T CLAMP     */
                jgl_force_param(cur_tex_unit_binding, 0x2801, 0x2601);
                jgl_force_param(cur_tex_unit_binding, 0x2800, 0x2601);
                jgl_force_param(cur_tex_unit_binding, 0x2802, 0x812F);
                jgl_force_param(cur_tex_unit_binding, 0x2803, 0x812F);
            } else if (mf >= 0x2700 && mf <= 0x2703 && !vid_nomipfix) {
                static unsigned said;
                p_glTexParameteri(0x0DE1, 0x2801, 0x2601);
                jgl_force_param(cur_tex_unit_binding, 0x2801, 0x2601);
                if (said != mf) {
                    said = mf;
                    fprintf(stderr, "[padglhost] video texture asked for "
                            "MIN_FILTER 0x%x (a mipmap mode) but only level 0 "
                            "exists - demoted to LINEAR\n", mf);
                }
            }
        }
        break;
    }
    case PADGL_TEXSUBIMAGE:
        if (!u[0] && u[7]) tex_unscale_bound();               /* PAD-2532 */
        p_glTexSubImage2D(0x0DE1,(int)u[0],(int)u[1],(int)u[2],(int)u[3],(int)u[4],
                          u[5],u[6], u[7] ? pl + 32 : 0);
        d2t_sub[cur_tex_unit_binding & (MAXNAME - 1)]++;          /* item 67 */
        d2_upload_note("texsubimage", u[3], u[4], u[1], u[2], u[5]);
        break;
    case PADGL_TEXCOMPRESSED:
        if (u[0] == 0) {
            texd_obj[cur_tex_unit_binding & (MAXNAME-1)] = 0;
            tex_set_scaled(cur_tex_unit_binding, 0);          /* PAD-2532 */
        }
        p_glCompressedTexImage2D(0x0DE1,(int)u[0],u[1],(int)u[2],(int)u[3],0,
                                 (int)u[4], u[4] ? pl + 20 : 0);
        if (u[0] == 0) yuv_forget(cur_tex_unit_binding);   /* PAD-358 */
        break;
    case PADGL_TEXCOMPRESSEDSUB:
        if (u[6])
            p_glCompressedTexSubImage2D(0x0DE1,(int)u[0],(int)u[1],(int)u[2],
                                        (int)u[3],(int)u[4],u[5],(int)u[6],
                                        pl + 28);
        break;

    case PADGL_GENBUF:          if (u[0] < MAXNAME) p_glGenBuffers(1, &map_buf[u[0]]); break;
    case PADGL_DELBUF:
        /* DEFERRED, never immediate, because of save states.  glDeleteBuffers
         * on a buffer referenced by the bound VAO zeroes that attachment, and
         * the attribute's recorded byte OFFSET silently becomes a CLIENT
         * pointer.  A restored guest resumes drawing the SAVE-time scene; if
         * the pre-kill guest crossed a scene teardown after the save (a ball
         * drain was the reproduction), the scene's VBOs were deleted here and
         * the restored guest's first DrawArrays made Mesa memcpy vertex data
         * from client address == the offset (0x8, 88 bytes) - the padglhost
         * SIGSEGV crash, three identical cores.  Parking the object in a
         * bounded graveyard keeps the VAO attachment and its data alive, so a
         * post-restore draw is CORRECT, not just non-fatal.  ~KB per VBO, so
         * the graveyard is a few MB at worst; the oldest is freed when the
         * ring wraps, long after any restore could still want it. */
        if (u[0] < MAXNAME && map_buf[u[0]]) {
            unsigned on = grave_buf_name[grave_head], oo = grave_buf_obj[grave_head];
            if (oo) {
                if (on < MAXNAME && map_buf[on] == oo) map_buf[on] = 0;
                p_glDeleteBuffers(1, &oo);
            }
            grave_buf_name[grave_head] = u[0];
            grave_buf_obj[grave_head]  = map_buf[u[0]];
            grave_head = (grave_head + 1) % GRAVE_N;
            /* map_buf[u[0]] deliberately KEPT - a restored guest's stale
             * re-bind of this name must still find the object. */
        }
        break;
    case PADGL_BINDBUF: {
        unsigned host = u[1] < MAXNAME ? map_buf[u[1]] : 0;
        if (u[0] == 0x8892) {                                       /* ARRAY_BUFFER */
            cur_array_buf = host;
            cur_array_buf_g = u[1] < MAXNAME ? u[1] : 0;            /* item 67 */
        }
        else if (u[0] == 0x8893) vao_elem[cur_vao_g] = host ? 1 : 0; /* ELEMENT_ARRAY */
        p_glBindBuffer(u[0], host); break;
    }
    case PADGL_BUFDATA:
        if (dbg) {
            static int shown;
            if (shown < 3 && len > 12) {
                const float *f = (const float *)(pl + 12);
                shown++;
                fprintf(stderr, "[padglhost] BUFDATA target=0x%x %u bytes: "
                        "%.2f %.2f %.2f %.2f | %.2f %.2f %.2f %.2f\n",
                        u[0], u[2], f[0],f[1],f[2],f[3], f[4],f[5],f[6],f[7]);
            }
        }
        if (u[0] == 0x8892 && cur_array_buf_g)                      /* item 67 */
            buf_quad[cur_array_buf_g] = (u[2] == 96 && len >= 12 + 96)
                ? (unsigned char)d2_quad_kind((const float *)(pl + 12)) : 0;
        p_glBufferData(u[0], (long)u[2], len > 12 ? pl + 12 : 0, u[1]);
        break;
    case PADGL_BUFSUBDATA:      p_glBufferSubData(u[0], (long)u[1], (long)u[2],
                                                  len > 12 ? pl + 12 : 0); break;

    case PADGL_GENVAO:          if (u[0] < 1024) {
                                    p_glGenVertexArrays(1, &map_vao[u[0]]);
                                    vao_on[u[0]] = vao_backed[u[0]] = 0;
                                    vao_elem[u[0]] = 0;
                                } break;
    case PADGL_BINDVAO:         cur_vao_g = u[0] < 1024 ? u[0] : 0;
                                p_glBindVertexArray(u[0] < 1024 ? map_vao[u[0]] : 0); break;
    case PADGL_VERTEXATTRIB: {
        int idx = attr_resolve(u[0]);
        if (cur_vao_g < 1024)                                       /* item 67 */
            vao_abuf[cur_vao_g] = (unsigned short)cur_array_buf_g;
        if (idx >= 0) {
            /* Record whether this attribute has a REAL buffer behind it.  A
             * VertexAttribPointer with ARRAY_BUFFER 0 records u[5] as a
             * CLIENT-memory pointer, and a later draw makes Mesa memcpy
             * vertex data from that address - the restored-guest crash.  A
             * cross-session load hits it hardest: the restored guest binds
             * buffer names this renderer never created, so map_buf[] is 0
             * and the bind lands on 0. */
            if (idx < 16) {
                if (cur_array_buf) vao_backed[cur_vao_g] |=  (unsigned short)(1u << idx);
                else               vao_backed[cur_vao_g] &= (unsigned short)~(1u << idx);
            }
            p_glVertexAttribPointer((unsigned)idx,(int)u[1],u[2],(unsigned char)u[3],
                                    (int)u[4],(const void *)(unsigned long)u[5]);
        }
        break;
    }
    case PADGL_ENABLEATTRIB: {
        int idx = attr_resolve(u[0]);
        if (idx >= 0) {
            if (idx < 16) vao_on[cur_vao_g] |= (unsigned short)(1u << idx);
            p_glEnableVertexAttribArray((unsigned)idx);
        }
        break;
    }
    case PADGL_DISABLEATTRIB: {
        int idx = attr_resolve(u[0]);
        if (idx >= 0) {
            if (idx < 16) vao_on[cur_vao_g] &= (unsigned short)~(1u << idx);
            p_glDisableVertexAttribArray((unsigned)idx);
        }
        break;
    }
    case PADGL_REGATTRIB: {
        unsigned g = u[0], slot = u[1], n = len > 8 ? len - 8 : 0;
        if (g >= MAXPROG || slot >= PADGL_ATTR_PER_PROG) break;
        if (n > 39) n = 39;
        memcpy(attr_name[g][slot], pl + 8, n); attr_name[g][slot][n] = 0;
        attr_loc[g][slot] = p_glGetAttribLocation(map_obj[g], attr_name[g][slot]);
        if (dbg)
            fprintf(stderr, "[padglhost] attrib prog=%u slot=%u '%s' -> real loc %d\n",
                    g, slot, attr_name[g][slot], attr_loc[g][slot]);
        break;
    }

    case PADGL_CREATESHADER:    if (u[0] < MAXNAME) {
                                    map_obj[u[0]] = p_glCreateShader(u[1]);
                                    /* a NEW shader object starts with empty
                                     * source; without this a re-created name
                                     * APPENDS to the old one's text (bites
                                     * on journal replay, latent before) */
                                    shader_len[u[0]] = 0;
                                } break;
    case PADGL_CREATEPROGRAM:   if (u[0] < MAXNAME) map_obj[u[0]] = p_glCreateProgram(); break;
    case PADGL_SHADERSOURCE: {
        unsigned g = u[0], n = u[1];
        if (g >= MAXNAME) break;
        shader_src[g] = realloc(shader_src[g], shader_len[g] + n + 1);
        memcpy(shader_src[g] + shader_len[g], pl + 8, n);
        shader_len[g] += n;
        shader_src[g][shader_len[g]] = 0;
        break;
    }
    case PADGL_COMPILESHADER: {
        unsigned g = u[0];
        if (g < MAXNAME && shader_src[g]) {
            const char *s = shader_src[g];
            /* Naming the program that draws a frame is only useful if you know
             * what it is. "the ImGui overlay" was a guess from two uniform
             * names; the source settles it. */
            if (dbg >= 3)
                fprintf(stderr, "[shader] guest id %u source:\n%s\n[/shader]\n", g, s);
            p_glShaderSource(map_obj[g], 1, &s, 0);
            p_glCompileShader(map_obj[g]);
            check_shader(map_obj[g], g);
        }
        break;
    }
    case PADGL_ATTACHSHADER:
        if (u[0] < MAXNAME && u[1] < MAXNAME) p_glAttachShader(map_obj[u[0]], map_obj[u[1]]);
        break;
    case PADGL_BINDATTRIBLOC: {
        char nm[64]; unsigned n = len > 8 ? len - 8 : 0;
        if (n > 63) n = 63;
        memcpy(nm, pl + 8, n); nm[n] = 0;
        if (u[0] < MAXNAME) p_glBindAttribLocation(map_obj[u[0]], u[1], nm);
        break;
    }
    case PADGL_LINKPROGRAM: {
        unsigned g = u[0]; int ok = 0;
        if (g >= MAXNAME) break;
        p_glLinkProgram(map_obj[g]);
        p_glGetProgramiv(map_obj[g], 0x8B82, &ok);
        if (!ok) { char log[2048]; p_glGetProgramInfoLog(map_obj[g], sizeof log, 0, log);
                   fprintf(stderr, "[padglhost] program %u FAILED to link:\n%s\n", g, log); }
        /* Uniform names registered before the link resolve only now. */
        if (g < MAXPROG) { int k; for (k = 0; k < MAXUNI; k++)
            if (uni_name[g][k][0]) uni_loc[g][k] = p_glGetUniformLocation(map_obj[g], uni_name[g][k]); }
        break;
    }
    case PADGL_USEPROGRAM:
        cur_prog_name = u[0];                    /* item 67 */
        if (u[0] < MAXNAME) p_glUseProgram(map_obj[u[0]]);
        break;
    case PADGL_REGUNIFORM: {
        unsigned g = u[0], slot = u[1], n = len > 8 ? len - 8 : 0;
        if (g >= MAXPROG || slot >= MAXUNI) break;
        if (n > 39) n = 39;
        memcpy(uni_name[g][slot], pl + 8, n); uni_name[g][slot][n] = 0;
        uni_loc[g][slot] = p_glGetUniformLocation(map_obj[g], uni_name[g][slot]);
        break;
    }
    case PADGL_UNIFORM: {
        unsigned g = u[0], slot = u[1], kind = u[2];
        const float *f = (const float *)(pl + 12);
        int loc;
        if (g >= MAXPROG || slot >= MAXUNI) break;
        loc = uni_loc[g][slot];
        if (dbg) {
            static int shown;
            if (shown < 8) {
                shown++;
                fprintf(stderr, "[padglhost] uniform prog=%u slot=%u '%s' loc=%d kind=%u",
                        g, slot, uni_name[g][slot], loc, kind);
                if (kind == PADGL_UM4FV) {
                    int r;
                    fprintf(stderr, " matrix(col-major):");
                    for (r = 0; r < 16; r++) fprintf(stderr, " %.4g", f[r]);
                }
                fprintf(stderr, "\n");
            }
        }
        if (loc < 0) break;
        switch (kind) {
        case PADGL_U1F:   p_glUniform1f(loc, f[0]); break;
        case PADGL_U2F:   p_glUniform2f(loc, f[0], f[1]); break;
        case PADGL_U3F:   p_glUniform3f(loc, f[0], f[1], f[2]); break;
        case PADGL_U4F:   p_glUniform4f(loc, f[0], f[1], f[2], f[3]); break;
        case PADGL_U4FV:  p_glUniform4fv(loc, 1, f); break;
        case PADGL_UM4FV: p_glUniformMatrix4fv(loc, 1, 0, f); break;
        case PADGL_U1I:   p_glUniform1i(loc, *(const int *)f); break;
        default: break;
        }
        break;
    }

    case PADGL_GENFBO:          if (u[0] < 256) p_glGenFramebuffers(1, &map_fbo[u[0]]); break;
    case PADGL_BINDFBO:         /* item 44: shadow the guest's binding so a
                                 * TARGET switch knows whether FBO 0 is live */
                                if (u[0] == 0x8D40u || u[0] == 0x8CA9u)
                                    cur_guest_fbo = u[1];
                                p_glBindFramebuffer(u[0], u[1] < 256 ? map_fbo[u[1]] : 0);
                                if (drw_scale > 1.0) guest_view(1, 1);  /* PAD-2526 */
                                break;
    case PADGL_FBOTEX: {
        /* ★ ITEM 51: an attachment the game only ever defined through the
         * Vivante map path has no host storage - the FBO would be
         * INCOMPLETE and every draw into it silently dropped, which is how
         * star_wars' playfield-LCD scene composed black while the bridge's
         * canned glCheckFramebufferStatus told the game all was well. Give
         * a storage-less attachment fb-sized RGBA storage; the game's own
         * later uploads and TEXPARAMs still win, they arrive after this in
         * the stream. */
        unsigned g = u[3];
        if (g < MAXNAME && !map_tex[g])
            p_glGenTextures(1, &map_tex[g]);
        if (g < MAXNAME && map_tex[g] && !tex_stored[g]) {
            int prevtex = 0;
            p_glGetIntegerv(0x8069, &prevtex);
            p_glBindTexture(0x0DE1, map_tex[g]);
            {   int big = target_sized(0, (unsigned)fb_w, (unsigned)fb_h, 0);  /* PAD-2532 */
                p_glTexImage2D(0x0DE1, 0, 0x1908, big ? drw_w : fb_w, big ? drw_h : fb_h,
                               0, 0x1908, 0x1401, 0);
                tex_native[g][0] = tex_native[g][1] = 0x1908; tex_native[g][2] = 0x1401;
                tex_scaled[g] = (unsigned char)big;
            }
            p_glTexParameteri(0x0DE1, 0x2801, 0x2601);
            p_glTexParameteri(0x0DE1, 0x2800, 0x2601);
            p_glBindTexture(0x0DE1, (unsigned)prevtex);
            tex_stored[g] = 1;
            texd_obj[g] = 0;                                  /* PAD-359 */
            yuv_forget(g);                                 /* PAD-358 */
            fprintf(stderr, "[padglhost] fbo attachment: guest tex %u had no "
                    "storage (VIV-mapped?); allocated %dx%d RGBA so the FBO "
                    "is complete\n", g, fb_w, fb_h);
        }
        p_glFramebufferTexture2D(u[0],u[1],u[2], g < MAXNAME ? map_tex[g] : 0,(int)u[4]);
        if (u[1] == 0x8CE0 && cur_guest_fbo < 256 && drw_scale > 1.0) {   /* PAD-2526 */
            unsigned b = g & (MAXNAME - 1);
            fbo_tex[cur_guest_fbo] = (unsigned short)b;
            {   static int said;
                if (said++ < 12)
                    fprintf(stderr, "[padglhost] guest fbo %u draws into tex %u, %ux%u%s\n",
                            cur_guest_fbo, g, d2t_w[b], d2t_h[b],
                            tex_scaled[b] ? " (stored at the drawn size)" : ""); }
            guest_view(1, 1);
        }
        {   /* the verdict, once per guest fbo: the game cannot see this */
            static unsigned long long said;
            unsigned f = cur_guest_fbo;
            unsigned s = p_glCheckFramebufferStatus(u[0]);
            if (f < 64 && !(said & (1ull << f)) && s != 0x8CD5) {
                said |= 1ull << f;
                fprintf(stderr, "[padglhost] guest fbo %u INCOMPLETE after "
                        "attach (status 0x%x) - draws into it will be "
                        "dropped\n", f, s);
            }
        }
        break;
    }

    /* THE DRAW GUARD.  If any ENABLED attribute of the bound VAO was
     * specified without a backing buffer, GL would read vertex data from
     * CLIENT memory at the recorded offset (~NULL) and padglhost dies in a
     * Mesa memcpy - four identical cores from restored save states.  Such a
     * draw is one frame of one element of a guest that is ahead of its
     * scene rebuild; skipping it costs nothing visible and the game's own
     * per-frame binds and next scene build heal the state.  DRAWELEMENTS
     * additionally needs an element buffer, or its offset is a client
     * pointer too. */
    case PADGL_DRAWARRAYS:
        if (vao_on[cur_vao_g] & (unsigned short)~vao_backed[cur_vao_g]) {
            if (++draws_skipped == 1 || draws_skipped % 500 == 0)
                fprintf(stderr, "[padglhost] draw skipped: enabled attribute "
                        "with no backing buffer (x%u) - a restored guest "
                        "ahead of its scene rebuild\n", draws_skipped);
            break;
        }
        swap_draws++;                            /* item 27: this frame drew */
        if (cur_tgt) d2_draw_note();             /* item 67                  */
        if (cur_tgt && !cur_guest_fbo && u[2] == 6 && d2_mirror < 0)
            d2_mirror_from_draw(cur_vao_g);      /* item 67: the present draw */
        draw_say(u[2], u[1], 0, 0, 0, 0);        /* item 43                  */
        p_glDrawArrays(u[0],(int)u[1],(int)u[2]);
        /* ★ ITEM 51: WHICH STAGE OF A TWO-STAGE SCENE GOES BLACK. The
         * star_wars LCD scene renders video into guest FBO 1, then
         * composites FBO 1's texture into FBO 0 - real clip content in,
         * zero pixels out, no draw skipped, wire clean. Only inside the
         * armed sequence-dump window: read a centre patch back after every
         * draw and say what the target now holds, so one run names the
         * stage that zeroes it. */
        if (seq_trigger_armed && frames_done >= seq_from - 1
                && frames_done < seq_to) {
            unsigned char px[16 * 16 * 4];
            int i, lit = 0, vp[4] = {0, 0, 0, 0};
            p_glGetIntegerv(0x0BA2, vp);
            p_glFinish();
            p_glReadPixels(vp[0] + vp[2] / 2 - 8, vp[1] + vp[3] / 2 - 8,
                           16, 16, 0x1908, 0x1401, px);
            for (i = 0; i < 256; i++)
                if (px[i*4] | px[i*4+1] | px[i*4+2]) lit++;
            fprintf(stderr, "[seq] post-draw guest_fbo=%u tgt=%d lit=%d/256 "
                    "vp=%d,%d %dx%d err=0x%x\n",
                    cur_guest_fbo, cur_tgt, lit, vp[0], vp[1], vp[2], vp[3],
                    (unsigned)p_glGetError());
        }
        break;
    case PADGL_DRAWELEMENTS:
        if ((vao_on[cur_vao_g] & (unsigned short)~vao_backed[cur_vao_g])
                || !vao_elem[cur_vao_g]) {
            if (++draws_skipped == 1 || draws_skipped % 500 == 0)
                fprintf(stderr, "[padglhost] draw skipped: enabled attribute "
                        "with no backing buffer (x%u) - a restored guest "
                        "ahead of its scene rebuild\n", draws_skipped);
            break;
        }
        swap_draws++;                            /* item 27: this frame drew */
        if (cur_tgt) d2_draw_note();             /* item 67                  */
        {   /* item 43: the indices come from the mirrored element buffer the
             * journal keeps for this VAO, so an indexed quad reports the same
             * box a direct one would. */
            unsigned e = jcur_vao < 1024 ? jvao[jcur_vao].elem : 0;
            if (e && e < MAXNAME && jbuf[e].data)
                draw_say(u[1], 0, jbuf[e].data, jbuf[e].size, u[2], u[3]);
        }
        p_glDrawElements(u[0],(int)u[1],u[2],
                         (const void *)(unsigned long)u[3]); break;
    case PADGL_NOP:             break;
    default:
        if (++unknown_ops < 8)
            fprintf(stderr, "[padglhost] UNKNOWN op %u len %u - the picture will be wrong\n", op, len);
        break;
    }
}

int main(int argc, char **argv)
{
    const char *path = argc > 1 ? argv[1] : "/dev/shm/padgl";
    unsigned long ring_mb = 64;
    int fd;
    void *mem;
    unsigned long total;
    EGLint major, minor, n;
    EGLDisplay dpy; EGLConfig cfg; EGLContext ctx; EGLSurface surf;
    /* EGL_SURFACE_TYPE asks for WINDOW|PBUFFER (0x0005) rather than the old
     * PBUFFER-only 0x0001, so the one config serves both the headless path and
     * the live window. All 80 configs on the WSLg X11 display support both.
     *
     * BUT a SURFACELESS display (EGL_PLATFORM=surfaceless, or d3d12/llvmpipe
     * with no X server at all) exposes NO window-capable config, so asking for
     * WINDOW_BIT there returns "no ES3 config" and the headless run cannot even
     * start. That is the exact wall a run hits after `wsl -t Ubuntu` reaps a
     * zombie strand: WSLg's X server does not come back (only `wsl --shutdown`
     * restarts it), /tmp/.X11-unix is empty, and a measurement run - which
     * never opens a window - is stranded for want of a window config it will
     * never use. So when this run is headless (win_open() left win_on clear),
     * ask for PBUFFER-only: it is what the code already falls back to a line
     * below, it matches on both windowed and surfaceless displays, and the
     * windowed path (win_on==1) is byte-for-byte unchanged. */
    static const EGLint cfgattr_win[] = { 0x3033,0x0005, 0x3040,0x0040,
        0x3024,8, 0x3023,8, 0x3022,8, 0x3021,8, 0x3038 };
    static const EGLint cfgattr_hl[]  = { 0x3033,0x0001, 0x3040,0x0040,
        0x3024,8, 0x3023,8, 0x3022,8, 0x3021,8, 0x3038 };
    const EGLint *cfgattr;
    static const EGLint pbattr[]  = { 0x3057,16, 0x3056,16, 0x3038 };
    static const EGLint ctxattr[] = { 0x3098,3, 0x30FB,0, 0x3038 };
    double t0; long last_frames = 0; double last_report;

    binds_init();
    /* ★ ITEM 48: resolve-and-print, so the legend a title will get is
     * judgeable at a desk - no X, no ring, no run:
     *     PAD_TABLES=<tables> PAD_GAME=<title> ./padglhost --binds
     * Prints the padbinds bytes to stdout (the generation log goes to
     * stderr) and exits 0 if the title's own switch list resolved, 1 if it
     * is missing or empty - in which case what IS printed is the withheld
     * form a run would export, which is also worth being able to see. */
    if (argc > 1 && !strcmp(argv[1], "--binds")) {
        int r = binds_resolve();
        binds_resolved = (r != 0);
        binds_write(stdout);
        return r == 1 ? 0 : 1;
    }

    if (getenv("PAD_GL_W")) fb_w = atoi(getenv("PAD_GL_W"));
    if (getenv("PAD_GL_H")) fb_h = atoi(getenv("PAD_GL_H"));
    drw_w = fb_w; drw_h = fb_h;
    if (getenv("PAD_GL_SCALE")) drw_scale = atof(getenv("PAD_GL_SCALE"));
    if (!(drw_scale > 1.0 && drw_scale <= 8.0)) drw_scale = 1.0;
    {   const char *e = getenv("PAD_GL_SCALE_TARGETS");      /* PAD-2532 */
        scale_targets = e && e[0] == '1'; }
    dump_dir = getenv("PAD_GL_DUMP");
    if (dump_dir && !dump_dir[0]) dump_dir = 0;   /* empty means unset, not "/" */
    if (getenv("PAD_GL_FRAME_EVERY")) dump_every = atoi(getenv("PAD_GL_FRAME_EVERY"));
    if (getenv("PAD_GL_MAX_FRAMES"))  dump_max   = atoi(getenv("PAD_GL_MAX_FRAMES"));
    if (getenv("PAD_VID_BURST"))      vid_burst_frames = atoi(getenv("PAD_VID_BURST"));
    if (getenv("PAD_VID_OFFLOG"))     vid_offlog = atoi(getenv("PAD_VID_OFFLOG"));
    gl_tick = getenv("PAD_GL_TICK") && getenv("PAD_GL_TICK")[0] != '0';
    if (gl_tick) fprintf(stderr, "[padglhost] per-swap tick ON (8 blocks, "
                                 "top-left): the swap counter, for measuring "
                                 "what reaches the desktop\n");
    vid_nosizeguard = getenv("PAD_VID_NOSIZEGUARD")
                    ? atoi(getenv("PAD_VID_NOSIZEGUARD")) : 0;
    if (vid_nosizeguard)
        fprintf(stderr, "[padglhost] PAD_VID_NOSIZEGUARD: a video frame whose "
                "size disagrees with its channel will be uploaded anyway\n");
    if (getenv("PAD_VID_SNAP") && getenv("PAD_VID_SNAP")[0]) {
        const char *s = getenv("PAD_VID_SNAP");
        if (!strcmp(s, "all")) vid_snap_all = 1;
        else if (sscanf(s, "%dx%d", &vid_snap_w, &vid_snap_h) != 2) vid_snap_w = 0;
        vid_snap_dir = getenv("PAD_VID_SNAP_DIR");
        if (vid_snap_dir && !vid_snap_dir[0]) vid_snap_dir = 0;
        if (getenv("PAD_VID_SNAP_MAX")) vid_snap_max = atoi(getenv("PAD_VID_SNAP_MAX"));
    }
    vid_nomipfix = getenv("PAD_VID_NOMIPFIX") ? atoi(getenv("PAD_VID_NOMIPFIX")) : 0;
    vid_texfull = getenv("PAD_VID_TEXFULL") ? atoi(getenv("PAD_VID_TEXFULL")) : 0;
    if (vid_texfull)
        fprintf(stderr, "[padglhost] PAD_VID_TEXFULL: every video frame "
                "re-specifies its texture (glTexImage2D)\n");
    vid_cpuconv = getenv("PAD_VID_CPUCONV") ? atoi(getenv("PAD_VID_CPUCONV")) : 0;
    if (vid_cpuconv)
        fprintf(stderr, "[padglhost] PAD_VID_CPUCONV: I420 video converts on "
                "the CPU and uploads as RGBA (the pre-PAD-358 path)\n");
    vid_gpucheck = getenv("PAD_VID_GPUCHECK") ? atoi(getenv("PAD_VID_GPUCHECK")) : 0;
    if (vid_nomipfix)
        fprintf(stderr, "[padglhost] PAD_VID_NOMIPFIX: a mipmap MIN_FILTER on a "
                "video texture will be left as the game asked\n");
    if (getenv("PAD_VID_TESTPAT") && getenv("PAD_VID_TESTPAT")[0]) {
        const char *s = getenv("PAD_VID_TESTPAT");
        if (!strcmp(s, "all")) vid_pat_all = 1;
        else if (sscanf(s, "%dx%d", &vid_pat_w, &vid_pat_h) != 2) vid_pat_w = 0;
        fprintf(stderr, "[padglhost] video TEST PATTERN on for %s "
                "(red=x, green=y, white grid every 32)\n", s);
    }
    if (getenv("PAD_GL_RING_MB"))     ring_mb    = strtoul(getenv("PAD_GL_RING_MB"), 0, 10);
    if (getenv("PAD_GL_PICCHECK"))    pic_every  = atof(getenv("PAD_GL_PICCHECK"));
    dbg = getenv("PADGL_DEBUG") ? atoi(getenv("PADGL_DEBUG")) : 0;
    if (getenv("PADGL_SEQ_FROM")) seq_from = atol(getenv("PADGL_SEQ_FROM"));
    if (getenv("PADGL_SEQ_TO"))   seq_to   = atol(getenv("PADGL_SEQ_TO"));
    if (dump_every <= 0) dump_every = 1;

    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    ring_bytes = (unsigned)(ring_mb << 20);
    total = PADGL_HDR_BYTES + ring_bytes;
    fd = open(path, O_RDWR | O_CREAT | O_TRUNC, 0666);
    if (fd < 0) { perror("open ring"); return 1; }
    if (ftruncate(fd, (off_t)total)) { perror("ftruncate"); return 1; }
    mem = mmap(0, total, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    close(fd);
    if (mem == MAP_FAILED) { perror("mmap"); return 1; }
    hdr = (padgl_hdr *)mem;
    ring = (unsigned char *)mem + PADGL_HDR_BYTES;
    memset(hdr, 0, sizeof *hdr);
    hdr->magic = PADGL_MAGIC; hdr->version = PADGL_VERSION;
    hdr->ring_bytes = ring_bytes;
    hdr->fb_w = (unsigned)fb_w; hdr->fb_h = (unsigned)fb_h;
    /* item 27: resolve the key binds from the title's own switch list BEFORE
     * the windows exist - the legend draws from binds[] and the window-open
     * latch closes whatever the 'B' row holds. Item 39 then exports the
     * resolved table for the playfield window's key panel.
     *
     * ★ ITEM 49: on a title's FIRST run the list does not exist yet; say so
     * ONCE here, and win_pump() keeps trying - it lands mid-run, built by
     * mktables from this very run's [sw] dump. Until then sw_publish()
     * withholds every non-platform row, so the game is handed an honestly
     * empty trough instead of Godzilla's six ids masquerading as one. */
    {
        int r = binds_resolve();
        /* -1 = no rig env: the compiled ids are all the semantics there
         * are, so they ACT, as they always did - the gate is for titles
         * whose table has not ARRIVED, not for launches with no rig. */
        binds_resolved = (r != 0);
        if (r == 0)
            fprintf(stderr, "[padglhost] no switch list for %s yet; "
                    "playfield keys and the trough latch WAIT for it "
                    "(cabinet keys work; the table normally arrives a "
                    "minute into a first run)\n",
                    getenv("PAD_GAME") ? getenv("PAD_GAME") : "?");
    }
    binds_export();

    /* Open the window FIRST: the EGL display should be the X display it lives
     * on, and the surface below has to be a window surface rather than the
     * pbuffer. If this fails for any reason it clears win_on and we carry on
     * exactly as before, headless. */
    win_open();

    dpy = eglGetDisplay(win_on ? (void *)xdpy : (void *)0);
    if (!eglInitialize(dpy, &major, &minor)) { fprintf(stderr, "eglInitialize failed\n"); return 1; }
    eglBindAPI(0x30A0);
    /* win_open() has run, so win_on is known: a headless run asks for a
     * PBUFFER-only config (see cfgattr_hl above), which a surfaceless display
     * can satisfy where the WINDOW|PBUFFER request cannot. */
    cfgattr = win_on ? cfgattr_win : cfgattr_hl;
    if (!eglChooseConfig(dpy, cfgattr, &cfg, 1, &n) || n < 1) {
        fprintf(stderr, "no ES3 config\n"); return 1; }
    if (win_on) {
        surf = eglCreateWindowSurface(dpy, cfg, xwin, 0);
        if (!surf) {
            fprintf(stderr, "[padglhost] eglCreateWindowSurface failed 0x%x; "
                            "falling back to headless\n", eglGetError());
            win_on = 0;
            /* ★ PAD-127: TAKE THE WINDOW BACK DOWN. It is the same rule the
             * second display has followed since item 44, and the main window
             * was the one place that did not follow it.
             *
             * win_open() created and MAPPED this window before eglInitialize,
             * so by the time we get here it is on the desktop and in the
             * taskbar carrying the game's name, and under WSLg it has a RAIL
             * mirror that msrdc is painting. Nothing will ever draw into it:
             * every path that touches it from here on is gated on win_on,
             * which just went to 0. Left mapped it can only mislead - the
             * reporter of this ticket sent a screenshot of its taskbar
             * preview, blank, and rebooted the machine - and it makes
             * watch.sh's own "THE RENDERER HAS NO WINDOW" verdict false on
             * the one screen the user is actually looking at.
             *
             * UNMAP AND DO NOT DESTROY, for the reason display 2 records: the
             * id stays valid, so every guard that asks "is this our window"
             * keeps matching, and the teardown at the end of main() destroys
             * it with the others while the X connection is still healthy,
             * which is what WSLg's mirror needs to see.
             *
             * XSync AND NOT XFlush, for the same reason as that teardown: the
             * point is the ROUND TRIP. It returns once the server has
             * processed the unmap, so the compositor has seen it before this
             * process goes on to spend the next half second in Mesa. */
            XUnmapWindow(xdpy, xwin);
            XSync(xdpy, 0);
            surf = eglCreatePbufferSurface(dpy, cfg, pbattr);
        }
    } else {
        surf = eglCreatePbufferSurface(dpy, cfg, pbattr);
    }
    ctx  = eglCreateContext(dpy, cfg, 0, ctxattr);
    if (!ctx || !eglMakeCurrent(dpy, surf, surf, ctx)) {
        fprintf(stderr, "context/makecurrent failed 0x%x\n", eglGetError()); return 1; }
    egl_dpy = dpy; egl_surf = surf;
    /* item 44: the lazy second-display window shares this config and context. */
    egl_ctx = ctx; egl_cfg = cfg; egl_cur = surf;
    /* Vsync on by default so the window is smooth; PAD_GL_VSYNC=0 removes the
     * 60 Hz block on eglSwapBuffers if it ever starves the ring drain. */
    if (win_on) eglSwapInterval(dpy, getenv("PAD_GL_VSYNC") &&
                                    getenv("PAD_GL_VSYNC")[0] == '0' ? 0 : 1);
    load_gl();
    win_init_gl();

    fprintf(stderr, "[padglhost] %s | %s\n", p_glGetString(0x1F01), p_glGetString(0x1F02));
    fprintf(stderr, "[padglhost] ring %s (%lu MB), display %dx%d\n", path, ring_mb, fb_w, fb_h);

    /* Guest FBO 0 = the screen; give it a real texture-backed target. */
    p_glGenTextures(1, &tex_screen);
    p_glBindTexture(0x0DE1, tex_screen);
    if (drw_scale > 1.0) {                                    /* PAD-2526 */
        int most = 0, big = fb_w > fb_h ? fb_w : fb_h;
        p_glGetIntegerv(0x0D33, &most);                /* MAX_TEXTURE_SIZE */
        if (most > 0 && big * drw_scale > most) drw_scale = (double)most / big;
        drw_w = (int)(fb_w * drw_scale / 2.0 + 0.5) * 2;
        drw_h = (int)(fb_h * drw_scale / 2.0 + 0.5) * 2;
        fprintf(stderr, "[padglhost] sharper videos: the game's %dx%d screen is "
                "drawn at %dx%d\n", fb_w, fb_h, drw_w, drw_h);
    }
    p_glTexImage2D(0x0DE1, 0, 0x1908, drw_w, drw_h, 0, 0x1908, 0x1401, 0);
    p_glTexParameteri(0x0DE1, 0x2801, 0x2601);
    p_glTexParameteri(0x0DE1, 0x2800, 0x2601);
    p_glGenFramebuffers(1, &fbo_screen);
    p_glBindFramebuffer(0x8D40, fbo_screen);
    p_glFramebufferTexture2D(0x8D40, 0x8CE0, 0x0DE1, tex_screen, 0);
    if (p_glCheckFramebufferStatus(0x8D40) != 0x8CD5) {
        fprintf(stderr, "[padglhost] screen framebuffer incomplete\n"); return 1; }
    map_fbo[0] = fbo_screen;
    map_vao[0] = 0;

    /* The journal + oracle request files live beside the ring, whichever
     * directory that is - for the rig, $ROOT/dump, the same one the scripts
     * reach through the guest's /proc/PID/root. */
    {
        const char *sl = strrchr(path, '/');
        if (!sl) {
            snprintf(jdir, sizeof jdir, ".");
        } else if (sl == path) {
            snprintf(jdir, sizeof jdir, "/");
        } else if ((size_t)(sl - path) < sizeof jdir - 1) {
            memcpy(jdir, path, (size_t)(sl - path));
            jdir[sl - path] = 0;
        } else {
            /* LOUD, and disabled - a silent fall-back to "." would strand
             * the request protocol in whatever directory we started in
             * while the scripts wait on $ROOT/dump forever. */
            fprintf(stderr, "[padglhost] ring directory is too long for the "
                    "journal request files - journal and shot DISABLED\n");
            jdir[0] = 0;
        }
        if (jdir[0]) {
            /* Request files from an ABORTED save/load of a previous session
             * (script killed mid-wait, wsl --shutdown) would otherwise be
             * honoured by THIS session's first idle poll - replaying a dead
             * slot's whole world before the game even boots. */
            static const char *stale[] = { "glstate.req", "glstate.bin",
                "glstate.bin.tmp", "glreplay.req", "glreplay.bin",
                "glreplay.ok", "glshot.req", "glthumb.req", "glthumb.png", "padhist",
                "glstream.req", "glstream.json" };
            char p[560]; unsigned si;
            for (si = 0; si < sizeof stale / sizeof stale[0]; si++) {
                snprintf(p, sizeof p, "%s/%s", jdir, stale[si]);
                unlink(p);
            }
        }
    }

    hdr->rw_undo_ack = hdr->rw_undo; hdr->rw_mark_ack = hdr->rw_mark;
    hdr->rw_host = 1;                                        /* PAD-2547 */
    hdr->host_ready = 1;
    fprintf(stderr, "[padglhost] ready, waiting for the game\n");

    t0 = last_report = now_s();
    {
        unsigned char *payload = malloc(ring_bytes / 2 + 64);
        int idle_polls = 0;
        while (!stop_now) {
            padgl_cmd c;
            unsigned long long head = hdr->head, tail = hdr->tail;
            __sync_synchronize();   /* a mark is set before the head past it */
            if (ju_poll(tail)) continue;                     /* PAD-2547 */
            /* A PRODUCER THAT MOVED BACKWARD IS A RESTORED GUEST, NOT DATA
             * (item 13). head/tail are free-running counters, and a
             * save-state load brings back a guest whose memory holds the
             * SAVE-time head - it resumes writing from there, so head drops
             * below tail and the unsigned `head - tail` below becomes a huge
             * number. This loop then parsed STALE RING BYTES as commands,
             * and one of them handed Mesa a vertex pointer of 8: memcpy from
             * address 8, SIGSEGV, the window closed, and watch.sh took the
             * whole session down. Twice, both on David's loads (2026-08-09
             * 09:23 and 09:30, cores in wsl-crashes/) - his sessions had a
             * clip mid-flight at the save, so the counters always diverged;
             * calm-attract verification loads kept them aligned and never
             * saw it. Resync by adopting the producer's position: commands
             * the OLD guest wrote past the save were already executed
             * (harmless extra draws), and the restored guest writes fresh
             * ones from `head`. The second clause catches the same fault
             * from the other side - a gap wider than the ring cannot be
             * produced legitimately either. */
            if (head < tail || head - tail > (unsigned long long)ring_bytes) {
                fprintf(stderr, "[padglhost] ring counters rewound (head=%llu"
                        " tail=%llu) - resyncing to a restored guest\n",
                        head, tail);
                hdr->tail = head;
                continue;
            }
            /* Pump X while idle too, so the window stays responsive (and can
             * still be closed) even if the guest stops feeding the ring. */
            /* Idle back-off. A flat usleep(200) is 5000 wakeups a second for as
             * long as the guest has nothing to say, which is most of the time
             * while it is booting or parked. Stay at 200 us for the first few
             * empty polls so a frame that is about to arrive is not delayed,
             * then drop to 2 ms. Worst case this adds 2 ms to the start of a
             * burst, against a 16.7 ms frame. The loop does NOT sleep at all
             * while there is work, so throughput is untouched. */
            if (head - tail < sizeof c) {
                win_pump();
                /* the drained-ring poll is the only one that honours a
                 * REPLAY request - see jgl_poll for why.  ~1 s of silence
                 * counts as `quiet` (a dead or parked guest). */
                jgl_poll(1, idle_polls > 500);
                usleep(++idle_polls > 16 ? 2000 : 200);
                continue;
            }
            ring_get(tail, &c, sizeof c);
            /* A header that CANNOT be real is stale or foreign ring bytes
             * being parsed at the wrong phase (a restored guest's absolute
             * head-publish landing somewhere unexpected).  Without this, a
             * garbage len bigger than the ring makes the length check below
             * true FOREVER - the drain spins, the guest's reserve() times
             * out, bridge dead, window frozen.  Resync to the producer: the
             * same one-command-drop recovery as the rewind case above. */
            if (c.op >= PADGL_OP_MAX || c.len > ring_bytes) {
                fprintf(stderr, "[padglhost] impossible command header "
                        "(op=%u len=%u) at tail=%llu - resyncing to the "
                        "producer's head\n", c.op, c.len, tail);
                hdr->tail = head;
                continue;
            }
            if (head - tail < sizeof c + ((c.len + 7u) & ~7u)) { usleep(200); continue; }
            idle_polls = 0;
            if (c.len) ring_get(tail + sizeof c, payload, c.len);
            dispatch(c.op, payload, c.len);
            hdr->tail = tail + sizeof c + ((c.len + 7u) & ~7u);

            if (now_s() - last_report >= 2.0) {
                double dt = now_s() - last_report;
                static long last_up, last_dist;
                long nf = frames_done - last_frames;
                fprintf(stderr, "[padglhost] %.1f fps (%ld frames total)"
                        "  vid %.1f uploads/s %.1f NEW/s"
                        "  conv %.2f ms/f  upload %.2f ms/f  swap %.2f ms/f"
                        "  (%ld sub)\n",
                        nf / dt, frames_done,
                        (vid_uploads - last_up) / dt,
                        (vid_distinct - last_dist) / dt,
                        nf ? conv_us / nf / 1000.0 : 0.0,
                        nf ? up_us / nf / 1000.0 : 0.0,
                        nf ? swap_us / nf / 1000.0 : 0.0, vid_texsub);
                /* PAD-1201: a second screen's own rate beside the main one's
                 * (Fallout's Pip-Boy), so a run says which screen the frames
                 * went to - "fps" above is the main window only. */
                {
                    static long last_f2;
                    if (frames2_done != last_f2)
                        fprintf(stderr, "[padglhost] display 2: %.1f fps (%ld frames total)\n",
                                (frames2_done - last_f2) / dt, frames2_done);
                    last_f2 = frames2_done;
                }
                if (drw_scale > 1.0) {                       /* PAD-2526 */
                    static long last_hd, last_all;
                    if (vid_texdirect != last_all)
                        fprintf(stderr, "[padglhost] sharper videos: %ld of %ld "
                                "uploads used the bigger copy\n",
                                vid_hdshown - last_hd, vid_texdirect - last_all);
                    last_hd = vid_hdshown; last_all = vid_texdirect;
                }
                last_up = vid_uploads; last_dist = vid_distinct;
                conv_us = up_us = swap_us = 0;
                if (vid_back || vid_skip) {
                    fprintf(stderr, "[padglhost] video OUT OF ORDER: %ld frame"
                            "(s) shown after a later one, %ld jump(s) ahead "
                            "(PAD-617)\n", vid_back, vid_skip);
                    vid_back = vid_skip = 0;
                }
                if (vid_swaphist[1] + vid_swaphist[2] + vid_swaphist[3] +
                    vid_swaphist[4] + vid_swaphist[5]) {
                    long h = vid_swaphist[3] + vid_swaphist[4] + vid_swaphist[5];
                    fprintf(stderr, "[padglhost] swaps/video frame: 1x%ld "
                            "2x%ld 3x%ld 4x%ld 5+x%ld   HOLDS %.1f/s\n",
                            vid_swaphist[1], vid_swaphist[2], vid_swaphist[3],
                            vid_swaphist[4], vid_swaphist[5], h / dt);
                    memset(vid_swaphist, 0, sizeof vid_swaphist);
                }
                /* item 27: the per-swap content masks - see the declaration.
                 * Printed as maskxcount, mask bit N = video from channel N;
                 * mask 0 with draws is a frame composed without any video. */
                if (swap_total) {
                    char sc[200]; int sp = 0, mi;
                    sp += snprintf(sc + sp, sizeof sc - (unsigned)sp,
                                   "[padglhost] swap content:");
                    for (mi = 0; mi < 16; mi++)
                        if (swap_content_hist[mi] && sp < (int)sizeof sc - 24)
                            sp += snprintf(sc + sp, sizeof sc - (unsigned)sp,
                                           " %xx%ld", mi, swap_content_hist[mi]);
                    if (swap_content_hi && sp < (int)sizeof sc - 24)
                        sp += snprintf(sc + sp, sizeof sc - (unsigned)sp,
                                       " hix%ld", swap_content_hi);
                    snprintf(sc + sp, sizeof sc - (unsigned)sp,
                             "  no-draw %ld/%ld\n", swap_nodraw, swap_total);
                    fputs(sc, stderr);
                    memset(swap_content_hist, 0, sizeof swap_content_hist);
                    swap_content_hi = swap_nodraw = swap_total = 0;
                }
                /* item 44: the second display's own line. Each window's masks
                 * being a SINGLE family - where the one shared window showed
                 * item 27's alternating 2x60 4x60 - is the no-flicker
                 * evidence the routing exists to produce. */
                if (swap2_total) {
                    char sc[200]; int sp = 0, mi;
                    sp += snprintf(sc + sp, sizeof sc - (unsigned)sp,
                                   "[padglhost] swap content d2:");
                    for (mi = 0; mi < 16; mi++)
                        if (swap2_content_hist[mi] && sp < (int)sizeof sc - 24)
                            sp += snprintf(sc + sp, sizeof sc - (unsigned)sp,
                                           " %xx%ld", mi, swap2_content_hist[mi]);
                    if (swap2_content_hi && sp < (int)sizeof sc - 24)
                        sp += snprintf(sc + sp, sizeof sc - (unsigned)sp,
                                       " hix%ld", swap2_content_hi);
                    snprintf(sc + sp, sizeof sc - (unsigned)sp,
                             "  no-draw %ld/%ld\n", swap2_nodraw, swap2_total);
                    fputs(sc, stderr);
                    memset(swap2_content_hist, 0, sizeof swap2_content_hist);
                    swap2_content_hi = swap2_nodraw = swap2_total = 0;
                }
                if (dbg) dump_op_histogram();
                last_frames = frames_done; last_report = now_s();
            }
        }
        free(payload);
    }
    pause_release();                    /* PAD-204: never leave it frozen */
    fprintf(stderr, "[padglhost] stopped after %ld frames in %.1f s (%.1f fps avg)\n",
            frames_done, now_s() - t0, frames_done / (now_s() - t0));
    /* Always, not only under PADGL_DEBUG: this is the run's answer to "were
     * the video frames read at the size they were decoded at", and a run that
     * has to be repeated with a debug flag to find that out is a run wasted. */
    vid_geom_dump();

    ph_end();
    /* TAKE THE WINDOWS DOWN OURSELVES rather than letting process exit do it.
     *
     * Exiting drops the X connection and the server destroys our windows, which
     * is correct X11 and was all this did for a long time. But these are RAIL
     * windows: WSLg mirrors each one into a Windows window painted by msrdc,
     * and a mirror that misses the destroy leaves a GHOST - a window still on
     * the desktop with no X client behind it, whose X button therefore does
     * nothing, and which cannot be killed either because msrdc is a protected
     * process. David hit exactly that on 2026-08-05 with the Controls window,
     * and the only cure found was `wsl --shutdown`.
     *
     * XSync (not XFlush) because the point is the ROUND TRIP: it returns once
     * the server has processed the destroys, so the compositor has seen them
     * while our connection is still healthy, instead of racing process exit.
     *
     * HONESTLY LABELLED: this is belt and braces, not a proven fix. The ghost
     * did NOT reproduce in testing - a clean stop here removed both windows
     * every time - and the one instrument that could have driven the real
     * failure (posting WM_CLOSE/SC_CLOSE to the RAIL window from Windows) is
     * ignored by msrdc, the same UIPI class as the SendInput and PrtScn blocks
     * this rig has already run into. So this makes the shutdown more correct;
     * it does not let anyone claim the ghost is gone. */
    if (xdpy) {
        if (legend_win) XDestroyWindow(xdpy, legend_win);
        if (xwin2)      XDestroyWindow(xdpy, xwin2);   /* item 44 */
        if (xwin)       XDestroyWindow(xdpy, xwin);
        XSync(xdpy, 0);
        XCloseDisplay(xdpy);
    }
    return 0;
}
