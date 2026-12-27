"""`wait for "text"` and `wait gone "text"`: the wait ends on the element table
that answers it, not on a guessed time (brain/wait_text.py)."""

from __future__ import annotations

import asyncio
import time

import pytest

from brain_host import as_brain_host
from freefall.brain import wait_text as wt
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import Command, Rejected, parse_line
from freefall.elements import ElementStore
from freefall.providers.fake import FakeProvider
from freefall.types import Frame
from test_elements import FIELD, H, SEARCH, SEND, W, client, payload, table
from test_server import HEADER, frame, send, until

BUSY = dict(n=6, role="AXStaticText", value="Uploading 3 files", x=4, y=34, w=80, h=14)
SAVED = dict(n=7, role="AXStaticText", value="Saved", x=4, y=34, w=80, h=14)


@pytest.fixture(autouse=True)
def _mac_brain(monkeypatch):
    as_brain_host(monkeypatch, "macos")


# ----------------------------------------------------------------- grammar
@pytest.mark.parametrize(
    ("line", "until_", "gone", "ms"),
    [
        ('wait for "Saved"', "Saved", False, 5000),
        ('wait for "Saved" 800', "Saved", False, 800),
        ("wait until 'Saved' 800ms", "Saved", False, 800),
        ('wait gone "Uploading" 10000', "Uploading", True, 10000),
        (r'WAIT FOR "Say \"hi\"", 900', 'Say "hi"', False, 900),
    ],
)
def test_the_line_parses(line, until_, gone, ms):
    p = parse_line(line, elements=table(FIELD))
    assert isinstance(p, Command) and p.verb == "wait", p
    assert p.args == {"ms": ms, "until": until_, "gone": gone}


def test_bad_lines_are_rejected_and_wait_ms_is_unchanged():
    t = table(FIELD)
    assert "has none" in parse_line('wait for "Saved"').reason  # no list this turn: it could never end
    assert "0-10000" in parse_line('wait for "Saved" 10001', elements=t).reason
    assert "text on screen" in parse_line('wait for " "', elements=t).reason
    assert "text on screen" in parse_line(f'wait for "{"x" * 121}"', elements=t).reason
    assert isinstance(parse_line('wait for "Saved', elements=t), Rejected)
    assert parse_line("wait for it", elements=t).reason == "wait needs MS"
    assert parse_line("wait 200", elements=t).args == {"ms": 200}


# ----------------------------------------------------------------- matching
def test_what_counts_as_listed():
    t = table(FIELD, SEND, BUSY)
    assert wt.lists_text(t, "uploading") and wt.lists_text(t, "Uploading  3 FILES")
    assert not wt.lists_text(t, "load")  # whole words
    assert not wt.lists_text(t, "send-button")  # an id is not on screen
    typed = table({**FIELD, "value": "Siam"})
    assert not wt.lists_text(typed, "Siam")  # what was typed is not a result
    assert wt.lists_text(typed, "Search")
    assert wt.lists_text(table({**SAVED, "value": "已完成了"}), "完成")


# ----------------------------------------------------------------- the wait
def run_wait(text, tables, *, gone=False, cap_s=2.0, acted=False, **kw):
    """Wait while `tables` arrive as (delay, table, new_frame)."""

    async def go():
        clock, ring, store = SessionClock(), FrameRing(16), ElementStore()

        def show(t, new_frame=True):
            if new_frame:
                ring.push(Frame(b"", W, H, clock.now()))
            t.frame_seq = ring.newest().seq
            store.put(t)

        show(tables[0])
        await asyncio.sleep(0.01)
        since = (clock.now(), None) if acted else None

        async def later():
            for delay, *rest in tables[1:]:
                await asyncio.sleep(delay)
                show(*rest)

        task = asyncio.create_task(later())
        end = await wt.wait_text(store, ring, clock, text, gone=gone, cap_s=cap_s, acted=since, **kw)
        task.cancel()
        return end

    return asyncio.run(go())


def test_it_ends_on_the_table_that_lists_the_text():
    end = run_wait("Saved", [table(BUSY), (0.2, table(SAVED))])
    assert end.reason == "met" and 0.15 < end.waited_s < 0.6


def test_it_misses_at_its_ms():
    end = run_wait("Saved", [table(BUSY)], cap_s=0.3)
    assert end.reason == "missed" and 0.3 <= end.waited_s < 0.6


def test_a_table_from_before_the_action_does_not_answer():
    end = run_wait("Saved", [table(SAVED), (0.1, table(BUSY)), (0.2, table(SAVED))], acted=True)
    assert end.reason == "met" and end.waited_s >= 0.25


def test_a_screen_that_did_not_change_counts_after_the_grace(monkeypatch):
    monkeypatch.setattr(wt, "GRACE_S", 0.2)
    end = run_wait("Saved", [table(SAVED)], acted=True)
    assert end.reason == "met" and 0.2 <= end.waited_s < 0.6


