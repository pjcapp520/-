"""Select a section or inclusive line range from a page ledger and retain physical evidence."""
import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

def read(p):return json.loads(p.read_text(encoding="utf-8-sig"))
def norm(s):return " ".join(unicodedata.normalize("NFC",s).strip().rstrip(":：").casefold().split())

def extract(a):
    index=read(a.layout/"index.json");doc=read(a.layout/index["document"])
    pages=[read(a.layout/meta["file"]) for meta in index["pages"]]
    line_map={line["id"]:(page["page"],line) for page in pages for line in page["lines"]}
    order={key:i for i,key in enumerate(line_map)}
    if not line_map:raise ValueError("no readable lines in supplied layout")
    first,last=0,len(order)-1
    headings=sorted(doc["sections"],key=lambda b:order[b["line_ids"][0]])
    if a.heading:
        candidates=[h for h in headings if norm(h["text"])==norm(a.heading) and (a.page is None or h["page"]==a.page)]
        if len(candidates)!=1:raise ValueError(f"{len(candidates)} matches for heading; select exact heading and physical page or use line IDs")
        h=candidates[0];first=order[h["line_ids"][-1]]+1
        limit=next((obj for obj in headings if order[obj["line_ids"][0]]>=first and
                    (obj.get("level_candidate") or 1)<=(h.get("level_candidate") or 1)),None)
        if limit:last=order[limit["line_ids"][0]]-1
    else:
        first,last=order[a.start_line],order[a.end_line]
    if first>last:raise ValueError("empty or reversed selected range")
    ids=set(list(order)[first:last+1]);blocks=[];used=set()
    for b in sorted([*doc["sections"],*doc["paragraphs"],*doc["equations"]],key=lambda b:order[b["line_ids"][0]]):
        covered=[k for k in b["line_ids"] if k in ids and k not in used]
        if not covered:continue
        used.update(covered)
        blocks.append((order[covered[0]],b["kind"],covered,b.get("section_path") or []))
    for key in sorted(ids-used,key=order.get):
        blocks.append((order[key],line_map[key][1]["kind"],[key],[]))
    rows=[]
    for _,kind,keys,section in sorted(blocks):
        page=line_map[keys[0]][0];lines=[line_map[k][1] for k in keys]
        literal="\n".join(line["text"] for line in lines)
        # Hard hyphens can be part of compound names. Retain them unless the reader confirms the original.
        soft=literal.replace("\u00ad\n","")
        boxes=[line["bbox"] for line in lines]
        rows.append({"source":index["source"],"source_sha256":index.get("sha256"),"page":page,
                     "locator":f"physical page {page}, "+", ".join(keys),"line_ids":keys,"boxes_pt":boxes,
                     "kind":kind,"section":" / ".join(section),"text":re.sub(r"\s+"," ",soft).strip(),
                     "printed_lines":literal,"review_line_breaks":bool(re.search(r"(?<=\w)-\n(?=\w)",literal))})
    selected_pages=sorted({r["page"] for r in rows})
    gaps=[n for n in range(min(selected_pages),max(selected_pages)+1) if n not in selected_pages]
    return rows,{"source_sha256":index.get("sha256"),"first":list(order)[first],"last":list(order)[last],
                 "physical_pages":selected_pages,"unobserved_pages_in_range":gaps,"source_lines":len(ids),
                 "selected_blocks":len(rows),"status":"partial" if gaps else "selected",
                 "layout_issues":[{"page":p["page"],"issues":p["issues"]} for p in pages if p["page"] in selected_pages and p["issues"]]}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("layout",type=Path);p.add_argument("--heading")
    p.add_argument("--page",type=int);p.add_argument("--start-line");p.add_argument("--end-line");p.add_argument("--out",type=Path,required=True)
    a=p.parse_args()
    if bool(a.heading)==bool(a.start_line) or bool(a.start_line)!=bool(a.end_line):p.error("choose one heading or a start/end line pair")
    a.out.mkdir(parents=True,exist_ok=True)
    if any(a.out.iterdir()):p.error("use an empty output directory")
    try:
        rows,report=extract(a)
        (a.out/"blocks.json").write_text(json.dumps(rows,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    except (OSError,ValueError,KeyError,IndexError) as e:report={"status":"blocked","error":str(e)}
    (a.out/"scope.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(report["status"]);sys.exit({"selected":0,"partial":1,"blocked":2}[report["status"]])
