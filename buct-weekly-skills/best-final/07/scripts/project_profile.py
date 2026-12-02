"""Find a real TeX entry point, included sources, bibliography, and an appropriate installed engine."""
import argparse
import json
from pathlib import Path
import re
import shutil
import sys

ENGINES=("pdflatex","xelatex","lualatex","tectonic")
INCLUDE=re.compile(r"\\(?:input|include|subfile)\s*\{([^{}]+)\}")

def clean(text):
    return re.sub(r"(?m)(?<!\\)%.*$","",text)

def profile(folder,chosen="auto",available=None):
    root=folder.resolve()
    def read(p):return p.read_text(encoding="utf-8-sig",errors="replace")
    tex=list(sorted(p for p in root.rglob("*.tex") if p.is_file() and not p.is_symlink() and
                    not any(part.startswith(".") for part in p.relative_to(root).parts)))
    mains=[p for p in tex if re.search(r"\\documentclass\s*(?:\[[^\]]*\]\s*)?\{",clean(read(p)))]
    if chosen=="auto":
        if len(mains)!=1:raise ValueError("select --main explicitly from: "+", ".join(p.relative_to(root).as_posix() for p in mains))
        entry=mains[0]
    else:entry=(root/chosen).resolve()
    if not entry.is_relative_to(root) or not entry.is_file() or entry.suffix.lower()!=".tex":
        raise ValueError("main must be a TeX file inside the supplied project")
    seen=set();missing=[];dynamic=[];queue=[entry];corpus=[]
    while queue:
        path=queue.pop(0)
        if path in seen:continue
        seen.add(path);visible=clean(read(path));corpus.append(visible)
        for link in INCLUDE.findall(visible):
            if any(c in link for c in "\\#{}$"):dynamic.append(link);continue
            wanted=Path(link.strip())
            if not wanted.suffix:wanted=wanted.with_suffix(".tex")
            options=[(p/wanted).resolve() for p in (path.parent,entry.parent,root)]
            found=next((p for p in options if p.is_relative_to(root) and p.is_file() and not p.is_symlink()),None)
            if found:queue.append(found)
            else:missing.append({"source":path.relative_to(root).as_posix(),"input":link})
    text="\n".join(corpus)
    magic=re.search(r"(?im)^\s*%\s*!\s*tex\s+(?:ts-)?program\s*=\s*(pdftex|pdflatex|xetex|xelatex|luatex|lualatex|tectonic)\b",read(entry))
    pinned={"pdftex":"pdflatex","xetex":"xelatex","luatex":"lualatex"}.get(magic[1].lower(),magic[1].lower()) if magic else None
    if re.search(r"\\(?:directlua|latelua)\b|\{luacode\*?\}",text):order=("lualatex",);reason="LuaTeX commands in active sources"
    elif re.search(r"\\(?:setmainfont|setCJKmainfont)\b|(?:fontspec|unicode-math|xeCJK|ctex(?:art|rep|book)?)[,}]",text):
        order=("xelatex","tectonic") if "xeCJK" in text else ("xelatex","lualatex","tectonic")
        reason="Unicode font or CJK packages"
    else:order=ENGINES;reason="standard LaTeX source"
    biber=bool(re.search(r"\\addbibresource\b|backend\s*=\s*biber",text)) and not re.search(r"backend\s*=\s*bibtex",text)
    if biber:order=tuple(e for e in order if e!="tectonic")
    if pinned:order=(pinned,);reason="explicit editor program directive"
    installed=list(available) if available is not None else [e for e in ENGINES if shutil.which(e)]
    engine=next((e for e in order if e in installed),None)
    return {"main":entry.relative_to(root).as_posix(),"entry_points":[p.relative_to(root).as_posix() for p in mains],
            "included_sources":sorted(p.relative_to(root).as_posix() for p in seen),"missing_input_candidates":missing,
            "dynamic_inputs":dynamic,"engine":engine,"engine_reason":reason,"compatible_engines":list(order),"installed":installed,
            "bibliography":"biber" if biber else "bibtex" if re.search(r"\\bibliography\s*\{",text) else "internal_or_none"}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("project",type=Path);p.add_argument("--main",default="auto")
    p.add_argument("--out",type=Path,required=True);a=p.parse_args()
    try:d=profile(a.project,a.main)
    except (OSError,ValueError) as e:d={"error":str(e)}
    a.out.parent.mkdir(parents=True,exist_ok=True)
    a.out.write_text(json.dumps(d,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(d.get("main") or d["error"]);sys.exit(int("error" in d))
