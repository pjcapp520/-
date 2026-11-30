"""Inventory an original case and turn selected real sources into locatable, verbatim material."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile, BadZipFile

W="{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
X="{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
R="{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PR="{http://schemas.openxmlformats.org/package/2006/relationships}"
TEXT_EXT={".txt",".md",".tex",".bib",".ris",".yaml",".yml",".log"}

def sha(path):
    with path.open("rb") as stream:
        h=hashlib.sha256()
        for chunk in iter(lambda:stream.read(1024*1024),b""):h.update(chunk)
        return h.hexdigest()

def write_json(path,value):
    path.write_text(json.dumps(value,indent=2,ensure_ascii=False,allow_nan=False)+"\n",encoding="utf8")

def ptr(key):
    return str(key).replace("~","~0").replace("/","~1")

def select(value,pointer):
    if pointer and not pointer.startswith("/"):raise ValueError("selector must be a JSON pointer")
    for k in pointer.split("/")[1:]:
        k=k.replace("~1","/").replace("~0","~")
        value=value[int(k)] if isinstance(value,list) else value[k]
    return value

def string_values(value,pointer=""):
    if isinstance(value,list):
        for i,v in enumerate(value):yield from string_values(v,f"{pointer}/{i}")
    elif isinstance(value,dict):
        for k,v in value.items():yield from string_values(v,pointer+"/"+ptr(k))
    elif isinstance(value,(str,int,float,bool)) and str(value).strip():
        text=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False)
        yield pointer or "/",text

def paragraph_text(el):
    if el.tag in {W+"del",W+"moveFrom"}:return ""
    if el.tag==W+"t":return el.text or ""
    if el.tag==W+"tab":return "\t"
    if el.tag in {W+"br",W+"cr"}:return "\n"
    return "".join(paragraph_text(x) for x in el)

def docx(path):
    with ZipFile(path) as z:
        for part in ["word/document.xml","word/footnotes.xml","word/endnotes.xml"]:
            if part not in z.namelist():continue
            root=ET.fromstring(z.read(part))
            parent={child:el for el in root.iter() for child in el}
            tables={id(el):i for i,el in enumerate(root.iter(W+"tbl"),1)}
            for i,p in enumerate(root.iter(W+"p"),1):
                ancestors=[];a=p
                while a in parent:
                    a=parent[a];ancestors.append(a)
                if any(a.tag in {W+"del",W+"moveFrom"} for a in ancestors):continue
                loc=f"{part} paragraph {i}"
                cell=next((a for a in ancestors if a.tag==W+"tc"),None)
                if cell is not None:
                    row=parent[cell];table=parent[row]
                    if id(table) in tables:
                        loc+=f", table {tables[id(table)]} row {table.findall(W+'tr').index(row)+1} cell {row.findall(W+'tc').index(cell)+1}"
                note=next((a for a in ancestors if a.tag in {W+"footnote",W+"endnote"}),None)
                if note is not None:loc+=f", note {note.get(W+'id')}"
                yield loc,paragraph_text(p)

def xlsx(path):
    import posixpath
    with ZipFile(path) as z:
        shared=[]
        if "xl/sharedStrings.xml" in z.namelist():
            for el in ET.fromstring(z.read("xl/sharedStrings.xml")):
                shared.append("".join((t.text or "") for t in el.iter(X+"t")))
        book=ET.fromstring(z.read("xl/workbook.xml"))
        rel={r.get("Id"):r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall(PR+"Relationship")}
        for sh in book.findall(".//"+X+"sheet"):
            target=rel.get(sh.get(R+"id"),"")
            member=target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join("xl",target))
            if member not in z.namelist():continue
            for cell in ET.fromstring(z.read(member)).iter(X+"c"):
                typ=cell.get("t");value=cell.findtext(X+"v","")
                if typ=="s":value=shared[int(value)]
                if typ=="inlineStr":value="".join(t.text or "" for t in cell.iter(X+"t"))
                loc=f"{sh.get('name')}!{cell.get('r')}"
                formula=cell.findtext(X+"f")
                if formula is not None:
                    yield loc+" formula","="+formula
                    if value:yield loc+" stored calculation",value
                elif value:yield loc,value

def file_blocks(path,selector):
    kind=path.suffix.lower()
    if selector is not None or kind==".json":
        obj=json.loads(path.read_text(encoding="utf-8-sig"))
        yield from string_values(select(obj,selector or ""),selector or "")
    elif kind==".docx":yield from docx(path)
    elif kind==".xlsx":yield from xlsx(path)
    elif kind in {".csv",".tsv"}:
        with path.open(encoding="utf-8-sig",newline="") as stream:
            for rownum,row in enumerate(csv.reader(stream,delimiter="\t" if kind==".tsv" else ","),1):
                for col,value in enumerate(row,1):
                    if value.strip():yield f"record {rownum}, column {col}",value
    elif kind in TEXT_EXT:
        for i,line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(),1):
            if line.strip():yield f"line {i}",line
    else:raise ValueError(f"{kind}: use the topic's native reader (e.g. page layout for PDF, paragraph index for JATS)")

def run(args):
    case=args.case.resolve()
    data=json.loads(case.read_text(encoding="utf-8-sig"))
    root=case.parent
    out=args.out.resolve()
    if not isinstance(data,dict):raise ValueError("case must be a JSON object")
    if out.exists() and any(out.iterdir()):raise ValueError("use a fresh work directory")
    if out==root:raise ValueError("work directory must differ from the input")
    out.mkdir(parents=True,exist_ok=True)
    files=[{"path":p.relative_to(root).as_posix(),"bytes":p.stat().st_size} for p in sorted(root.rglob("*"))
           if p.is_file() and not p.is_symlink() and not p.is_relative_to(out)]
    report={"case_id":data.get("case_id"),"case_sha256":sha(case),"output_contract":data.get("output_contract"),
            "case_fields":{k:{"type":type(v).__name__,"items":len(v) if isinstance(v,(list,dict,str)) else None}
                           for k,v in data.items()},"input_files":files,"sources":[],"issues":[]}
    write_json(out/"intake.json",report)
    blocks=[]
    for name,selector in [(p,None) for p in args.file]+[(case.name,q) for q in args.pointer]:
        try:
            path=(root/name).resolve()
            if not path.is_relative_to(root) or not path.is_file():raise ValueError("missing or outside the input directory")
            name=path.relative_to(root).as_posix()
            digest=sha(path)
            source=name+("#"+selector if selector is not None else "")
            sid=hashlib.sha256(source.encode()).hexdigest()[:16]
            if any(item["source"]==source for item in report["sources"]):continue
            rows=[]
            for loc,text in file_blocks(path,selector):
                if text.strip():
                    rows.append({"source":source,"locator":loc,"text":text,
                                 "id":"a-"+hashlib.sha256((source+"\n"+loc).encode()).hexdigest()[:16],
                                 "ordinal":len(blocks)+len(rows)+1})
            transcript=out/(sid+".txt")
            with transcript.open("w",encoding="utf8",newline="\n") as stream:
                line=1
                for row in rows:
                    value=row["text"].replace("\r\n","\n").replace("\r","\n")
                    stream.write(value+"\n")
                    row.update(transcript=transcript.name,first_line=line,last_line=line+value.count("\n"))
                    line=row["last_line"]+1
            report["sources"].append({"source":source,"sha256":digest,"transcript":transcript.name,"blocks":len(rows)})
            if not rows:report["issues"].append({"source":source,"reason":"no readable text in the selection"})
            blocks.extend(rows)
        except (OSError,ValueError,KeyError,TypeError,IndexError,ET.ParseError,BadZipFile) as exc:
            report["issues"].append({"source":name,"selector":selector,"reason":str(exc)})
    write_json(out/"blocks.json",blocks)
    write_json(out/"intake.json",report)
    print(f"case {data.get('case_id')} | {len(files)} files | {len(blocks)} blocks | {len(report['issues'])} issues")
    return 1 if report["issues"] else 0

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("case",type=Path);p.add_argument("--out",type=Path,required=True)
    p.add_argument("--file",action="append",default=[],help="Selected input path relative to the case directory")
    p.add_argument("--pointer",action="append",default=[],help="Selected original material inside case.json, JSON Pointer")
    try:sys.exit(run(p.parse_args()))
    except (ValueError,OSError) as exc:p.exit(2,str(exc)+"\n")
