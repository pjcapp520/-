#!/usr/bin/env python3
"""Verify the editable project, rendered PDF, and case-specific content invariants."""

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import shutil
import subprocess
import unicodedata

from compile_tex import file_hash, source_inventory


TEX_ANCHOR = re.compile(r"\\(?P<kind>label|(?:page|eq|auto|[cC])?ref|(?:[a-zA-Z]*cite[a-zA-Z]*))"
                        r"(?:\s*\[[^\]]*\]){0,2}\s*\{(?P<keys>[^{}]+)\}")


def normalized(text):
    return " ".join(unicodedata.normalize("NFKC", text).replace("\u2212", "-").split())


def literal_count(content, phrase):
    edges = (r"(?<!\w)" if phrase[0].isalnum() else "", r"(?!\w)" if phrase[-1].isalnum() else "")
    return sum(1 for _ in re.finditer(edges[0] + re.escape(phrase) + edges[1], content))


def file_under(root, relative):
    path = (root / relative).resolve()
    if not path.is_relative_to(root):
        raise ValueError(f"path outside project: {relative}")
    return path


def inspect_tex(root, inventory):
    labels = defaultdict(list)
    references = []
    for name in inventory:
        if not name.lower().endswith((".tex", ".ltx", ".sty", ".cls")):
            continue
        for number, raw in enumerate((root / name).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            plain = re.split(r"(?<!\\)%", raw, maxsplit=1)[0]
            for match in TEX_ANCHOR.finditer(plain):
                anchors = [{"key": key.strip(), "file": name, "line": number}
                           for key in match["keys"].split(",") if key.strip()]
                if match["kind"] == "label":
                    for anchor in anchors:
                        labels[anchor["key"]].append(anchor)
                else:
                    references.extend({**anchor, "kind": match["kind"]} for anchor in anchors)
    return labels, references


def pdf_text(pdf):
    executable = shutil.which("pdftotext")
    if executable:
        run = subprocess.run([executable, "-enc", "UTF-8", "-layout", str(pdf), "-"],
                             capture_output=True, check=True, timeout=40)
        return run.stdout.decode("utf-8", "replace").rstrip("\f").split("\f"), "poppler"
    try:
        import pymupdf
    except ImportError:
        return [], None
    with pymupdf.open(pdf) as document:
        return [page.get_text(sort=True) for page in document], "pymupdf"


def compiled_labels(build, hashes):
    labels = defaultdict(list)
    for name, expected in hashes.items():
        path = file_under(build, name)
        if not path.is_file() or file_hash(path) != expected:
            raise ValueError(f"auxiliary file disagrees with the build snapshot: {name}")
        for index, line in enumerate(path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
            match = re.match(r"^\s*\\newlabel\{([^{}]+)\}\{\{([^{}]*)\}\{([^{}]*)\}", line)
            if match:
                labels[match[1]].append({"number":match[2], "printed_page":match[3],
                                         "auxiliary":name, "line":index})
    return labels


def check_rules(rules, project, pages, labels=None):
    outcomes = []
    for rule in rules:
        kind = rule["kind"]
        if kind == "compiled_label":
            wanted = {key: str(rule[key]) for key in ("number", "printed_page") if key in rule}
            if not wanted or not isinstance(rule.get("key"),str) or not rule["key"].strip():
                raise ValueError("compiled_label needs a label key and its expected number or printed page")
            rows = (labels or {}).get(rule["key"], [])
            passed = len(rows) == 1 and all(rows[0][k] == v for k,v in wanted.items())
            outcomes.append({"rule":rule, "observed":rows,
                             "status":"unverified" if labels is None else "pass" if passed else "fail"})
            continue
        expected = rule["text"]
        if not isinstance(expected, str) or not expected.strip():
            raise ValueError("empty protected content")
        if kind == "tex_literal":
            source = file_under(project, rule["file"])
            content = source.read_text(encoding="utf-8", errors="replace") if source.is_file() else ""
            numbers = [number for number, line in enumerate(content.splitlines(), 1)
                       if literal_count(line, expected)]
            count, evidence = literal_count(content, expected), {"file": rule["file"], "lines": numbers}
            readable = True
        elif kind == "pdf_text":
            page_number = rule.get("page")
            selected = [(i, text) for i, text in enumerate(pages, 1)
                        if page_number is None or i == page_number]
            counts = [(i, literal_count(normalized(text), normalized(expected))) for i, text in selected]
            count = sum(n for _, n in counts)
            evidence = {"physical_pages": [i for i, n in counts if n]}
            readable = bool(selected and any(text.strip() for _, text in selected))
        else:
            raise ValueError(f"unknown rule kind: {kind}")
        required = rule.get("count")
        if required is not None and (type(required) is not int or required < 0):
            raise ValueError("count must be a nonnegative integer")
        passed = count == required if required is not None else count > 0
        outcomes.append({"rule": rule, "matches": count, "observed": evidence,
                         "status": "unverified" if not readable else "pass" if passed else "fail"})
    return outcomes


def render(pdf, preview_dir, pages):
    executable = shutil.which("pdftoppm")
    if not executable:
        raise FileNotFoundError("pdftoppm renderer unavailable")
    preview_dir.mkdir(parents=True, exist_ok=True)
    result = []
    for page in pages:
        target = preview_dir / f"page-{page:04d}"
        subprocess.run([executable, "-f", str(page), "-l", str(page), "-r", "135", "-png",
                        "-singlefile", str(pdf), str(target)], check=True, capture_output=True, timeout=45)
        image = target.with_suffix(".png")
        with image.open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                raise ValueError(f"renderer did not produce a PNG for page {page}")
        result.append({"page": page, "file": image.name, "sha256": file_hash(image)})
    return result


def review(args, report):
    project, build = args.project.resolve(), args.build.resolve()
    status = json.loads((build / "build-report.json").read_text(encoding="utf-8"))
    report["build_status"] = status["status"]
    report["build_diagnostics"] = status.get("diagnostics", [])
    revised = source_inventory(project, build)
    if status.get("project_before") != revised:
        report["findings"].append({"type": "source_snapshot_mismatch"})
    if args.baseline:
        baseline = source_inventory(args.baseline.resolve())
        report["source_changes"] = [{"file": name, "before_sha256": baseline.get(name),
                                     "after_sha256": revised.get(name)}
                                    for name in sorted(baseline.keys() | revised.keys())
                                    if baseline.get(name) != revised.get(name)]
    labels, mentions = inspect_tex(project, revised)
    report["label_inventory"] = dict(labels)
    report["source_references"] = mentions
    report["duplicate_label_candidates"] = {k: v for k, v in labels.items() if len(v) > 1}
    pages = []
    info = status.get("pdf")
    if info:
        pdf = file_under(build, info["path"])
        if file_hash(pdf) != info["sha256"]:
            raise ValueError("PDF does not match the build report")
        if args.checks:
            try:
                pages, backend = pdf_text(pdf)
                report["text_backend"] = backend
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                report["findings"].append({"type": "text_extraction_error", "error": str(exc)})
        if args.preview_pages:
            try:
                report["previews"] = render(pdf, args.out / "preview", args.preview_pages)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                report["findings"].append({"type": "preview_error", "error": str(exc)})
    else:
        report["findings"].append({"type": "verified_pdf_unavailable"})
    if args.checks:
        rules = json.loads(args.checks.read_text(encoding="utf-8-sig"))
        hashes = status.get("auxiliary_hashes")
        labels = compiled_labels(build, hashes) if hashes and info and any(r["kind"]=="compiled_label" for r in rules) else None
        report["checks"] = check_rules(rules, project, pages, labels)
    if not info:
        report["status"] = "blocked"
    elif (status["status"] != "compiled" or report["findings"]
          or any(rule["status"] != "pass" for rule in report.get("checks", []))):
        report["status"] = "review_required"
    else:
        report["status"] = "verified"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--build", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--checks", type=Path)
    parser.add_argument("--preview-pages", nargs="+", type=int, choices=range(1, 10001), metavar="PAGE")
    args = parser.parse_args()
    if args.out.exists() and any(args.out.iterdir()):
        parser.error("--out must be empty")
    args.out.mkdir(parents=True, exist_ok=True)
    report = {"schema": "latex-review/v2", "status": "blocked", "findings": []}
    try:
        review(args, report)
    except (ValueError, TypeError, KeyError, OSError) as exc:
        report["findings"].append({"type": "review_failure", "error": str(exc)})
    (args.out / "review.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                                           encoding="utf-8")
    print(report["status"])
    return {"verified": 0, "review_required": 3}.get(report["status"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
