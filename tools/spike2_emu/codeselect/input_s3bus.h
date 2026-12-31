/* input_s3bus.h - a Spike 3 machine's flippers, START and ACTION (input_s3bus.c, PAD-2796) */
#ifndef CODESELECT_INPUT_S3BUS_H
#define CODESELECT_INPUT_S3BUS_H
#include "input.h"

struct s3bus;

/* Start reading the cabinet buttons on a thread of their own, into *in*. Returns NULL when there is
 * no port or no thread: the menu then has its coin-door buttons only. The keys are not `present`
 * until their board has answered, and stop being so when it goes quiet. */
struct s3bus *s3bus_open(struct input *in, const struct input_cfg *cfg);
/* the coin door as the cabinet chain reads it: when it moves, the boards' power moves with it, so a
 * wait between two tries ends at once */
void s3bus_door(struct s3bus *b, int open);
/* stop, and give the port back: the game opens it next */
void s3bus_close(struct s3bus *b);

#endif
