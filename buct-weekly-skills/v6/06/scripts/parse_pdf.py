#!/usr/bin/env python3
"""Extract page-local reading order and auditable evidence from scientific PDFs."""

import argparse
from collections import Counter, defaultdict
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
from statistics import median
import subprocess
import xml.etree.ElementTree as ET

from document_structure import borderless_tables, document_map


CAPTION = re.compile(r"^(?:fig(?:ure)?\.?|table|scheme|图|表)\s*[SＡA]?\d+[.：:\s–—-]", re.I)
TABLE_CAPTION = re.compile(r"^(?:table|表)\s*[SA]?\d+\b", re.I)
EQUATION = re.compile(r"\(\s*[A-Z]?\d+(?:[.\-]\d+)?[a-z]?\s*\)\s*$")
SYMBOL = re.compile(r"[=∑∫±×√≈≤≥∂]|[α-ωΑ-Ω]")
HEADING = re.compile(
    r"^(?:(?P<num>\d+(?:\.\d+){0,4})[.、]?\s+|"
    r"(?P<named>abstract|summary|introduction|methods|methodology|materials and methods|results|discussion|"
    r"conclusions?|references|acknowledg(?:e)?ments|supplementary materials?|"
    r"摘要|引言|绪论|实验方法|材料与方法|结果|讨论|结论|参考文献|致谢)(?:\s*[:：.]|\s*$))",
    re.I,
)


def dump(path, value):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                   encoding="utf-8")
    tmp.replace(path)


def bbox(box):
    return [round(float(n), 2) for n in box]


def union(boxes):
    return bbox([min(b[0] for b in boxes), min(b[1] for b in boxes),
                 max(b[2] for b in boxes), max(b[3] for b in boxes)])


def line(text, box, block, method, **details):
    return {"text": text, "bbox": bbox(box), "block": block, "method": method, **details}


def native_lines(page, pdf, textpage=None):
    flags = pdf.TEXTFLAGS_DICT & ~pdf.TEXT_PRESERVE_IMAGES
    objects = page.get_text("dict", flags=flags, textpage=textpage)["blocks"]
    lines = []
    for block in objects:
        for item in block.get("lines", []):
            direction = item.get("dir", (1, 0))
            spans = [s for s in item["spans"] if s["text"].strip()]
            if not spans:
                continue
            groups = [[spans[0]]]
            for prev, span in zip(spans, spans[1:]):
                if abs(direction[1]) < 0.1 and span["bbox"][0] - prev["bbox"][2] > max(
                    18, 2 * max(prev["size"], span["size"])
                ):
                    groups.append([])
                groups[-1].append(span)
            for group in groups:
                text = group[0]["text"]
                for prev, span in zip(group, group[1:]):
                    if (abs(direction[1]) < 0.1 and span["bbox"][0] - prev["bbox"][2] > 2
                            and not text.endswith(" ") and not span["text"].startswith(" ")):
                        text += " "
                    text += span["text"]
                lines.append(line(
                    text, union([s["bbox"] for s in group]), block["number"], "native",
                    direction=list(direction), size=round(median(s["size"] for s in group), 2),
                    spans=[{"text": s["text"], "bbox": bbox(s["bbox"]), "font": s["font"],
                            "size": round(s["size"], 2), "flags": s["flags"],
                            "baseline": bbox(s["origin"])} for s in group],
                ))
    return lines


def xml_words(parent):
    return [(w.text or "", [float(w.attrib[k]) for k in ("xMin", "yMin", "xMax", "yMax")])
            for w in parent.findall("{*}word")]


def poppler_pages(path, timeout):
    cmd = shutil.which("pdftotext")
    if not cmd:
        raise RuntimeError("Install PyMuPDF or put Poppler pdftotext on PATH.")
    raw = subprocess.run([cmd, "-enc", "UTF-8", "-bbox-layout", str(path), "-"],
                         capture_output=True, check=True, timeout=timeout).stdout
    root = ET.fromstring(raw)
    for p in root.findall(".//{*}page"):
        lines = []
        for bid, block in enumerate(p.findall(".//{*}block")):
            for node in block.findall("{*}line"):
                words = xml_words(node)
                if words:
                    lines.append(line(" ".join(w[0] for w in words), union([w[1] for w in words]),
                                      bid, "poppler"))
        yield float(p.attrib["width"]), float(p.attrib["height"]), lines


