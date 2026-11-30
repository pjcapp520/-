"""Turn the page ledger into a source-ordered, standalone extract and readable Markdown."""

import argparse
from collections import Counter
import html
import json
from pathlib import Path
import re
from document_structure import NUMERIC_CELL, fingerprint


FIGURE = re.compile(r"^(?:fig(?:ure)?\.?|scheme|图)\s*(?:S|A)?\d+", re.I)


def read(path):
    return path.read_text(encoding="utf-8-sig")


def candidate_images(caption, page):
    candidates = []
    a = caption["bbox"]
    for region in page["image_regions"]:
        b = region["bbox"]
        overlap = max(0, min(a[2], b[2]) - max(a[0], b[0]))
        gap = max(0, a[1] - b[3], b[1] - a[3])
        if (min(a[2] - a[0], b[2] - b[0]) * .45 <= overlap and gap <= 45
                and (b[2] - b[0]) * (b[3] - b[1]) < .8 * page["width_pt"] * page["height_pt"]):
            candidates.append({"image_id": region["id"], "bbox_pt": b, "gap_pt": round(gap, 2)})
    return sorted(candidates, key=lambda row: row["gap_pt"])


def compatible_data_rows(a, b):
    """An explicitly continued, headerless table needs a matching numeric schema and grid."""
    def profile(row):
        return [bool(NUMERIC_CELL.fullmatch((cell.get("text") or "").strip())) for cell in row]
    def edges(row):
        if any(not cell.get("bbox") for cell in row):
            return []
        return [row[0]["bbox"][0],*[cell["bbox"][2] for cell in row]]
    prior=a["rows"][-1]
    expected=profile(prior)
    x=edges(prior)
    if not any(expected) or not x:
        return False
    tol=max(3,(x[-1]-x[0])*.025)
    for row in b["rows"]:
        y=edges(row)
        if profile(row)!=expected or len(y)!=len(x) or any(abs(i-j)>tol for i,j in zip(x,y)):
            return False
    return True


def join_table_pages(pages, links):
    tables = {b["id"]:(p["physical_page"],b) for p in pages for b in p["blocks"] if b["kind"]=="table"}
    outgoing = Counter(link["previous_table_id"] for link in links)
    incoming = Counter(link["table_id"] for link in links)
    joined, reviews, used = [], [], {}
    for link in links:
        left, right = link["previous_table_id"], link["table_id"]
        if left not in tables or right not in tables:
            reviews.append({**link,"reason":"missing table segment"})
            continue
        first,a = tables[left]; second,b = tables[right]
        group=used.get(left)
        header = group["header"] if group else a.get("header")
        def values(row):
            return [c.get("text") for c in row]
        same = bool(header and fingerprint(header)==fingerprint(b.get("header")))
        if (not header or second!=first+1 or not link.get("continued_caption_line_id") or
                b.get("caption_line_id")!=link["continued_caption_line_id"] or outgoing[left]!=1 or incoming[right]!=1 or
                not a["rows"] or not b["rows"] or values(a["rows"][0])!=a.get("header") or values(b["rows"][0])!=b.get("header") or
                any(len(row)!=len(header) for row in a["rows"]+b["rows"]) or
                (not same and not compatible_data_rows(a,b)) or
                right in used or (left in used and used[left]["segments"][-1]!=left)):
            reviews.append({**link,"reason":"check caption, header, page adjacency, dimensions or competing continuation"})
            continue
        def located(page,table,include_header):
            return [{"page":page,"table_id":table["id"],"original_row":i,"cells":row}
                    for i,row in enumerate(table["rows"],1) if include_header or i>1]
        if group is None:
            group={"segments":[left],"header":header,"rows":located(first,a,True),"removed_repeat_headers":[]}
            joined.append(group);used[left]=group
        group["rows"].extend(located(second,b,not same))
        group["segments"].append(right)
        if same:
            group["removed_repeat_headers"].append({"page":second,"table_id":right,"original_row":1})
        used[right]=group
    return joined,reviews


