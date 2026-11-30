"""Create editable Word prose or a two-column translation from reviewed results and optionally render the saved file."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile

W="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()

def build(a,report):
    dest=a.out/"manuscript.docx"
    report["source_sha256"]=digest(a.source)
    if a.kind=="markdown" and shutil.which("pandoc"):
        cmd=["pandoc","-f","markdown","-t","docx","--resource-path",str(a.source.resolve().parent)]
        if a.template:cmd+=["--reference-doc",str(a.template.resolve())]
        cmd+=["-o",str(dest.resolve()),str(a.source.resolve())]
        subprocess.run(cmd,capture_output=True,check=True,timeout=100)
        report["writer"]="Pandoc"
    else:
        from docx import Document
        from docx.oxml import OxmlElement
        from docx.shared import Pt
        if a.template:raise ValueError("template-based conversion needs Pandoc and Markdown; keep the supplied template intact")
        d=Document()
        if a.kind=="bilingual":
            rows=json.loads(a.source.read_text(encoding="utf-8-sig"))["items"]
            if not rows:raise ValueError("no translation rows")
            if a.title:d.add_heading(a.title,level=0)
            tab=d.add_table(rows=1,cols=2);tab.style="Table Grid"
            tab.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
            tab.rows[0].cells[0].text="原文 / Source";tab.rows[0].cells[1].text="译文 / Translation"
            for row in rows:
                c1,c2=tab.add_row().cells
                loc=f"{row['source']} · {row['locator']}"
                c1.paragraphs[0].add_run(loc).italic=True
                c1.add_paragraph(row["source_text"])
                c2.text=row.get("translation") or ""
                if row.get("status")!="checked":
                    c2.add_paragraph("待核 / Review: "+" | ".join(row.get("review") or [row.get("status","unresolved")]))
            report["rows"]=len(rows)
        else:
            text=a.source.read_text(encoding="utf-8-sig")
            if re.search(r"(?m)^\s*(?:\||~~~|\x60\x60\x60)|\$\$|!\[",text):
                raise ValueError("use Pandoc for Markdown with a table, figure, formula or code block")
            if a.title:d.add_heading(a.title,level=0)
            for paragraph in re.split(r"\n\s*\n",text.strip()):
                for line in paragraph.splitlines():
                    m=re.match(r"^(#{1,6})\s+(.+)",line)
                    if m:d.add_heading(m[2],level=len(m[1]))
                    elif re.match(r"^[-*]\s+",line):d.add_paragraph(line[2:],style="List Bullet")
                    else:d.add_paragraph(line)
        d.styles["Normal"].font.size=Pt(11);d.save(dest)
        report["writer"]="python-docx"
    with ZipFile(dest) as z:
        if z.testzip():raise ValueError("invalid Office package")
        body=ET.fromstring(z.read("word/document.xml"))
        all_text="\n".join(t.text or "" for t in body.iter(W+"t"))
        if not all_text.strip():raise ValueError("document contains no editable text")
        report["native_paragraphs"]=sum(1 for _ in body.iter(W+"p"))
        report["native_tables"]=sum(1 for _ in body.iter(W+"tbl"))
        if a.kind=="bilingual":
            for row in rows:
                if row["locator"] not in all_text:raise ValueError("source locator lost on Word export")
                for key in ("source_text","translation"):
                    if row.get(key) and " ".join(row[key].split()) not in " ".join(all_text.split()):
                        raise ValueError("a bilingual cell changed on Word export")
    report.update(status="editable_created",docx=dest.name,docx_sha256=digest(dest))
    if not a.render:return
    pdf=dest.with_suffix(".pdf")
    soffice=shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run([soffice,"-env:UserInstallation="+Path(tmp).resolve().as_uri(),"--headless",
                            "--convert-to","pdf","--outdir",str(a.out.resolve()),str(dest.resolve())],capture_output=True,check=True,timeout=100)
        backend="LibreOffice"
    elif os.name=="nt" and shutil.which("powershell.exe"):
        command="""$ErrorActionPreference='Stop'
$app=New-Object -ComObject Word.Application
$doc=$null
try {
 $app.Visible=$false
 $app.DisplayAlerts=0
 $app.AutomationSecurity=3
 $doc=$app.Documents.Open($env:DOC_RENDER_INPUT,$false,$true,$false)
 $doc.ExportAsFixedFormat($env:DOC_RENDER_PDF,17)
} finally { if ($null -ne $doc) { $doc.Close(0) }; $app.Quit(0) }"""
        subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",command],capture_output=True,check=True,timeout=100,
                       env=dict(os.environ,DOC_RENDER_INPUT=str(dest.resolve()),DOC_RENDER_PDF=str(pdf.resolve())))
        backend="Microsoft Word"
    else:raise RuntimeError("editable DOCX is ready; no Office renderer available")
    if pdf.read_bytes()[:5]!=b"%PDF-":raise ValueError("Office did not create a valid PDF")
    report.update(renderer=backend,pdf=pdf.name,pdf_sha256=digest(pdf))
    ppm=shutil.which("pdftoppm")
    if not ppm:raise RuntimeError("PDF rendered; pdftoppm unavailable for page images")
    subprocess.run([ppm,"-r","90","-png",str(pdf),str(a.out/"page")],capture_output=True,check=True,timeout=90)
    previews=sorted(a.out.glob("page-*.png"))
    if not previews or not all(p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n") for p in previews):raise ValueError("invalid page previews")
    report.update(status="rendered",pages=[p.name for p in previews])

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("kind",choices=("markdown","bilingual"));p.add_argument("source",type=Path)
    p.add_argument("--out",type=Path,required=True);p.add_argument("--title");p.add_argument("--template",type=Path);p.add_argument("--render",action="store_true")
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=True)
    if any(a.out.iterdir()):p.error("use an empty output directory")
    report={"status":"blocked"}
    try:build(a,report)
    except (OSError,RuntimeError,ValueError,KeyError,TypeError,ImportError,subprocess.SubprocessError) as e:report["error"]=str(e)
    (a.out/"word-evidence.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(report["status"]);sys.exit(2 if "error" in report else 0)