def ocr_lines(image, width, height, pixels, language, timeout):
    cmd = shutil.which("tesseract")
    if not cmd:
        raise RuntimeError("Tesseract is unavailable on PATH.")
    completed = subprocess.run([cmd, str(image), "stdout", "-l", language, "--psm", "3", "tsv"],
                               capture_output=True, check=True, timeout=timeout)
    groups = defaultdict(list)
    for row in csv.DictReader(io.StringIO(completed.stdout.decode("utf-8-sig")), delimiter="\t"):
        if row["level"] == "5" and (row.get("text") or "").strip():
            groups[tuple(row[k] for k in ("block_num", "par_num", "line_num"))].append(row)
    results = []
    sx, sy = width / pixels[0], height / pixels[1]
    for (block, paragraph, _), words in groups.items():
        boxes = []
        for w in words:
            x, y, dx, dy = (int(w[k]) for k in ("left", "top", "width", "height"))
            boxes.append([x * sx, y * sy, (x + dx) * sx, (y + dy) * sy])
        scores = [float(w["conf"]) for w in words]
        results.append(line(" ".join(w["text"] for w in words), union(boxes),
                            f"{block}.{paragraph}", "ocr",
                            confidence=round(sum(scores) / len(scores), 1),
                            min_word_confidence=round(min(scores), 1)))
    return results


def recognize(page, pdf, image, width, height, pixels, dpi, args):
    if shutil.which("tesseract"):
        return ocr_lines(image, width, height, pixels, args.lang, args.ocr_timeout), "tesseract_cli"
    tessdata = os.environ.get("TESSDATA_PREFIX")
    if not tessdata:
        raise RuntimeError("Tesseract executable unavailable and TESSDATA_PREFIX is unset.")
    textpage = page.get_textpage_ocr(language=args.lang, dpi=dpi, full=True, tessdata=tessdata)
    results = native_lines(page, pdf, textpage)
    for item in results:
        item["method"] = "ocr"
    return results, "mupdf_tesseract"


def overlap(box, region):
    area = max(0, min(box[2], region[2]) - max(box[0], region[0])) * max(
        0, min(box[3], region[3]) - max(box[1], region[1]))
    return area / max(1, (box[2] - box[0]) * (box[3] - box[1]))


def tables_on(page, lines):
    result = []
    for table in page.find_tables(strategy="lines_strict").tables:
        if table.col_count < 2 or table.row_count < 2:
            continue
        rows = []
        for row in table.rows:
            rendered = []
            for cell in row.cells:
                if cell is None:
                    rendered.append({"bbox": None, "text": None, "status": "no_distinct_cell"})
                else:
                    text = page.get_textbox(cell)
                    rendered.append({"bbox": bbox(cell), "text": text,
                                     "status": "native" if text.strip() else "empty_or_image"})
            rows.append(rendered)
        if sum(bool(c["text"] and c["text"].strip()) for row in rows for c in row) < 3:
            continue
        describe_spans(rows)
        result.append({"bbox": bbox(table.bbox), "rows": rows, "method": "ruled_geometry",
                       "header": list(table.header.names) if not table.header.external else None,
                       "line_count": sum(overlap(item["bbox"], table.bbox) > .65 for item in lines)})
    return result


def grid_edges(coords):
    groups = []
    for value in sorted(coords):
        if groups and value - groups[-1][0] <= 1.0:
            groups[-1].append(value)
        else:
            groups.append([value])
    return [median(values) for values in groups]


