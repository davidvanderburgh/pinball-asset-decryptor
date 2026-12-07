#!/usr/bin/env python3
"""Which renderer the IMAGE's own Mesa gives on this display (PAD-1955).

Run INSIDE the jail by jjpgpu.sh, with the environment the game would get, on
the display the game will use.  It makes a GLX context on a small window that
is never mapped, draws and swaps one frame, and prints

    renderer: D3D12 (NVIDIA GeForce RTX 5090)

or exits non-zero.  A context that cannot be made, or one that cannot present
a frame, must fail HERE, before the game is started with the same settings.

ctypes over the image's libX11 and libGL: every JJP image has Python 3 and
both libraries, and nothing is installed.  Python 3.9 standard library only.
"""
import ctypes as C
import sys


class VisualInfo(C.Structure):
    _fields_ = [("visual", C.c_void_p), ("visualid", C.c_ulong),
                ("screen", C.c_int), ("depth", C.c_int)]


class SetWindowAttributes(C.Structure):
    _fields_ = [("background_pixmap", C.c_ulong), ("background_pixel", C.c_ulong),
                ("border_pixmap", C.c_ulong), ("border_pixel", C.c_ulong),
                ("bit_gravity", C.c_int), ("win_gravity", C.c_int),
                ("backing_store", C.c_int), ("backing_planes", C.c_ulong),
                ("backing_pixel", C.c_ulong), ("save_under", C.c_int),
                ("event_mask", C.c_long), ("do_not_propagate_mask", C.c_long),
                ("override_redirect", C.c_int), ("colormap", C.c_ulong),
                ("cursor", C.c_ulong)]


GLX_RGBA, GLX_DOUBLEBUFFER = 4, 5
GLX_RED_SIZE, GLX_GREEN_SIZE, GLX_BLUE_SIZE, GLX_DEPTH_SIZE = 8, 9, 10, 12
CW_BORDER_PIXEL, CW_COLORMAP = 1 << 3, 1 << 13
GL_RENDERER, GL_COLOR_BUFFER_BIT = 0x1F01, 0x4000


def main():
    x = C.CDLL("libX11.so.6")
    gl = C.CDLL("libGL.so.1")
    x.XOpenDisplay.restype = C.c_void_p
    x.XOpenDisplay.argtypes = [C.c_char_p]
    dpy = x.XOpenDisplay(None)
    if not dpy:
        return "no display"
    x.XDefaultScreen.argtypes = [C.c_void_p]
    scr = x.XDefaultScreen(dpy)
    x.XRootWindow.restype = C.c_ulong
    x.XRootWindow.argtypes = [C.c_void_p, C.c_int]
    root = x.XRootWindow(dpy, scr)
    want = (C.c_int * 11)(GLX_RGBA, GLX_RED_SIZE, 8, GLX_GREEN_SIZE, 8,
                          GLX_BLUE_SIZE, 8, GLX_DOUBLEBUFFER, GLX_DEPTH_SIZE, 16, 0)
    gl.glXChooseVisual.restype = C.c_void_p
    gl.glXChooseVisual.argtypes = [C.c_void_p, C.c_int, C.c_void_p]
    vi = gl.glXChooseVisual(dpy, scr, want)
    if not vi:
        return "no GL visual"
    gl.glXCreateContext.restype = C.c_void_p
    gl.glXCreateContext.argtypes = [C.c_void_p, C.c_void_p, C.c_void_p, C.c_int]
    ctx = gl.glXCreateContext(dpy, vi, None, 1)
    if not ctx:
        return "no GL context"
    v = C.cast(vi, C.POINTER(VisualInfo)).contents
    x.XCreateColormap.restype = C.c_ulong
    x.XCreateColormap.argtypes = [C.c_void_p, C.c_ulong, C.c_void_p, C.c_int]
    swa = SetWindowAttributes()
    swa.colormap = x.XCreateColormap(dpy, root, v.visual, 0)
    x.XCreateWindow.restype = C.c_ulong
    x.XCreateWindow.argtypes = [C.c_void_p, C.c_ulong, C.c_int, C.c_int, C.c_uint,
                                C.c_uint, C.c_uint, C.c_int, C.c_uint, C.c_void_p,
                                C.c_ulong, C.c_void_p]
    # never mapped: nothing shows on the game's screen
    win = x.XCreateWindow(dpy, root, 0, 0, 64, 64, 0, v.depth, 1, v.visual,
                          CW_BORDER_PIXEL | CW_COLORMAP, C.byref(swa))
    gl.glXMakeCurrent.argtypes = [C.c_void_p, C.c_ulong, C.c_void_p]
    if not gl.glXMakeCurrent(dpy, win, ctx):
        return "the GL context would not attach to a window"
    gl.glGetString.restype = C.c_char_p
    renderer = (gl.glGetString(GL_RENDERER) or b"").decode("ascii", "replace")
    if not renderer:
        return "the GL context names no renderer"
    gl.glClear(GL_COLOR_BUFFER_BIT)
    gl.glXSwapBuffers.argtypes = [C.c_void_p, C.c_ulong]
    gl.glXSwapBuffers(dpy, win)
    gl.glFinish()
    print("renderer: %s" % renderer)
    return None


if __name__ == "__main__":
    err = main()
    if err:
        sys.stderr.write("jjpglprobe: %s\n" % err)
        sys.exit(1)
