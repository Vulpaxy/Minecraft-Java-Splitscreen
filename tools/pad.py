"""Drive a fake controller (MCSPLIT_FAKE_PADS) from the command line, for
end-to-end tests against real game copies.

  python tools/pad.py <dir> <player> tap <code> [seconds]
  python tools/pad.py <dir> <player> hold <code>=<value> ... [for <seconds>]
  python tools/pad.py <dir> <player> cursor <x> <y>     # menu cursor to window coords
  python tools/pad.py <dir> <player> state

<dir> holds pad<player>.json (the fake pads) and state.json
(MCSPLIT_STATE_FILE)."""

import json
import os
import sys
import time


def _retry(fn):
    # the app may have the file open for a moment (Windows won't replace it then)
    for _ in range(50):
        try:
            return fn()
        except (PermissionError, json.JSONDecodeError):
            time.sleep(0.01)
    return fn()


def write(d, n, codes):
    path = os.path.join(d, f"pad{n}.json")
    with open(path + ".tmp", "w") as f:
        json.dump({"codes": codes}, f)
    _retry(lambda: os.replace(path + ".tmp", path))


def state(d, n):
    def read():
        with open(os.path.join(d, "state.json")) as f:
            return json.load(f)[str(n)]
    return _retry(read)


def main():
    d, n, cmd = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    args = sys.argv[4:]
    if cmd == "tap":
        write(d, n, {args[0]: 1})
        time.sleep(float(args[1]) if len(args) > 1 else 0.15)
        write(d, n, {})
        time.sleep(0.1)
    elif cmd == "hold":
        secs = None
        if "for" in args:
            i = args.index("for")
            secs = float(args[i + 1])
            args = args[:i]
        write(d, n, {k: float(v) for k, v in (a.split("=") for a in args)})
        if secs is not None:
            time.sleep(secs)
            write(d, n, {})
    elif cmd == "cursor":
        tx, ty = float(args[0]), float(args[1])
        end = time.time() + 15
        while time.time() < end:
            st = state(d, n)["state"]
            dx, dy = tx - st["cx"], ty - st["cy"]
            if abs(dx) < 4 and abs(dy) < 4:
                break
            codes = {}
            for axis, v in (("leftx", dx), ("lefty", dy)):
                mag = min(1.0, 0.35 + abs(v) / 150)
                if abs(v) >= 4:
                    codes[f"pad:{axis}{'+' if v > 0 else '-'}"] = mag
            write(d, n, codes)
            time.sleep(0.03)
        write(d, n, {})
        time.sleep(0.1)
        print(state(d, n)["state"])
    elif cmd == "state":
        print(json.dumps(state(d, n), indent=1))


if __name__ == "__main__":
    main()
