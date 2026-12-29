import asyncio
from freefall.commands import parse_line
from freefall.elements import parse_table
from freefall.safety.gate import SafetyGate


async def press(name):
    el = dict(n=1, role="AXButton", title=name, x=2, y=2, w=24, h=8)
    table = parse_table(dict(table="t", frame_seq=1, frame=[768, 480], elements=[el]))
    v = await SafetyGate(None, platform="macos").assess(parse_line("press #1", elements=table))
    print(f"{name:26}{'ASKS' if v.action == 'confirm' else 'runs without asking'}")


NAMES = ["Delete", "Löschen", "Poista", "Lähetä", "Maksa", "Ta bort", "Skicka", "Köp", "Slet", "Betal", "Slett", "Kjøp"]
NAMES += ["Tallenna", "Spara", "Kopier", "Poista käytöstä"]
for name in NAMES:
    asyncio.run(press(name))
