"""Tests for semantic waits (`wait_for` / `wait_gone`) and Vision OCR fallback
routing through full SafetyGate context."""

from __future__ import annotations

import asyncio
from io import BytesIO

import pytest
from PIL import Image

from freefall.act.executor import ExecResult
from freefall.brain.loop import Brain, BrainConfig
from freefall.brain.settle import table_has_text
from freefall.capture.ring import FrameRing
from freefall.clock import SessionClock
from freefall.commands import GUIDE_VERBS, MUTATING, Command, Rejected, parse_line
from freefall.elements import ElementStore, ElementTable
from freefall.providers.base import Delta, Provider
from freefall.safety.gate import GATE_FLOOR, SafetyGate
from freefall.safety.killswitch import KillSwitch
from freefall.types import Frame


def _frame(seq: int = 1, w: int = 800, h: int = 600, t: float = 1.0) -> Frame:
    buf = BytesIO()
    Image.new("RGB", (w, h), "white").save(buf, "JPEG")
    return Frame(buf.getvalue(), w, h, t, seq=seq, meta={"captured": t})


class _ScriptedPlanner(Provider):
    name = "scripted:test"

    def __init__(self, replies: list[str]):
        self.replies = list(replies)
        self.turns = 0

    async def stream(self, messages, images=(), tools=(), *, max_tokens=512, timing=None):
        reply = self.replies[self.turns] if self.turns < len(self.replies) else 'done "finished"\n'
        self.turns += 1
        yield Delta(reply, 0)


class _RecordingExecutor:
    class _Held:
        def describe(self):
            return "none"

        def active(self):
            return ()

    def __init__(self):
        self.held = self._Held()
        self.killswitch = KillSwitch()
        self.ran: list[dict] = []

    def reset_seen(self):
        pass

    async def execute(self, cmd, frame, **kw):
        self.ran.append({"verb": cmd.verb, "raw": cmd.raw, "args": dict(cmd.args)})
        return ExecResult(command=cmd, via="fake", posted_t=frame.t)

    async def run(self, cmd, frame, **kw):
        return await self.execute(cmd, frame, **kw)

    def release_all(self):
        return []


# ------------------------------------------------------------------ DSL parsing


def test_parse_wait_for_and_wait_gone():
    c1 = parse_line('wait_for "Download complete"')
    assert isinstance(c1, Command)
    assert c1.verb == "wait_for"
    assert c1.args == {"text": "Download complete", "ms": 5000}

    c2 = parse_line('wait_gone "Loading..." 1500')
    assert isinstance(c2, Command)
    assert c2.verb == "wait_gone"
    assert c2.args == {"text": "Loading...", "ms": 1500}

    assert "wait_for" in GUIDE_VERBS and "wait_gone" in GUIDE_VERBS
    assert "wait_for" not in MUTATING and "wait_gone" not in MUTATING

    # Bounds and validation.
    assert isinstance(parse_line('wait_for "Saved" 5001'), Rejected)
    assert isinstance(parse_line('wait_for ""'), Rejected)
    assert isinstance(parse_line('wait_for "unterminated'), Rejected)
    assert isinstance(parse_line('wait_for "Saved" 1000 press return'), Rejected)
    assert isinstance(parse_line("wait_gone unquoted"), Rejected)
    # Capitalized prose is ignored, not rejected.
    assert parse_line("Wait_for the page to load") is None


def test_floor_marks_semantic_wait_stale():
    gate = SafetyGate(decider=None, profile=GATE_FLOOR)
    assert gate.floor_marks_stale(parse_line('wait_for "Saved"'), (), "com.apple.TextEdit") is True
    assert gate.floor_marks_stale(parse_line('wait_gone "Loading"'), (), "com.apple.Safari") is True


def test_table_has_text_skips_secure_fields():
    table = ElementTable(
        table="t1",
        frame_seq=1,
        width=800,
        height=600,
        elements={
            1: {"n": 1, "role": "AXStaticText", "title": "Download complete", "x": 10, "y": 10, "w": 120, "h": 20},
            2: {"n": 2, "role": "AXSecureTextField", "title": "SecretToken123", "x": 10, "y": 40, "w": 120, "h": 20},
        },
    )
    assert table_has_text(table, "download COMPLETE") is True
    assert table_has_text(table, "SecretToken123") is False
    assert table_has_text(table, "Not present") is False


