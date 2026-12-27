/* PAD-2367: keeping our own panels moving on a still screen.
 *
 * vidprog only shows a new frame when something of the game's own changed: Screen::render() draws and
 * Screen::present() shows when the screen's "changed" flag is set. A video or a rolling score sets it many times a
 * second, but on a still screen nothing does, and a panel of ours (its clock, the flipper menu, the initials, a score
 * table) would freeze or never come up. So while one is up and the game has shown nothing for a tenth of a second, the
 * flag is set as the game sets it, and the game draws its own picture again under ours. With none up, twice a second
 * is enough to notice the next one.
 *
 * The program keeps its symbols: `screens` is its list, and where the flag sits is read from the compare
 * Screen::render() makes (cmpb $0, <offset>(reg)). A program without them is left as it is. */
static uintptr_t rp_list;                                         /* std::vector<Screen *> screens */
static int rp_flag = -1;                                          /* the flag's place in a Screen */
static double rp_shown, rp_asked;

/* the first cmpb $0, <disp8>(reg) in n bytes of code: the offset, -1 none */
static int rp_flag_in(const uint8_t *c, size_t n)
{
    for (size_t i = 0; i + 4 < n; i++)
        if (c[i] == 0x80 && (c[i + 1] & 0xf8) == 0x78 && (c[i + 1] & 7) != 4 && !c[i + 3] && (c[i + 4] == 0x75 || c[i + 4] == 0x74))
            return c[i + 2] < 0x80 ? c[i + 2] : -1;
    return -1;
}

static void rp_find(void)
{
    uint8_t *f = NULL;
    uint32_t n = 0;
    if (read_file("/proc/self/exe", &f, &n) || n < sizeof(Elf64_Ehdr)) { free(f); return; }
    Elf64_Ehdr *eh = (Elf64_Ehdr *)f;
    uintptr_t bias = 0, render = 0, list = 0;
    if (eh->e_type == ET_DYN) {
        Elf64_Phdr *ph = (Elf64_Phdr *)(f + eh->e_phoff);
        for (int i = 0; i < eh->e_phnum; i++)
            if (ph[i].p_type == PT_PHDR) bias = getauxval(AT_PHDR) - ph[i].p_vaddr;
    }
    Elf64_Shdr *sh = (Elf64_Shdr *)(f + eh->e_shoff);
    size_t len = 0;
    for (int i = 0; eh->e_shoff && i < eh->e_shnum; i++) {
        if (sh[i].sh_type != SHT_SYMTAB || sh[i].sh_link >= eh->e_shnum) continue;
        Elf64_Sym *sym = (Elf64_Sym *)(f + sh[i].sh_offset);
        const char *str = (const char *)(f + sh[sh[i].sh_link].sh_offset);
        for (size_t k = 0; k < sh[i].sh_size / sizeof(Elf64_Sym); k++) {
            const char *nm = str + sym[k].st_name;
            if (!sym[k].st_value) continue;
            if (!strcmp(nm, "screens") && sym[k].st_size == 3 * sizeof(void *)) list = sym[k].st_value;
            if (!strcmp(nm, "_ZN6Screen6renderEv")) { render = sym[k].st_value; len = sym[k].st_size; }
        }
    }
    free(f);
    if (!list || !render) return;
    rp_flag = rp_flag_in((const uint8_t *)(render + bias), len < 64 ? len : 64);
    if (rp_flag < 0) return;
    rp_list = list + bias;
    say("modes: a panel keeps moving on a still screen (the screen's own changed flag, at %d)", rp_flag);
}

/* PAD-2497: vidprog keeps every picture it has loaded, so another theme's need it started again: it ends itself once the
 * settings page is closed on another theme, and the machine's init script (S11vidprog) starts it a second later. */
static void th_tick(double now)
{
    static double at;
    static int was;
    if (!pth_on || now - at < 0.5) return;
    at = now;
    int t = pth_now();
    if (!was) was = t;
    if (t == was || (PM.sh && PM.sh->menu.on)) return;
    say("themes: theme %d: the screen starts again with its pictures", t);
    _exit(0);
}

/* from the game's own event poll, once each time round its loop */
static void rp_tick(double now)
{
    th_tick(now);
    static int looked;
    if (!looked) { looked = 1; rp_find(); }
    if (!rp_list || !PM.on || !PM.sh) return;
    double each = PM.sh->ch_a ? 0.03 : pm_up() ? 0.1 : 0.5;       /* PAD-2466: a photo fades in and out */
    if (now - rp_shown < each || now - rp_asked < each) return;
    rp_asked = now;
    uint8_t **s = ((uint8_t ***)rp_list)[0], **e = ((uint8_t ***)rp_list)[1];
    if (!s || e < s || e - s > 8) return;
    for (; s < e; s++) if (*s) (*s)[rp_flag] = 1;
}
