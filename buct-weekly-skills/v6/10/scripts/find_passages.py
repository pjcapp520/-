"""Rank original paragraphs per paper for manual claim and relationship extraction."""

import argparse
from collections import Counter
import json
import math
from pathlib import Path
import re
import sys


def tokens(value):
    words = re.findall(r"[a-z0-9]+(?:[.-][a-z0-9]+)*|[\u3400-\u9fff]+", value.casefold())
    result = []
    for word in words:
        if len(word) > 1 and "\u3400" <= word[0] <= "\u9fff":
            result.extend(word[i:i+2] for i in range(len(word)-1))
        else:
            result.append(word)
    return result


def search(index, query, limit):
    paragraphs = index["passages"]
    bags = [Counter(tokens(p["text"])) for p in paragraphs]
    terms = set(tokens(query))
    df = Counter(term for bag in bags for term in terms if term in bag)
    mean = sum(sum(bag.values()) for bag in bags) / max(1, len(bags))
    by_source = {row["id"]: [] for row in index["sources"]}
    for row, bag in zip(paragraphs, bags):
        terms_found = sorted(terms.intersection(bag))
        length_norm = 0.25 + 0.75 * sum(bag.values()) / max(1, mean)
        score = sum(math.log1p((len(bags)-df[t]+0.5)/(df[t]+0.5))
                    * bag[t]*2.2/(bag[t]+1.2*length_norm) for t in terms_found)
        if score:
            by_source[row["source_id"]].append({"score": round(score, 5),
                                                 "matched_terms": terms_found, **row})
    return {"query": query, "results": {sid: sorted(rows, key=lambda r: -r["score"])[:limit]
                                         for sid, rows in by_source.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("index", type=Path)
    parser.add_argument("query")
    parser.add_argument("--per-paper", default=3, type=int)
    args = parser.parse_args()
    try:
        if args.per_paper < 1:
            raise ValueError("--per-paper must be positive")
        result = search(json.loads(args.index.read_bytes()), args.query, args.per_paper)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"Cannot search source index: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
