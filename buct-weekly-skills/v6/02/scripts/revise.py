#!/usr/bin/env python3
"""Prepare a text editing inventory and apply a checked, reversible patch plan."""

import argparse
from bisect import bisect_left
from collections import Counter, defaultdict
import csv
import difflib
import hashlib
import io
import json
from pathlib import Path
import re
import unicodedata

from limits import bounds


PROTECT = {
    "markup": re.compile(
        r"(?ms)(?:^ {0,3}(?:\x60{3,}|~{3,})[^\n]*\n.*?^ {0,3}(?:\x60{3,}|~{3,})[ \t]*$)"
        r"|(?<!\\)\$\$(?:(?!\$\$).)+\$\$|(?<!\\)\$(?:\\.|[^$\n])+\$"
        r"|\\\((?:\\(?!\))|[^\\])*\\\)|\\\[(?:\\(?!\])|[^\\])*\\\]"
        r"|\x60+[^\x60\n]+\x60+|\]\([^\n)]+\)|https?://[^\s)]+"
        r"|\\(?:eqref|ref|label|cite\w*|SI|num|qty)\*?(?:\[[^\]]*\])?(?:\{[^{}]+\})+"
    ),
    "reference": re.compile(
        r"\[[^\]\n]*?@[\w:.+/-]+[^\]\n]*\]|\[[0-9]+(?:\s*[,\-–;]\s*[0-9]+)*\]|(?:\b(?:fig(?:ure)?|tables?|equations?|eq|sec(?:tion)?|appendix)"
        r"\.?\s+|[图表式]\s*)[0-9]+(?:[.\-][0-9]+)*(?:[a-z])?"
        r"|\((?:[A-Z][A-Za-z'’-]+(?:\s+et al\.)?,?\s+\d{4}[a-z]?)(?:;\s*[^)]+)?\)",
        re.I
    ),
    "quantity": re.compile(
        r"(?<![A-Za-z0-9.])(?:[<>≤≥≈~]\s*)?[+−-]?\d+(?:[.,]\d+)*"
        r"(?:[eE][+-]?\d+|\s*[×x]\s*10(?:\^|\s+)[+−-]?\d+)?"
        r"(?:\s*(?:%|‰|°[CFK]|(?:mm|cm|μm|µm|nm|km|mg|kg|μg|µg|mL|μL|µL|L|mM|kHz|Hz|"
        r"kPa|MPa|Pa|mV|kV|Ω|rpm|ms|min|s|h|d|g|K|V|A|W|m|mol)(?:[²³]|\s*[/·]\s*"
        r"(?:mm|cm|mol|kg|g|s|m|h)(?:[²³])?)?(?![A-Za-z])))?"
    ),
    "relation": re.compile(
        r"(?i)\b(?:no|not|neither|nor|cannot|failed to|without|only|unless|except|"
        r"if|when|in contrast|at least|at most|more than|less than|higher|lower|"
        r"versus|compared with|before|after|caus(?:e|es|ed|ing)|associated|correlat\w*|"
        r"independently|adjusted|unadjusted|respectively|all|none|may|might|could|"
        r"suggest(?:s|ed)?|indicat(?:e|es|ed)|proves?|demonstrat(?:e|es|ed)|"
        r"approximately|about|significant(?:ly)?)\b|"
        r"仅限|仅在|仅|未观察到|没有|不能|并非|无显著|显著|"
        r"可能|提示|导致|相关|因果|增加|减少|升高|降低|"
        r"分别|相比|至少|至多|高于|低于|不超过|不低于|约"
    ),
}
IDENTITY = {"markup", "reference", "quantity"}
REVIEWABLE = {"relation", "binding"}


