"""Reconcile an editable Markdown manuscript against supplied CSL-JSON or RIS records."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

from citation_sync import INDEX, normalize_doi, scan, sync
from author_evidence import recover
from evidence_citations import plan
from bibtex_input import bib_records


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ris_records(text):
    fields = {}
    last = None
    for line in text.splitlines():
        if not line.strip():
            continue
        tag = re.fullmatch(r"([A-Z0-9]{2})  -\s?(.*)", line)
        if not tag:
            if not last or not line[:1].isspace():
                raise ValueError("unrecognized RIS line: " + line[:70])
            fields[last][-1] += " " + line.strip()
            continue
        last, value = tag.groups()
        if last == "TY" and fields:
            raise ValueError("missing RIS record terminator ER")
        if last != "ER":
            fields.setdefault(last, []).append(value.strip())
            continue
        if not fields.get("TY"):
            raise ValueError("missing RIS type")
        def get(*tags):
            return next((fields[t][0] for t in tags if fields.get(t)), "")
        typ = {"JOUR":"article-journal","CONF":"paper-conference","BOOK":"book","CHAP":"chapter",
               "THES":"thesis","RPRT":"report","UNPB":"manuscript"}.get(get("TY"), "document")
        record = {"type":typ,"id":get("ID","AN"),"title":get("TI","T1","CT"),"DOI":get("DO"),
                  "container-title":get("JF","JO","T2","JA"),"volume":get("VL"),"issue":get("IS"),
                  "page":"–".join(filter(None,[get("SP"),get("EP")])),"URL":get("UR"),"publisher":get("PB")}
        authors = []
        for author in fields.get("AU",fields.get("A1",[])):
            parts = author.split(",", 1)
            authors.append({"family":parts[0].strip(),"given":parts[1].strip()} if len(parts)==2 else {"literal":author})
        record["author"] = authors
        year = re.match(r"(\d{4})", get("PY","Y1","DA"))
        if year:
            record["issued"] = {"date-parts":[[int(year[1])]]}
        yield {k:v for k,v in record.items() if v}, fields
        fields, last = {}, None
    if fields:
        raise ValueError("unterminated RIS record")


def read_library(paths, evidence_path=None):
    refs, csl, provenance, issues = [], {}, [], []
    recoveries=json.loads(evidence_path.read_text(encoding="utf-8-sig")) if evidence_path else {}
    for libnum, path in enumerate(paths, 1):
        text = path.read_text(encoding="utf-8-sig")
        source_digest = sha(path)
        if path.suffix.lower() == ".ris":
            rows = ris_records(text)
            raw_label = "ris_fields"
        elif path.suffix.lower() == ".bib":
            rows = bib_records(text)
            raw_label = "bibtex_record"
        else:
            records = json.loads(text)
            if not isinstance(records,list):
                raise ValueError("CSL-JSON must contain an array")
            rows = ((r,None) for r in records)
            raw_label = "csl"
        for index, (raw, original) in enumerate(rows,1):
            record = dict(raw)
            key = str(record.get("id") or f"lib{libnum}-r{index}")
            if key in csl:
                raise ValueError(f"duplicate library ID {key} at {path.name} record {index}; disambiguate IDs in a working copy")
            record["id"] = key
            csl[key] = record
            src = {"file":path.name,"record":index,"sha256":source_digest}
            if key in recoveries:
                src["recovered"]=recover(record,recoveries.pop(key),evidence_path.parent)
            provenance.append({"id":key,**src,**({raw_label:original} if original else {})})
            if raw_label == "bibtex_record":
                marked = [k for k in ("title","author","journal","booktitle","publisher")
                          if re.search(r"\\[A-Za-z]+|\\['\x22\x60^~=.]|(?<!\\)\$", original["fields"].get(k,""))]
                if marked:
                    issues.append({"key":key,"issue":"verify preserved TeX markup before publication",
                                   "fields":marked,"source":src})
            if raw_label == "bibtex_record" and any(k in original["fields"] for k in ("crossref","xdata")):
                issues.append({"key":key,"issue":"review inherited BibTeX fields against parent entries","source":src})
            authors = record.get("author",[])
            names = [a.get("literal") or " ".join(filter(None,[a.get("family"),a.get("given")])) for a in authors]
            families = [a.get("literal") or " ".join(filter(None, [a.get("non-dropping-particle"),
                        a.get("family")])) or a.get("given", "") for a in authors]
            families = [name for name in families if name]
            narrative = " and ".join(families) if len(families) <= 2 else families[0] + " et al."
            parts = (record.get("issued") or {}).get("date-parts") or [[]]
            year = str(parts[0][0]) if parts[0] else ""
            title = record.get("title","")
            doi = record.get("DOI","")
            bits = [", ".join(names),title,record.get("container-title"),year,
                    " ".join(str(record[k]) for k in ("volume","issue","page") if record.get(k)),
                    record.get("publisher"),doi or record.get("URL")]
            if not title or not names or not year:
                issues.append({"key":key,"issue":"incomplete title, author or year","source":src})
            refs.append({"key":key,"title":title,"doi":doi,"year":year,"narrative_author":narrative,
                         "first_author":names[0] if names else "", "version":record.get("version") or record.get("type"),
                         "source":src,"text":". ".join(str(b).rstrip(".") for b in bits if b) or key})
    if recoveries:raise ValueError("unknown author-recovery keys: "+", ".join(recoveries))
    return refs,csl,provenance,issues


def reconcile(args):
    manuscript = args.manuscript.read_text(encoding="utf-8-sig")
    refs,csl,provenance,issues = read_library(args.library,args.author_evidence)
    data = json.loads(args.plan.read_text(encoding="utf-8-sig")) if args.plan else {}
    matches = list(INDEX.finditer(manuscript))
    if len(matches)>1:
        raise ValueError("multiple reference sections; inventory and split the manuscript explicitly")
    body = manuscript[:matches[0].start()] if matches else manuscript
    if matches:
        tail = manuscript[matches[0].end():].strip()
        # A trailing appendix, comment or unnumbered item must never disappear during conversion.
        entries = re.split(r"(?m)^\[(\d+)\]\s+",tail)
        if entries[0].strip() or len(entries)==1 or any(re.search(r"(?m)^#{1,6}\s",s) for s in entries[2::2]):
            raise ValueError("bibliography tail is not an isolated numbered list; split it losslessly first")
        originals = dict(zip(entries[1::2],entries[2::2]))
        if len(originals) != len(entries[1::2]):
            raise ValueError("duplicate existing bibliography numbers")
        # Explicit links carry an exact original entry, making accidental remapping visible.
        mapping = data.get("old_bibliography",{})
        if set(originals) != set(mapping):
            raise ValueError("old_bibliography must account for every original entry")
        for number, entry in originals.items():
            link = mapping[number]
            if link["entry"] != entry.strip() or link["key"] not in csl:
                raise ValueError("old bibliography mapping mismatch at " + number)
            d = normalize_doi(csl[link["key"]].get("DOI",""))
            if not d or d not in entry.casefold():
                if not link.get("match_basis","").strip():
                    raise ValueError("provide a verified metadata match_basis for old entry " + number)
    else:
        mapping = data.get("old_bibliography",{})
    markers = scan(body,None)
    if data.get("approved_offsets") is None:
        if any(not m.get("keyed") for m in markers):
            raise ValueError("numeric brackets require explicit approved_offsets; inspect markers using --inventory")
        approved = [m["start"] for m in markers]
    else:
        approved = data["approved_offsets"]
    refs_by_id = {r["key"]:r for r in refs}
    # Alias numeric old labels to stable IDs in the original source coordinates.
    pieces, used, cursor, delta = [], [], 0, 0
    selected = scan(body,set(approved))
    if {m["start"] for m in selected} != set(approved):
        raise ValueError("approved offset does not locate a citation")
    shifted = []
    for m in selected:
        start,end = m["start"],m["end"]
        token = m["before"]
        if m.get("issue"):
            raise ValueError(f"line {m['line']}: {m['issue']}")
        if not m.get("keyed"):
            ids = [mapping.get(k,{}).get("key",k) for k in m["keys"]]
            if not all(k in refs_by_id for k in ids):
                raise ValueError("unresolved existing number at " + str(start))
            token = "[" + "; ".join("@"+k for k in ids) + "]"
        pieces.extend([body[cursor:start],token])
        used.append(start+delta)
        delta += len(token)-(end-start)
        shifted.append((start,end,delta))
        cursor = end
    pieces.append(body[cursor:])
    normalized_body = "".join(pieces)
    if data.get("edits"):
        edits = [dict(e) for e in data["edits"]]
        for e in edits:
            for field in ("start","marker_start"):
                if field in e:
                    pos = e[field]
                    if any(a<pos<b for a,b,_ in shifted):
                        raise ValueError("edit starts inside an existing marker")
                    e[field] += next((d for a,b,d in reversed(shifted) if b<=pos),0)
        report,draft,bib = plan({"body":normalized_body,"references":refs,"edits":edits,
                                 "documents":data.get("documents",[]),"approved_offsets":used},
                                args.plan.resolve().parent,args.omit_uncited)
        audit = report.get("citation_audit",{})
    else:
        report,draft,bib = sync({"body":normalized_body,"references":refs,"approved_offsets":used},args.omit_uncited)
        audit = report
    report.update(manuscript_sha256=sha(args.manuscript),library_records=provenance,metadata_review=issues,
                  original_markers=selected,old_bibliography=mapping)
    if issues and report["status"]=="success":
        report["status"]="partial"
    if draft is not None:
        heading = matches[0].group(0).strip() if matches else "## "+args.heading
        gap = "" if draft.endswith("\n\n") else "\n" if draft.endswith("\n") else "\n\n"
        (args.out/"manuscript.md").write_text(draft+gap+heading+"\n\n"+bib,encoding="utf-8")
        # For the no-marker removal branch the engine reports merges without a numbered inventory.
        if "bibliography" in audit:
            order = [r["key"] for r in audit["bibliography"]]
        else:
            aliases = {k:m["canonical_key"] for m in report.get("reference_merges",[]) for k in m["keys"]}
            order = [] if args.omit_uncited else list(dict.fromkeys(aliases.get(k,k) for k in csl))
        save(args.out/"references.csl.json",[csl[k] for k in order])
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("manuscript",type=Path)
    p.add_argument("library",type=Path,nargs="+")
    p.add_argument("--plan",type=Path)
    p.add_argument("--heading",default="References",help="Heading when the manuscript has no reference section")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--omit-uncited",action="store_true")
    p.add_argument("--inventory",action="store_true")
    p.add_argument("--author-evidence",type=Path,help="Reviewed DOI-matched PDF bylines for missing author lists")
    a = p.parse_args()
    if a.out.exists() and any(a.out.iterdir()):
        p.error("--out requires a fresh directory")
    a.out.mkdir(parents=True,exist_ok=True)
    try:
        if a.inventory:
            body = INDEX.split(a.manuscript.read_text(encoding="utf-8-sig"),maxsplit=1)[0]
            refs,_,_,issues=read_library(a.library,a.author_evidence)
            save(a.out/"inventory.json",{"candidate_markers":scan(body,None),"library":refs,"issues":issues})
            return 0
        report = reconcile(a)
    except (OSError,ValueError,KeyError,TypeError,IndexError,AttributeError) as exc:
        report = {"status":"blocked","issue":str(exc)}
    save(a.out/"audit.json",report)
    print(report["status"])
    return {"success":0,"partial":3}.get(report["status"],2)


if __name__=="__main__":
    sys.exit(main())