# ------------------------------------------------------------------ Brain loop


def test_wait_for_completes_when_text_appears_in_same_turn():
    async def run():
        clock = SessionClock()
        ring = FrameRing()
        ring.push(_frame(seq=1, t=clock.now()))
        store = ElementStore()
        store.receive(
            {
                "table": "t1",
                "frame_seq": 1,
                "frame": [800, 600],
                "app": "Safari",
                "elements": [{"n": 1, "role": "AXStaticText", "title": "Loading", "x": 10, "y": 10, "w": 80, "h": 20}],
            }
        )
        planner = _ScriptedPlanner(['wait_for "Saved" 2000\ndone "saved"\n'])
        executor = _RecordingExecutor()
        gate = SafetyGate(decider=None)
        brain = Brain(
            provider=planner,
            decider=None,
            ring=ring,
            executor=executor,
            gate=gate,
            clock=clock,
            config=BrainConfig(max_turns=2, dry_run=True, named_press=True, read_back=False),
            elements=store,
        )

        async def push_later():
            await asyncio.sleep(0.06)
            t = clock.now()
            ring.push(_frame(seq=2, t=t))
            store.receive(
                {
                    "table": "t2",
                    "frame_seq": 2,
                    "frame": [800, 600],
                    "app": "Safari",
                    "elements": [
                        {"n": 1, "role": "AXStaticText", "title": "Saved", "x": 10, "y": 10, "w": 80, "h": 20}
                    ],
                }
            )

        bg = asyncio.create_task(push_later())
        await brain.run("Wait until saved")
        await bg
        return planner.turns, executor.ran

    turns, ran = asyncio.run(run())
    assert turns == 1
    assert any(r["verb"] == "done" for r in ran)


def test_wait_gone_and_timeout_skip_trailing_lines():
    async def run():
        clock = SessionClock()
        ring = FrameRing()
        ring.push(_frame(seq=1, t=clock.now()))
        store = ElementStore()
        store.receive(
            {
                "table": "t1",
                "frame_seq": 1,
                "frame": [800, 600],
                "app": "Safari",
                "elements": [
                    {"n": 1, "role": "AXStaticText", "title": "Still loading", "x": 10, "y": 10, "w": 80, "h": 20}
                ],
            }
        )
        planner = _ScriptedPlanner(['wait_gone "Still loading" 100\nclick 50 50\n', 'done "timed out"\n'])
        executor = _RecordingExecutor()
        gate = SafetyGate(decider=None)
        brain = Brain(
            provider=planner,
            decider=None,
            ring=ring,
            executor=executor,
            gate=gate,
            clock=clock,
            config=BrainConfig(max_turns=2, dry_run=True, named_press=True, read_back=False),
            elements=store,
        )
        await brain.run("Wait for spinner to clear")
        return executor.ran

    ran = asyncio.run(run())
    assert not any(r["verb"] == "click" for r in ran)


def _run_wait_gone(tables, line='wait_gone "Uploading" 250'):
    """Run `line` then a press; `tables` are (elements, truncated), one per
    frame, 60 ms apart. Returns the verbs that ran and the feedback."""

    def table(i, elements, truncated):
        return {
            "table": f"t{i}",
            "frame_seq": i,
            "frame": [800, 600],
            "app": "FixtureApp",
            "truncated": truncated,
            "elements": elements,
        }

    async def run():
        clock = SessionClock()
        ring = FrameRing()
        store = ElementStore()
        ring.push(_frame(seq=1, t=clock.now()))
        store.receive(table(1, *tables[0]))
        executor = _RecordingExecutor()
        brain = Brain(
            provider=_ScriptedPlanner([f"{line}\nclick 50 50\n", 'done "end"\n']),
            decider=None,
            ring=ring,
            executor=executor,
            gate=SafetyGate(decider=None),
            clock=clock,
            config=BrainConfig(max_turns=1, dry_run=True, named_press=True, read_back=False),
            elements=store,
        )

        async def later():
            for i, (elements, truncated) in enumerate(tables[1:], start=2):
                await asyncio.sleep(0.06)
                ring.push(_frame(seq=i, t=clock.now()))
                store.receive(table(i, elements, truncated))

        bg = asyncio.create_task(later())
        await brain.run("Wait for the upload")
        await bg
        return [r["verb"] for r in executor.ran], " ".join(brain.feedback)

    return asyncio.run(run())


