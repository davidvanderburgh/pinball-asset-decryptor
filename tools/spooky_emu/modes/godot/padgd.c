/* padgd.c - libpadvm as a Godot 4.1 GDExtension: the class PadVM, for the Godot mode runtime (pad_modes.gd) on
 * Looney Tunes (PAD-1675, epic PAD-1654).
 *
 * The game's Godot (4.1.2, Spooky's own build) loads it at run time: pad_modes.gd asks GDExtensionManager to load
 * padvm.gdextension beside it, which names this library and its entry, padvm_gd_init. The class is registered at the
 * scene level as a RefCounted, its methods called with Variants (pad_modes.gd calls them by name):
 *
 *   open(prefix: String) -> int          <prefix>.vmpack loaded, each picture sheet the <prefix>.vmcfg names read; 0 ok
 *   start(seed: int, level: int, offset: int)
 *   step(input: int) -> int              1 while the mode runs (VM_IN_* bits)
 *   info(what: int) -> int               0 step, 1 score, 2 outcome, 3 cover, 4/5 the hash's low/high 32 bits,
 *                                        6 events this step, 7 sound cues this step, 8 the drawing time in us
 *   ev(i: int, field: int) -> int        this step's event i, field 0..3 (type, a, b, c)
 *   cue(i: int, field: int) -> int       this step's sound cue i, field 0..3 (sound, op, duck, fade)
 *   frame(w: int, h: int, flags: int) -> PackedByteArray   the newest list handed to the drawing thread, and the last
 *                                        finished frame (w x h RGBA), or an empty array when there is no new one
 *   close()                              pictures and frames given back
 *
 * Loading it also starts the machine's health counts and crash record (PAD-1796, padgdhealth.c).
 *
 * Godot's C interface (core/extension/gdextension_interface.h, 4.1) is written out here as far as this file uses it:
 * the interface functions are looked up by name, the structs are 4.1's.
 */
#define _GNU_SOURCE                     /* padgdhealth.c: dladdr, the crash record's registers */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* libpadvm (vm_host.c, linked in) */
int pvm_load(const uint8_t *pack, uint32_t len);
void pvm_start(uint32_t seed, int32_t level);
void pvm_set_audio_offset(int32_t ms);
int pvm_step(uint32_t input);
uint32_t pvm_step_no(void);
uint64_t pvm_hash(void);
int32_t pvm_score(void);
int32_t pvm_outcome(void);
int pvm_cover(void);
int pvm_events(int32_t *out, int cap);
int pvm_cues(int32_t *out, int cap);
int pvm_atlas_file(int n, const char *path, int w, int h, int nearest);
int pvm_submit(int w, int h, uint32_t flags);
uint8_t *pvm_take(uint32_t *step);
double pvm_draw_ms(void);
void pvm_free(void);

/* ---- Godot 4.1's C interface, the part used here ---- */
typedef uint8_t GDBool;
typedef int64_t GDInt;
typedef void *GDPtr;
typedef const void *GDCPtr;
typedef struct { int32_t error, argument, expected; } GDCallError;
typedef void (*GDFn)(void);
typedef GDFn (*GDGetProcAddress)(const char *name);
enum { INIT_CORE, INIT_SERVERS, INIT_SCENE, INIT_EDITOR };
typedef struct {
    int32_t minimum_level;
    void *userdata;
    void (*initialize)(void *userdata, int32_t level);
    void (*deinitialize)(void *userdata, int32_t level);
} GDInitialization;
enum { T_NIL = 0, T_BOOL = 1, T_INT = 2, T_FLOAT = 3, T_STRING = 4, T_STRING_NAME = 21, T_PACKED_BYTE_ARRAY = 29 };
typedef struct { int32_t type; GDPtr name; GDPtr class_name; uint32_t hint; GDPtr hint_string; uint32_t usage; } GDPropertyInfo;
typedef void (*GDMethodCall)(void *mud, GDPtr inst, const GDCPtr *args, GDInt argc, GDPtr r_return, GDCallError *err);
typedef void (*GDMethodPtrCall)(void *mud, GDPtr inst, const GDCPtr *args, GDPtr r_ret);
typedef struct {
    GDPtr name;
    void *method_userdata;
    GDMethodCall call_func;
    GDMethodPtrCall ptrcall_func;
    uint32_t method_flags;
    GDBool has_return_value;
    GDPropertyInfo *return_value_info;
    int32_t return_value_metadata;
    uint32_t argument_count;
    GDPropertyInfo *arguments_info;
    int32_t *arguments_metadata;
    uint32_t default_argument_count;
    GDPtr *default_arguments;
} GDMethodInfo;
typedef struct {
    GDBool is_virtual, is_abstract;
    void *set_func, *get_func, *get_property_list_func, *free_property_list_func, *property_can_revert_func,
         *property_get_revert_func, *notification_func, *to_string_func, *reference_func, *unreference_func;
    GDPtr (*create_instance_func)(void *class_userdata);
    void (*free_instance_func)(void *class_userdata, GDPtr instance);
    void *get_virtual_func, *get_rid_func;
    void *class_userdata;
} GDClassCreationInfo;

