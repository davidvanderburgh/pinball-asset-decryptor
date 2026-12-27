/* padquiet_sdl.h - quiet hours (PAD-2545) for a game that plays its sound through SDL 2 or SDL_mixer.
 *
 * Included by a host after padrules.h, with PR_HOST_QUIET. The game's volume setting is left alone: the finished sound is
 * scaled by pq_s16 on its way to the sound card.
 *
 *   pq_sdl_ours(want, mine)   the request a program opens its sound with, our callback in place of its own
 *   pq_mix_opened()           after Mix_OpenAudio: the mixer runs us over each finished buffer */
#ifndef PADQUIET_SDL_H
#define PADQUIET_SDL_H
#define PQ_FMT_S16 0x8010

/* SDL_AudioSpec: the same on 32 and 64 bit up to the callback */
struct pq_spec { int32_t freq; uint16_t format; uint8_t channels, silence; uint16_t samples, pad; uint32_t size;
                 void (*fill)(void *, uint8_t *, int); void *user; };

static void (*pq_fill_real)(void *, uint8_t *, int);
static int pq_channels;

__attribute__((unused)) static void pq_fill(void *user, uint8_t *buf, int len)
{
    if (pq_fill_real) pq_fill_real(user, buf, len);
    pq_s16((int16_t *)(void *)buf, len / 2 / pq_channels, pq_channels);
}

/* as it is when it is not 16 bit sound from a callback */
__attribute__((unused)) static const struct pq_spec *pq_sdl_ours(const struct pq_spec *want, struct pq_spec *mine)
{
    if (!want || !want->fill || want->format != PQ_FMT_S16 || !want->channels) return want;
    *mine = *want;
    pq_fill_real = want->fill;
    pq_channels = want->channels;
    mine->fill = pq_fill;
    return mine;
}

/* 1: the mixer's sound is ours to turn down */
__attribute__((unused)) static int pq_mix_opened(void)
{
    int (*spec)(int *, uint16_t *, int *);
    void (*post)(void (*)(void *, uint8_t *, int), void *);
    int freq = 0, ch = 0;
    uint16_t format = 0;
    if (pq_fill_real) return 1;          /* a mixer that opened its sound through our SDL_OpenAudio is scaled there */
    *(void **)&spec = dlsym(RTLD_DEFAULT, "Mix_QuerySpec");
    *(void **)&post = dlsym(RTLD_DEFAULT, "Mix_SetPostMix");
    if (!spec || !post || !spec(&freq, &format, &ch) || format != PQ_FMT_S16 || ch < 1) return 0;
    pq_channels = ch;
    post(pq_fill, 0);
    return 1;
}
#endif
