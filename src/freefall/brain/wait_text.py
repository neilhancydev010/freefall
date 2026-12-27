"""`wait for "text"` and `wait gone "text"`: wait until the element table
lists a text, or stops listing it.

`wait MS` makes the model guess how long an upload, a search or a dialog
takes: too short costs another turn, too long is dead time. Here the brain
reads the client's own tables (ax.elements) as they arrive and ends the wait
on the one that answers, with no model call. MS is only the most it may take.

What it does not claim:
- A table read before the step's last action says nothing about its effect, so
  only a table for a later frame counts. A screen that did not change sends no
  frame: after GRACE_S the newest table is taken as current.
- "Gone" needs a text that was listed first. One never seen may not have
  appeared yet ("Uploading" right after Upload), so it ends as `not_seen`.
- An empty or cut-off table proves no absence.
- What the user or the model typed into a field is not a result: a text
  field counts by its label, never by its value.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from ..capture.ring import shows_after
from ..elements import ElementStore, ElementTable
from .settle import STOP_POLL_S
from .table_proof import TEXT_ROLES

GRACE_S = 1.0  # how long a new table, or the first sight of a text to go, may take
GONE_STILL_S = 0.25  # a list redrawn from scratch is briefly without its rows
NAME_KEYS = ("title", "label", "placeholder", "help")  # what a user can read: not `id`


@dataclass
class TextWait:
    """How one text wait ended: met | missed | not_seen | no_table | stopped."""

    reason: str
    waited_s: float


def _pattern(text: str) -> re.Pattern:
    """The text as whole words in any case, spaces collapsed ("Save" is not in
    "Autosaved"). Only ASCII letters and digits mark a word's edge: Chinese and
    Japanese write no spaces between words."""
    t = " ".join(text.split())
    word = "[A-Za-z0-9_]"
    before = f"(?<!{word})" if re.match(word, t) else ""
    after = f"(?!{word})" if re.search(f"{word}$", t) else ""
    return re.compile(before + re.escape(t) + after, re.I)


def lists_text(table: ElementTable, text: str, *, hidden: bool = False) -> bool:
    """Whether an element of the table shows `text`. `hidden`: also those
    scrolled out of view (still there, so not gone)."""
    find = _pattern(text).search
    for el in [*table.elements.values(), *(table.offscreen if hidden else ())]:
        keys = NAME_KEYS if el.get("role") in TEXT_ROLES else (*NAME_KEYS, "value")
        if any(isinstance(v := el.get(k), str) and find(v) for k in keys):
            return True
    return False


async def wait_text(
    store: ElementStore,
    ring,
    clock,
    text: str,
    *,
    gone: bool,
    cap_s: float,
    acted: tuple[float, float | None] | None = None,
    seen: bool = False,
    stopped: Callable[[], bool] = lambda: False,
) -> TextWait:
    """Wait at most `cap_s`. `acted`: when the step's last action was posted
    (session time, client time), None when it posted nothing. `seen`: the text
    was listed on the table the step was planned on."""
    t0 = clock.now()
    absent_since: float | None = None
    read = False  # a table that counts came

    def current(t: ElementTable | None) -> bool:
        if t is None:
            return False
        if acted is None or clock.now() - t0 >= GRACE_S:
            return True
        return any(f.seq <= t.frame_seq and shows_after(f, *acted) for f in ring.latest(1 << 16))

    while True:
        now = clock.now()
        waited = now - t0
        if stopped():
            return TextWait("stopped", waited)
        table, wake = store.latest, cap_s
        if current(table):
            read = True
            if lists_text(table, text, hidden=gone):
                if not gone:
                    return TextWait("met", waited)
                seen, absent_since = True, None
            elif gone and len(table) and not table.truncated:
                if absent_since is None:
                    absent_since = now
                if seen and now - absent_since >= GONE_STILL_S:
                    return TextWait("met", waited)
                if not seen and waited >= GRACE_S:
                    return TextWait("not_seen", waited)
                wake = (absent_since - t0 + GONE_STILL_S) if seen else GRACE_S
            else:
                absent_since = None
        if waited >= cap_s:
            return TextWait("missed" if read else "no_table", waited)
        if waited < GRACE_S:
            wake = min(wake, GRACE_S)
        await store.next_update(max(0.001, min(wake - waited, cap_s - waited, STOP_POLL_S)))


def ended_early(line: str, text: str, gone: bool, end: TextWait) -> str:
    """What the planner is told when the wait ended without its answer."""
    after = f"after {end.waited_s:.1f} s"
    if end.reason == "not_seen":
        why = f"{text!r} was not on the element list, so it may be done already or may never have started"
    elif end.reason == "no_table":
        why = f"no newer element list came {after}, so whether {text!r} is there is not known"
    else:
        why = f"{text!r} was {'still' if gone else 'not'} on the element list {after}"
    return f"{line}: {why}. The lines after it did not run. Look at the new screenshot and plan from there."