def assemble(layout):
    inventory = json.loads(read(layout / "index.json"))
    structure = (json.loads(read(layout / inventory["document"]))
                 if inventory.get("document") else {})
    by_page = {}
    for key in ("sections", "paragraphs", "equations"):
        for obj in structure.get(key, []):
            by_page.setdefault(obj["page"], []).append(obj)
    pages = []
    for meta in inventory["pages"]:
        p = json.loads(read(layout / meta["file"]))
        order = {key: idx for idx, key in enumerate(p["reading_order"])}
        blocks = list(by_page.get(p["page"], []))
        for table in p["tables"]:
            blocks.append({"kind": "table", "bbox_pt": table["bbox"], **table})
        covered = {key for block in blocks for key in block["line_ids"]}
        for line in p["lines"]:
            if line["id"] not in covered:
                blocks.append({"id": line["id"], "kind": line["kind"], "line_ids": [line["id"]],
                               "bbox_pt": line["bbox"], "text": line["text"]})
        blocks.sort(key=lambda obj: min((order[i] for i in obj["line_ids"]), default=len(order)))
        figures = [{"caption_line_id": line["id"], "caption": line["text"], "caption_bbox_pt": line["bbox"],
                    "candidate_images": candidate_images(line, p)}
                   for line in p["lines"] if FIGURE.match(line["text"].strip())]
        pages.append({"physical_page": p["page"], "printed_page": p.get("page_label"),
                      "width_pt": p["width_pt"], "height_pt": p["height_pt"],
                      "coordinate_system": p["coordinate_system"], "extraction_status": p["status"],
                      "issues": p["issues"], "blocks": blocks, "figure_captions": figures,
                      "image_regions": p["image_regions"], "margin_candidates": p["margin_candidates"],
                      "rotated_lines": p["rotated_lines"], "editorial_sidebar":p.get("editorial_sidebar",[])})
    continuations = structure.get("table_continuations", [])
    joined, reviews = join_table_pages(pages,continuations)
    return {"source": inventory["source"], "sha256": inventory.get("sha256"),
            "extraction_status": inventory["status"], "issues": inventory["issues"], "pages": pages,
            "table_continuations": continuations, "joined_tables":joined, "continuations_to_review":reviews}


def table_html(rows):
    out = ["<table>"]
    for row in rows:
        out.append("<tr>")
        for cell in row:
            if cell["status"] == "covered_by_span":
                continue
            attrs = "".join(f' {name}="{cell[name]}"' for name in ("rowspan", "colspan")
                            if cell.get(name, 1) > 1)
            value = cell["text"] if cell["text"] is not None else "[unresolved cell]"
            out.append(f"<td{attrs}>" + html.escape(value).replace("\n", "<br>") + "</td>")
        out.append("</tr>")
    return "".join(out) + "</table>"


def markdown(doc):
    lines = [f"# {doc['source']}", ""]
    for page in doc["pages"]:
        number = page["physical_page"]
        lines.extend([f"## PDF page {number}", ""])
        for block in page["blocks"]:
            lines.append(f"<!-- p{number}: {block['id']} -->")
            if block["kind"] == "table":
                lines.append(table_html(block["rows"]))
            elif block["kind"] == "heading":
                level = min(6, 2 + (block.get("level_candidate") or 1))
                lines.append("#" * level + " " + block["text"])
            else:
                lines.append(block["text"])
            lines.append("")
        for label, field in (("Margin candidates", "margin_candidates"), ("Rotated text", "rotated_lines"),
                             ("Editorial sidebar","editorial_sidebar")):
            if page[field]:
                lines.extend([f"### {label}", ""])
                lines.extend(f"- {item['text']} ({item['id']})" for item in page[field])
                lines.append("")
        if page["issues"]:
            lines.extend(["Extraction issues: " + ", ".join(page["issues"]), ""])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("layout", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--markdown", type=Path)
    args = parser.parse_args()
    doc = assemble(args.layout)
    for path, contents in [(args.out, json.dumps(doc, ensure_ascii=False, indent=2)),
                           (args.markdown, markdown(doc) if args.markdown else "")]:
        if path:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(contents + "\n", encoding="utf-8")
    print(f"{doc['extraction_status']}: {len(doc['pages'])} extracted pages")


if __name__ == "__main__":
    main()
