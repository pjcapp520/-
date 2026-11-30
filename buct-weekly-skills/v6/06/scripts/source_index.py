"""Build and verify stable source anchors from ordered, visually checked blocks."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def norm(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def serial_id(*parts):
    value = json.dumps(parts, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def build(blocks):
    seen = set()
    result = []
    for row in blocks:
        text, source, locator = row["text"], row["source"], row["locator"]
        if not all(isinstance(value, str) and value.strip() for value in (text, source, locator)):
            raise ValueError("Every block needs nonempty text, source, and locator strings")
        key = source, locator
        if key in seen:
            raise ValueError(f"Duplicate source/locator {key}; distinguish individual blocks")
        seen.add(key)
        if row.get("page") is not None and (type(row["page"]) is not int or row["page"] < 1):
            raise ValueError(f"{key}: page must be the one-based physical PDF page")
        result.append({**row, "id": "a-" + serial_id(source, locator), "ordinal": len(result) + 1})
    if not result:
        raise ValueError("The source inventory is empty")
    return {"version": 1, "blocks": result}


def plain_blocks(path, source):
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    blocks = []
    start = None
    parts = []
    for index, line in enumerate([*lines, ""], 1):
        if line.strip():
            if start is None:
                start = index
            parts.append(line)
        elif parts:
            blocks.append({"source": source, "locator": f"lines {start}-{index - 1}",
                           "kind": "paragraph", "text": "\n".join(parts)})
            start, parts = None, []
    return blocks


def markdown_blocks(path, source):
    lines = Path(path).read_text(encoding="utf-8-sig").splitlines()
    blocks, sections, paragraph = [], [], []
    start = 1
    def add(kind, snippet, left, right):
        blocks.append({"source": source, "locator": f"lines {left}-{right}", "kind": kind,
                       "section": " / ".join(v for v in sections if v), "text": snippet})
    for line_no, line in enumerate([*lines, ""], 1):
        heading = re.match(r"^ {0,3}(#{1,6})\s+(.+)$", line)
        if heading or not line.strip():
            if paragraph:
                add("paragraph", "\n".join(paragraph), start, line_no - 1)
                paragraph = []
            if heading:
                level = len(heading[1])
                sections = (sections + [""] * level)[:level - 1] + [heading[2]]
                add("heading", heading[2], line_no, line_no)
        else:
            if not paragraph:
                start = line_no
            paragraph.append(line)
    return blocks


def layout_blocks(path, source):
    root = Path(path)
    inventory = read(root / "index.json")
    document = read(root / inventory["document"])
    by_page = {}
    for kind in ("sections", "paragraphs", "equations"):
        for block in document[kind]:
            by_page.setdefault(block["page"], []).append(block)
    result = []
    active_section = ""
    for summary in inventory["pages"]:
        page = read(root / summary["file"])
        number = page["page"]
        order = {line_id: ordinal for ordinal, line_id in enumerate(page["reading_order"])}
        source_id = source or inventory["source"]
        candidates = []
        provenance = {"source": source_id, "page": number, "printed_page": page["page_label"]}
        assigned = set()
        for block in by_page.get(number, []):
            ids = block["line_ids"]
            if not ids or any(line_id in assigned for line_id in ids):
                continue
            candidates.append((order[ids[0]], 0, {
                **provenance, "locator": f"p. {number} {','.join(ids)}", "text": block["text"],
                "section": " / ".join(block["section_path"]), "kind": block["kind"],
                "bbox_pt": block["bbox_pt"], "line_ids": ids,
            }))
            assigned.update(ids)
        for table in page["tables"]:
            ids = table["line_ids"]
            first = min((order[line_id] for line_id in ids), default=len(order))
            for ordinal, row in enumerate(table["rows"], 1):
                if not any(cell["text"] and cell["text"].strip() for cell in row):
                    continue
                boxes = [cell["bbox"] for cell in row if cell.get("bbox")]
                row_box = ([min(b[0] for b in boxes), min(b[1] for b in boxes),
                            max(b[2] for b in boxes), max(b[3] for b in boxes)] if boxes else table["bbox"])
                candidates.append((first, ordinal, {
                    **provenance, "locator": f"p. {number} {table['id']} row {ordinal}",
                    "text": " | ".join((cell["text"] or "").strip() for cell in row),
                    "kind": "table_row", "cells": row, "table_id": table["id"],
                    "row_number": ordinal, "column_headers": table.get("header"),
                    "caption_line_id": table.get("caption_line_id"), "bbox_pt": row_box,
                }))
            assigned.update(ids)
        for line in page["lines"]:
            if line["id"] not in assigned:
                candidates.append((order[line["id"]], 0, {
                    **provenance, "locator": f"p. {number} {line['id']}", "text": line["text"],
                    "kind": line["kind"], "bbox_pt": line["bbox"], "line_ids": [line["id"]],
                }))
        for _, _, block in sorted(candidates, key=lambda item: item[:2]):
            if block["kind"] == "heading":
                active_section = block["section"]
            if not block.get("section"):
                block["section"] = active_section
            result.append({**block, "page_issues": summary["issues"]})
    return result


def check_ref(index, ref):
    """Return the block when the quote matches this exact anchor."""
    block = index.get(ref["anchor"])
    if block is None:
        raise ValueError(f"unknown anchor {ref['anchor']}")
    quote = norm(ref.get("quote", ""))
    if not quote or quote not in norm(block["text"]):
        raise ValueError(f"quotation absent at {ref['anchor']} ({block['locator']})")
    return block, quote


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input")
    parser.add_argument("--format", choices=["blocks", "text", "markdown", "layout"], default="blocks")
    parser.add_argument("--source", help="source ID for plain UTF-8 text")
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        if args.format == "text":
            blocks = plain_blocks(args.input, args.source or Path(args.input).name)
        elif args.format == "markdown":
            blocks = markdown_blocks(args.input, args.source or Path(args.input).name)
        elif args.format == "layout":
            blocks = layout_blocks(args.input, args.source)
        else:
            blocks = read(args.input)
        result = build(blocks)
        write(args.out, result)
    except (OSError, TypeError, ValueError, KeyError) as exc:
        parser.exit(2, f"source_index: {exc}\n")
    print(f"{len(result['blocks'])} source anchors")


if __name__ == "__main__":
    main()