def describe_spans(rows):
    """Recognize covered cells only when the native geometry defines one grid."""
    boxes = [c["bbox"] for row in rows for c in row if c["bbox"] is not None]
    xs, ys = (grid_edges(edge for b in boxes for edge in (b[axis], b[axis + 2]))
              for axis in (0, 1))
    if len(ys) != len(rows) + 1 or any(len(xs) != len(row) + 1 for row in rows):
        return
    ownership = {}
    spans = []
    for r, row in enumerate(rows):
        for c, cell in enumerate(row):
            b = cell["bbox"]
            if b is None:
                continue
            start_c, start_r, end_c, end_r = [
                min(range(len(edges)), key=lambda i: abs(edges[i] - val))
                for edges, val in zip((xs, ys, xs, ys), b)]
            if (start_r, start_c) != (r, c) or end_c <= c or end_r <= r:
                return
            for rr in range(r, end_r):
                for cc in range(c, end_c):
                    if (rr, cc) in ownership:
                        return
                    ownership[rr, cc] = (r, c)
            spans.append((cell, end_r - r, end_c - c))
    for cell, height, width in spans:
        cell.update(rowspan=height, colspan=width)
    for (r, c), (owner_r, owner_c) in ownership.items():
        if (r, c) != (owner_r, owner_c):
            rows[r][c].update(status="covered_by_span", owner_row=owner_r + 1, owner_col=owner_c + 1)


def ymid(item):
    return (item["bbox"][1] + item["bbox"][3]) / 2


def gutter(lines, left, right):
    """Select a well-supported vertical gap with overlapping columns."""
    width = right - left
    if len(lines) < 4 or width < 95:
        return None
    best = None
    candidates = {left + width * i / 28 for i in range(7, 22)}
    for x in sorted(candidates):
        pad = max(3, width * .008)
        a = [it for it in lines if it["bbox"][2] <= x - pad]
        b = [it for it in lines if it["bbox"][0] >= x + pad]
        if min(len(a), len(b)) < 2:
            continue
        a_left, b_left = (median(it["bbox"][0] for it in group) for group in (a, b))
        spread = b_left - a_left
        if spread < width * .22 or a_left > left + width * .25 or b_left > x + width * .2:
            continue
        ay, by = [[ymid(it) for it in group] for group in (a, b)]
        common = min(max(ay), max(by)) - max(min(ay), min(by))
        if common < -3:
            continue
        local_a = max(it["bbox"][2] for it in a)
        local_b = min(it["bbox"][0] for it in b)
        cross = len(lines) - len(a) - len(b)
        score = min(len(a), len(b)) * 2 + .25 * (len(a) + len(b)) - 1.4 * cross
        score += min(common, 100) / 60
        candidate = (score, (local_a + local_b) / 2)
        if best is None or candidate > best:
            best = candidate
    return best[1] if best and best[0] > 1 else None


def isolated_heading(item, lines, split):
    if item.get("kind") != "heading_candidate" or item["bbox"][2] >= split:
        return False
    _, y0, _, y1 = item["bbox"]
    gap = max(12, 1.2 * (y1 - y0))
    others = [el for el in lines if el is not item]
    if any(el["bbox"][1] < y1 + gap and el["bbox"][3] > y0 - gap for el in others):
        return False
    for top in (True, False):
        local = [el for el in others if 0 <= (y0 - el["bbox"][3] if top else el["bbox"][1] - y1)
                 <= 160]
        if (sum(el["bbox"][2] < split for el in local) < 2 or
                sum(el["bbox"][0] > split for el in local) < 2):
            return False
    return True


def sort_band(items, left, right, depth=0):
    split = gutter(items, left, right) if depth < 2 else None
    if split is None:
        return [(item, ()) for item in sorted(items, key=lambda it: (ymid(it), it["bbox"][0]))]
    bands = []
    group = []
    for item in sorted(items, key=ymid):
        x0, _, x1, _ = item["bbox"]
        if (x0 < split - 1 and x1 > split + 1) or isolated_heading(item, items, split):
            bands.append((group, item))
            group = []
        else:
            group.append(item)
    bands.append((group, None))
    ordered = []
    for group, spanning in bands:
        a = [item for item in group if item["bbox"][0] < split]
        b = [item for item in group if item["bbox"][0] >= split]
        for side, column, low, high in ((1, a, left, split), (2, b, split, right)):
            ordered.extend((item, (side,) + branch)
                           for item, branch in sort_band(column, low, high, depth + 1))
        if spanning is not None:
            ordered.append((spanning, ()))
    return ordered