typedef void (*GDPtrConstructor)(GDPtr base, const GDCPtr *args);
typedef void (*GDPtrDestructor)(GDPtr base);
typedef void (*GDFromType)(GDPtr r_variant, GDPtr value);
typedef void (*GDToType)(GDPtr r_value, GDPtr variant);

static GDPtrConstructor (*variant_get_ptr_constructor)(int32_t type, int32_t ctor);
static GDPtrDestructor (*variant_get_ptr_destructor)(int32_t type);
static GDFromType (*get_variant_from_type_constructor)(int32_t type);
static GDToType (*get_variant_to_type_constructor)(int32_t type);
static void (*variant_call)(GDPtr self, GDCPtr method, const GDCPtr *args, GDInt argc, GDPtr r_return, GDCallError *err);
static void (*variant_destroy)(GDPtr v);
static void (*string_new_with_latin1_chars)(GDPtr r_dest, const char *s);
static GDInt (*string_to_utf8_chars)(GDCPtr self, char *r_text, GDInt max);
static uint8_t *(*packed_byte_array_operator_index)(GDPtr self, GDInt index);
static GDPtr (*classdb_construct_object)(GDCPtr class_name);
static void (*object_set_instance)(GDPtr o, GDCPtr class_name, GDPtr instance);
static void (*classdb_register_extension_class)(GDPtr lib, GDCPtr name, GDCPtr parent, const GDClassCreationInfo *info);
static void (*classdb_register_extension_class_method)(GDPtr lib, GDCPtr class_name, const GDMethodInfo *info);
static void (*print_error)(const char *d, const char *fn, const char *file, int32_t line, GDBool notify);

static GDPtr gd_lib;
static GDFromType from_int, from_pba;
static GDToType to_int, to_string;
static GDPtrDestructor destroy_string, destroy_pba;
typedef struct { uint64_t w[2]; } GDStr8;      /* String, StringName: one pointer; room for two */
typedef struct { uint64_t w[4]; } GDPba;       /* PackedByteArray: 16 bytes; room for 32 */
typedef struct { uint64_t w[6]; } GDVariant;   /* a Variant: 24 bytes on 64-bit; room for 48 */

static GDStr8 sn_class, sn_parent, sn_empty_name, sn_resize;
static GDStr8 s_empty;

static void make_sn(GDStr8 *out, const char *text)
{
    GDStr8 s;
    memset(&s, 0, sizeof s);
    string_new_with_latin1_chars(&s, text);
    GDCPtr args[1] = { &s };
    memset(out, 0, sizeof *out);
    variant_get_ptr_constructor(T_STRING_NAME, 2)(out, args);   /* StringName(String) */
    destroy_string(&s);
}

/* ---- the class ---- */
typedef struct { int open; } PadVM;

static GDPtr create_instance(void *ud)
{
    (void)ud;
    GDPtr o = classdb_construct_object(&sn_parent);
    PadVM *vm = (PadVM *)calloc(1, sizeof *vm);
    object_set_instance(o, &sn_class, vm);
    return o;
}

static void free_instance(void *ud, GDPtr inst)
{
    (void)ud;
    PadVM *vm = (PadVM *)inst;
    if (vm && vm->open) pvm_free();
    free(vm);
}

