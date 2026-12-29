"""python measure.py TREE OUT: GTK 3, GTK 4 and libadwaita labels through SafetyGate, no decider."""
import asyncio,gettext,glob,json,sys
sys.path[:0]=[sys.argv[1]+"/src"]
from freefall.commands import parse_line
from freefall.elements import parse_table
from freefall.safety.gate import SafetyGate
async def asks(name):
    t=parse_table(dict(table="t",frame_seq=1,frame=[768,480],elements=[dict(n=1,role="AXButton",title=name,x=2,y=2,w=24,h=8)]))
    return (await SafetyGate(None,platform="macos").assess(parse_line("press #1",elements=t))).action!="allow"
async def main():
    out={}
    for loc in ("fi","sv","da","nb","nn","en_GB","es","fr","de","pt_BR","it"):
        labels={}
        for d in ("gtk30","gtk40","libadwaita"):
            for f in glob.glob(f"/usr/share/locale/{loc}/LC_MESSAGES/{d}.mo"):
                for k,v in gettext.GNUTranslations(open(f,"rb"))._catalog.items():
                    k=k if isinstance(k,str) else k[0]; e=k.split("\x04")[-1]
                    if v and e and len(e)<=25 and "%" not in e and "\n" not in e: labels[v.replace("_","")]=e.replace("_","")
        out[loc]={l:[e,await asks(l)] for l,e in labels.items()}
    json.dump(out,open(sys.argv[2],"w"),ensure_ascii=False)
asyncio.run(main())
