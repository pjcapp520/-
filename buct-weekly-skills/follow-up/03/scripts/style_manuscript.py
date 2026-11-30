"""Run Pandoc citeproc on an editable manuscript and supplied sources, then verify citation and bibliography IDs."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from zipfile import ZipFile
from xml.dom import minidom
from from_library import read_library

STYLES = {
    "apa7": ("apa", "3917def5fc951b104d64216c3373096042368b9704ba269ca83c14ebaba889fc"),
    "gbt7714-2015": ("china-national-standard-gb-t-7714-2015-numeric",
                     "d9cd04f94bc21a99dc320d0a2230d5a1fb47e3634c17c5820cf975c40db3c0c7"),
}


def style_source(requested):
    if requested in STYLES:
        name, expected = STYLES[requested]
        template = Path(__file__).resolve().parents[1] / "styles" / (name + ".md")
        _, fence, block = template.read_bytes().partition(b"```xml\n")
        if not fence or not block.endswith(b"```\n"):
            raise ValueError("missing XML block in the style template: " + template.name)
        data = block[:-4]
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError("style template differs from its published upstream digest: " + name)
        filename = name + ".csl"
    else:
        path = Path(requested).resolve()
        data, filename = path.read_bytes(), path.name
    if ET.fromstring(data).tag != "{http://purl.org/net/xbiblio/csl}style":
        raise ValueError("expected a Citation Style Language document")
    return filename, data


def bibliography_layout(docx, style_data):
    bibliography = ET.fromstring(style_data).find("{http://purl.org/net/xbiblio/csl}bibliography")
    if bibliography is None:
        return {}
    options = {key: bibliography.get(key) for key in ("hanging-indent", "line-spacing", "entry-spacing")
               if bibliography.get(key) is not None}
    if not options:
        return {}
    word = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    temp = docx.with_suffix(".layout.docx")
    with ZipFile(docx) as original:
        xml = minidom.parseString(original.read("word/styles.xml"))
        style = next((node for node in xml.getElementsByTagNameNS(word, "style")
                      if node.getAttributeNS(word, "styleId") == "Bibliography"), None)
        if style is None:
            raise ValueError("Word manuscript has no editable Bibliography paragraph style")
        def child(parent, tag, before=()):
            for node in parent.childNodes:
                if node.nodeType == node.ELEMENT_NODE and node.namespaceURI == word and node.localName == tag:
                    return node
            node = xml.createElementNS(word, "w:" + tag)
            later = next((n for n in parent.childNodes if n.nodeType == n.ELEMENT_NODE
                          and n.namespaceURI == word and n.localName in before), None)
            parent.insertBefore(node, later)
            return node
        props = child(style, "pPr", ("rPr",))
        spacing = child(props, "spacing", ("ind", "contextualSpacing", "jc", "rPr"))
        if "line-spacing" in options:
            spacing.setAttributeNS(word, "w:line", str(int(240 * float(options["line-spacing"]))))
            spacing.setAttributeNS(word, "w:lineRule", "auto")
        if options.get("entry-spacing") == "0":
            for attribute in ("before", "after"):
                spacing.setAttributeNS(word, "w:" + attribute, "0")
        if options.get("hanging-indent") == "true":
            indent = child(props, "ind", ("contextualSpacing", "jc", "rPr"))
            for attribute in ("left", "hanging"):
                indent.setAttributeNS(word, "w:" + attribute, "720")
            for attribute in ("firstLine", "firstLineChars"):
                if indent.hasAttributeNS(word, attribute):
                    indent.removeAttributeNS(word, attribute)
        with ZipFile(temp, "w") as copy:
            copy.comment = original.comment
            for info in original.infolist():
                data = xml.toxml(encoding="UTF-8") if info.filename == "word/styles.xml" else original.read(info)
                copy.writestr(info, data)
    temp.replace(docx)
    return options


def office_preview(docx, report):
    pdf = docx.with_suffix(".pdf")
    preview = report["preview"] = {"status": "partial"}
    office = shutil.which("soffice") or shutil.which("libreoffice")
    try:
        if office:
            with tempfile.TemporaryDirectory() as profile:
                subprocess.run([office, "-env:UserInstallation=" + Path(profile).resolve().as_uri(),
                                "--headless", "--convert-to", "pdf", "--outdir", str(docx.parent.resolve()),
                                str(docx.resolve())], check=True, capture_output=True, timeout=90)
            preview["renderer"] = "LibreOffice"
        elif os.name == "nt" and shutil.which("powershell.exe"):
            command = """$ErrorActionPreference='Stop'
$app=New-Object -ComObject Word.Application
$doc=$null
try {
 $app.Visible=$false
 $app.DisplayAlerts=0
 $app.AutomationSecurity=3
 $doc=$app.Documents.Open($env:CITATION_INPUT,$false,$true,$false)
 $doc.ExportAsFixedFormat($env:CITATION_PREVIEW,17)
} finally {
 if ($null -ne $doc) { try { $doc.Close(0) } catch {} }
 try { $app.Quit(0) } catch {}
}
exit 0"""
            process = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command],
                                     env=dict(os.environ, CITATION_INPUT=str(docx.resolve()), CITATION_PREVIEW=str(pdf.resolve())),
                                     capture_output=True, timeout=90)
            preview["renderer"] = "Microsoft Word"
            preview["renderer_exit_code"] = process.returncode
            if process.returncode and not pdf.is_file():
                raise ValueError("Word export failed: " + process.stderr.decode(errors="replace")[-450:])
        else:
            raise ValueError("Office renderer unavailable for the editable manuscript")
        pdf_bytes = pdf.read_bytes()
        if not pdf_bytes.startswith(b"%PDF-") or b"%%EOF" not in pdf_bytes[-1024:]:
            raise ValueError("Office did not return a PDF")
        preview.update(pdf=pdf.name, pdf_sha256=hashlib.sha256(pdf_bytes).hexdigest(), status="rendered")
        ppm = shutil.which("pdftoppm")
        if ppm:
            subprocess.run([ppm, "-r", "100", "-png", str(pdf), str(docx.parent / "page")],
                           capture_output=True, check=True, timeout=90)
            pages = sorted(docx.parent.glob("page-*.png"))
            if not pages or any(not p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for p in pages):
                raise ValueError("invalid page image export")
            preview["pages"] = [p.name for p in pages]
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        detail = str(exc)
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            detail = exc.stderr.decode(errors="replace").strip()[-700:]
        preview["detail"] = detail
        report["messages"].append("Preview: " + detail)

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
    style_name, style_data = style_source(args.style)
    report.update(engine=version,style=style_name,style_sha256=hashlib.sha256(style_data).hexdigest(),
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
    with tempfile.TemporaryDirectory(prefix="citation-style-") as scratch:
        style = Path(scratch) / "selected.csl"
        style.write_bytes(style_data)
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
        report["bibliography_layout"] = bibliography_layout(dest, style_data)
        with ZipFile(dest) as z:
            if z.testzip() or "word/document.xml" not in z.namelist():raise ValueError("invalid DOCX output")
        office_preview(dest, report)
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
    except (OSError,ValueError,KeyError,TypeError,ET.ParseError,subprocess.SubprocessError) as exc:report["error"]=str(exc)
    put(a.out/"style-audit.json",report)
    print(report["status"])
    sys.exit({"rendered":0,"partial":1,"blocked":2}[report["status"]])
