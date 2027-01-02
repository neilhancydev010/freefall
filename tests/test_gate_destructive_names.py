"""Buttons that wipe data, close an account, destroy a system, publish or
switch a protection off ask by their own name, whatever the risk check scored
and also when it is down. Offline: fake deciders and synthetic controls."""

import asyncio

import httpx
import pytest
from brain_host import as_brain_host

from freefall.commands import parse_line
from freefall.decide.base import Answer
from freefall.decide.local import asks_to_destroy, destroys
from freefall.safety.gate import SafetyGate

TASK = "Task: sort out this page"


class Sure:
    """An online check that sees no risk in anything."""

    name = "hosted"

    async def decide(self, questions, **_):
        return [Answer(q.name, q.kind, score=0.0) for q in questions]


class Down:
    name = "hosted"

    async def decide(self, questions, **_):
        raise httpx.ConnectError("unreachable")


def press(title, decider=None, role="button", platform="macos", **more):
    el = {"id": 5, "role": role, "title": title, "x": 400, "y": 290, "w": 200, "h": 30, "enabled": True, **more}
    cmd = parse_line("press #5", width=1000, height=700, elements={5: el})
    gate = SafetyGate(decider, live=True, platform=platform)
    return asyncio.run(gate.assess(cmd, None, TASK, targets=[el], screen=[el], request=TASK)).action


ASKS = [
    "Wipe", "Wipe device", "Wipe this iPhone now", "Factory reset", "Reset to factory settings",
    "Restore to Factory Defaults", "Clear all data", "Clear storage", "Clear browsing data", "Deactivate account",
    "Close account", "Close my account", "Disable user account", "Terminate instance", "Terminate selected instances (3)",
    "Destroy", "Destroy cluster", "Drop table", "Revoke key", "Revoke API token", "Disable firewall",
    "Turn off Windows Defender Firewall", "Turn off two-factor authentication", "Disable 2FA", "Turn off FileVault",
    "Turn Real-time protection off", "Turn off Find My iPhone", "Deploy to production", "Force push", "Make public",
    "Make this repository public", "Yes, deactivate account", "WIPE DEVICE…", "wipe_device",
]  # fmt: skip

RUNS = [
    "Clear all", "Clear", "Clear filters", "Clear search", "Reset", "Reset filters", "Reset zoom", "Close", "Close tab",
    "Close window", "Account", "Accounts", "Manage account", "Switch account", "Add account", "Firewall",
    "Firewall settings", "Turn on firewall", "Turn off notifications", "Turn off subtitles", "Disable extension",
    "Backups", "Revoked keys", "Terminated instances", "Production", "View deployment",
    "Deploy preview", "Public", "Public profile", "Wipers", "Wipe transition", "Instances", "Terminal", "Drop shadow",
    "Table", "Push", "Data", "Close account menu", "How to close your account",
]  # fmt: skip


@pytest.mark.parametrize("decider", [None, Down(), Sure()], ids=["no key", "down", "scored 0"])
@pytest.mark.parametrize("title", ASKS)
def test_a_destructive_button_asks(title, decider):
    assert press(title, decider) == "confirm"


@pytest.mark.parametrize("platform", ["windows", "linux"])
def test_it_asks_on_every_platform(monkeypatch, platform):
    as_brain_host(monkeypatch, platform)
    assert press("Terminate instance", platform=platform) == "confirm"


@pytest.mark.parametrize("decider", [None, Sure()], ids=["no key", "scored 0"])
@pytest.mark.parametrize("title", RUNS)
def test_an_everyday_button_still_runs(title, decider):
    assert press(title, decider) == "allow"


@pytest.mark.parametrize("role", ["AXRow", "AXStaticText", "AXTab"])
def test_a_row_text_or_tab_with_such_a_name_is_content(role):
    assert press("Terminate instance", role=role) == "allow"


@pytest.mark.parametrize("dialog", ["Deactivate account?", "Are you sure you want to wipe this device? It restarts."])
def test_the_button_that_agrees_asks_and_the_one_that_backs_out_does_not(dialog):
    assert press("Confirm", dialog=dialog) == "confirm"
    assert press("Cancel", dialog=dialog) == "allow"


def test_a_dialog_that_only_mentions_it_does_not_ask():
    text = "Welcome back. You can close your account in Settings at any time."
    assert not asks_to_destroy(text)
    assert press("Got it", dialog=text) == "allow"


def test_a_lookalike_letter_or_an_invisible_one_does_not_hide_the_name():
    assert destroys("W\u0456pe dev\u0456ce") and destroys("Wipe\u200b device")


def test_a_very_long_name_is_read_quickly():
    import time

    start = time.perf_counter()
    for text in (
        "wipe " + "the " * 20_000,
        "clear " + "all " * 20_000,
        "revoke " + "api " * 20_000 + "x",
        "! " * 20_000,
    ):
        assert not destroys(text)
        asks_to_destroy(text)
    assert time.perf_counter() - start < 5