def margin_key(item, width, height):
    x0, y0, _, y1 = item["bbox"]
    if y1 < height * .085:
        side = "top"
    elif y0 > height * .915:
        side = "bottom"
    else:
        return None
    text = re.sub(r"\b\d+\b", "#", item["text"].strip().casefold())
    if not text or len(text) > 145:
        return None
    # Coordinate buckets avoid conflating identical labels in different header/footer positions.
    return side, round(x0 / width * 8), text


def page_number_candidate(item, page, width, height):
    x0, y0, x1, y1 = item["bbox"]
    key = item["text"].strip()
    center = (x0 + x1) / 2
    return ((y0 >= height * .94 or y1 <= height * .06)
            and (abs(center / width - .5) <= .05 or center / width <= .12 or center / width >= .88)
            and key in {str(page["page"]), page.get("page_label")})


def classify(item, typical):
    text = item["text"].strip()
    if CAPTION.match(text):
        return "caption", None
    if EQUATION.search(text) and (SYMBOL.search(text) or re.match(r"^\s*\(", text)):
        return "equation_candidate", None
    if (re.match(r"^\d{1,2}[\s,]", text) and
            re.search(r"\b(?:universit\w*|institute|department|school|laboratory|fellow|faculty)\b|大学|研究所|学院", text, re.I)):
        return "affiliation", None
    match = HEADING.match(text)
    if match and len(text) < 105:
        number = match["num"]
        if not number or item.get("size", typical) >= typical * 1.07 or not text.endswith("."):
            return "heading_candidate", number.count(".") + 1 if number else None
    if abs(item.get("direction", [1, 0])[1]) > .15:
        return "rotated_text", None
    return "text", None


def editorial_sidebar(lines, width):
    markers = [row for row in lines if row["bbox"][0]<.22*width and row["bbox"][2]<.42*width and
               re.match(r"^(?:[•▪●]\s*)?(?:doi\s*:|licen[cs]e\b|software$|review$|repository$|archive$|submitted\b|published\b|copyright\b)",
                        row["text"].strip(),re.I)]
    if len({row["text"].strip().lower() for row in markers})<3:
        return set()
    left_limit=max(row["bbox"][2] for row in markers)
    body=[row["bbox"][0] for row in lines if left_limit+4<row["bbox"][0]<.45*width
          and row["bbox"][2]-row["bbox"][0]>.45*width]
    if len(body)<3:
        return set()
    boundary=median(body)
    return {id(row) for row in lines if row["bbox"][2]<boundary-2 and row["bbox"][0]<.22*width}


def layout_items(body, tables):
    """Reserve a single reading-order position for each detected table."""
    remaining = list(body)
    anchors = []
    for table in tables:
        box = table["bbox"]
        cells = [it for it in remaining if overlap(it["bbox"], box) > .65]
        remaining = [it for it in remaining if it not in cells]
        candidates = [(distance, it) for it in remaining
                      if TABLE_CAPTION.match(it["text"].strip())
                      and (distance := max(box[1] - it["bbox"][3],
                                           it["bbox"][1] - box[3])) >= 0
                      and distance <= 40
                      and min(box[2], it["bbox"][2]) > max(box[0], it["bbox"][0])]
        caption = min(candidates, key=lambda pair: pair[0], default=(None, None))[1]
        contents = sorted(cells, key=lambda it: (round(ymid(it) / 3), it["bbox"][0]))
        if caption is not None:
            remaining.remove(caption)
            contents.insert(0 if caption["bbox"][3] <= box[1] else len(contents), caption)
        if contents:
            anchors.append({"bbox": union([box, *[it["bbox"] for it in contents]]),
                            "table_lines": contents})
        table["_cell_lines"] = cells
        table["_caption"] = caption
    return remaining + anchors


