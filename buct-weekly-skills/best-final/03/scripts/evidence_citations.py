#!/usr/bin/env python3
"""Apply source-backed citation edits to an exact manuscript snapshot."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata

from citation_sync import KEY, load_references, resolve_dois, scan, sync


def norm(text):
    return " ".join(unicodedata.normalize("NFC", text).split())


def locate(text, anchor, start=None):
    if not isinstance(anchor, str) or not anchor.strip():
        raise ValueError("empty anchor")
    if start is not None:
        if type(start) is not int or start < 0 or not text.startswith(anchor, start):
            raise ValueError("anchor does not match the stated character offset")
        return start
    first = text.find(anchor)
    if first < 0 or text.find(anchor, first + 1) >= 0:
        raise ValueError("anchor is absent or repeats; use a verified character offset")
    return first


def read_sources(data, directory):
    sources = {}
    for row in data.get("documents", []):
        key, path = row["key"], (directory / row["path"]).resolve()
        if key in sources or not path.is_relative_to(directory):
            raise ValueError("source IDs must be unique and transcript paths must resolve under the input directory")
        sources[key] = (path.read_text(encoding="utf-8-sig"), row.get("origin", row["path"]),
                        str(row["reference_key"]))
    return sources


def verify_evidence(evidence, sources, keys):
    confirmed, rejected = [], []
    for ev in evidence:
        key = str(ev["reference_key"])
        src = sources.get(ev["document"])
        quote = ev["quote"]
        if key not in keys or src is None or key != src[2]:
            rejected.append({"key": key, "reason": "reference and transcript identity disagree"})
            continue
        if ev.get("relation") != "direct":
            rejected.append({"key": key, "reason": "evidence marked as context, contrary or unresolved"})
            continue
        if not ev.get("locator"):
            rejected.append({"key": key, "reason": "missing source locator"})
            continue
        try:
            position = locate(src[0], quote, ev.get("start"))
        except ValueError as exc:
            rejected.append({"key": key, "reason": str(exc)})
            continue
        confirmed.append({"reference_key": key, "document": ev["document"], "original_source": src[1],
                          "locator": ev["locator"], "quote": quote, "transcript_start": position})
    return confirmed, rejected


def plan(data, directory, omit=False):
    body = data["body"]
    files = read_sources(data, directory)
    approved = data.get("approved_offsets")
    if approved is None or not isinstance(approved, list) or any(type(x) is not int for x in approved):
        raise ValueError("approve existing citation opening offsets explicitly; use [] if there are none")
    old = {mark["start"]: mark for mark in scan(body, set(approved))}
    if set(old) != set(approved):
        raise ValueError("an existing citation offset does not resolve to a numeric or keyed marker")
    keys = {str(ref["key"]) for ref in data["references"]}
    entries, reserved, review = [], [], []
    seen = set()
    for edit in data["edits"]:
        key = edit["id"]
        if key in seen:
            raise ValueError("duplicate edit ID")
        seen.add(key)
        try:
            claim = edit["claim"]
            claim_start = locate(body, claim, edit.get("start"))
            claim_end = claim_start + len(claim)
            support, rejected = verify_evidence(edit.get("evidence", []), files, keys)
            action = edit.get("action", "add")
            edit_start = edit_end = claim_end
            if action in {"replace", "remove"}:
                replace_at = edit["marker_start"]
                if replace_at not in old or not claim_start <= replace_at <= claim_end + 3:
                    raise ValueError("replacement marker is outside the anchored claim or its immediate suffix")
                edit_start, edit_end = replace_at, old[replace_at]["end"]
                if edit_start >= claim_end and any(c not in " .;:,。，；：" for c in body[claim_end:edit_start]):
                    raise ValueError("replacement marker is separated from the anchored claim")
            elif action == "add":
                while edit_start > claim_start and body[edit_start - 1] in " .;:,。，；：!?！？":
                    edit_start -= 1
                edit_end = edit_start
                if edit_start <= claim_start:
                    raise ValueError("no claim text at the insertion point")
            else:
                raise ValueError("unknown action")
            requested = list(dict.fromkeys(map(str, edit.get("references", []))))
            supported = {row["reference_key"] for row in support}
            if action == "remove":
                if not norm(edit.get("reason", "")):
                    raise ValueError("a removal requires a specific reason")
                inserted = ""
            else:
                if not requested or any(ref not in supported or not re.fullmatch(KEY, ref) for ref in requested):
                    raise ValueError("every selected reference must have its own verified direct quotation")
                inserted = (" " if action == "add" else "") + "[" + "; ".join("@" + r for r in requested) + "]"
            if any(edit_start == s or edit_start < e and edit_end > s for s, e in reserved):
                raise ValueError("overlapping or duplicate edit location")
            # Preserve an independently approved existing marker unless this edit explicitly replaces it.
            if action == "add" and any(m["start"] < edit_start < m["end"] for m in old.values()):
                raise ValueError("insertion falls inside an existing marker")
            reserved.append((edit_start, edit_end))
            entries.append({"id": key, "action": action, "start": edit_start, "end": edit_end,
                            "original_claim": claim, "claim_start": claim_start,
                            "line": body.count("\n", 0, claim_start) + 1,
                            "reference_keys": requested, "verified_evidence": support,
                            "rejected_evidence": rejected, "before": body[edit_start:edit_end],
                            "replacement": inserted, "reason": edit.get("reason")})
        except (ValueError, KeyError, TypeError) as exc:
            review.append({"id": key, "reason": str(exc), "claim": edit.get("claim")})

    chunks, cursor, size, offsets = [], 0, 0, []
    by_number = defaultdict(list)

    def append_prior(stop):
        nonlocal size
        offsets.extend(size + start - cursor for start in old if cursor <= start < stop)
        fragments = body[cursor:stop]
        chunks.append(fragments)
        size += len(fragments)

    entries.sort(key=lambda entry: entry["start"])
    for edit in entries:
        start, end = edit["start"], edit["end"]
        append_prior(start)
        part = edit["replacement"]
        if part:
            final_offset = size + part.index("[")
            by_number[final_offset].append(edit)
            offsets.append(final_offset)
        chunks.append(part)
        size += len(part)
        cursor = end
    append_prior(len(body))
    modified = "".join(chunks)
    if not offsets:
        issues = []
        references, by_doi = load_references(data["references"], issues)
        canonical, merges = resolve_dois(references, by_doi, issues)
        blocked = any(issue.get("severity") != "warning" for issue in issues)
        order = [] if omit else list(dict.fromkeys(canonical.values()))
        bibliography = "".join(f"[{index}] {references[key]['text'].strip()}\n"
                               for index, key in enumerate(order, 1))
        return {"status": "blocked" if blocked else "partial" if review or issues else "success",
                "changes": entries, "review": review, "issues": issues, "reference_merges": merges,
                "source_sha256": hashlib.sha256(body.encode()).hexdigest(), "remaining_markers": 0}, (
                    None if blocked else modified), (None if blocked else bibliography)
    audit, draft, bibliography = sync({"body": modified, "references": data["references"],
                                      "approved_offsets": offsets}, omit)
    for marker in audit.get("citations", []):
        for change in by_number.get(marker["start"], ()):
            change["final_marker"] = marker.get("after")
            change["final_numbers"] = marker.get("numbers")
    report = {"status": "blocked" if draft is None else "partial" if review or audit["issues"] else "success",
              "source_sha256": hashlib.sha256(body.encode()).hexdigest(), "changes": entries,
              "review": review, "citation_audit": audit}
    return report, draft, bibliography


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--omit-uncited", action="store_true")
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("--out must be empty")
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        report, draft, refs = plan(data, args.input.resolve().parent, args.omit_uncited)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
        report, draft, refs = {"status": "blocked", "error": str(exc)}, None, None
    if draft is not None:
        (args.out / "draft.md").write_text(draft, encoding="utf-8")
        (args.out / "references.txt").write_text(refs, encoding="utf-8")
    (args.out / "evidence-audit.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                                  encoding="utf-8")
    print(report["status"])
    return 2 if draft is None else 3 if report["status"] == "partial" else 0


if __name__ == "__main__":
    raise SystemExit(main())
