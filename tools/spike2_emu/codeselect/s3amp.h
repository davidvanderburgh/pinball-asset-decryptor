/* s3amp.h - the Spike 3 cabinet's sound hardware, started the way the game starts it (PAD-2793).
 * s3amp.c says what it does and where every byte comes from. */
#ifndef CODESELECT_S3AMP_H
#define CODESELECT_S3AMP_H

/* the menu's volume, 0-100: 100 is the loudest the game itself can be set to, 0 is silent */
void s3amp_volume(int pct);
/* start the amplifier, on a thread of its own; it stays muted */
void s3amp_start(void);
/* wait for that to finish: 0 = the amplifier is up (muted), -1 = there is none, or it refused */
int s3amp_ready(void);
/* the stream has run for a moment: let it be heard */
void s3amp_unmute(void);
/* quiet, with the stream still running */
void s3amp_mute(void);
/* power it down, as the game does; safe to call at any time, any number of times */
void s3amp_stop(void);

/* in stubs_s3.c: the cabinet chain.  The last of the eight bytes it sends carries the
 * amplifier's power pins, so everything that uses the chain sends s3_chain_pins. */
extern volatile unsigned char s3_chain_pins;
int s3_chain_open(void);
int s3_chain_send(int fd);

#endif
