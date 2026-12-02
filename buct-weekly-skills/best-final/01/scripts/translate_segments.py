"""Freeze paragraph order and lossless scientific tokens, then merge checked translations."""

import argparse
from collections import Counter
import csv
from pathlib import Path
import re

from source_index import norm, read, write
from limits import bounds, without_bounds


PROTECTED = re.compile(
    r"(?P<formula>\\\(.+?\\\)|\\\[.+?\\\]|\$\$.+?\$\$|(?<!\\)\$(?![\s$])(?:\\.|[^$\\\n])+?(?<!\s)\$(?!\d))"
    r"|(?P<reference>\[\s*\d+(?:\s*[,;–—−-]\s*\d+)*\s*\]"
    r"|\((?:[A-Z][A-Za-z'’-]+(?:\s+et\s+al\.)?[, ]+\s*(?:19|20)\d{2}[a-z]?(?:;\s*)?)+\))"
    r"|(?P<measurement>(?<![A-Za-z0-9_.])(?:[<>≤≥≈=]\s*)?[+\-−]?"
    r"(?:[0-9]+(?:[.,][0-9]+)*|\.[0-9]+)(?:[eE][+\-−]?[0-9]+)?"
    r"(?:\s?(?:±|×|–)\s*[+\-−]?[0-9]+(?:[.,][0-9]+)*(?:[eE][+\-−]?[0-9]+)?)?"
    r"(?:[ \t]?(?:%|‰|°[CF]|[μµunmckMG]?(?:g|m|L|s|Hz|Pa|V|W|J)|K)"
    r"(?:[²³]|[−-]?[123])?(?:/(?:ha|min|h|s|mL|L|g|kg)(?:[²³])?)?(?![A-Za-z]))?)",
    re.S,
)
MASK = re.compile(r"@@A[0-9]{4,}@@")
MARKERS = {
    "negation": re.compile(r"\b(?:not|no|never|neither|without|failed to|cannot)\b|未(?:能|测|作|做|经|曾|发现|接受|报告|验证|使用|观察|进行)|没有|并非|不支持|不能", re.I),
    "uncertainty": re.compile(r"\b(?:may|might|possibly|suggests?|preliminary|uncertain)\b|可能|或许|提示|初步|尚不确定", re.I),
    "restriction": re.compile(r"\b(?:only|unless|limited to|at most|at least|except)\b|仅限|仅在|只有|至多|至少|除非|排除", re.I),
}


def term_regex(term):
    literal = r"\s+".join(re.escape(word) for word in norm(term).split())
    if term.isascii():
        literal = r"(?<![A-Za-z0-9_])" + literal + r"(?![A-Za-z0-9_])"
    return re.compile(literal, re.I)


def term_present(term, text):
    return term_regex(term).search(norm(text)) is not None


def mask_text(text, locks=()):
    if MASK.search(text):
        raise ValueError("The source already contains a reserved placeholder. Use a literal review.")
    tokens = []

    def protect(kind, literal, target=None):
        token = f"@@A{len(tokens) + 1:04d}@@"
        record = {"token": token, "type": kind, "literal": literal}
        if target is not None:
            record["target"] = target
        tokens.append(record)
        return token

    spans = [(m.start(), m.end(), m.lastgroup, None) for m in PROTECTED.finditer(text)]
    for rule in locks:
        spans.extend((m.start(), m.end(), "glossary", rule["target"])
                     for m in term_regex(rule["source"]).finditer(text))
    # Prefer verbatim evidence to intersecting terminology, then the longest matching term.
    selected = [s for s in spans if s[2] != "glossary"]
    for term in sorted((s for s in spans if s[2] == "glossary"), key=lambda s: (s[0] - s[1], s[0])):
        if all(term[1] <= s[0] or s[1] <= term[0] for s in selected):
            selected.append(term)
    pieces, start = [], 0
    for left, right, kind, target in sorted(selected):
        pieces.extend([text[start:left], protect(kind, text[left:right], target)])
        start = right
    return "".join([*pieces, text[start:]]), tokens


