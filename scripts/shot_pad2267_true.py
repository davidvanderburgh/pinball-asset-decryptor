"""PAD-2267 proof shot: "is true" / "is false" in the Modes tab's Blocks, for an If on bits of a variable.

    python scripts/shot_pad2267_true.py <repo to run> <out dir> --prefix before|after

<prefix>_bit_true.png: Ben's two checks of a drop target bank. Before, each types the bit's value twice; after, the
second one says "is true" and its list is laid open. Same scratch project as shot_pad2267.py, which serves the page.
"""
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import shot_pad2267 as S  # noqa: E402


def program(after):
    num = lambda v: {"k": "num", "v": v}                            # noqa: E731

    def check(bit, true):
        return {"op": "if", "cond": {"k": "cmp", "op": "!=" if true else "=", "b": num(0 if true else bit),
                                     "a": {"k": "op", "op": "&", "a": S.TARGETS, "b": num(bit)}},
                "then": [{"op": "score", "points": num(1000)}], "else": []}
    return {"name": "TARGET BANK", "seconds": 60, "vars": [{"name": "targets", "reset": "mode"}],
            "scripts": [{"hat": {"kind": "any_shot"}, "do": [check(1, False), check(2, after)]}]}


def shoot(page, out, prefix):
    # driven like a person would: the list's own choices, not only a saved program
    sel = page.locator("select:has(option[value='<='])").nth(1)
    sel.scroll_into_view_if_needed()
    if prefix == "after":
        rights = lambda: page.evaluate("document.querySelectorAll('.bk-rep.num input').length")     # noqa: E731
        print("opens as", sel.input_value(), "boxes", rights())
        sel.select_option("=")
        time.sleep(.5)
        print("picked =: boxes", rights(), "values", page.evaluate("[...document.querySelectorAll('.bk-rep.num input')].map(i => i.value).join()"))
        for pick in ("false", "true"):
            sel.select_option(pick)
            time.sleep(.5)
            print("picked", pick, "shows", sel.input_value(), "boxes", rights())
    print(sel.evaluate("""e => { e.size = e.options.length; e.style.height = "auto";
        return [...e.options].map(o => o.text).join(" | "); }"""))
    time.sleep(1)
    page.screenshot(path=os.path.join(out, "%s_bit_true.png" % prefix))


if __name__ == "__main__":
    S.main(program, shoot)
