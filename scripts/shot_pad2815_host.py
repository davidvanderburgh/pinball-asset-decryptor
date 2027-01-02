"""The app's server for scripts/shot_pad2815.py: shot_pad2777_host.py's machines.  Only the Stern has a PIN on its card."""
import sys

import shot_pad2777_host as base

base.KEPT["192.0.2.42"] = dict(base.KEPT["192.0.2.41"])


class NoPin:
    Rules = base.Plugin.Rules


base.house_rules._plugin = lambda machine: base.Plugin if machine.address == "192.0.2.71" else NoPin

if __name__ == "__main__":
    sys.exit(base.host.main(sys.argv[1:]))
