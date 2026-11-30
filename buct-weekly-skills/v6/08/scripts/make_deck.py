"""Build an editable presentation from reviewed conclusions and exact PDF line anchors."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def render(deck, count):
    out = deck.parent
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if soffice:
        with tempfile.TemporaryDirectory() as profile:
            subprocess.run([soffice,"-env:UserInstallation="+Path(profile).resolve().as_uri(),
                            "--headless","--convert-to","pdf","--outdir",str(out),str(deck)],
                           check=True,capture_output=True,timeout=120)
        backend = "LibreOffice"
    elif os.name=="nt" and shutil.which("powershell.exe"):
        # Open a read-only, windowless presentation. Do not close any other open presentation.
        cmd = """$ErrorActionPreference='Stop'
$app=New-Object -ComObject PowerPoint.Application
$doc=$null
try {
 $doc=$app.Presentations.Open($env:SLIDE_INPUT,-1,0,0)
 $doc.SaveAs($env:SLIDE_PDF,32)
} finally {
 if ($null -ne $doc) { $doc.Close() }
 if ($app.Presentations.Count -eq 0) { $app.Quit() }
}"""
        env=dict(os.environ, SLIDE_INPUT=str(deck), SLIDE_PDF=str(deck.with_suffix(".pdf")))
        subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",cmd],
                       check=True,capture_output=True,timeout=120,env=env)
        backend = "Microsoft PowerPoint"
    else:
        raise RuntimeError("PPTX ready; install LibreOffice or render the saved PPTX in PowerPoint")
    pdf=deck.with_suffix(".pdf")
    if not pdf.is_file() or pdf.read_bytes()[:5]!=b"%PDF-":
        raise ValueError("presentation renderer returned no PDF")
    converter=shutil.which("pdftoppm")
    if not converter:
        raise RuntimeError("PDF available; pdftoppm is required for slide PNGs")
    subprocess.run([converter,"-r","105","-png",str(pdf),str(out/"slide")],
                   check=True,capture_output=True,timeout=100)
    previews=sorted(out.glob("slide-*.png"), key=lambda p:int(p.stem.split("-")[-1]))
    if len(previews)!=count or any(p.read_bytes()[:8]!=b"\x89PNG\r\n\x1a\n" for p in previews):
        raise ValueError("rendered page count or PNG signature mismatch")
    return {"backend":backend,"pdf":pdf.name,"pdf_sha256":digest(pdf),"pages":[p.name for p in previews]}


def add_source_table(slide, source, page, y):
    from pptx.dml.color import RGBColor
    from pptx.util import Inches, Pt
    rows = source["rows"]
    if not rows or not rows[0] or any(len(row) != len(rows[0]) for row in rows):
        raise ValueError("source table has an unresolved grid")
    count, width = len(rows), len(rows[0])
    if count > 8 or width > 7:
        raise ValueError("table exceeds the readable slide grid; deliver the full table in the extract and plan a scoped slide")
    table = slide.shapes.add_table(count,width,Inches(.85),Inches(y),Inches(11.6),
                                   Inches(min(6.55-y, .62*count))).table
    coords = []
    coverage = {}
    for i,row in enumerate(rows):
        for j,cell in enumerate(row):
            if cell["status"]=="covered_by_span":
                if coverage.get((i,j))!=(cell["owner_row"]-1,cell["owner_col"]-1):
                    raise ValueError("ambiguous table span owner")
                continue
            if (i,j) in coverage or cell.get("text") is None:
                raise ValueError("unresolved table cell or conflicting span")
            rs,cs=cell.get("rowspan",1),cell.get("colspan",1)
            if not (type(rs) is int and type(cs) is int and 1<=rs<=count-i and 1<=cs<=width-j):
                raise ValueError("table span outside the parsed grid")
            dest=table.cell(i,j)
            if rs>1 or cs>1:
                for a in range(i,i+rs):
                    for b in range(j,j+cs):
                        if (a,b) in coverage:
                            raise ValueError("overlapping table spans")
                        coverage[a,b]=(i,j)
                dest.merge(table.cell(i+rs-1,j+cs-1))
            dest.text=cell["text"]
            dest.fill.solid()
            dest.fill.fore_color.rgb=RGBColor.from_string("245267" if i==0 else "EBF1F3" if i%2 else "FFFFFF")
            for paragraph in dest.text_frame.paragraphs:
                for run in paragraph.runs:
                    run.font.size=Pt(16)
                    run.font.color.rgb=RGBColor.from_string("FFFFFF" if i==0 else "173746")
            coords.append({"row":i+1,"column":j+1,"text":cell["text"],"bbox_pt":cell.get("bbox"),
                           "rowspan":rs,"colspan":cs})
    return {"page":page,"id":source["id"],"bbox_pt":source["bbox"],"cells":coords}


def add_source_figure(slide, pdf, layout_dir, layout_page, ref):
    from pptx.util import Inches
    from reading_view import candidate_images, FIGURE
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            fitz=None
    caption=next((line for line in layout_page["lines"] if line["id"]==ref.get("caption_line")),None)
    if not caption or not FIGURE.match(caption["text"].strip()):
        raise ValueError("figure requires a figure caption line from the same physical page")
    candidates=candidate_images(caption,layout_page)
    if "id" in ref:
        region=next((item for item in candidates if item["image_id"]==ref["id"]),None)
        if region is None:
            raise ValueError("figure ID does not resolve near the selected caption")
        coords=region["bbox_pt"]
        mode="embedded_image_region"
    else:
        coords=ref.get("bbox_pt")
        if not (ref.get("verified_in_page_preview") is True and isinstance(coords,list) and len(coords)==4
                and all(isinstance(v,(int,float)) for v in coords)):
            raise ValueError("a vector plot needs a page-preview-verified source crop and its caption")
        mode="reviewed_page_crop"
    x0,y0,x1,y1=coords
    if not (0<=x0<x1<=layout_page["width_pt"]+.1 and 0<=y0<y1<=layout_page["height_pt"]+.1):
        raise ValueError("figure crop outside source page")
    if fitz:
        with fitz.open(pdf) as document:
            page=document[ref["page"]-1]
            page.set_rotation(0)
            bitmap=page.get_pixmap(matrix=fitz.Matrix(2,2),clip=fitz.Rect(coords),alpha=False)
            width,height=bitmap.width,bitmap.height
            png=bitmap.tobytes("png")
        backend="PyMuPDF"
    else:
        from PIL import Image
        preview=layout_dir/f"page-{ref['page']:04d}.png"
        if (preview.name!=layout_page.get("preview") or not preview.is_file() or
                digest(preview)!=layout_page.get("preview_sha256")):
            raise ValueError("figure crop needs PyMuPDF or a hash-verified page PNG from parse_pdf.py --preview")
        with Image.open(preview) as view:
            sx=view.width/layout_page["width_pt"]
            sy=view.height/layout_page["height_pt"]
            box=tuple(round(v*s) for v,s in zip(coords,(sx,sy,sx,sy)))
            cropped=view.crop(box)
            width,height=cropped.size
            stream=io.BytesIO();cropped.save(stream,format="PNG")
            png=stream.getvalue()
        backend="indexed_page_png"
    if min(width,height)<12:
        raise ValueError("unusable source figure crop")
    scale=min(6.2/width,4.9/height)
    w,h=scale*width,scale*height
    slide.shapes.add_picture(io.BytesIO(png),Inches(6.42+(6.2-w)/2),Inches(1.72+(4.9-h)/2),
                             width=Inches(w),height=Inches(h))
    return {"page":ref["page"],"id":ref.get("id"),"bbox_pt":coords,"crop_mode":mode,"crop_backend":backend,
            "caption_line":caption["id"],"caption":caption["text"],"png_sha256":hashlib.sha256(png).hexdigest()}


def build(args,report):
    from pptx import Presentation
    from pptx.dml.color import RGBColor
    from pptx.util import Inches,Pt
    index=read(args.layout/"index.json")
    if digest(args.pdf)!=index.get("sha256"):
        raise ValueError("source PDF does not match indexed document")
    lines={}
    tables={}
    layout_pages={}
    for item in index["pages"]:
        page=read(args.layout/item["file"])
        layout_pages[page["page"]]=page
        for row in page["lines"]:
            lines[row["id"]]=(page["page"],row)
        for table in page["tables"]:
            tables[(page["page"],table["id"])]=table
    spec=read(args.plan)
    if not spec.get("slides"):
        raise ValueError("slide plan must contain slides")
    deck=Presentation()
    deck.slide_width=Inches(13.333)
    deck.slide_height=Inches(7.5)
    def box(slide,text,x,y,w,h,size,color,bold=False):
        frame=slide.shapes.add_textbox(Inches(x),Inches(y),Inches(w),Inches(h)).text_frame
        frame.word_wrap=True
        p=frame.paragraphs[0]
        p.text=text
        for run in p.runs:
            run.font.size=Pt(size);run.font.bold=bold;run.font.color.rgb=RGBColor.from_string(color)
    for num,s in enumerate(spec["slides"],1):
        title=s["title"].strip()
        points=s["points"]
        if not title or not s["notes"].strip() or not 1<=len(points)<=4:
            raise ValueError(f"slide {num}: need a title, notes, and 1–4 grounded points")
        if (s.get("table") or s.get("figure")) and len(points)>2:
            raise ValueError("a visual slide fits one or two takeaways")
        if s.get("table") and s.get("figure"):
            raise ValueError("give each table or figure its own slide")
        slide=deck.slides.add_slide(deck.slide_layouts[6])
        box(slide,title,.7,.46,11.95,1.2,32,"143749",True)
        pages=set();evidence=[];note_parts=[s["notes"].strip()]
        for i,point in enumerate(points):
            text=point["text"].strip()
            if not text or not point.get("evidence"):
                raise ValueError(f"slide {num}: missing claim or evidence")
            sources=[]
            for ref in point["evidence"]:
                ids=ref["lines"]
                if not ids:raise ValueError("empty line anchor")
                located=[lines[k] for k in ids]
                if {p for p,_ in located}!={ref["page"]}:
                    raise ValueError("anchor page does not match line IDs")
                quote=ref["quote"]
                if not quote.strip() or quote not in " ".join(line["text"] for _,line in located):
                    raise ValueError("quoted words do not occur in selected PDF lines")
                pages.add(ref["page"])
                sources.append({**ref,"boxes_pt":[line["bbox"] for _,line in located]})
                note_parts.append(f"p. {ref['page']} [{', '.join(ids)}] {quote}")
            evidence.append({"text":text,"sources":sources})
            if s.get("figure"):
                box(slide,text,.85,2.07+i*2,5.15,1.85,22,"18343D")
            else:
                box(slide,text,.85,1.92+i*1.08,11.65,1.03,23,"18343D")
        table_evidence=None
        figure_evidence=None
        if s.get("figure"):
            ref=s["figure"]
            figure_evidence=add_source_figure(slide,args.pdf,args.layout,layout_pages[ref["page"]],ref)
            pages.add(ref["page"])
            note_parts.append(f"p. {ref['page']} [{figure_evidence['caption_line']}] {figure_evidence['caption']}, source crop {figure_evidence['bbox_pt']}")
        if s.get("table"):
            ref=s["table"]
            t=tables.get((ref["page"],ref["id"]))
            if t is None:
                raise ValueError("table ID and source page do not resolve together")
            table_evidence=add_source_table(slide,t,ref["page"],1.95+1.08*len(points))
            pages.add(ref["page"])
            note_parts.append(f"p. {ref['page']} [{t['id']}] {len(t['rows'])} table rows")
        box(slide,f"{args.pdf.name}  |  pp. {', '.join(map(str,sorted(pages)))}",.85,6.8,11.7,.4,12,"49656D")
        slide.notes_slide.notes_text_frame.text="\n".join(note_parts)
        report["slides"].append({"slide":num,"title":title,"speaker_notes":s["notes"],"points":evidence,
                                 "table":table_evidence,"figure":figure_evidence})
    path=args.out/"paper.pptx"
    deck.save(path)
    reopened=Presentation(path)
    if len(reopened.slides)!=len(spec["slides"]) or any(not slide.notes_slide.notes_text_frame.text.strip() for slide in reopened.slides):
        raise ValueError("saved PowerPoint failed structural verification")
    report.update(status="editable_created",source_sha256=digest(args.pdf),pptx=path.name,pptx_sha256=digest(path))
    if args.render:
        report["preview"]=render(path,len(reopened.slides))
        report["status"]="rendered"


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf",type=Path);parser.add_argument("layout",type=Path);parser.add_argument("plan",type=Path)
    parser.add_argument("--out",type=Path,required=True);parser.add_argument("--render",action="store_true")
    args=parser.parse_args();args.out=args.out.resolve();args.out.mkdir(parents=True,exist_ok=True)
    if any(args.out.iterdir()):parser.error("--out must be empty")
    report={"status":"blocked","slides":[]}
    try:
        build(args,report)
    except (OSError,RuntimeError,ValueError,TypeError,KeyError,ImportError,subprocess.SubprocessError) as exc:
        report["error"]=str(exc)
        if isinstance(exc,subprocess.CalledProcessError) and exc.stderr:
            report["renderer_message"]=exc.stderr.decode(errors="replace")[-1200:]
    (args.out/"slide-evidence.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    print(report["status"])
    raise SystemExit(2 if "error" in report else 0)
