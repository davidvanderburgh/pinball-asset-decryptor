# PAD-2456: Send to machine checks files while they arrive

A Send used to read every file it had written back only after the last one was there: the machine's card sat unread
for the whole upload, then the Send waited on it. Now a second connection reads files back behind the upload, so
little is left when the last byte lands. What counts as right hasn't changed: a file goes into place only when what the
card holds hashes to what the image holds.

## How

`core/send_arrivals.py` (`Arrivals`) serves every maker's Send: `core/remote_send.py` (Spike 2 and Spike 3, quick, full
and pieces) and `core/remote_send_jjp.py` (JJP and the makers that share it).

- `expect()` names a file about to go, and what it must hash to. The object it returns is told how many of the file's
  first bytes are written on the machine, and then that all of it is.
- A file of 2 MiB or more is read in 64 MiB parts as they arrive (`padpieces check`), against the sha1s of its 64 KB
  pieces. That drops the pages from memory first, so it reads the card. The last part also checks the length. Smaller
  files, and a machine without the helper, are hashed whole once they are there.
- Over the direct connection, bytes count as arrived only when the helper has said it wrote them (its `S` frame), on
  both lanes.
- `finish()` ends the Send: its own connection takes what is left from the other end, so both cores work on it.
- A second connection that can't be made, drops or goes quiet is never a wrong file. What it left is asked over the
  Send's own connection.
- A wrong file ends the Send as soon as it is seen, not after the rest has gone. Nothing unchecked is renamed.
- A part is read once. Damage to it after that, before the rename, isn't seen; the old check had the same gap
  between its read and the rename, only shorter.

`PAD_SEND_CHECK_AFTER=1` checks everything at the end, files whole.

## Measured

A stand-in of a Godzilla LE 1.17.0 card: the card's own system and login server under qemu, on two cores of the PC,
400 MB of memory, card limited to 20 MB/s each way, 512 MB sent. Seconds from the last byte sent to the check being done:

| 512 MB sent | network | before | now | upload before / now |
|---|---|---|---|---|
| 128 files of 4 MB | 8 MB/s | 26.9 | 0.4 | 77.5 / 77.7 |
| one file | 8 MB/s | 26.9 | 5.3 | 67.3 / 67.2 |
| one file | 16 MB/s | 27.0 | 3.5 | 39.2 / 37.2 |
| full Send, 1.67 GB image.bin, 512 MB of it new (to the end of the Send) | 8 MB/s | 86.7 | 37.7 | 79.3 / 80.7 |

So about 10 s per GB for whole files, and about 23 s per GB of a file updated in pieces. Every game file on the card
matched the image after each Send. Each case was timed once or twice. The card's speed is a limit set for the test and
the cores are the PC's, so a real machine's seconds will differ. No real machine was used, and the other makers' Send
was tested against fakes only, not timed.

Four bytes changed on the card after a file arrived, 16 MB/s: before, refused 58 s later, with all 512 MB sent; now
refused 6 s later, with about half of it sent. The game's files were as before the Send both times.
