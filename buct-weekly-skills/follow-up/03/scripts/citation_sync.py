#!/usr/bin/env python3
"""Audit and synchronize numbered citations and bibliography in an editable text draft."""

import argparse
import bisect
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import unquote


NUMBER = r"[1-9][0-9]*"
KEY = r"[\w]+(?:[.:\-+/#?%&$~]+[\w]+)*"
NUMBERS = re.compile(rf"{NUMBER}(?:\s*[-–—]\s*{NUMBER})?"
                     rf"(?:\s*[,;，；]\s*{NUMBER}(?:\s*[-–—]\s*{NUMBER})?)*")
KEYS = re.compile(rf"@{KEY}(?:\s*[,;，；]\s*@{KEY})*")
LOCATED = re.compile(rf"@({KEY})(?:\s*[,，]\s*((?:pp?\.?|pages?|ch(?:apter)?\.?|sec(?:tion)?\.?|fig(?:ure)?\.?|table|§|第)\s*[\w.]+(?:\s*[-–—]\s*[\w.]+)?(?:\s*[页章节])?))?",re.I)
NARRATIVE = re.compile(rf"(?<![\w@./\\+-])(?P<suppress>-?)@(?P<key>{KEY})")
LOCATOR_TAIL = re.compile(r"[ \t]+\[([^\[\]\r\n]+)\](?![\(:])")
LINK = re.compile(r"!?\\?\[[^\]\r\n]*\](?:\([^\r\n)]*\)|\[[^\]\r\n]*\])"
                  r"|(?:https?://|mailto:)[^\s<>]+|<[^<>\s]*@[^<>\s]+>", re.I)
BRACKETS = re.compile(r"(?<![\\!])\[([^\[\]\r\n]+)\](?![\(\:])")
DOI = re.compile(r"10\.[0-9]{4,9}/\S+", re.I)
INDEX = re.compile(r"(?m)^[ ]{0,3}(?:#{1,6}\s*)?(?:references|bibliography|参考文献)\s*[：:]?\s*$", re.I)
FENCE = re.compile(r"^[ ]{0,3}([~\x60]{3,})")
INLINE = re.compile(r"(\x60+)[^\r\n]*?\1|<!--[\s\S]*?(?:-->|$)|(?<!\\)\$[^$\r\n]+\$")


def normalize(text):
    return "".join(c for c in unicodedata.normalize("NFKC", text).casefold() if c.isalnum())


def normalize_doi(text):
    doi = unquote(text).strip().removeprefix("<").removesuffix(">")
    doi = re.sub(r"^(?:doi:\s*|https?://(?:dx\.)?doi\.org/)", "", doi, flags=re.I)
    return doi.casefold() if DOI.fullmatch(doi) else None