static int64_t arg_int(const GDCPtr *args, GDInt argc, int i)
{
    int64_t v = 0;
    if (i < argc) to_int(&v, (GDPtr)args[i]);
    return v;
}

static void ret_int(GDPtr r, int64_t v) { if (r) from_int(r, &v); }

static long read_all(const char *path, uint8_t **out)
{
    FILE *f = fopen(path, "rb");
    if (!f) return -1;
    fseek(f, 0, SEEK_END);
    long n = ftell(f);
    fseek(f, 0, SEEK_SET);
    uint8_t *b = (uint8_t *)malloc(n > 0 ? (size_t)n : 1);
    if (!b || fread(b, 1, (size_t)n, f) != (size_t)n) { fclose(f); free(b); return -1; }
    fclose(f);
    *out = b;
    return n;
}

/* open(prefix): the pack, then every "pic <atlas> <file> <w> <h> [nearest]" of the .vmcfg */
static int do_open(PadVM *vm, const char *prefix)
{
    char p[1024];
    uint8_t *pack = NULL;
    snprintf(p, sizeof p, "%s.vmpack", prefix);
    long n = read_all(p, &pack);
    if (n <= 0) return -100;
    int err = pvm_load(pack, (uint32_t)n);
    free(pack);
    if (err) return err;
    char dir[1024];
    snprintf(dir, sizeof dir, "%s", prefix);
    char *slash = strrchr(dir, '/');
    if (slash) slash[1] = 0; else dir[0] = 0;
    snprintf(p, sizeof p, "%s.vmcfg", prefix);
    FILE *f = fopen(p, "r");
    if (!f) return -101;
    char line[600];
    int bad = 0;
    while (fgets(line, sizeof line, f)) {
        int a = 0, w = 0, h = 0;
        char fn[400], near[40];
        near[0] = 0;
        if (sscanf(line, "pic %d %399s %d %d %39s", &a, fn, &w, &h, near) >= 4) {
            char path[1500];
            snprintf(path, sizeof path, "%s%s", dir, fn);
            if (pvm_atlas_file(a, path, w, h, strcmp(near, "nearest") == 0) != 0) bad++;
        }
    }
    fclose(f);
    vm->open = 1;
    return bad ? -102 : 0;
}

static int32_t evbuf[4 * 64], cuebuf[4 * 16];
static int nev, ncue;

enum { M_OPEN, M_START, M_STEP, M_INFO, M_EV, M_CUE, M_FRAME, M_CLOSE };

