"""python measure_gate.py TREE: real GTK 3, GTK 4 and libadwaita translations through SafetyGate, no decider."""
import sys,gettext,glob,os,re,unicodedata,asyncio,json
sys.path[:0]=[sys.argv[1]+"/src"]
from freefall.commands import parse_line
from freefall.elements import parse_table
from freefall.safety.gate import SafetyGate
DANGER=["_Delete","Delete","_Remove","Remove","Delete File"]
EVERYDAY=["_Cancel","_Save","_Open","_Close","_Copy","_Paste","Cu_t","_Undo","_Redo","_Search","_Edit","_Help","_Print","_Find","_New","_Yes","_No","_Properties","_Apply","Select _All","_About","_Back","_Add"]
COVERED={"en","es","fr","de","pt","it"}
clean=lambda s: re.sub(r"\s*\(_\w\)$","",s).replace("_","")
async def asks(name,screen):
    els=[dict(n=i,role="AXButton",title=t,x=2,y=2,w=24,h=8) for i,t in enumerate([name,*screen],1)]
    t=parse_table(dict(table="t",frame_seq=1,frame=[768,480],elements=els))
    v=await SafetyGate(None,platform="macos").assess(parse_line("press #1",elements=t),screen=list(t.elements.values()))
    return v.action!="allow"
async def main():
    out={"danger":{},"covered":{}}
    for loc in sorted(os.listdir("/usr/share/locale")):
        m={}
        for f in [p for n in ("gtk30","gtk40","libadwaita") for p in glob.glob(f"/usr/share/locale/{loc}/LC_MESSAGES/{n}.mo")]:
            m.update(gettext.GNUTranslations(open(f,"rb"))._catalog)
        m={(k if isinstance(k,str) else k[0]).split("\x04")[-1]:v for k,v in m.items() if isinstance(v,str) and v and k}
        if len(m)<200: continue
        labels=sorted({clean(v) for k,v in m.items() if len(k)<=25 and "%" not in k and "\n" not in k})
        letters=[c for l in labels for c in l if c.isalpha()]
        if sum(unicodedata.name(c,"").startswith("LATIN") for c in letters)<.7*len(letters): continue
        screen=[s for s in dict.fromkeys(clean(m[k]) for k in EVERYDAY if k in m)][:12]
        if re.split("[_@]",loc)[0] in COVERED:
            for l in labels: out["covered"][f"{loc}|{l}"]=await asks(l,screen)
        else:
            for l in sorted({clean(m[k]) for k in DANGER if k in m and m[k]!=k}): out["danger"][f"{loc}|{l}"]=await asks(l,screen)
    json.dump(out,open(sys.argv[2],"w"),ensure_ascii=False)
asyncio.run(main())
