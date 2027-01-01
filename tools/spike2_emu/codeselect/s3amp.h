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

/* in stubs_s3.c: the cabinet chain.  The last of the eight bytes it sends switches power, so
 * everything that uses the chain sends s3_chain_pins as it stands.  The bits (read out of the games'
 * programs, the same in all of them; in play the byte is 0x6c):
 *   0x08 0x20 0x04   the speaker amplifier (s3amp.c)
 *   0x40             the node boards: flippers, START, ACTION (input_s3bus.c)
 *   0x01 0x80        set by the game in a special mode only; never sent here
 * Two threads change it, each its own bits: s3_chain_set and s3_chain_clear only. */
#define S3_PIN_NODES 0x40
extern unsigned char s3_chain_pins;
static inline void s3_chain_set(unsigned char bits)   { __atomic_or_fetch(&s3_chain_pins, bits, __ATOMIC_SEQ_CST); }
static inline void s3_chain_clear(unsigned char bits) { __atomic_and_fetch(&s3_chain_pins, (unsigned char)~bits, __ATOMIC_SEQ_CST); }
static inline unsigned char s3_chain_now(void)        { return __atomic_load_n(&s3_chain_pins, __ATOMIC_SEQ_CST); }
int s3_chain_open(void);
int s3_chain_send(int fd);

#endif
