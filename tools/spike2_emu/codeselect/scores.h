/* scores.h - one high-score table shared by images that keep their own
 * settings (PAD-1194).
 *
 * pb_lawww (Pinside, 2026-11): "would it be possible to separate 'own
 * highscores' and 'own settings' for multiboot?" - an Original image with
 * everything of its own, and two Heisei images with their own settings but
 * one high-score table between them.
 *
 * WHERE THE TABLE LIVES.  A Spike 2 game keeps /data/nv/<title>/ as eight
 * stores, each a directory of generations named "%08d" (the greatest name is
 * the newest) with a <name>.crc32 sidecar (zlib CRC32 of the file, LE).  The
 * game plays from LKRAM: an 'NFI2' file holding one 'NSEC' section (+12 =
 * CRC32 of everything from +20 to the end) of named blocks, each
 *
 *   tag[4] ('NDAT' | 'NMEM') | len u32 (bytes after this field) | id u32 | ...
 *
 * and on every Spike 2 title the rig's stores hold (read 2026-11-12) the blocks are
 * replay_data, redemption_block, the adjustments (id 0xedfea13d, value/check
 * pairs), the audits (0x242b9532), THE HIGH SCORES (0xee0420dd: element size
 * u32, count u32, then count rows of 96 bytes - 88 on the oldest titles -
 * initials +32, score +72, check +88) and three small ones.  NVM keeps a
 * keyed copy for version migration; the live table is LKRAM's: a generation
 * whose score block alone was changed showed the changed grand champion in
 * attract, everything else as it was (emulator, Godzilla LE 1.16).
 *
 * So the selector hands over that one block and nothing else: the images
 * keep their own settings, audits and the rest of LKRAM.  The boot hook
 * saves the block of the store that booted LAST into the group's file
 * (--scores-save) and loads the group's file into the store about to boot
 * (--scores-load), which writes it as a NEW LKRAM generation.  Every failure
 * leaves the store as the game left it.
 *
 * SPIKE 3 (PAD-2088).  A Spike 3 game keeps the same stores, and its LKRAM
 * the same NFI2 / NSEC framing (the section at +44 too) and the same blocks:
 * replay_data and redemption_block keep their ids (each is the CRC32 of its
 * name), the adjustments, audits and high scores have others - the scores
 * 0x6ce092eb, element size 96 (34 rows on Pokemon, 32 on AC/DC, 80 on
 * Fallout), read 2026-12-13 from AC/DC 0.87, Fallout LE 0.82, Pokemon LE and
 * Pro 0.88, Walking Dead LE 0.92 and Star Wars LE 0.96 booted on the rig.  A
 * Pokemon LE 0.88 generation whose score block alone was swapped showed the
 * swapped grand champion in attract.  So the same swap carries a Spike 3
 * table; a block saved by one platform is never loaded into the other's. */
#ifndef CODESELECT_SCORES_H
#define CODESELECT_SCORES_H

#define SCORES_BLOCK_ID 0xee0420ddu     /* Spike 2 */
#define SCORES_BLOCK_ID_S3 0x6ce092ebu  /* Spike 3 (PAD-2088) */

/* The newest good LKRAM generation in <store>/LKRAM -> its score block,
 * written to <to> (via <to>.part).  0 = saved, 1 = nothing to save (no
 * LKRAM yet, or none that reads), 2 = refused (cannot write).  msg says
 * what happened either way. */
int scores_save(const char *store, const char *to, char *msg, int msglen);

/* <from>'s block -> a new LKRAM generation in <store>/LKRAM, the newest
 * good one with only its score block replaced.  0 = written, 1 = nothing
 * to do (no file, no LKRAM yet, or the table is already that one), 2 =
 * refused (a block of another size or row length: another game version). */
int scores_load(const char *from, const char *store, char *msg, int msglen);

#endif