def format_page(data, repeated):
    p = data["page"]
    lines = data.pop("lines")
    w, h = data["width_pt"], data["height_pt"]
    typical = median([el["size"] for el in lines if "size" in el] or [10])
    margins, body, rotated, sidebar = [], [], [], []
    sidebar_ids = editorial_sidebar(lines,w) if p==1 else set()
    title_sizes=[it.get("size",0) for it in lines if id(it) not in sidebar_ids and
                 it["bbox"][1]<h*.30 and len(it["text"].strip())>=8]
    title_size=max(title_sizes,default=0)
    for el in lines:
        kind, level = classify(el, typical)
        el.update(kind=kind, heading_level_candidate=level)
        if id(el) in sidebar_ids:
            el["kind"]="editorial_sidebar"
            sidebar.append(el)
        elif margin_key(el, w, h) in repeated:
            el["kind"] = "repeated_margin_candidate"
            margins.append(el)
        elif page_number_candidate(el, data, w, h):
            el["kind"] = "page_number_candidate"
            margins.append(el)
        elif kind == "rotated_text":
            rotated.append(el)
        else:
            if (p==1 and kind=="text" and el["bbox"][1]<h*.30 and title_size>=typical*1.45
                    and el.get("size",0)>=title_size*.97 and len(el["text"].strip())>=8):
                el["kind"]="document_title"
            body.append(el)
    items = layout_items(body, data["tables"])
    traversal = sort_band(items, min((it["bbox"][0] for it in items), default=0),
                          max((it["bbox"][2] for it in items), default=w))
    ordered = [(part, path) for item, path in traversal for part in item.get("table_lines", [item])]
    for idx, (item, column) in enumerate(ordered + [(it, ()) for it in rotated + margins + sidebar], 1):
        item.update(id=f"p{p:04d}-l{idx:04d}", column_path=list(column))
    for idx, table in enumerate(data["tables"], 1):
        table["id"] = f"p{p:04d}-t{idx:03d}"
        table["line_ids"] = [it["id"] for it in table.pop("_cell_lines")]
        caption = table.pop("_caption")
        table["caption_line_id"] = caption["id"] if caption else None
    for idx, figure in enumerate(data["image_regions"], 1):
        figure["id"] = f"p{p:04d}-i{idx:03d}"
    data["lines"] = [it for it, _ in ordered]
    data["margin_candidates"] = margins
    data["editorial_sidebar"] = sidebar
    data["rotated_lines"] = rotated
    data["reading_order"] = [it["id"] for it in data["lines"]]
    data["status"] = ("partial" if data["issues"] else "success") if lines else "unreadable"
    return data


def page_record(number, width, height, lines, label=None):
    return dict(page=number, page_label=label, width_pt=round(width, 2), height_pt=round(height, 2),
                coordinate_system="unrotated page, top-left origin, PDF points, x0 y0 x1 y1",
                lines=lines, tables=[], image_regions=[], issues=[])


def image_info(page, width, height):
    regions = []
    for im in page.get_image_info():
        box = bbox(im["bbox"])
        if (box[2] - box[0]) * (box[3] - box[1]) >= width * height * .012:
            regions.append({"bbox": box, "kind": "embedded_image", "pixel_width": im["width"],
                            "pixel_height": im["height"]})
    return regions


def text_health(lines, images, area):
    txt = "".join(item["text"] for item in lines)
    letters = sum(c.isalnum() for c in txt)
    raster = max(((b["bbox"][2] - b["bbox"][0]) * (b["bbox"][3] - b["bbox"][1])
                  for b in images), default=0)
    damaged = txt.count("\ufffd") + txt.count("\x00") + sum("\ue000" <= c <= "\uf8ff" for c in txt)
    return letters, raster / max(1, area), damaged / max(1, len(txt))


