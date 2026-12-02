"""Generate auditable structural candidates from page lines and geometry."""

from collections import defaultdict
import re
from statistics import median


TABLE_LABEL = re.compile(r"^(?:table|表)\s*([SA]?\d+(?:[.-]\d+)*)", re.I)
CONTINUED = re.compile(r"\bcont(?:inued|['’]d|\.)\b|续表|续", re.I)
NUMERIC_CELL = re.compile(r"^[<>≤≥±+\-−]?\s*\d(?:[\d.,eE%±+\-− ()]*)(?:\s*[\wμµ/°]*)$")
EQUATION_ID = re.compile(r"^\(\s*[A-Z]?\d+(?:[.\-]\d+)?[a-z]?\s*\)$")
MATH = re.compile(r"[=≈≤≥∫∑√≠∂]|[±×]\s*\d")
FOOTNOTE = re.compile(r"^(?:[*†‡]+|\d{1,2}[.)])\s*\S")


def box(lines):
    return [min(row["bbox"][0] for row in lines), min(row["bbox"][1] for row in lines),
            max(row["bbox"][2] for row in lines), max(row["bbox"][3] for row in lines)]


def ycenter(line):
    return (line["bbox"][1] + line["bbox"][3]) / 2


def row_groups(lines, tolerance):
    rows = []
    for line in sorted(lines, key=ycenter):
        if rows and abs(ycenter(rows[-1][0]) - ycenter(line)) <= tolerance:
            rows[-1].append(line)
        else:
            rows.append([line])
    return rows


def aligned_cells(rows):
    # Stable left edges for labels and stable right edges for right-aligned numbers.
    starts = {item["bbox"][0] for row in rows for item in row}
    ends = {item["bbox"][2] for row in rows for item in row}
    alignments = []
    for coordinate, edges in ((0, starts), (2, ends)):
        for target in sorted(edges):
            matches = {i: min(row, key=lambda item: abs(item["bbox"][coordinate] - target))
                       for i, row in enumerate(rows)}
            matches = {i: item for i, item in matches.items()
                       if abs(item["bbox"][coordinate] - target) <= 6}
            if len(matches) >= max(3, len(rows) - 1):
                signature = {id(item) for item in matches.values()}
                alignments.append((len(matches), coordinate, target, signature, matches))
    columns, used = [], set()
    for _, _, _, signature, members in sorted(alignments, key=lambda value: value[:3], reverse=True):
        if not signature & used:
            columns.append(members)
            used |= signature
    columns.sort(key=lambda col: median(item["bbox"][0] for item in col.values()))
    return columns, used


def borderless_candidate(caption, lines, direction, existing):
    height = max(9, (caption["bbox"][3] - caption["bbox"][1]))
    tolerance = max(3, height * .35)
    center = ycenter(caption)
    window = [item for item in lines if 0 < (ycenter(item) - center) * direction <= 265
              and abs(item["bbox"][0] - caption["bbox"][0]) < 520]
    rows = row_groups(window, tolerance)[::direction]
    kept = []
    last = center
    for row in rows[:16]:
        at = ycenter(row[0])
        gap = abs(at - last)
        if any(TABLE_LABEL.match(item["text"].strip()) for item in row):
            break
        if not kept and len(row) == 1 and gap <= height * 1.6:
            last = at
            continue
        if gap > max(32, height * 2.6) or len(row) < 2:
            break
        if any(len(item["text"].split()) > 8 for item in row):
            break
        kept.append(row)
        last = at
    if len(kept) < 3:
        return None
    kept = kept[::direction]
    columns, used = aligned_cells(kept)
    if not 2 <= len(columns) <= 12:
        return None
    if len(used) / sum(map(len, kept)) < .85:
        return None
    datarows = sum(any(NUMERIC_CELL.fullmatch(item["text"].strip()) for item in row) for row in kept[1:])
    if datarows < 2 and len(columns) < 3:
        return None
    cells = [item for column in columns for item in column.values()]
    region = box(cells)
    if any(region[0] < prior["bbox"][2] and region[2] > prior["bbox"][0]
           and region[1] < prior["bbox"][3] and region[3] > prior["bbox"][1] for prior in existing):
        return None
    if not region[0] - 30 <= caption["bbox"][0] <= region[2]:
        return None

    result = []
    for i in range(len(kept)):
        result.append([{"text": column[i]["text"], "bbox": column[i]["bbox"], "status": "native_candidate"}
                       if i in column else {"text": None, "bbox": None, "status": "unresolved_cell"}
                       for column in columns])
    return {"bbox": region, "rows": result, "method": "caption_aligned_borderless",
            "header": [cell["text"] for cell in result[0]], "line_count": len(cells),
            "review": "Check header depth, cell assignment, empty cells, and footnotes in the source preview."}


