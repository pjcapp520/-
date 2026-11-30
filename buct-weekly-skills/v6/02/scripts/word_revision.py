#!/usr/bin/env python3
"""Apply the reversible text plan to ordinary Word body and table paragraphs."""
import argparse
from difflib import SequenceMatcher
import hashlib
import io
import json
from pathlib import Path
from xml.dom import minidom
from zipfile import BadZipFile, ZipFile

from revise import apply_plan, inventory, review_sheet, save, write


W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
XML = "http://www.w3.org/XML/1998/namespace"


def elements(node):
    return [n for n in node.childNodes if n.nodeType == n.ELEMENT_NODE]


def node_text(node):
    return "".join(n.data for n in node.childNodes if n.nodeType in (n.TEXT_NODE, n.CDATA_SECTION_NODE))


def read_document(raw):
    with ZipFile(io.BytesIO(raw)) as archive:
        doc = minidom.parseString(archive.read("word/document.xml"))
    rows = []
    body = doc.getElementsByTagNameNS(W, "body")[0]
    for index, p in enumerate(body.getElementsByTagNameNS(W, "p"), 1):
        ancestor = p.parentNode
        while ancestor != body and not (ancestor.namespaceURI == W and ancestor.localName == "p"):
            ancestor = ancestor.parentNode
        if ancestor != body:
            continue
        nodes = list(p.getElementsByTagNameNS(W, "t"))
        text = "".join(node_text(n) for n in nodes)
        simple = all(n.namespaceURI == W and (n.localName == "pPr" or
                     n.localName == "r" and all(c.namespaceURI == W and c.localName in {"t", "rPr"}
                                               for c in elements(n))) for n in elements(p))
        if text.strip():
            rows.append((f"word/document.xml#p{index}", text, nodes, simple and "\n" not in text and "\r" not in text))
    return doc, rows


def mapped_document(raw):
    doc, rows = read_document(raw)
    # Flatten XML whitespace inside locked paragraphs only, for stable block offsets.
    transcript = "\n\n".join(text.replace("\r", " ").replace("\n", " ") for _, text, _, _ in rows)
    inv = inventory(transcript)
    if len(inv["blocks"]) != len(rows):
        raise ValueError("Unmappable Word paragraph boundaries")
    for block, (location, _, _, editable) in zip(inv["blocks"], rows):
        block.update(location=location, word_editable=editable and not block["frozen"])
    inv["document_sha256"] = hashlib.sha256(raw).hexdigest()
    return doc, rows, transcript, inv


def replace_nodes(nodes, original, revised):
    start = 0
    bounds = []
    values = []
    for n in nodes:
        value = node_text(n)
        bounds.append((start, start + len(value)))
        values.append(value)
        start += len(value)
    for tag, a, b, c, d in reversed(SequenceMatcher(None, original, revised, autojunk=False).get_opcodes()):
        if tag == "equal":
            continue
        first = next((i for i, (_, end) in enumerate(bounds) if a < end), len(bounds)-1)
        last = next((i for i, (_, end) in enumerate(bounds) if b <= end and i >= first), len(bounds)-1)
        for i in range(first, last+1):
            left = max(0, a - bounds[i][0])
            right = min(bounds[i][1], b) - bounds[i][0]
            values[i] = values[i][:left] + (revised[c:d] if i == first else "") + values[i][max(0, right):]
    for n, value in zip(nodes, values):
        if node_text(n) == value:
            continue
        for child in list(n.childNodes):
            n.removeChild(child)
        n.appendChild(n.ownerDocument.createTextNode(value))
        if value != value.strip():
            n.setAttributeNS(XML, "xml:space", "preserve")


def apply_word(raw, plan, output):
    doc, rows, transcript, inv = mapped_document(raw)
    if plan.get("document_sha256") != inv["document_sha256"]:
        raise ValueError("Word package changed. Regenerate its inventory.")
    blocks = {block["id"]: block for block in inv["blocks"]}
    allowed, uneditable = [], []
    for number, edit in enumerate(plan.get("edits", []), 1):
        block = blocks.get(edit.get("block"))
        if not block or not block["word_editable"]:
            uneditable.append({**edit, "edit":number, "location": (block or {}).get("location"),
                               "error":"Unknown or structurally protected Word paragraph"})
        else:
            allowed.append((number, edit))
    _, _, audit = apply_plan(transcript, {**plan, "edits":[edit for _,edit in allowed]})
    for edit in audit["accepted"] + audit["rejected"]:
        edit["edit"] = allowed[edit["edit"] - 1][0]
    audit["rejected"].extend(uneditable)
    audit["status"] = "partial" if audit["rejected"] else "applied"
    expected = []
    for block, (location, original, nodes, _) in zip(blocks.values(), rows):
        revised = original
        for edit in sorted((e for e in audit["accepted"] if e["block"] == block["id"]),
                           key=lambda e: e["start"], reverse=True):
            if edit["end"] > len(original) or any(ch in edit["after"] for ch in "\r\n"):
                raise ValueError("Use paragraph-local edits. Splitting or merging Word paragraphs requires a document editor.")
            edit["location"] = location
            revised = revised[:edit["start"]] + edit["after"] + revised[edit["end"]:]
        if revised != original:
            replace_nodes(nodes, original, revised)
        expected.append(revised)
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp = output.with_suffix(".tmp.docx")
    with ZipFile(io.BytesIO(raw)) as src, ZipFile(tmp, "w") as dst:
        for info in src.infolist():
            data = doc.toxml(encoding="utf-8") if info.filename == "word/document.xml" else src.read(info)
            dst.writestr(info, data)
    result = tmp.read_bytes()
    _, actual = read_document(result)
    if [t for _, t, _, _ in actual] != [t for t in expected if t.strip()]:
        raise ValueError("Round-trip Word text verification failed")
    tmp.replace(output)
    audit["input_document_sha256"] = inv["document_sha256"]
    audit["output_document_sha256"] = hashlib.sha256(result).hexdigest()
    return audit


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    for name in ("inventory", "apply"):
        cmd = sub.add_parser(name)
        cmd.add_argument("source", type=Path)
        if name == "apply":
            cmd.add_argument("plan", type=Path)
            cmd.add_argument("--audit", type=Path, required=True)
            cmd.add_argument("--review", type=Path)
            cmd.add_argument("--tracked-out",type=Path,help="Also save an editable native tracked-change Word copy")
        cmd.add_argument("--out", required=True, type=Path)
    args = p.parse_args()
    try:
        if args.mode == "apply":
            paths = [args.source, args.plan, args.out, args.audit]
            if args.review:
                paths.append(args.review)
            if args.tracked_out:
                paths.append(args.tracked_out)
        else:
            paths = [args.source, args.out]
        if len({p.resolve() for p in paths}) != len(paths):
            raise ValueError("Use distinct input and output paths")
        raw = args.source.read_bytes()
        if args.mode == "inventory":
            save(args.out, mapped_document(raw)[3])
            return 0
        report = apply_word(raw, json.loads(args.plan.read_text(encoding="utf-8-sig")), args.out)
        if args.tracked_out:
            from tracked_word import write_tracked
            report["tracked_document"]=write_tracked(raw,report,args.tracked_out)
        save(args.audit, report)
        if args.review:
            write(args.review, review_sheet(mapped_document(raw)[3]["blocks"], report))
        return int(bool(report["rejected"]))
    except (OSError, ValueError, KeyError, BadZipFile) as exc:
        p.exit(2, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