def test_gone_ends_once_the_text_stays_away():
    # One table without it (a list redrawn) does not end the wait.
    tables = [table(BUSY), (0.1, table(FIELD)), (0.1, table(BUSY)), (0.1, table(FIELD))]
    end = run_wait("Uploading", tables, gone=True)
    assert end.reason == "met" and end.waited_s >= 0.3 + wt.GONE_STILL_S - 0.05


def test_gone_never_seen_is_not_called_gone(monkeypatch):
    monkeypatch.setattr(wt, "GRACE_S", 0.4)
    assert run_wait("Uploading", [table(FIELD)], gone=True).reason == "not_seen"
    late = run_wait("Uploading", [table(FIELD), (0.2, table(BUSY)), (0.5, table(FIELD))], gone=True)
    assert late.reason == "met" and late.waited_s > 0.7


def test_an_empty_cut_off_or_scrolled_table_proves_nothing_gone():
    cut = table(FIELD)
    cut.truncated = True
    scrolled = table(FIELD)
    scrolled.offscreen = [{**BUSY, "offscreen": True}]
    for t in (table(), cut, scrolled):
        assert run_wait("Uploading", [t], gone=True, seen=True, cap_s=0.5).reason == "missed"


def test_a_stop_ends_it_at_once():
    end = run_wait("Saved", [table(BUSY)], stopped=lambda: True)
    assert end.reason == "stopped" and end.waited_s < 0.1


# ----------------------------------------------------------------- a whole run
def play(monkeypatch, script, after_press, *, first=(SEARCH, BUSY)):
    """A background run against a fake client. `after_press`: (delay, elements)
    tables it sends once `press #2` ran. Returns the lines the client got, what
    the planner was told on its second turn, and how long the run took."""
    asked = []

    class Planner(FakeProvider):
        async def stream(self, messages, **kwargs):
            asked.append("\n".join(str(m.content) for m in messages))
            async for piece in super().stream(messages, **kwargs):
                yield piece

    monkeypatch.setattr("freefall.server.session.get_provider", lambda *_: Planner(script=script))

    async def show(ws):
        for i, (delay, els) in enumerate(after_press):
            await asyncio.sleep(delay)
            shot = frame(18 + i, "red" if i % 2 else "blue")
            await ws.send(HEADER.pack(1, time.time(), 18 + i) + shot[HEADER.size :])
            await send(ws, "media.frame.meta", seq=18 + i, display=7)
            await send(ws, "ax.elements", **payload(*els, table=f"t{2 + i}", seq=18 + i))

    async def run():
        lines, shows = [], None
        async with client(monkeypatch=monkeypatch) as (ws, s):
            await send(ws, "ax.elements", **payload(*first))
            await asyncio.sleep(0.05)
            t0 = time.monotonic()
            await send(ws, "input.text.append", text="search")
            while True:
                c = (await until(ws, "computer.commands"))["cmds"][0]
                lines.append(c["line"])
                await send(ws, "computer.command.results", results=[dict(cmd_id=c["cmd_id"], at=time.time(), ok=True)])
                if c["line"] == "press #2":
                    shows = asyncio.create_task(show(ws))
                if c["line"].startswith("done"):
                    break
            if shows:
                await shows
            return lines, asked, time.monotonic() - t0

    return asyncio.run(run())


def test_a_run_goes_on_with_element_lines_when_the_text_comes(monkeypatch):
    lines, asked, took = play(
        monkeypatch,
        ['press #2\nwait for "Saved" 8000\npress #2\ndone "ok"\n'],
        [(0.3, (SEARCH, SAVED))],
    )
    # The client only ever sees a plain wait: older clients need no change.
    assert lines[:3] == ["press #2", "wait 0", "press #2"]
    assert lines[-1] == 'done "ok"' and took < 6


def test_a_missed_wait_drops_the_rest_of_the_turn_and_the_run_goes_on(monkeypatch):
    lines, asked, _ = play(
        monkeypatch,
        ['press #2\nwait for "Saved" 600\npress #3\ndone "wrong"\n', 'done "ok"\n'],
        [(0.1, (SEARCH, SEND, BUSY))],
        first=(SEARCH, SEND, BUSY),
    )
    assert lines == ["press #2", "wait 0", 'done "ok"']
    assert "'Saved' was not on the element list" in asked[1]
    assert "ended without it" in asked[1] and "The user interrupted" not in asked[1]


def test_a_point_from_the_old_screenshot_is_not_clicked_after_it(monkeypatch):
    lines, asked, _ = play(
        monkeypatch,
        ['press #2\nwait gone "Uploading" 8000\nclick 40 30\n', 'done "ok"\n'],
        [(0.1, (SEARCH, SAVED))],
    )
    assert lines == ["press #2", "wait 0", 'done "ok"']
    assert "Aim on the new screenshot" in asked[1]


def test_the_prompt_offers_it_only_with_an_element_list():
    from freefall.brain.prompt import system_prompt

    assert 'wait gone "text"' in system_prompt(elements=True)
    assert 'wait gone "text"' not in system_prompt()
