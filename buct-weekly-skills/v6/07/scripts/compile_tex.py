#!/usr/bin/env python3
"""Compile a LaTeX project in a fresh build directory and record actual evidence."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time


ENGINE_ORDER = ("pdflatex", "xelatex", "lualatex", "tectonic")
AUXILIARY = {".aux", ".bbl", ".bcf", ".toc", ".out", ".lof", ".lot", ".nav", ".snm"}
FILE_LINE = re.compile(r"^(?:(?:error|warning):\s*)?(.+\.(?:tex|sty|cls|bib|bst|aux|bbl)):(\d+):\s*(.*)$", re.I)
TEX_LINE = re.compile(r"^\s*l\.(\d+)\b")
WARNING_PATTERNS = (
    ("undefined_reference", r"(?:reference|citation).{0,140}undefined|undefined (?:references|citations)"),
    ("rerun_requested", r"rerun to get|label\(s\) may have changed|please.*(?:\(?re\)?[-\s]?)?run (?:biber|bibtex|latex)"),
    ("duplicate_label", r"multiply defined|duplicate.*(?:label|destination)"),
    ("missing_glyph", r"missing character"),
    ("overfull_box", r"overfull \\[hv]box"),
    ("missing_font", r"could not locate a virtual/physical font|unable to generate PK font|font .{1,80} not loadable"),
)


def file_hash(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            digest.update(block)
    return digest.hexdigest()


PROJECT_FILES = {".tex", ".sty", ".cls", ".bib", ".bst", ".bbx", ".cbx", ".cfg", ".def",
                 ".tikz", ".png", ".jpg", ".jpeg", ".pdf", ".eps", ".svg", ".csv", ".tsv", ".dat",
                 ".otf", ".ttf", ".ldf", ".clo", ".fd", ".ltx", ".txt", ".json", ".lua"}


def source_inventory(root, out=None):
    inventory = {}
    for path in sorted(root.rglob("*")):
        if (path.suffix.lower() in PROJECT_FILES and path.is_file() and not path.is_symlink()
                and path.resolve().is_relative_to(root)
                and (out is None or not path.resolve().is_relative_to(out))
                and not any(part.startswith(".") for part in path.relative_to(root).parts)):
            inventory[path.relative_to(root).as_posix()] = file_hash(path)
    return inventory


def aux_signature(out):
    return {p.relative_to(out).as_posix(): file_hash(p) for p in out.rglob("*")
            if p.is_file() and p.suffix.lower() in AUXILIARY}


def classify_error(message):
    msg = message.lower()
    if "bundle" in msg or "cache" in msg:
        return "missing_tex_bundle"
    if ("file" in msg and ("not found" in msg or "can't find" in msg or "cannot find" in msg)
            or "could not open input file" in msg):
        return "missing_input_or_package"
    if "font" in msg and ("not found" in msg or "cannot" in msg):
        return "missing_font"
    if "undefined control sequence" in msg:
        return "undefined_command"
    if "missing $" in msg or "runaway argument" in msg or "extra }" in msg:
        return "unbalanced_tex"
    return "tex_error"


def diagnostics(log):
    result = []
    seen = set()

    def add(kind, message, file=None, line=None):
        key = kind, message, file, line
        if key not in seen and len(result) < 100:
            seen.add(key)
            result.append({"kind": kind, "message": message, "file": file, "line": line})

    lines = log.splitlines()
    for index, raw in enumerate(lines):
        raw = raw.strip()
        match = FILE_LINE.match(raw)
        if match and not raw.lower().startswith("warning:") and not any(
                re.search(pattern, match[3], re.I) for _, pattern in WARNING_PATTERNS):
            add(classify_error(match[3]), match[3], match[1], int(match[2]))
        elif raw.startswith("!") and not raw.startswith("!  ==>"):
            message = raw[1:].strip()
            line = next((int(m[1]) for item in lines[index + 1:index + 9]
                         if (m := TEX_LINE.match(item))), None)
            add(classify_error(message), message, line=line)
        elif re.match(r"^error:", raw, re.I):
            add(classify_error(raw), raw)
        elif re.search(r"bundle.{0,120}(?:not cached|isn't cached|couldn't get)|"
                       r"(?:could not|failed to) (?:load|open|retrieve).{0,100}bundle", raw, re.I):
            add("missing_tex_bundle", raw)
        for kind, pattern in WARNING_PATTERNS:
            if re.search(pattern, raw, re.I):
                add(kind, raw, match[1] if match else None, int(match[2]) if match else None)
    return result


def write_report(out, report):
    pending = out / "build-report.json.tmp"
    pending.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    pending.replace(out / "build-report.json")


def bibliography_tool(choice, out, stem):
    if choice in {"bibtex", "biber"}:
        return choice
    if choice == "none":
        return None
    if (out / f"{stem}.bcf").is_file():
        return "biber"
    for candidate in sorted(out.rglob("*.aux")):
        if re.search(r"(?m)^\\bibdata\{", candidate.read_text(encoding="utf-8", errors="replace")):
            return "bibtex"
    return None


def build(args, out, report):
    root = args.project.resolve()
    from project_profile import profile
    info = profile(root,str(args.main))
    report["project_profile"]=info
    main = (root / info["main"]).resolve()
    relative_main = main.relative_to(root)
    if main.suffix.lower() != ".tex" or not main.is_file():
        raise ValueError("--main must be an existing .tex entry point within --project")
    main_name = relative_main.as_posix()
    report["main"] = main_name
    report["main_sha256"] = file_hash(main)
    engine_input = "./" + main_name if main_name.startswith("-") else main_name
    if out == root:
        raise ValueError("Use a separate directory for compilation artifacts")
    report["project_before"] = source_inventory(root, out)
    engine = args.engine
    if engine == "auto":
        engine = info["engine"]
    if engine is None:
        raise FileNotFoundError(f"No compatible installed engine for {info['engine_reason']}: {info['compatible_engines']}")
    executable = shutil.which(engine)
    if not executable:
        raise FileNotFoundError(f"Required engine {engine} was not found on PATH")
    report["engine"] = engine
    version = subprocess.run([executable, "--version"], capture_output=True, timeout=8, check=False)
    version_lines = version.stdout.decode("utf-8", errors="replace").splitlines()
    report["engine_version"] = version_lines[0] if version_lines else None
    env = dict(os.environ, openin_any="p", openout_any="p")
    for variable in ("TEXINPUTS","BIBINPUTS","BSTINPUTS"):
        env[variable]=os.pathsep.join((str(main.parent),str(root),env.get(variable,"")))
    deadline = time.monotonic() + args.timeout
    stem = main.stem

    def run(command, phase, cwd=root):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError("Build time budget exhausted")
        log_name = f"{len(report['passes']) + 1:02d}-{phase}.txt"
        log_path = out / log_name
        record = {"phase": phase, "argv": [str(arg) for arg in command], "cwd": str(cwd), "log": log_name}
        report["passes"].append(record)
        write_report(out, report)
        with log_path.open("wb") as target:
            result = subprocess.run(command, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                    stdout=target, stderr=subprocess.STDOUT, timeout=remaining, check=False)
        record["returncode"] = result.returncode
        write_report(out, report)
        return result.returncode == 0, log_path

    if engine == "tectonic":
        if args.bibliography == "biber":
            raise ValueError("Select a TeX Live engine for a Biber project")
        command = [executable, "--untrusted", "--only-cached", "--keep-logs",
                   "--keep-intermediates", "--color", "never", "--outdir", str(out)]
        if args.bundle:
            bundle = args.bundle.resolve()
            if not bundle.is_file():
                raise FileNotFoundError(f"Local Tectonic bundle does not exist: {bundle}")
            command += ["--bundle", str(bundle)]
        command.append(engine_input)
        ok, last_output = run(command, "tex")
        report["convergence"] = "engine_managed"
    else:
        if args.bundle:
            raise ValueError("--bundle is only used with Tectonic")
        command = [executable, "-no-shell-escape", "-halt-on-error", "-file-line-error",
                   "-interaction=nonstopmode", "-recorder", f"-output-directory={out}",
                   engine_input]
        # TeX \\include may need matching directories to create auxiliary files.
        for item in root.rglob("*.tex"):
            if out not in item.parents and not item.is_symlink():
                (out / item.parent.relative_to(root)).mkdir(parents=True, exist_ok=True)
        prior = {}
        prior_bibliography = None
        report["convergence"] = "pass_limit"
        for _ in range(args.passes):
            ok, last_output = run(command, "tex")
            if not ok:
                break
            signature = aux_signature(out)
            runner = bibliography_tool(args.bibliography, out, stem)
            relevant = {p: digest for p, digest in signature.items()
                        if p.endswith(".bcf" if runner == "biber" else ".aux")}
            biblio_input = json.dumps(relevant, sort_keys=True)
            if runner and biblio_input != prior_bibliography:
                tool = shutil.which(runner)
                if not tool:
                    raise FileNotFoundError(f"Bibliography requires {runner} on PATH")
                env["BIBINPUTS"] = str(root) + os.pathsep + env.get("BIBINPUTS", "")
                env["BSTINPUTS"] = str(root) + os.pathsep + env.get("BSTINPUTS", "")
                if runner == "biber":
                    bib_command = [tool, "--input-directory", str(out), "--output-directory", str(out), stem]
                    ok, last_output = run(bib_command, runner)
                else:
                    ok, last_output = run([tool, stem], runner, cwd=out)
                if not ok:
                    break
                prior_bibliography = biblio_input
                prior = aux_signature(out)
                continue
            if prior == signature:
                report["convergence"] = "stable_auxiliary_files"
                break
            prior = signature

    final_log = out / f"{stem}.log"
    raw_log = final_log.read_text(encoding="utf-8", errors="replace") if final_log.is_file() else ""
    if not ok or not raw_log:
        raw_log += "\n" + last_output.read_text(encoding="utf-8", errors="replace")
    report["diagnostics"] = diagnostics(raw_log)
    pdf = out / f"{stem}.pdf"
    if not ok or not pdf.is_file():
        report["status"] = "compile_failed"
        if not report["diagnostics"]:
            report["diagnostics"].append({
                "kind": "no_verified_pdf", "message": f"See the actual build output in {last_output.name}",
                "file": last_output.name, "line": None,
            })
        return
    with pdf.open("rb") as stream:
        if stream.read(5) != b"%PDF-":
            raise ValueError("TeX output did not have a PDF signature")
    report["pdf"] = {"path": pdf.name, "sha256": file_hash(pdf), "bytes": pdf.stat().st_size}
    report["auxiliary_hashes"] = {p.relative_to(out).as_posix(): file_hash(p)
                                  for p in sorted(out.rglob("*.aux")) if p.is_file() and not p.is_symlink()}
    report["project_after"] = source_inventory(root, out)
    if report["project_before"] != report["project_after"]:
        report["diagnostics"].append({"kind": "source_changed_during_build",
                                      "message": "Project contents changed during compilation.",
                                      "file": None, "line": None})
    report["status"] = ("review_required" if report["diagnostics"] or report["convergence"] == "pass_limit"
                        else "compiled")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--main", type=Path, default=Path("auto"),help="Entry file, or auto for one unambiguous root")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--engine", choices=("auto", *ENGINE_ORDER), default="auto")
    parser.add_argument("--bibliography", choices=("auto", "none", "bibtex", "biber"), default="auto")
    parser.add_argument("--bundle", type=Path, help="Local Tectonic bundle supplied by the environment")
    parser.add_argument("--passes", type=int, choices=range(2, 9), default=6)
    parser.add_argument("--timeout", type=int, default=120, help="Total compile timeout in seconds")
    args = parser.parse_args()
    if args.main.is_absolute() or args.timeout < 1:
        parser.error("--main must be relative and --timeout must be positive")
    out = args.out.resolve()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        parser.error("--out must be a fresh, empty directory")
    out.mkdir(parents=True, exist_ok=True)
    report = {"schema": "latex-build-report/v1", "status": "building", "passes": [], "diagnostics": []}
    write_report(out, report)
    try:
        build(args, out, report)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        report["status"] = "timed_out" if isinstance(exc, (TimeoutError, subprocess.TimeoutExpired)) else "blocked"
        report["diagnostics"].append({"kind": type(exc).__name__, "message": str(exc),
                                      "file": None, "line": None})
    write_report(out, report)
    print(json.dumps({"status": report["status"], "report": str(out / "build-report.json"),
                      "pdf": report.get("pdf", {}).get("path")}, ensure_ascii=False))
    return {"compiled": 0, "review_required": 3}.get(report["status"], 2)


if __name__ == "__main__":
    raise SystemExit(main())