static void method_call(void *mud, GDPtr inst, const GDCPtr *args, GDInt argc, GDPtr r, GDCallError *err)
{
    PadVM *vm = (PadVM *)inst;
    if (err) { err->error = 0; err->argument = 0; err->expected = 0; }
    switch ((int)(intptr_t)mud) {
    case M_OPEN: {
        char prefix[1024] = "";
        if (argc >= 1) {
            GDStr8 s;
            memset(&s, 0, sizeof s);
            to_string(&s, (GDPtr)args[0]);
            GDInt k = string_to_utf8_chars(&s, prefix, (GDInt)sizeof prefix - 1);
            prefix[k < 0 ? 0 : (k < (GDInt)sizeof prefix ? k : (GDInt)sizeof prefix - 1)] = 0;
            destroy_string(&s);
        }
        ret_int(r, do_open(vm, prefix));
        break;
    }
    case M_START:
        pvm_set_audio_offset((int32_t)arg_int(args, argc, 2));
        pvm_start((uint32_t)arg_int(args, argc, 0), (int32_t)arg_int(args, argc, 1));
        nev = ncue = 0;
        break;
    case M_STEP: {
        int more = pvm_step((uint32_t)arg_int(args, argc, 0));
        nev = pvm_events(evbuf, 64);
        ncue = pvm_cues(cuebuf, 16);
        ret_int(r, more);
        break;
    }
    case M_INFO: {
        int64_t v = 0;
        switch ((int)arg_int(args, argc, 0)) {
        case 0: v = pvm_step_no(); break;
        case 1: v = pvm_score(); break;
        case 2: v = pvm_outcome(); break;
        case 3: v = pvm_cover(); break;
        case 4: v = (int64_t)(pvm_hash() & 0xffffffffu); break;
        case 5: v = (int64_t)(pvm_hash() >> 32); break;
        case 6: v = nev; break;
        case 7: v = ncue; break;
        case 8: v = (int64_t)(pvm_draw_ms() * 1000.0); break;
        }
        ret_int(r, v);
        break;
    }
    case M_EV: case M_CUE: {
        int i = (int)arg_int(args, argc, 0), k = (int)arg_int(args, argc, 1);
        int n = (int)(intptr_t)mud == M_EV ? nev : ncue;
        int32_t *b = (int)(intptr_t)mud == M_EV ? evbuf : cuebuf;
        ret_int(r, i >= 0 && i < n && k >= 0 && k < 4 ? b[4 * i + k] : 0);
        break;
    }
    case M_FRAME: {
        int w = (int)arg_int(args, argc, 0), h = (int)arg_int(args, argc, 1);
        uint32_t flags = (uint32_t)arg_int(args, argc, 2);
        static uint32_t last_sub = 0xffffffffu;
        if (pvm_step_no() != last_sub && pvm_submit(w, h, flags)) last_sub = pvm_step_no();   /* a new list only */
        uint32_t step = 0;
        uint8_t *px = pvm_take(&step);
        /* a PackedByteArray: made empty, sized through its own resize() (a Variant call: no method hash needed),
         * then filled through operator_index on the copy we hand back */
        GDPba a;
        memset(&a, 0, sizeof a);
        variant_get_ptr_constructor(T_PACKED_BYTE_ARRAY, 0)(&a, NULL);
        if (px && w > 0 && h > 0) {
            GDVariant v, n, ret;
            memset(&v, 0, sizeof v); memset(&n, 0, sizeof n); memset(&ret, 0, sizeof ret);
            from_pba(&v, &a);
            destroy_pba(&a);
            int64_t size = (int64_t)w * h * 4;
            from_int(&n, &size);
            GDCPtr cargs[1] = { &n };
            GDCallError ce = { 0, 0, 0 };
            variant_call(&v, &sn_resize, cargs, 1, &ret, &ce);
            variant_destroy(&ret);
            memset(&a, 0, sizeof a);
            GDToType to_pba = get_variant_to_type_constructor(T_PACKED_BYTE_ARRAY);
            to_pba(&a, &v);
            variant_destroy(&v);
            uint8_t *dst = packed_byte_array_operator_index(&a, 0);
            if (dst) memcpy(dst, px, (size_t)size);
        }
        if (r) from_pba(r, &a);
        destroy_pba(&a);
        break;
    }
    case M_CLOSE:
        if (vm->open) pvm_free();
        vm->open = 0;
        break;
    }
}

static void method_ptrcall(void *mud, GDPtr inst, const GDCPtr *args, GDPtr r)
{
    (void)mud; (void)inst; (void)args; (void)r;   /* pad_modes.gd calls by name, with Variants */
}

static GDPropertyInfo prop(int32_t type, GDStr8 *name)
{
    GDPropertyInfo p = { type, name, &sn_empty_name, 0, &s_empty, 6 };
    return p;
}

static void reg(const char *name, int id, int nargs, const int32_t *types, const char *const *names, int32_t ret_type)
{
    static GDStr8 names_sn[8][8], method_sn[8];
    static GDPropertyInfo infos[8][8], rets[8];
    static int32_t meta[8][8];
    make_sn(&method_sn[id], name);
    for (int i = 0; i < nargs; i++) {
        make_sn(&names_sn[id][i], names[i]);
        infos[id][i] = prop(types[i], &names_sn[id][i]);
        meta[id][i] = 0;
    }
    rets[id] = prop(ret_type, &sn_empty_name);
    GDMethodInfo mi;
    memset(&mi, 0, sizeof mi);
    mi.name = &method_sn[id];
    mi.method_userdata = (void *)(intptr_t)id;
    mi.call_func = method_call;
    mi.ptrcall_func = method_ptrcall;
    mi.method_flags = 1;                                   /* METHOD_FLAG_NORMAL */
    mi.has_return_value = ret_type != T_NIL;
    mi.return_value_info = ret_type != T_NIL ? &rets[id] : NULL;
    mi.argument_count = (uint32_t)nargs;
    mi.arguments_info = nargs ? infos[id] : NULL;
    mi.arguments_metadata = nargs ? meta[id] : NULL;
    classdb_register_extension_class_method(gd_lib, &sn_class, &mi);
}