UPLOADING = [{"n": 1, "role": "AXStaticText", "title": "Uploading", "x": 10, "y": 10, "w": 80, "h": 20}]
OTHER = [{"n": 1, "role": "AXStaticText", "title": "Files", "x": 10, "y": 10, "w": 80, "h": 20}]


@pytest.mark.parametrize("unproven", [([], False), (OTHER, True)], ids=["empty", "cut-short"])
@pytest.mark.parametrize("before", [[], [(UPLOADING, False)]], ids=["from-the-start", "after-it-showed"])
def test_wait_gone_is_not_met_by_a_list_that_is_empty_or_cut_short(before, unproven):
    ran, feedback = _run_wait_gone([*before, unproven])
    assert "click" not in ran
    assert "wait_timeout" in feedback and "empty or cut short" in feedback


def test_wait_gone_is_met_by_a_complete_list_without_the_text():
    ran, _ = _run_wait_gone([(UPLOADING, False), (OTHER, False)])
    assert "click" in ran


def test_wait_gone_goes_on_once_the_list_is_complete_again():
    ran, _ = _run_wait_gone([(UPLOADING, False), ([], False), (OTHER, False)], 'wait_gone "Uploading" 2000')
    assert "click" in ran


def test_wait_for_still_counts_a_text_in_a_cut_short_list():
    ran, _ = _run_wait_gone([(OTHER, False), (UPLOADING, True)], 'wait_for "Uploading" 2000')
    assert "click" in ran


# ------------------------------------------------------------------ OCR fallback + SafetyGate


def test_ocr_fallback_on_non_truncated_table_still_enforces_full_safety_gate():
    async def run():
        clock = SessionClock()
        ring = FrameRing()
        ring.push(_frame(seq=1, t=clock.now()))
        store = ElementStore()
        # Non-truncated table (e.g. canvas app) with a destructive dialog context.
        store.receive(
            {
                "table": "t1",
                "frame_seq": 1,
                "frame": [800, 600],
                "app": "CanvasApp",
                "truncated": False,
                "elements": [
                    {
                        "n": 1,
                        "role": "AXStaticText",
                        "title": "Delete account permanently?",
                        "dialog": "Delete account permanently? This cannot be undone.",
                        "x": 200,
                        "y": 150,
                        "w": 300,
                        "h": 24,
                    }
                ],
            }
        )
        planner = _ScriptedPlanner(['press "Delete"\n', 'done "stopped"\n'])
        executor = _RecordingExecutor()
        asked: list[str] = []

        async def ask_user(cmd, verdict):
            asked.append(cmd.raw)
            return False  # user declines

        gate = SafetyGate(decider=None, confirmations=True, live=True, confirm=ask_user)
        brain = Brain(
            provider=planner,
            decider=None,
            ring=ring,
            executor=executor,
            gate=gate,
            clock=clock,
            config=BrainConfig(max_turns=2, dry_run=False, named_press=True, read_back=False),
            elements=store,
        )
        brain.supports_ocr_named = lambda: True  # type: ignore[method-assign]

        async def fake_ocr_lookup(name: str, frame: Frame):
            assert name == "Delete"
            return ElementTable(
                table="ocr_1",
                frame_seq=frame.seq,
                width=frame.width,
                height=frame.height,
                elements={1: {"n": 1, "role": "AXButton", "title": "Delete", "x": 320, "y": 240, "w": 80, "h": 28}},
                app="CanvasApp",
            )

        brain.find_named_controls = fake_ocr_lookup  # type: ignore[method-assign]
        await brain.run("Press Delete")
        return asked, executor.ran

    asked, ran = asyncio.run(run())
    # SafetyGate MUST ask before pressing an OCR-located "Delete" button.
    assert asked == ["press #1"]
    assert not any(r["verb"] == "el_press" for r in ran)
