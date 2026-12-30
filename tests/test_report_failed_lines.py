"""The console of `freefall run` says when an allowed line failed.

The report printed only the gate's verdict, so a line that failed looked like
one that worked: `gate: allow ...` and nothing else (public #63, `open` from
`freefall run --live`).
"""

import asyncio
import io

import pytest

from freefall import typed_text
from freefall.act.executor import ExecResult
from freefall.brain.loop import NO_ACKNOWLEDGEMENT, REPORT_ERROR_CHARS, STOPPED_BEFORE_SEND, Printer

from test_brain import make


def run(script, error=None, go_on=False, dry_run=False):
    """One run's printed lines, result and provider. `error`: what every
    mutating line comes back with. `go_on`: as the app's brain, which plans
    again after a refused line instead of stopping."""
    brain, provider, _, _ = make(script, dry_run=dry_run, app_response_timeout_s=0.01, verify_done=False)
    provider.chunk = 10_000
    brain.executor.live = not dry_run
    brain.stops_on_refused_line = not go_on
    out = io.StringIO()
    brain.print = Printer(brain.clock, out)
    if error is not None:
        real = brain.executor.execute

        async def execute(cmd, frame):
            return await real(cmd, frame) if cmd.verb == "done" else ExecResult(cmd, error=error)

        brain.executor.execute = execute
    result = asyncio.run(brain.run("test"))
    # Without the "[  0.123] " clock.
    return [line.split("] ", 1)[-1] for line in out.getvalue().splitlines()], result, provider


def outcomes(lines):
    return [line.strip() for line in lines if line.startswith(("  FAILED", "  UNKNOWN"))]


def test_a_failed_open_is_reported_right_after_its_gate_line():
    lines, result, _ = run('open "Notepad"\n')
    assert result.status == "stopped"
    at = next(i for i, line in enumerate(lines) if line.startswith("  gate: allow"))
    assert lines[at + 1] == "  FAILED open: open needs the Freefall app client"


@pytest.mark.parametrize("dry_run", [False, True])
def test_a_line_that_ran_reports_no_failure(dry_run):
    lines, _, _ = run("click 10 10\n", dry_run=dry_run)
    assert any(line.startswith("  gate: allow") for line in lines)
    assert outcomes(lines) == []


def test_a_click_refused_after_the_focus_moved_is_reported_when_the_run_goes_on():
    lines, result, provider = run(["click 10 10\n", 'done "ok"\n'], error="stale_target", go_on=True)
    assert outcomes(lines) == ["FAILED click: stale_target"]
    assert len(provider.calls) == 2, "the app's brain plans again"


def test_a_line_without_an_answer_is_unknown_never_failed():
    lines, _, _ = run("click 10 10\n", error=NO_ACKNOWLEDGEMENT)
    assert outcomes(lines) == ["UNKNOWN click: sent, no acknowledgement (it may have run)"]


def test_a_line_stopped_before_it_was_sent_is_skipped_not_failed():
    lines, _, _ = run("click 10 10\n", error=STOPPED_BEFORE_SEND)
    assert outcomes(lines) == []
    assert any("SKIPPED click" in line for line in lines)


def test_a_typed_value_in_the_error_never_prints_even_where_it_is_cut():
    secret = "hunter2 correct horse battery"
    typed_text.remember(secret, "password")
    # The cut falls inside the value, which then no longer matches a scrub.
    error = "x" * (REPORT_ERROR_CHARS - 12) + " " + secret
    lines, _, _ = run("click 10 10\n", error=error)
    (line,) = outcomes(lines)
    assert "hunter2" not in line


def test_a_long_or_multiline_error_prints_as_one_short_line():
    lines, _, _ = run("click 10 10\n", error="first\nsecond\r\n" + "y" * 1000)
    (line,) = outcomes(lines)
    assert line.startswith("FAILED click: first second y") and line.endswith("...")
    assert len(line) <= len("FAILED click: ") + REPORT_ERROR_CHARS
