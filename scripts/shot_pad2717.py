"""PAD-2717 shots: the Network tab's Duel card, with Duel on the card and (after) a code for a rival over the internet.

    python scripts/shot_pad2717.py <repo to run> <out dir> --prefix before|after --source <project>

PAD-2600's harness: a scratch copy of a project, nothing written to a card.
"""
import sys

import shot_pad2600 as S


def staged(after):
    keys = ["game_history", "race_best", "duel"]
    return {"service_menu": {"on": keys, "pages": [{"id": "ex", "name": "Extras", "keys": keys, "under": "machine"}]},
            "duel": dict({"name": "GARAGE"}, **({"code": "GDZ7K2MN"} if after else {}))}


if __name__ == "__main__":
    S.staged = staged
    sys.exit(S.main())
