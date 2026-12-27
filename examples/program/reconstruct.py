"""A stand-in for a command-line tool: an analysis, a simulation, a firmware loader, rsync...
It knows nothing about labfsm: it prints its progress and ends with an exit code.

    python examples/program/reconstruct.py --run 7 --out /tmp/run7.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--run", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--seconds", type=float, default=1.0)
    args = parser.parse_args()
    for percent in range(0, 101, 10):
        print(f"progress {percent}%", flush=True)
        if args.run == 13 and percent == 50:
            sys.exit("error: run 13 has no calibration")  # exit code 1, text on stderr
        time.sleep(args.seconds / 11)
    args.out.write_text(json.dumps({"run": args.run, "tracks": 1234}))