def sentence_spans(text):
    start = 0
    protected = [(m.start(), m.end()) for m in PROTECTED.finditer(text)]
    for m in re.finditer(r'[。！？]+[”’」』]*|[.!?]+[”"\')\]]*(?=\s+[A-Z\u4e00-\u9fff])', text):
        if any(a <= m.start() < b for a, b in protected):
            continue
        if re.search(r'(?:\b(?:Fig|Figs|Eq|Eqs|Dr|Prof|Ref|Refs|al|vs)|\b[A-Z]|e\.g|i\.e)\.$',
                     text[:m.end()]):
            continue
        yield start, m.end()
        start = m.end()
    if text[start:].strip():
        yield start, len(text)


def scoped_segments(blocks, sentences):
    for block in blocks:
        spans = (list(sentence_spans(block["text"])) if sentences and block.get("kind", "paragraph")
                 in {"paragraph", "body", "text", "caption"} else [(0, len(block["text"]))])
        for i, (a, b) in enumerate(spans, 1):
            yield {**block, "text": block["text"][a:b], "parent_id": block["id"],
                   "char_range": [a, b], "id": block["id"] if len(spans) == 1 else f"{block['id']}.s{i}"}


def prepare(index, glossary, size, out, locks=False, sentences=False, target_language=None):
    if size < 1:
        raise ValueError("Batch size must be positive")
    if not all(isinstance(rule.get(k), str) and rule[k].strip()
               for rule in glossary for k in ("source", "target")):
        raise ValueError("Every glossary entry needs nonempty source and target")
    names = [norm(rule["source"]).casefold() for rule in glossary]
    if len(names) != len(set(names)):
        raise ValueError("Glossary source terms need unique keys. Resolve scope before masking.")

    segments = []
    for block in scoped_segments(index["blocks"], sentences):
        if block.get("kind") == "equation" and not MASK.search(block["text"]):
            protected = "@@A0001@@"
            tokens = [{"token": protected, "type": "formula", "literal": block["text"]}]
            hits = []
        else:
            hits = [rule for rule in glossary if term_present(rule["source"], block["text"])]
            protected, tokens = mask_text(block["text"], [rule for rule in hits
                                          if locks and rule.get("lock", True) and not rule.get("accepted")])
        segments.append({"id": block["id"], "source": block["source"], "locator": block["locator"],
                         "page": block.get("page"), "section": block.get("section"),
                         "kind": block.get("kind", "paragraph"), "source_text": block["text"],
                         "parent_id": block["parent_id"], "char_range": block["char_range"],
                         "target_language": target_language, "line_ids": block.get("line_ids", []),
                         "bbox_pt": block.get("bbox_pt"), "printed_page": block.get("printed_page"),
                         "masked_source": protected, "anchors": tokens, "glossary": hits})

    folders = Path(out)
    if folders.exists() and any(folders.iterdir()):
        raise ValueError("Choose a fresh preparation directory to prevent stale batches")
    for start in range(0, len(segments), size):
        batch = {"segments": segments[start:start + size]}
        if start:
            batch["preceding_context"] = segments[start - 1]["source_text"]
        if start + size < len(segments):
            batch["following_context"] = segments[start + size]["source_text"]
        write(folders / f"batch-{start // size + 1:04d}.json", batch)
    write(folders / "manifest.json", {"version": 1, "segments": segments})
    return len(segments)