def protected_spans(body):
    spans = [(m.start(), m.end()) for m in INLINE.finditer(body)]
    spans.extend(m.span() for m in LINK.finditer(body))
    position, opened = 0, None
    for line in body.splitlines(keepends=True):
        fence = FENCE.match(line)
        if fence and len(set(fence[1])) == 1:
            marker = fence[1]
            if opened is None:
                opened = (marker, position)
            elif marker.startswith(opened[0]) and not line[fence.end():].strip():
                spans.append((opened[1], position + len(line)))
                opened = None
        position += len(line)
    if opened is not None:
        spans.append((opened[1], len(body)))
    merged = []
    for start, end in sorted(spans):
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def scan(body, approved):
    protected = protected_spans(body)
    positions = [a for a, _ in protected]
    newlines = [-1] + [m.start() for m in re.finditer("\n", body)]
    result = []
    for match in BRACKETS.finditer(body):
        start, end = match.span()
        value = match[1].strip()
        keyed = bool(re.search(r"(?:^|[ ;；,，])-?@[\w]",value))
        if not (NUMBERS.fullmatch(value) or keyed):
            continue
        idx = bisect.bisect_right(positions, start) - 1
        if idx >= 0 and start < protected[idx][1]:
            continue
        if approved is not None and start not in approved:
            continue
        row = bisect.bisect_left(newlines, start)
        marker = {"start": start, "end": end, "line": row,
                  "column": start - newlines[row - 1], "before": match[0], "keys": []}
        if keyed:
            marker["keyed"] = True
            if KEYS.fullmatch(value):
                marker["keys"] = re.findall(rf"@({KEY})", value)
            else:
                parts = [LOCATED.fullmatch(part.strip().removeprefix("-")) for part in re.split("[;；]",value)]
                if all(parts):
                    marker["keys"] = [p.group(1) for p in parts]
                    marker["locators"] = [p.group(2) for p in parts]
                else:
                    marker["issue"] = "citation prefix, suffix or locator needs a reviewed conversion"
        else:
            for part in re.split(r"[,;，；]", value):
                parts = [int(s) for s in re.split(r"\s*[-–—]\s*", part.strip())]
                first, last = parts[0], parts[-1]
                if last < first or last - first > 499:
                    marker["issue"] = "Descending or overly long citation range."
                    break
                marker["keys"].extend(str(n) for n in range(first, last + 1))
        result.append(marker)
    brackets = [m.span() for m in re.finditer(r"\[[^\[\]\r\n]*\]", body)]
    bracket_starts = [start for start, _ in brackets]
    for match in NARRATIVE.finditer(body):
        start, end = match.span()
        if approved is not None and start not in approved:
            continue
        idx = bisect.bisect_right(positions, start) - 1
        bi = bisect.bisect_right(bracket_starts, start) - 1
        if (idx >= 0 and start < protected[idx][1]) or (bi >= 0 and start < brackets[bi][1]):
            continue
        key = match["key"]
        row = bisect.bisect_left(newlines, start)
        marker = {"start": start, "line": row, "column": start - newlines[row - 1],
                  "keys": [key], "keyed": True, "narrative": True,
                  "suppress_author": bool(match["suppress"])}
        tail = LOCATOR_TAIL.match(body, end)
        if tail and "@" not in tail[1] and not NUMBERS.fullmatch(tail[1].strip()):
            located = LOCATED.fullmatch("@" + key + ", " + tail[1].strip())
            if located:
                marker["locators"] = [located[2]]
            else:
                marker["issue"] = "review the narrative citation suffix before conversion"
            end = tail.end()
        marker.update(end=end, before=body[start:end])
        result.append(marker)
    return sorted(result, key=lambda m: m["start"])


def load_references(rows, issues):
    by_key = {}
    by_doi = defaultdict(list)
    for index, ref in enumerate(rows, 1):
        if not isinstance(ref, dict):
            issues.append({"type": "invalid_reference", "entry": index})
            continue
        rawkey = ref.get("key")
        key = str(rawkey) if type(rawkey) in (str, int) else ""
        label = ref.get("text")
        if not re.fullmatch(KEY, key) or not isinstance(label, str) or not label.strip():
            issues.append({"type": "invalid_reference", "entry": index})
            continue
        if key in by_key:
            issues.append({"type": "duplicate_reference_key", "key": key, "entry": index})
            continue
        by_key[key] = ref
        doi_text = ref.get("doi")
        if isinstance(doi_text, str) and doi_text.strip():
            doi = normalize_doi(doi_text)
            if doi:
                by_doi[doi].append(key)
            else:
                issues.append({"type": "unrecognized_doi", "key": key,
                               "severity": "warning", "doi": doi_text})
    return by_key, by_doi


def resolve_dois(refs, by_doi, issues):
    canonical = {key: key for key in refs}
    merged = []
    for doi, keys in by_doi.items():
        if len(keys) < 2:
            continue
        fields = ("title", "year", "first_author", "version")
        conflicts = [field for field in fields
                     if len({norm for key in keys
                             if (norm := normalize(str(refs[key].get(field) or "")))}) > 1]
        if conflicts:
            issues.append({"type": "doi_metadata_conflict", "doi": doi, "keys": keys,
                           "fields": conflicts, "severity": "warning"})
            continue
        def weight(key):
            ref = refs[key]
            return sum(bool(ref.get(field)) for field in fields)
        chosen = max(keys, key=weight)
        for key in keys:
            canonical[key] = chosen
        merged.append({"doi": doi, "canonical_key": chosen, "keys": keys,
                       "basis": "supplied DOI agrees and known title, year, first author and version do not conflict"})
    return canonical, merged


