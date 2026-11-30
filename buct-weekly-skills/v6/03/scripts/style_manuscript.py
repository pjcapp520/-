"""Run Pandoc citeproc on an editable manuscript and supplied sources, then verify citation and bibliography IDs."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from zipfile import ZipFile
from from_library import read_library

STYLES={"apa7":"apa.csl","gbt7714-2015":"china-national-standard-gb-t-7714-2015-numeric.csl"}

def objects(value):
    if isinstance(value,list):
        for child in value:yield from objects(child)
    elif isinstance(value,dict):
        if "t" in value:yield value
        for child in value.values():yield from objects(child)

def put(p,value):
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2)+"\n",encoding="utf8")

def run(args,report):
    executable=shutil.which("pandoc")
    if not executable:raise ValueError("Pandoc with citeproc is required; preserve reconciled CSL and use the numeric route for an explicitly numeric task")
    version=subprocess.check_output([executable,"--version"],encoding="utf8").splitlines()[0]
    style=(Path(__file__).resolve().parents[1]/"styles"/STYLES[args.style]) if args.style in STYLES else Path(args.style).resolve()
    report.update(engine=version,style=style.name,style_sha256=hashlib.sha256(style.read_bytes()).hexdigest(),
                  source_sha256=hashlib.sha256(args.manuscript.read_bytes()).hexdigest())
    def pandoc(params,stdin=None):
        proc=subprocess.run([executable,*map(str,params)],input=stdin,capture_output=True,timeout=90)
        warnings=proc.stderr.decode("utf8",errors="replace").strip()
        if warnings:report["messages"].append(warnings)
        if proc.returncode:raise ValueError("Pandoc failed: "+warnings[-1200:])
        return proc.stdout
    kind={".md":"markdown",".markdown":"markdown",".tex":"latex",".docx":"docx"}.get(args.manuscript.suffix.lower())
    if not kind:raise ValueError("expected Markdown, LaTeX or DOCX with native citation metadata")
    ast=json.loads(pandoc(["-f",kind,"-t","json",args.manuscript]))
    if "nocite" in ast["meta"]:raise ValueError("resolve nocite or wildcard bibliography requirements explicitly before rendering")
    for field in ("references","bibliography","csl","citation-abbreviations","citation-style"):
        ast["meta"].pop(field,None)
    cite=[n for n in objects(ast["blocks"]) if n.get("t")=="Cite"]
    sets=[[v["citationId"] for v in n["c"][0]] for n in cite]
    keys=list(dict.fromkeys(k for group in sets for k in group))
    if not keys:raise ValueError("no native citations found: map literal numbers to verified keys before using citeproc")
    if any(n.get("t")=="Div" and n["c"][0][0]=="refs" for n in objects(ast["blocks"])):
        raise ValueError("remove the previous rendered bibliography in a working copy and retain the original entry mapping")
    refs,records,provenance,issues=read_library(args.libraries,args.author_evidence)
    missing=set(keys)-set(records)
    if missing:raise ValueError("unresolved citation IDs: "+", ".join(sorted(missing)))
    selected=[records[k] for k in keys]
    put(args.out/"references.csl.json",selected)
    report.update(citation_groups=sets,library_records=provenance,metadata_review=[r for r in issues if r.get("key") in keys])
    params=["-f","json","-t","json","--citeproc","--bibliography",args.out/"references.csl.json","--csl",style]
    processed=json.loads(pandoc(params,json.dumps(ast,ensure_ascii=False).encode()))
    ids=[n["c"][0][0][4:] for n in objects(processed["blocks"]) if n.get("t")=="Div" and n["c"][0][0].startswith("ref-")]
    if len(ids)!=len(set(ids)) or set(ids)!=set(keys):
        raise ValueError("rendered bibliography IDs differ from cited records; inspect the style and source library")
    report.update(bibliography_order=ids)
    dest=args.out/("manuscript."+args.format)
    writer={"docx":"docx","html":"html5","md":"markdown"}[args.format]
    opts=["-f","json","-t",writer,"--standalone","--output",dest]
    if args.reference_doc:
        if args.format!="docx":raise ValueError("--reference-doc requires docx output")
        opts+=["--reference-doc",args.reference_doc]
    pandoc(opts,json.dumps(processed,ensure_ascii=False).encode())
    if args.format=="docx":
        with ZipFile(dest) as z:
            if z.testzip() or "word/document.xml" not in z.namelist():raise ValueError("invalid DOCX output")
    report.update(artifact=dest.name,artifact_sha256=hashlib.sha256(dest.read_bytes()).hexdigest(),
                  status="partial" if report["metadata_review"] or report["messages"] else "rendered")

if __name__=="__main__":
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("manuscript",type=Path);ap.add_argument("libraries",nargs="+",type=Path)
    ap.add_argument("--style",required=True,help="apa7, gbt7714-2015 or a supplied local CSL style")
    ap.add_argument("--format",choices=("md","docx","html"),default="docx")
    ap.add_argument("--reference-doc",type=Path);ap.add_argument("--author-evidence",type=Path)
    ap.add_argument("--out",type=Path,required=True);a=ap.parse_args()
    if a.out.exists() and any(a.out.iterdir()):ap.error("use an empty output directory")
    a.out.mkdir(parents=True,exist_ok=True);report={"status":"blocked","messages":[]}
    try:run(a,report)
    except (OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:report["error"]=str(exc)
    put(a.out/"style-audit.json",report)
    print(report["status"])
    sys.exit({"rendered":0,"partial":1,"blocked":2}[report["status"]])
