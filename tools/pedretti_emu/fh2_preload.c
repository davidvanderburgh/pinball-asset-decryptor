/* fh2_preload.c - what a PC lacks that Funhouse 2.0's program needs, for fh2_rig.py only (PAD-2516).
 * No part of this goes to a machine. */
#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#define REAL(ret, name, ...) static ret (*real)(__VA_ARGS__); if (!real) *(void **)&real = dlsym(RTLD_NEXT, name)

/* the program flushes the port after each line it writes: on a pseudo-terminal that throws the line away */
int tcflush(int fd, int which) { (void)fd; (void)which; return 0; }

/* the board's own video decoder: the plain one instead */
const void *avcodec_find_decoder_by_name(const char *name)
{
    REAL(const void *, "avcodec_find_decoder_by_name", const char *);
    return real(!strcmp(name, "h264_v4l2m2m") ? "h264" : name);
}

/* no OpenGL: a plain window that is never shown, drawn by the processor */
void *SDL_CreateWindow(const char *title, int x, int y, int w, int h, uint32_t flags)
{
    REAL(void *, "SDL_CreateWindow", const char *, int, int, int, int, uint32_t);
    return real(title, x, y, w, h, flags & ~2u);
}
void *SDL_CreateRenderer(void *window, int index, uint32_t flags)
{
    REAL(void *, "SDL_CreateRenderer", void *, int, uint32_t);
    (void)index; (void)flags;
    return real(window, -1, 1);
}

/* a picture of the screen when /tmp/shot is there: raw 32-bit pixels, with its size in the name */
void SDL_RenderPresent(void *r)
{
    REAL(void, "SDL_RenderPresent", void *);
    extern int SDL_GetRendererOutputSize(void *, int *, int *);
    extern int SDL_RenderReadPixels(void *, const void *, uint32_t, void *, int);
    static uint32_t px[1920 * 1200];
    int w = 0, h = 0;
    if (!access("/tmp/shot", F_OK) && !SDL_GetRendererOutputSize(r, &w, &h) && w > 0 && h > 0 && w * h <= 1920 * 1200 &&
        !SDL_RenderReadPixels(r, 0, 0x16362004u /* ARGB8888 */, px, w * 4)) {
        char name[80];
        FILE *f;
        snprintf(name, sizeof name, "/tmp/shot_%dx%d.raw", w, h);
        if ((f = fopen("/tmp/shot.part", "wb"))) {
            fwrite(px, 4, (size_t)w * (size_t)h, f);
            fclose(f);
            rename("/tmp/shot.part", name);
        }
        unlink("/tmp/shot");
    }
    real(r);
}