def restore(segment, candidate):
    expected = [item["token"] for item in segment["anchors"]]
    seen = MASK.findall(candidate)
    if Counter(expected) != Counter(seen):
        return None, ["missing or duplicated scientific anchor",
                      *[f"missing:{token}" for token in (Counter(expected) - Counter(seen)).elements()],
                      *[f"extra:{token}" for token in (Counter(seen) - Counter(expected)).elements()]]
    flags = []
    if expected != seen:
        flags.append("anchor order changed; check the value-to-claim association")
    remainder = MASK.sub(" ", candidate)
    extra = [match.group().strip() for match in PROTECTED.finditer(remainder)
             if match.lastgroup in {"measurement", "reference", "formula"}]
    if extra:
        flags.append("new unanchored expressions: " + ", ".join(extra))
    lookup = {item["token"]: item.get("target", item["literal"]) for item in segment["anchors"]}
    restored = MASK.sub(lambda match: lookup[match.group()], candidate)
    if (segment.get("target_language") or "").lower().split("-")[0] in {"en","zh"}:
        from measurands import compare
        flags.extend(compare(segment,candidate))
    if bounds(segment["source_text"]) != bounds(restored):
        flags.append("numeric bound changed: check which value has an inclusive or exclusive lower/upper limit")
    for rule in segment["glossary"]:
        accepted = [rule["target"], *rule.get("accepted", [])]
        if not any(term_present(term, restored) for term in accepted):
            flags.append(f"locked glossary rendering missing: {rule['source']} → {rule['target']}")
    for label, pattern in MARKERS.items():
        original, translated = segment["source_text"], restored
        if label in {"restriction", "negation"}:
            original, translated = without_bounds(original), without_bounds(translated)
        if pattern.search(original) and not pattern.search(translated):
            flags.append(f"check {label} and its scope against the source")
    target = (segment.get("target_language") or "").lower().split("-")[0]
    lang_mismatch = ((target == "zh" and len(re.findall(r"[A-Za-z]{2,}", remainder)) >= 5
                      and not re.search(r"[\u3400-\u9fff]", restored)) or
                     (target == "en" and len(re.findall(r"[\u3400-\u9fff]", remainder)) >= 8
                      and not re.search(r"[A-Za-z]{2,}", remainder)))
    if lang_mismatch:
        flags.append("target-language prose may be missing; verify source-language carryover")
    return restored, flags


def merge(manifest, batches):
    candidates = {}
    duplicates = set()
    known = {segment["id"] for segment in manifest["segments"]}
    unknown = set()
    for batch in batches:
        for item in batch:
            key = item["id"]
            if key not in known:
                unknown.add(key)
                continue
            if key in candidates and candidates[key] != item:
                duplicates.add(key)
            candidates[key] = item

    output = []
    for segment in manifest["segments"]:
        key = segment["id"]
        item = candidates.get(key, {})
        flags = []
        text = None
        status = "partial"
        if key in duplicates:
            flags.append("conflicting target submissions for the same source segment")
        elif not item.get("masked_target", "").strip():
            flags.append(item.get("reason") or "target segment has not been supplied")
        else:
            text, flags = restore(segment, item["masked_target"])
            if text is not None:
                status = "review" if flags else "checked"
        output.append({**segment, "translation": text, "status": status, "review": flags,
                       "translation_note": item.get("translation_note")})
    counts = dict(Counter(item["status"] for item in output))
    return {"items": output, "counts": counts, "unknown_target_ids": sorted(unknown),
            "status": "partial" if unknown or counts.get("partial") else
                      "review" if counts.get("review") else "checked"}


def write_tsv(path, rows):
    with Path(path).open("w", newline="", encoding="utf-8") as stream:
        writer = csv.writer(stream, delimiter="\t")
        writer.writerow(["id", "source", "locator", "original", "translation", "status", "review"])
        for item in rows:
            writer.writerow([item["id"], item["source"], item["locator"], item["source_text"],
                             item["translation"], item["status"], " | ".join(item["review"])])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    prep = commands.add_parser("prepare")
    prep.add_argument("index")
    prep.add_argument("--glossary")
    prep.add_argument("--batch-size", type=int, default=12)
    prep.add_argument("--lock-terms", action="store_true")
    prep.add_argument("--sentences", action="store_true")
    prep.add_argument("--target-language", help="BCP-47 code, e.g. zh or en")
    prep.add_argument("--out", required=True)
    join = commands.add_parser("merge")
    join.add_argument("manifest")
    join.add_argument("targets", nargs="+")
    join.add_argument("--out", required=True)
    join.add_argument("--tsv")
    args = parser.parse_args()
    try:
        if args.command == "prepare":
            count = prepare(read(args.index), read(args.glossary) if args.glossary else [],
                            args.batch_size, args.out, args.lock_terms, args.sentences, args.target_language)
            print(f"{count} protected source segments")
            return 0
        report = merge(read(args.manifest), [read(path) for path in args.targets])
        write(args.out, report)
        if args.tsv:
            write_tsv(args.tsv, report["items"])
        print(report["status"], report["counts"])
        return 0 if report["status"] == "checked" else 1
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
        parser.exit(2, f"translate_segments: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