def read_utf8(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return stream.read()


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with tmp.open("w", encoding="utf-8", newline="") as stream:
        stream.write(value)
    tmp.replace(path)


def save(path, payload):
    write(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")


def digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def plain(value):
    value = unicodedata.normalize("NFC", value)
    return " ".join(value.split())


def matches(text, kind):
    return [m for m in PROTECT[kind].finditer(text)]


def normalized(fragment, kind):
    if kind == "markup" or (kind == "reference" and "@" in fragment):
        return fragment
    value = plain(fragment)
    if kind != "quantity":
        value = value.casefold()
    return re.sub(r"\s+", "", value.replace("−", "-").replace("µ", "μ"))


def named_counts(text, term):
    form = re.escape(term)
    if term.isascii():
        form = r"(?<![\w-])" + form + r"(?![\w-])"
    return len(re.findall(form, text))


def changed_bindings(before, after, frozen):
    """Check ordered values and protected entity membership within bounded clauses."""
    findings = []
    ordered_terms = re.compile("|".join(re.escape(n) for n in sorted(frozen, key=len, reverse=True))) if frozen else None
    for a, b in zip(
        re.split(r"[;；。!?！？]|\.(?=\s+[A-Z])|\n", before),
        re.split(r"[;；。!?！？]|\.(?=\s+[A-Z])|\n", after)
    ):
        negatives=r"\b(?:not(?! only\b)|never|no|neither|without|failed to)\b|没有|未曾|未测|并非"
        if bool(re.search(negatives,a,re.I))!=bool(re.search(negatives,b,re.I)):
            findings.append("Negation moved into or out of an assertion; verify which entity or action it qualifies")
            break
        refs_a = [normalized(m.group(), "reference") for m in matches(a, "reference")]
        refs_b = [normalized(m.group(), "reference") for m in matches(b, "reference")]
        if refs_a != refs_b:
            findings.append("A citation or cross-reference moved between assertions. Check the cited source and scope.")
            break
        nums_a = [normalized(m.group(), "quantity") for m in matches(a, "quantity")]
        nums_b = [normalized(m.group(), "quantity") for m in matches(b, "quantity")]
        names_a = [x for x in frozen if named_counts(a, x)]
        names_b = [x for x in frozen if named_counts(b, x)]
        before_names = ordered_terms.findall(a) if ordered_terms else []
        after_names = ordered_terms.findall(b) if ordered_terms else []
        if (nums_a or nums_b) and (names_a != names_b or nums_a != nums_b or before_names != after_names):
            findings.append("Quantity order or its clause-level association with a protected label changed")
            break
    return findings


def changes(before, after, frozen):
    issues = []
    if bounds(before) != bounds(after):
        issues.append({"kind": "binding", "detail": "Lower/upper bound or endpoint inclusivity changed for a stated value"})
    for kind in PROTECT:
        a = Counter(normalized(m.group(), kind) for m in matches(before, kind))
        b = Counter(normalized(m.group(), kind) for m in matches(after, kind))
        if a != b:
            issues.append({"kind": kind, "removed": dict(a - b), "added": dict(b - a)})
    for term in frozen:
        if named_counts(before, term) != named_counts(after, term):
            issues.append({"kind": "terminology", "term": term})
    for message in changed_bindings(before, after, frozen):
        issues.append({"kind": "binding", "detail": message})
    return issues


def inventory(text):
    """Use blank-line blocks. Entire fenced blocks may stay frozen."""
    spans = []
    start, fence = 0, None
    for record in re.finditer(r".*?(?:\r\n|\n|\r|$)", text):
        if not record.group():
            continue
        line = record.group().rstrip("\r\n")
        marker = re.match(r"^ {0,3}(\x60{3,}|~{3,})", line)
        if marker:
            symbol = marker.group(1)
            if fence is None:
                fence = symbol
            elif symbol[0] == fence[0] and len(symbol) >= len(fence) and not line[marker.end():].strip():
                fence = None
        if not line.strip() and fence is None:
            if text[start:record.start()].strip():
                spans.append((start, record.start()))
            start = record.end()
    if text[start:].strip():
        spans.append((start, len(text)))
    items = []
    line_ends = [record.end() for record in re.finditer(r"\r\n|\r|\n", text)]
    for n, (a, b) in enumerate(spans, 1):
        original = text[a:b]
        items.append({"id": f"p{n:04}", "start": a, "end": b, "text": original,
                      "line": bisect_left(line_ends, a + 1) + 1,
                      "frozen": bool(re.search(r"(?m)^ {0,3}(?:\x60{3,}|~{3,})", original)),
                      "tokens": {k: [m.group() for m in matches(original, k)] for k in PROTECT}})
    return {"source_sha256": digest(text), "blocks": items}


def review_sheet(blocks, audit):
    """Editable per-edit review; include full paragraph context for split or merged sentences."""
    stream = io.StringIO(newline="")
    writer = csv.writer(stream, dialect="excel-tab", lineterminator="\n")
    writer.writerow(["location", "original_context", "revised_context", "original_span",
                     "replacement", "type", "reason", "state"])
    for block in blocks:
        key, original = block["id"], block["text"].rstrip("\r\n")
        revised = original
        accepted = sorted((e for e in audit["accepted"] if e["block"] == key), key=lambda e: e["start"])
        for e in reversed(accepted):
            revised = revised[:e["start"]] + e["after"] + revised[e["end"]:]
        where = block.get("location", f"{key} / line {block['line']}")
        for e in accepted:
            writer.writerow([where, original, revised, e["before"], e["after"], e["type"], e["reason"], "edited"])
        declined = [e for e in audit["rejected"] if e.get("block") == key]
        for e in declined:
            writer.writerow([where, original, revised, e.get("before"), e.get("after"), e.get("type"),
                             e.get("error") or json.dumps(e.get("findings", []), ensure_ascii=False), "withheld"])
        if not accepted and not declined:
            writer.writerow([where, original, revised, "", "", "", "", "unchanged"])
    return stream.getvalue()


def edit_position(edit, original):
    before, after = edit["before"], edit["after"]
    if not (isinstance(before, str) and before and isinstance(after, str)
            and edit.get("reason", "").strip() and edit.get("type", "").strip()):
        raise ValueError("Use a literal before string, after string, reason, and type")
    start = edit.get("start")
    if start is None:
        start = original.find(before)
        if start < 0 or original.find(before, start + 1) >= 0:
            raise ValueError("Before text missing or repeated. Give a block-local start.")
    if type(start) is not int or start < 0 or original[start:start + len(before)] != before:
        raise ValueError("Block-local start does not match before text")
    return start, start + len(before)


def apply_plan(text, data):
    inv = inventory(text)
    if inv["source_sha256"] != data.get("source_sha256"):
        raise ValueError("Source SHA-256 changed. Regenerate inventory and rebase edits.")
    blocks = {x["id"]: x for x in inv["blocks"]}
    frozen = data.get("protected_terms", [])
    if not isinstance(frozen, list) or any(not isinstance(x, str) or not x for x in frozen):
        raise ValueError("protected_terms must be a list of nonempty case-sensitive strings")
    accepted, rejected, groups = [], [], defaultdict(list)
    for n, edit in enumerate(data.get("edits", []), 1):
        try:
            block = blocks[edit["block"]]
            if block["frozen"]:
                raise ValueError("Fenced blocks are preserved verbatim")
            a, b = edit_position(edit, block["text"])
            original = block["text"]
            candidate = original[:a] + edit["after"] + original[b:]
            flags = changes(original, candidate, frozen)
            allowances = edit.get("review_resolution", {})
            remaining = [x for x in flags if x["kind"] not in REVIEWABLE or
                         not allowances.get(x["kind"], "").strip()]
            if remaining:
                rejected.append({"edit": n, **edit, "findings": remaining})
                continue
            groups[block["id"]].append((a, b, n, edit, flags))
        except (ValueError, KeyError, AttributeError, TypeError) as error:
            rejected.append({"edit": n, "block": edit.get("block"), "error": str(error)})
    pieces, cursor = [], 0
    for key, block in blocks.items():
        pieces.append(text[cursor:block["start"]])
        original = block["text"]
        candidate = original
        operations, right, overlap = [], len(original), False
        for a, b, n, edit, flags in sorted(groups[key], key=lambda x: (x[0], x[1]), reverse=True):
            if b > right:
                overlap = True
            right = a
            candidate = candidate[:a] + edit["after"] + candidate[b:]
            operations.append({"edit": n, **edit, "start": a, "end": b, "source_line": block["line"],
                               "findings": flags})
        combined = changes(original, candidate, frozen)
        # Whole-block audit catches unexpected interactions between nearby edits.
        known_flags = {f["kind"] for op in operations for f in op["findings"]}
        interactions = [f for f in combined if f["kind"] not in known_flags or f["kind"] in IDENTITY]
        if overlap or interactions:
            rejected.extend({**op, "error": "Overlapping edits" if overlap else "Combined edit changes protected evidence",
                             "findings": interactions} for op in operations)
            candidate = original
        else:
            accepted.extend(reversed(operations))
        pieces.append(candidate)
        cursor = block["end"]
    pieces.append(text[cursor:])
    revised = "".join(pieces)
    diff = "".join(difflib.unified_diff(text.splitlines(keepends=True),
                   revised.splitlines(keepends=True), fromfile="original", tofile="revised"))
    return revised, diff, {
        "status": "partial" if rejected else "applied",
        "source_sha256": inv["source_sha256"], "revised_sha256": digest(revised),
        "blocks": len(blocks), "accepted": accepted, "rejected": rejected,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    prepare = sub.add_parser("inventory")
    prepare.add_argument("source", type=Path)
    prepare.add_argument("--out", type=Path, required=True)
    patch = sub.add_parser("apply")
    patch.add_argument("source", type=Path)
    patch.add_argument("plan", type=Path)
    patch.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        source = read_utf8(args.source)
        if args.command == "inventory":
            if args.source.resolve() == args.out.resolve():
                raise ValueError("Inventory must not overwrite its source")
            save(args.out, inventory(source))
            return 0
        data = json.loads(read_utf8(args.plan))
        targets = [args.out / x for x in ("revised.txt", "changes.diff", "audit.json", "review.tsv")]
        if any(p.resolve() in {args.source.resolve(), args.plan.resolve()} for p in targets):
            raise ValueError("Output must not overwrite input")
        revised, diff, report = apply_plan(source, data)
        write(targets[0], revised)
        write(targets[1], diff)
        save(targets[2], report)
        write(targets[3], review_sheet(inventory(source)["blocks"], report))
        print(f"{report['status']} accepted={len(report['accepted'])} rejected={len(report['rejected'])}")
        return 1 if report["rejected"] else 0
    except (ValueError, TypeError, KeyError, AttributeError, OSError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
