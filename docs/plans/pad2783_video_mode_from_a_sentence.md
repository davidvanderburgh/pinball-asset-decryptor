# A video mode from a sentence (PAD-2783)

Video modes tab > New video mode > Describe it.

1. `core/mode_writer.py` (Qwen3-4B, on the processor) answers a fixed form: kind, name, goal, who and what, sounds.
2. `core/video_mode/from_words.py` checks the form against the sentence. Numbers are read from the sentence by PAD, not
   by the model. A word of the sentence that is in no line of the plan is shown as left out, before anything is painted.
3. `from_words.build` starts from the kind's own starter (`kinds.py`, `kinds_buttons.py`) and sets it up. The result
   plays at once with drawn shapes.
4. `core/video_mode/word_art.py` paints each picture (`core/picture_maker.py`), cuts it out (`core/cutout.py`), brings
   it to the size the starter has for it, and puts it in. The sounds come from `core/sound_maker.py`.
5. `webui/vmode_words_ui.py` runs it as a job in a folder of its own and adopts the folder at the end, so a half made
   mode is never in the project. Stop keeps what is done.

Only the seven kinds above are offered: each has a starter that wins and loses without a hand written rule.

Scenery is dimmed and softened, dark things get a thin light edge, and a chase's ground is never near black, so what
moves can be seen.