static void initialize(void *ud, int32_t level)
{
    (void)ud;
    if (level != INIT_SCENE) return;
    from_int = get_variant_from_type_constructor(T_INT);
    to_int = get_variant_to_type_constructor(T_INT);
    to_string = get_variant_to_type_constructor(T_STRING);
    from_pba = get_variant_from_type_constructor(T_PACKED_BYTE_ARRAY);
    destroy_string = variant_get_ptr_destructor(T_STRING);
    destroy_pba = variant_get_ptr_destructor(T_PACKED_BYTE_ARRAY);
    memset(&s_empty, 0, sizeof s_empty);
    string_new_with_latin1_chars(&s_empty, "");
    make_sn(&sn_class, "PadVM");
    make_sn(&sn_parent, "RefCounted");
    make_sn(&sn_empty_name, "");
    make_sn(&sn_resize, "resize");
    GDClassCreationInfo ci;
    memset(&ci, 0, sizeof ci);
    ci.create_instance_func = create_instance;
    ci.free_instance_func = free_instance;
    classdb_register_extension_class(gd_lib, &sn_class, &sn_parent, &ci);
    static const int32_t t_s[] = { T_STRING }, t_i3[] = { T_INT, T_INT, T_INT }, t_i2[] = { T_INT, T_INT }, t_i1[] = { T_INT };
    static const char *const n_open[] = { "prefix" }, *const n_start[] = { "seed", "level", "offset" },
                             *const n_in[] = { "input" }, *const n_what[] = { "what" }, *const n_if[] = { "i", "field" },
                             *const n_frame[] = { "w", "h", "flags" };
    reg("open", M_OPEN, 1, t_s, n_open, T_INT);
    reg("start", M_START, 3, t_i3, n_start, T_NIL);
    reg("step", M_STEP, 1, t_i1, n_in, T_INT);
    reg("info", M_INFO, 1, t_i1, n_what, T_INT);
    reg("ev", M_EV, 2, t_i2, n_if, T_INT);
    reg("cue", M_CUE, 2, t_i2, n_if, T_INT);
    reg("frame", M_FRAME, 3, t_i3, n_frame, T_PACKED_BYTE_ARRAY);
    reg("close", M_CLOSE, 0, NULL, NULL, T_NIL);
}

static void deinitialize(void *ud, int32_t level) { (void)ud; (void)level; }

#include "padgdhealth.c"                /* PAD-1796: health counts and crash record */

#define GET(var, name) do { *(GDFn *)&var = gpa(name); if (!var) return 0; } while (0)

__attribute__((visibility("default"))) GDBool padvm_gd_init(GDGetProcAddress gpa, GDPtr lib, GDInitialization *init)
{
    pgd_health_start();                         /* PAD-1796: before anything here can fail */
    GET(variant_get_ptr_constructor, "variant_get_ptr_constructor");
    GET(variant_get_ptr_destructor, "variant_get_ptr_destructor");
    GET(get_variant_from_type_constructor, "get_variant_from_type_constructor");
    GET(get_variant_to_type_constructor, "get_variant_to_type_constructor");
    GET(variant_call, "variant_call");
    GET(variant_destroy, "variant_destroy");
    GET(string_new_with_latin1_chars, "string_new_with_latin1_chars");
    GET(string_to_utf8_chars, "string_to_utf8_chars");
    GET(packed_byte_array_operator_index, "packed_byte_array_operator_index");
    GET(classdb_construct_object, "classdb_construct_object");
    GET(object_set_instance, "object_set_instance");
    GET(classdb_register_extension_class, "classdb_register_extension_class");
    GET(classdb_register_extension_class_method, "classdb_register_extension_class_method");
    *(GDFn *)&print_error = gpa("print_error");
    gd_lib = lib;
    init->minimum_level = INIT_SCENE;
    init->userdata = NULL;
    init->initialize = initialize;
    init->deinitialize = deinitialize;
    return 1;
}