def borderless_tables(lines, existing):
    candidates = []
    for caption in lines:
        if TABLE_LABEL.match(caption["text"].strip()):
            before = borderless_candidate(caption, lines, -1, [*existing, *candidates])
            after = borderless_candidate(caption, lines, 1, [*existing, *candidates])
            selected = max((table for table in (before, after) if table), default=None,
                           key=lambda table: table["line_count"])
            if selected:
                candidates.append(selected)
    return candidates


def paragraph_key(line):
    return (line["column_path"], line["block"], line["method"])


def paragraph_block(group, number, section_path, kind):
    return {"id": f"p{number:04d}-{kind}-{group[0]['id'].split('-')[-1]}",
            "page": number, "bbox_pt": box(group), "line_ids": [line["id"] for line in group],
            "section_path": section_path[:], "kind": kind,
            "text": "\n".join(line["text"] for line in group)}


def formula_candidates(lines, page):
    formulas = []
    for label in lines:
        text = label["text"].strip()
        if EQUATION_ID.fullmatch(text):
            candidates = [line for line in lines if line is not label and MATH.search(line["text"])
                          and 0 <= label["bbox"][0] - line["bbox"][2] <= 350
                          and abs(ycenter(line) - ycenter(label)) <= 6]
            if not candidates:
                continue
            expression = max(candidates, key=lambda line: line["bbox"][2])
            formulas.append({**paragraph_block([expression, label], page, [], "equation"),
                             "equation_label": text, "review": "verify glyphs and expression in preview"})
        elif label["kind"] == "equation_candidate" and MATH.search(text):
            tail = re.search(r"\([A-Z]?\d+(?:[.\-]\d+)?[a-z]?\)\s*$", text)
            if tail:
                formulas.append({**paragraph_block([label], page, [], "equation"),
                                 "equation_label": tail.group().strip(),
                                 "review": "verify glyphs and expression in preview"})
    return formulas


def table_label(caption):
    match = TABLE_LABEL.match(caption.strip())
    return match.group(1).casefold() if match else None


def fingerprint(header):
    return tuple(re.sub(r"\W+", "", (part or "").casefold()) for part in header or [])


def document_map(pages, source):
    section_stack, sections, paragraphs, equations, tables, continuations = [], [], [], [], [], []
    by_table = {}
    for page in pages:
        number = page["page"]
        page_lines = {line["id"]: line for line in page["lines"]}
        table_lines = {line_id for table in page["tables"] for line_id in table["line_ids"]}
        formulas = formula_candidates(page["lines"], number)
        equations.extend(formulas)
        math_lines = {line_id for item in formulas for line_id in item["line_ids"]}
        pending = []

        def flush():
            if pending:
                paragraphs.append(paragraph_block(pending, number, section_stack, "body"))
                pending.clear()

        for line in page["lines"]:
            if line["id"] in table_lines or line["id"] in math_lines:
                flush()
                continue
            if line["kind"] == "heading_candidate":
                flush()
                level = line["heading_level_candidate"] or 1
                section_stack[level - 1:] = [line["text"]]
                sections.append({**paragraph_block([line], number, section_stack, "heading"),
                                 "level_candidate": level})
            elif line["kind"] in {"document_title","affiliation"}:
                flush()
                paragraphs.append(paragraph_block([line], number, [], line["kind"]))
            elif line["kind"] == "caption":
                flush()
                paragraphs.append(paragraph_block([line], number, section_stack, "caption"))
            elif line["bbox"][1] >= page["height_pt"] * .83 and FOOTNOTE.match(line["text"]):
                flush()
                paragraphs.append(paragraph_block([line], number, section_stack, "footnote_candidate"))
            else:
                if pending and (paragraph_key(line) != paragraph_key(pending[-1])
                                or line["bbox"][1] - pending[-1]["bbox"][3] > 10):
                    flush()
                pending.append(line)
        flush()

        for table in page["tables"]:
            caption = page_lines.get(table["caption_line_id"], {}).get("text", "")
            entry = {"id": table["id"], "page": number, "bbox_pt": table["bbox"],
                     "method": table["method"], "caption_line_id": table["caption_line_id"],
                     "caption": caption, "rows": len(table["rows"])}
            tables.append(entry)
            label = table_label(caption)
            key = fingerprint(table.get("header"))
            if label and key and sum(bool(field) for field in key) >= 2:
                if CONTINUED.search(caption):
                    for prev, previous_header in by_table.get((number - 1, label), []):
                        continuations.append({"previous_table_id": prev, "table_id": table["id"],
                                              "table_label": label, "same_header": previous_header==key,
                                              "continued_caption_line_id": table["caption_line_id"],
                                              "status": "continuation_candidate"})
                by_table.setdefault((number, label), []).append((table["id"],key))
    return {"source": source, "sections": sections, "paragraphs": paragraphs,
            "equations": equations, "tables": tables, "table_continuations": continuations}