def extract_fitz(args, doc, pdf, pages):
    started_ocr = 0
    for number in pages:
        page = doc[number - 1]
        width, height = ((page.rect.height, page.rect.width) if page.rotation in (90, 270)
                         else (page.rect.width, page.rect.height))
        item = page_record(number, width, height, [], page.get_label() or None)
        item["source_rotation"] = page.rotation
        # Extraction coordinates are unrotated. Match the render to that same frame.
        if page.rotation:
            page.set_rotation(0)
        try:
            try:
                item["lines"] = native_lines(page, pdf)
                item["image_regions"] = image_info(page, width, height)
            except (ValueError, RuntimeError) as err:
                item["issues"].append(f"native_extraction: {err}")
            native = item["lines"]
            letters, raster, damage = text_health(native, item["image_regions"], width * height)
            if damage > .025:
                item["issues"].append("native_text_has_unmapped_or_replacement_glyphs")
            need = args.ocr == "always" or (
                args.ocr == "auto" and (not letters or (letters < 45 and raster > .30) or damage > .04))
            if need and started_ocr < args.ocr_limit:
                started_ocr += 1
                render = args.out / f"page-{number:04d}.png"
                try:
                    dpi = min(args.dpi, max(36, int(4000 * 72 / max(width, height))))
                    pixels = page.get_pixmap(dpi=dpi, colorspace=pdf.csGRAY, alpha=False)
                    pixels.save(render)
                    recognized, engine = recognize(page, pdf, render, width, height,
                                                   (pixels.width, pixels.height), dpi, args)
                    item["ocr_engine"] = engine
                    if recognized and (not native or args.ocr == "always"
                                       or text_health(recognized, [], 1)[0] > letters):
                        item["lines"] = recognized
                        item["native_lines_before_ocr"] = native
                        item["issues"].append("ocr_candidate_transcription_verify_against_page")
                        if any(x.get("min_word_confidence", 100) < 55 for x in recognized):
                            item["issues"].append("ocr_contains_low_confidence_words")
                    elif not recognized:
                        item["issues"].append("ocr_returned_no_text")
                    else:
                        item["issues"].append("ocr_did_not_improve_native_text_coverage")
                except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as err:
                    item["issues"].append(f"ocr_unavailable_or_failed: {err}")
                finally:
                    if not args.preview:
                        render.unlink(missing_ok=True)
            elif need:
                item["issues"].append("ocr_page_limit_reached")
            if args.tables and hasattr(page, "find_tables") and native:
                try:
                    item["tables"] = tables_on(page, native)
                except (ValueError, RuntimeError) as err:
                    item["issues"].append(f"ruled_table_extraction: {err}")
            if args.tables and item["lines"]:
                item["tables"].extend(borderless_tables(item["lines"], item["tables"]))
            if not item["lines"]:
                item["issues"].append("no_readable_text_detected")
            if args.preview:
                render = args.out / f"page-{number:04d}.png"
                if not render.exists():
                    try:
                        page.get_pixmap(dpi=105, alpha=False).save(render)
                    except (OSError, ValueError, RuntimeError) as err:
                        item["issues"].append(f"page_render: {err}")
                if render.exists():
                    item["preview"] = render.name
                    item["preview_sha256"] = digest(render)
        finally:
            if page.rotation != item["source_rotation"]:
                page.set_rotation(item["source_rotation"])
        yield item


def selection(spec, total):
    if not spec:
        return list(range(1, total + 1))
    found = set()
    for field in spec.split(","):
        part = field.strip().split("-")
        low, high = int(part[0]), int(part[-1])
        if len(part) > 2 or not 1 <= low <= high <= total:
            raise ValueError(f"Invalid page interval {field!r} for {total} physical pages.")
        found.update(range(low, high + 1))
    return sorted(found)


def digest(path):
    result = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            result.update(block)
    return result.hexdigest()


