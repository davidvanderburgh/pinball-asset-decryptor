"""The app's server for scripts/shot_pad2815.py: shot_pad2777_host.py's machines, with each maker's own limits."""
import sys

import shot_pad2777_host as base

base.KEPT["192.0.2.42"] = dict(base.KEPT["192.0.2.41"])

if __name__ == "__main__":
    sys.exit(base.host.main(sys.argv[1:]))
