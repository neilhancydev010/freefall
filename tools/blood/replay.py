"""Run the cases Blood printed through Freefall's own functions.

    blood run -- 2000 1 > cases.jsonl
    python tools/blood/replay.py cases.jsonl

Exits 1 when a function and the model disagree, with the smallest-numbered case of each rule.
"""

import json
import sys
from functools import cache
from io import BytesIO
from pathlib import Path

from PIL import Image

from freefall.commands import Command
from freefall.config import Config
from freefall.elements import TEXT_KEYS, parse_element
from freefall.server.dispatch import stale
from freefall.types import Frame

SIZE = (200, 200)
MODES = ("dry-run", "background", "drive", "guide")
MARK = "s3cret-mark"
PASSWORD_ROLES = ("AXSecureTextField", "password text", "password")
# Everything else a client may send about a control: none of it may carry a password field's text.
OTHER_KEYS = ("page_url", "page_title", "editor_file")


@cache
def picture(dot: tuple[int, int] | None) -> bytes:
    """A blank picture, or one with a single changed pixel. PNG, so that only that pixel differs."""
    img = Image.new("RGB", SIZE, "white")
    if dot:
        img.putpixel(dot, (0, 0, 0))
    buf = BytesIO()
    img.save(buf, "PNG", compress_level=1)
    return buf.getvalue()


def run_stale(c: dict) -> bool:
    x, y, x2, y2 = c["x"], c["y"], c["x2"], c["y2"]
    cmd = (
        Command("el_press", {"el": 1, "element": {"x": x, "y": y, "w": 1, "h": 1}}, "press #1"),
        Command("inspect", {"x": x, "y": y, "w": 9, "h": 9}, "inspect"),
        Command("click", {"x": x, "y": y}, "click"),
        Command("drag", {"x1": x, "y1": y, "x2": x2, "y2": y2}, "drag"),
    )[c["verb"]]
    old = Frame(picture(None), *SIZE, 0.0, meta={"display": 0, "scale": 1, "region": [0, 0, 9, 9]})
    meta = {
        "display": 0 if c["same_display"] else 1,
        "scale": 1 if c["same_scale"] else 2,
        "region": [0, 0, 9, 9] if c["same_region"] else [1, 0, 9, 9],
    }
    size = SIZE if c["same_size"] else (SIZE[0] + 1, SIZE[1])
    new = Frame(picture((c["px"], c["py"]) if c["changed"] else None), *size, 0.0, meta=meta)
    return stale(cmd, old, old if c["same_frame"] else new, c["age_ms"] / 1000)


def run_secret(c: dict) -> int:
    wire = {"role": c["before"] + c["role"] + c["after"], "x": 1, "y": 1, "w": 9, "h": 9}
    wire |= {k: f"{MARK} {k}" for i, k in enumerate(TEXT_KEYS) if c["sent"] >> i & 1}
    el = parse_element(wire, *SIZE)
    kept = sum(1 << i for i, k in enumerate(TEXT_KEYS) if k in el)
    full = parse_element(wire | dict.fromkeys(OTHER_KEYS, MARK), *SIZE)
    leaked = MARK in json.dumps({k: v for k, v in full.items() if k not in TEXT_KEYS})
    return -1 if leaked and c["role"] in PASSWORD_ROLES else kept


def run_limits(c: dict) -> int:
    return Config(max_turns=c["max_turns"]).turns_for(MODES[c["mode"]])


RULES = {"stale": run_stale, "secret": run_secret, "limits": run_limits}


def main(path: str) -> int:
    seen, wrong = dict.fromkeys(RULES, 0), dict.fromkeys(RULES, 0)
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        d = json.loads(line)
        rule, got = d["rule"], RULES[d["rule"]](d["case"])
        seen[rule] += 1
        if got != d["want"]:
            wrong[rule] += 1
            if wrong[rule] == 1:
                print(f"{rule}: freefall says {got}, the model says {d['want']}: {json.dumps(d['case'])}")
    for rule, n in seen.items():
        print(f"{rule}: {n} cases, {wrong[rule]} differ")
    return 1 if any(wrong.values()) or not all(seen.values()) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
