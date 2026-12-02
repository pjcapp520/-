"""Local transcript evidence and safe publication for the writing workflow."""

import json
from pathlib import Path
import re
import unicodedata


def load_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def normalize(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def write_text(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".tmp")
    temp.write_text(text, encoding="utf-8")
    temp.replace(path)


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def rooted(folder, relative):
    root = folder.resolve()
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"Path outside project: {relative}")
    return path


def source_catalog(entries, base):
    catalog = {}
    for item in entries:
        source = dict(item)
        key = source["id"]
        if not isinstance(key, str) or not key.strip() or key in catalog:
            raise ValueError(f"Blank or reused source ID: {key!r}")
        path = rooted(base, source["path"])
        source["lines"] = path.read_text(encoding="utf-8-sig").splitlines()
        catalog[key] = source
    return catalog


def verify_evidence(records, catalog, reasons, item):
    output = []
    for ref in records:
        source = catalog.get(ref.get("source"))
        line = ref.get("line")
        last = ref.get("end_line", line)
        quote = ref.get("quote", "")
        if not isinstance(quote, str):
            reasons.append(f"{item}: non-text evidence quote")
            continue
        if (source is None or isinstance(line, bool) or isinstance(last, bool)
                or not isinstance(line, int) or not isinstance(last, int)
                or not 1 <= line <= last <= len(source["lines"])):
            reasons.append(f"{item}: invalid source or line interval")
            continue
        excerpt = " ".join(source["lines"][line - 1:last])
        if not normalize(quote) or normalize(quote) not in normalize(excerpt):
            reasons.append(f"{item}: evidence quote absent from {ref['source']} lines {line}-{last}")
            continue
        occurrence = normalize(excerpt).count(normalize(quote))
        if occurrence > 1:
            reasons.append(f"{item}: quote repeats in {ref['source']} lines {line}-{last}, narrow the interval")
            continue
        output.append({**ref, "end_line": last, "original_file": source.get("origin", source["path"]),
                       "source_kind": source.get("kind"), "source_version": source.get("version")})
    return output


def table_cell(value):
    if value is None:
        return "—"
    return str(value).replace("\\", "\\\\").replace("|", "\\|").replace("\n", " ")


def md_table(heads, rows):
    def row(values):
        return "| " + " | ".join(table_cell(v) for v in values) + " |"
    return "\n".join([row(heads), row(["---"] * len(heads)), *(row(x) for x in rows)])


def stable_id(value):
    return isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._:-]+", value) is not None