def sync(data, omit_uncited=False):
    body, rows = data["body"], data["references"]
    if not isinstance(body, str) or not isinstance(rows, list):
        raise ValueError("body must be text and references must be an array")
    if INDEX.search(body):
        raise ValueError("split the bibliography from body before processing")
    approved = data.get("approved_offsets")
    if approved is not None and (not isinstance(approved, list) or
                                 any(type(x) is not int or not 0 <= x < len(body) for x in approved)):
        raise ValueError("approved_offsets must contain zero-based character positions of citation starts")
    issues = []
    refs, by_doi = load_references(rows, issues)
    canonical, merged = resolve_dois(refs, by_doi, issues)
    markers = scan(body, set(approved) if approved is not None else None)
    if approved is not None:
        missed = set(approved) - {m["start"] for m in markers}
        issues.extend({"type": "approved_position_not_rewriteable", "start": n} for n in sorted(missed))
    if not markers:
        issues.append({"type": "no_supported_markers"})
    for marker in markers:
        absent = [key for key in marker["keys"] if key not in refs]
        if absent or "issue" in marker:
            issues.append({"type": "unresolved_citation", "line": marker["line"],
                           "column": marker["column"], "marker": marker["before"],
                           "missing_keys": list(dict.fromkeys(absent)), "issue": marker.get("issue")})
    result = {"schema_version": "citation-sync/v1",
              "source_sha256": hashlib.sha256(body.encode("utf-8")).hexdigest(),
              "issues": issues, "proposed_doi_merges": merged, "citations": markers,
              "bibliography": [], "change_records": []}
    if any(x.get("severity") != "warning" for x in issues):
        result["status"] = "blocked"
        return result, None, None

    numbers = {}
    for marker in markers:
        assigned = [numbers.setdefault(canonical[key], len(numbers) + 1)
                    for key in marker["keys"]]
        marker["numbers"] = list(dict.fromkeys(assigned))
        marker["after"] = "[" + ", ".join(map(str, marker["numbers"])) + "]"
        if "locators" in marker:
            marker["after"]="["+"; ".join(str(num)+(", "+loc if loc else "")
                                            for num,loc in zip(assigned,marker["locators"]))+"]"
        if marker.get("narrative") and not marker.get("suppress_author"):
            ref = refs[canonical[marker["keys"][0]]]
            label = ref.get("narrative_author") or ref.get("first_author") or ref.get("title")
            if label:
                marker["after"] = label + " " + marker["after"]
        marker["evidence"] = [{"original_key": key, "canonical_key": canonical[key],
                               "source": refs[canonical[key]].get("source")}
                              for key in dict.fromkeys(marker["keys"])]
        if marker["after"] != marker["before"]:
            result["change_records"].append({k: marker[k] for k in
                                             ("line", "column", "before", "after", "keys", "numbers")})

    cited = set(numbers)
    unique_refs = list(dict.fromkeys(canonical.values()))
    uncited = [key for key in unique_refs if key not in cited]
    if not omit_uncited:
        for key in uncited:
            numbers[key] = len(numbers) + 1
    result["uncited_keys"] = uncited
    result["bibliography"] = [{"number": number, "key": key, "cited": key in cited,
                               "reference": refs[key]} for key, number in numbers.items()]
    result["status"] = "partial" if issues else "success"
    updated = []
    cursor = 0
    for marker in markers:
        updated.extend([body[cursor:marker["start"]], marker["after"]])
        cursor = marker["end"]
    updated.append(body[cursor:])
    bibliography = "\n".join(f"[{n}] {refs[key]['text'].strip()}" for key, n in numbers.items()) + "\n"
    return result, "".join(updated), bibliography


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--omit-uncited", action="store_true")
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("--out must be a fresh directory")
    args.out.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(args.input.read_text(encoding="utf-8-sig"))
        audit, draft, refs = sync(data, args.omit_uncited)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        audit, draft, refs = {"status": "failed", "issues": [{"type": type(exc).__name__,
                                                           "message": str(exc)}]}, None, None
    if draft is not None:
        (args.out / "draft.md").write_text(draft, encoding="utf-8")
        (args.out / "references.txt").write_text(refs, encoding="utf-8")
    (args.out / "audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
                                       encoding="utf-8")
    print(audit["status"])
    return 2 if draft is None else 0


if __name__ == "__main__":
    raise SystemExit(main())
