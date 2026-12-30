/* s1_lamps.h - a Stern Spike 1 game's lamps: its LED layers and its light table. For the custom modes (padrules_s1.h) and
 * the lights of the initials page (s1_initials.h), either or both of which may be in a build.
 *
 * A light table entry names one LED (types 1, 3, 4) or an RGB three (type 2). An LED shows the highest layer that asks for
 * it with alpha 255; alpha 0 hands it back to the layers below. */
#ifndef S1_LAMPS_H
#define S1_LAMPS_H

struct led_layer_s;
struct light_entry { const uint16_t *leds; uint8_t type; };
#if defined S1_LED4 && S1_LED4   /* Ghostbusters LE: the layer's render callback takes 3 arguments and there is no 5th */
extern struct led_layer_s *g_layer_alloc4(unsigned short s, unsigned char prio, unsigned x, void *cb)
    __asm__("_Z19sys_led_layer_allocthjPFvP17led_render_data_sPK11led_layer_sxE");
#define LAYER_ALLOC(prio) g_layer_alloc4(0, (prio), 0, 0)
#else
extern struct led_layer_s *g_layer_alloc(unsigned short s, unsigned char prio, unsigned x, void *cb, unsigned y)
    __asm__("_Z19sys_led_layer_allocthjPFvjEj");
#define LAYER_ALLOC(prio) g_layer_alloc(0, (prio), 0, 0, 0)
#endif
extern void g_leda(unsigned short led, struct led_layer_s *l, unsigned char level, unsigned char alpha, unsigned char x)
    __asm__("_Z24sys_led_set_leda_requesttP11led_layer_shhh");
extern void g_alpha(unsigned short led, struct led_layer_s *l, unsigned char alpha)
    __asm__("_Z25sys_led_set_alpha_requesttP11led_layer_sh");
extern const struct light_entry *g_light(unsigned char n) __asm__("_Z25sys_light_table_get_entryh");

#endif