def run(args, report):
    try:
        import pymupdf as pdf
    except ImportError:
        pdf = None
    records = []
    counts = Counter()
    report["status"] = "partial"
    if args.backend != "poppler" and pdf is not None:
        doc = pdf.open(args.pdf)
    elif args.backend == "pymupdf":
        raise RuntimeError("PyMuPDF is unavailable.")
    else:
        doc = None
    try:
        if doc is not None:
            report.update(backend="pymupdf", backend_version=pdf.VersionBind, page_count=len(doc))
            if doc.needs_pass:
                raise PermissionError("PDF requires a password from the material owner.")
            wanted = selection(args.pages, len(doc))
            source = extract_fitz(args, doc, pdf, wanted)
        else:
            pages = list(poppler_pages(args.pdf, args.ocr_timeout))
            wanted = selection(args.pages, len(pages))
            source = (page_record(i, *pages[i - 1]) for i in wanted)
            report.update(backend="poppler", page_count=len(pages))
            report["issues"].append("poppler_fallback_has_text_geometry_only")
        for page in source:
            if doc is None and args.tables:
                page["tables"] = borderless_tables(page["lines"], [])
            if not page["lines"] and not page["issues"]:
                page["issues"].append("no_readable_text_detected")
            counts.update({key for line_item in page["lines"]
                           if (key := margin_key(line_item, page["width_pt"], page["height_pt"]))
                           is not None})
            records.append(page)
            provisional = format_page({**page, "lines": [dict(el) for el in page["lines"]],
                                       "tables": [dict(t) for t in page["tables"]],
                                       "image_regions": [dict(im) for im in page["image_regions"]]},
                                      set())
            name = f"page-{page['page']:04d}.json"
            dump(args.out / name, provisional)
            report["pages"].append({"page": page["page"], "file": name, "status": provisional["status"]})
            dump(args.out / "index.json", report)
        repeated = {key for key, count in counts.items() if count >= max(2, (len(records) + 1) // 2)}
        finalized = []
        for page, summary in zip(records, report["pages"]):
            final = format_page(page, repeated)
            dump(args.out / summary["file"], final)
            finalized.append(final)
            summary.update(status=final["status"], lines=len(final["lines"]),
                           margin_candidates=len(final["margin_candidates"]),
                           tables=len(final["tables"]), issues=final["issues"])
        structure = document_map(finalized, report["source"])
        dump(args.out / "document.json", structure)
        report["document"] = "document.json"
        report["document_summary"] = {key: len(values) for key, values in structure.items()
                                      if isinstance(values, list)}
        states = {p["status"] for p in report["pages"]}
        report["status"] = ("unreadable" if states == {"unreadable"} or not states else
                            "success" if states == {"success"} and not report["issues"] else "partial")
    finally:
        if doc is not None:
            doc.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pdf", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pages", help="Physical page numbers, e.g. 1-4,7")
    parser.add_argument("--backend", choices=["auto", "pymupdf", "poppler"], default="auto")
    parser.add_argument("--ocr", choices=["auto", "off", "always"], default="auto")
    parser.add_argument("--lang", default="eng", help="Installed Tesseract languages, e.g. chi_sim+eng")
    parser.add_argument("--ocr-limit", type=int, default=12)
    parser.add_argument("--ocr-timeout", type=int, default=25)
    parser.add_argument("--dpi", type=int, default=260)
    parser.add_argument("--preview", action="store_true")
    parser.add_argument("--no-tables", dest="tables", action="store_false")
    args = parser.parse_args()
    if args.dpi < 72 or args.ocr_timeout <= 0 or args.ocr_limit < 0:
        parser.error("Require dpi >= 72, a positive OCR timeout, and a nonnegative page limit.")
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("--out must be empty. Use a new directory for a retry.")
    args.out.mkdir(parents=True, exist_ok=True)
    report = {"schema_version": "academic-pdf-layout/v3", "source": args.pdf.name,
              "status": "failed", "pages": [], "issues": []}
    try:
        report["sha256"] = digest(args.pdf)
        run(args, report)
    except (OSError, ValueError, RuntimeError, ET.ParseError, subprocess.SubprocessError) as err:
        report["status"] = ("partial" if report["pages"] else
                            "needs_password" if isinstance(err, PermissionError) and
                            "requires a password" in str(err) else "failed")
        report["issues"].append(f"{type(err).__name__}: {err}")
    dump(args.out / "index.json", report)
    print(json.dumps({"status": report["status"], "index": str(args.out / "index.json"),
                      "pages_written": len(report["pages"])}, ensure_ascii=True))
    return 2 if report["status"] in {"failed", "needs_password"} else 0


if __name__ == "__main__":
    raise SystemExit(main())
