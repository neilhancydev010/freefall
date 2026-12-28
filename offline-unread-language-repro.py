"""Run from the repo root: .venv/bin/python repro.py"""
import asyncio

from freefall.commands import parse_line
from freefall.elements import parse_table
from freefall.safety.gate import SafetyGate


async def press(name, *others):
    els = [dict(n=n, role="AXButton", title=t, x=2, y=2, w=24, h=8) for n, t in enumerate((name, *others), 1)]
    table = parse_table(dict(table="t", frame_seq=1, frame=[768, 480], elements=els))
    gate = SafetyGate(None, platform="macos")  # no decider: the offline check
    v = await gate.assess(parse_line("press #1", elements=table), screen=list(table.elements.values()))
    print(f"{name:10} {'ASKS' if v.action == 'confirm' else 'runs without asking'}")


async def main():
    for name in ("Delete", "Löschen", "Usuń", "Wyślij", "Zapłać", "Ištrinti", "Șterge"):
        await press(name)
    await press("Sil", "Gönder", "Şifre", "Kaldır", "Bağış yap")  # Turkish: delete, in a Turkish app
    for name in ("Save", "Guardar", "Schließen"):
        await press(name)


asyncio.run(main())
