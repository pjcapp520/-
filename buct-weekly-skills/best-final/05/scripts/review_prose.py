"""Check a finished manuscript against exact source spans without changing its wording or paragraph order."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
import unicodedata

def norm(s):return " ".join(unicodedata.normalize("NFC",s).split())
NUM=re.compile(r"(?<![a-zA-Z0-9.])(?:[+−-]?\d+(?:\.\d+)?\s*(?:%|°[CF]|mm|cm|nm|mg|kg|ms|s|mL|Hz|kPa|MPa|V|K)\b|[+−-]?\d+(?:\.\d+)?\s*%)")
PLAN=re.compile(r"\bplanned\b|\bshould\b|\bproposed\b|\bintended\b|\bdesign note\b|计划|拟议|预设",re.I)
ACTUAL=re.compile(r"\bused\b|\brecorded\b|\bwas measured\b|实测|实际使用|记录显示",re.I)

def main(args):
    from claim_scope import check_scope
    raw=args.manuscript.read_bytes()
    paragraphs=args.manuscript.read_text(encoding="utf-8-sig").splitlines()
    block_list=json.loads(args.blocks.read_text(encoding="utf-8-sig"))
    if isinstance(block_list,dict):block_list=block_list["blocks"]
    lookup={b["id"]:b for b in block_list}
    if len(lookup)!=len(block_list):raise ValueError("duplicate source anchors")
    annotations=json.loads(args.annotations.read_text(encoding="utf-8-sig"))
    if annotations["manuscript_sha256"]!=hashlib.sha256(raw).hexdigest():raise ValueError("manuscript changed after claim annotation")
    accepted=[];issues=[];spans={}
    for i,r in enumerate(annotations["claims"],1):
        try:
            line=r["line"];claim=r["text"]
            if type(line) is not int or not 1<=line<=len(paragraphs) or not claim.strip():raise ValueError("invalid manuscript line or claim")
            txt=paragraphs[line-1];start=r.get("start",txt.find(claim))
            if type(start) is not int or start<0 or not txt.startswith(claim,start) or ("start" not in r and txt.count(claim)!=1):
                raise ValueError("claim missing or ambiguous at specified line")
            end=start+len(claim)
            if any(start<b and end>a for a,b in spans.get(line,[])):raise ValueError("overlapping annotated manuscript spans")
            kind=r["kind"]
            if kind not in {"reported","interpretation","proposed","unreported","transition"}:raise ValueError("unknown claim kind")
            sources=[]
            for e in r.get("evidence",[]):
                b=lookup[e["anchor"]];q=norm(e["quote"])
                if not q or q not in norm(b["text"]):raise ValueError("quote differs from original at "+b["locator"])
                sources.append({"source":b["source"],"locator":b["locator"],"anchor":b["id"],"quote":q})
            if kind!="transition" and not sources:raise ValueError("claim lacks an original excerpt")
            if kind in {"unreported","proposed","interpretation","transition"} and not (r.get("reason") or "").strip():
                raise ValueError("give the scope or rationale for this kind of statement")
            evidence=[e["quote"] for e in sources]
            if kind in {"reported","interpretation"}:
                contradictions=check_scope(claim,evidence)
                if contradictions:raise ValueError("; ".join(contradictions))
                def numbers(s):return {re.sub(r"\s+","",v).replace("−","-") for v in NUM.findall(s)}
                absent=numbers(claim)-set().union(*(numbers(q) for q in evidence))
                if absent:raise ValueError("unsupported quantity/unit: "+", ".join(sorted(absent)))
            if kind=="reported" and ACTUAL.search(claim) and evidence and all(PLAN.search(q) and not ACTUAL.search(q) for q in evidence):
                raise ValueError("execution asserted from design-only evidence")
            if kind=="transition" and NUM.search(claim):raise ValueError("quantitative transition needs an evidence-bearing claim")
            spans.setdefault(line,[]).append((start,end))
            accepted.append({**r,"start":start,"end":end,"evidence":sources})
        except (ValueError,KeyError,TypeError) as err:
            issues.append({"annotation":i,"reason":str(err),"line":r.get("line")})
    for line,txt in enumerate(paragraphs,1):
        if not txt.strip() or txt.lstrip().startswith("#"):continue
        # All visible prose must be covered, including unanchored clauses inside a partly annotated sentence.
        rest=list(txt)
        for a,b in spans.get(line,[]):rest[a:b]=[" " for _ in range(b-a)]
        residue=re.sub(r"\[(?:\d+(?:\s*[,–-]\s*\d+)*|@[^\]]+)\]"," ","".join(rest))
        if re.search(r"[\w\u3400-\u9fff]",residue):issues.append({"line":line,"reason":"unreviewed prose","remaining":residue.strip()})
    result={"status":"partial" if issues else "audited","manuscript_sha256":hashlib.sha256(raw).hexdigest(),
            "claims":accepted,"issues":issues}
    args.out.parent.mkdir(parents=True,exist_ok=True)
    args.out.write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(result["status"]);return 1 if issues else 0

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("manuscript",type=Path);p.add_argument("blocks",type=Path)
    p.add_argument("annotations",type=Path);p.add_argument("--out",type=Path,required=True)
    try:sys.exit(main(p.parse_args()))
    except (ValueError,OSError,KeyError,TypeError) as e:p.exit(2,str(e)+"\n")
