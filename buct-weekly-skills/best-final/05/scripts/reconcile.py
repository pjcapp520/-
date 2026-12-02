#!/usr/bin/env python3
"""Extract candidate settings, reconcile run evidence, and publish a methods draft."""

import argparse
from collections import defaultdict
from decimal import Decimal, InvalidOperation
import hashlib
from pathlib import Path
import re

from grounding import load_json, md_table, normalize, source_catalog, stable_id, verify_evidence, write_json, write_text


NUMBER = re.compile(r"(?<![A-Za-z0-9_.])[-+−]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?(?!\d|\.\d)", re.I)
SCALAR = re.compile(
    r"(?:^|(?<=[\s{,\[]))[\"']?([A-Za-z_][\w.-]*)[\"']?\s*[:=]\s*"
    r"(?![A-Za-z_][\w.-]*\s*[:=])"
    r"(\"(?:\\.|[^\"])*\"|'(?:\\.|[^'])*'|[^,\]}#;\s]+)"
)
UNIT_SUFFIX = re.compile(r"\s*(?:dimensionless|count|ms|min|kg|mg|cm|mm|[μµ]m|nm|kPa|MPa|Pa|mL|µL|μL|°[CF]|[smhgLK%])(?=$|[\s,.;)\]}])")
UNITS = {
    "s": ("time", "1"), "ms": ("time", "0.001"), "min": ("time", "60"), "h": ("time", "3600"),
    "m": ("length", "1"), "cm": ("length", "0.01"), "mm": ("length", "0.001"),
    "μm": ("length", "0.000001"), "nm": ("length", "0.000000001"),
    "kg": ("mass", "1"), "g": ("mass", "0.001"), "mg": ("mass", "0.000001"),
    "Pa": ("pressure", "1"), "kPa": ("pressure", "1000"), "MPa": ("pressure", "1000000"),
    "mL": ("volume", "0.001"), "L": ("volume", "1"), "μL": ("volume", "0.000001"),
    "dimensionless": ("ratio", "1"), "%": ("ratio", "0.01"),
}
STAGES = ("default", "planned", "observed")
OBSERVED_KINDS = {"run_log", "execution_manifest", "measurement", "actual_record"}
HEADINGS = ("Workflow", "Experiment settings", "Parameters", "Data and splits", "Controls",
            "Reproducibility and limitations")
SLOTS = re.compile(r"\{\{value:([A-Za-z0-9._:-]+)\}\}")
SENSITIVE_NAME = re.compile(r"secret|token|password|api[_-]?key|credential", re.I)


def shard(root):
    root = root.resolve()
    rows = []
    for p in sorted(root.rglob("*")):
        if not p.is_file() or p.is_symlink() or not p.resolve().is_relative_to(root):
            continue
        if p.suffix.lower() not in {".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".log", ".txt", ".md"}:
            continue
        if p.stat().st_size > 2_000_000 or SENSITIVE_NAME.search(p.name):
            continue
        try:
            lines = p.read_text(encoding="utf-8-sig").splitlines()
        except UnicodeError:
            continue
        for i, line in enumerate(lines, 1):
            if SENSITIVE_NAME.search(line) or line.lstrip().startswith(("#", "//")):
                continue
            for match in SCALAR.finditer(line):
                raw = match.group(2)
                suffix = UNIT_SUFFIX.match(line, match.end()) if NUMBER.fullmatch(raw) else None
                end = suffix.end() if suffix else match.end()
                rows.append({"path": p.relative_to(root).as_posix(), "line": i,
                             "field_candidate": match.group(1),
                             "raw_candidate": raw, "unit_candidate": suffix.group().strip() if suffix else None,
                             "evidence_quote": line[match.start():end].strip()})
    return {"status": "candidate_only", "root": str(root), "candidates": rows}


def scalar(value):
    try:
        return Decimal(str(value).replace("−", "-"))
    except InvalidOperation:
        return None


def unit_alias(unit):
    return unit.replace("µ", "μ")


def canonical(value, unit):
    """Convert only explicit recognized units within the same dimension."""
    n = scalar(value)
    u = unit_alias(unit)
    if n is None:
        return "text", normalize(str(value)).casefold(), u
    if not n.is_finite():
        raise ValueError("nonfinite numeric observation")
    if u in UNITS:
        dimension, factor = UNITS[u]
        return dimension, n * Decimal(factor)
    return u, n


def matching_content(value, unit, refs):
    desired = scalar(value)
    if desired is None:
        form = normalize(str(value)).casefold()
        pattern = r"(?<!\w)" + re.escape(form) + r"(?!\w)"
        return any(re.search(pattern, normalize(ref["quote"]).casefold()) for ref in refs)
    if not desired.is_finite():
        return False
    u = unit_alias(unit)
    for ref in refs:
        quote = unit_alias(ref["quote"])
        for match in NUMBER.finditer(quote):
            if scalar(match.group()) != desired:
                continue
            if u in {"dimensionless", "count", "identifier", "n/a"}:
                tail = quote[match.end():].lstrip()
                if not any(re.match(re.escape(unit) + r"(?![\w/²³])", tail)
                           for unit in UNITS if unit != "dimensionless"):
                    return True
                continue
            if re.match(r"\s*" + re.escape(u) + r"(?![\w/²³])", quote[match.end():]):
                return True
    return False


def field_support(row, refs):
    """Bind a value to its setting inside one source clause, even on packed log lines."""
    label = row.get("source_field", row["field"])
    if not isinstance(label, str) or not label.strip():
        return False
    parts = [re.escape(t) for t in re.split(r"[ _-]+", label.strip()) if t]
    spelling = r"[ _-]+".join(parts)
    anchor = re.compile(r"(?<![a-z0-9_])" + spelling + r"(?![a-z0-9_])", re.I)
    assignments = re.compile(r'''(?<![\w.])["']?[\w.-]+["']?\s*[:=]''')
    for ref in refs:
        for clause in re.split(r"[;；。\n]|,\s*(?=[\"']?[\w.-]+[\"']?\s*[:=])", ref["quote"]):
            for match in anchor.finditer(clause):
                tail = clause[match.end():]
                # Exclude values belonging to later fields on this same physical line.
                next_field = assignments.search(tail)
                tail = tail[:next_field.start()] if next_field else tail
                if matching_content(row["value"], row["unit"], [{"quote": tail}]):
                    return True
                # Prose can state a single quantity immediately before its object.
                preceding = clause[:match.start()].strip()
                if not assignments.search(preceding) and len(list(NUMBER.finditer(preceding))) == 1:
                    if matching_content(row["value"], row["unit"], [{"quote": preceding}]):
                        return True
    return False


def visible_measurements(text):
    units = sorted((u for u in UNITS if u != "dimensionless"), key=len, reverse=True)
    suffix = re.compile(r"\s*(" + "|".join(re.escape(u) for u in units) + r")(?![a-zA-Z/²³])")
    items = set()
    for match in NUMBER.finditer(text):
        unit = suffix.match(text, match.end())
        if unit:
            items.add((scalar(match.group()), unit.group(1)))
    return items


def group_key(row):
    keys = tuple(row.get(field, "") for field in ("run", "phase", "field"))
    if any(not stable_id(k) for k in keys):
        raise ValueError("Run, phase, and field must be URL-safe identifiers")
    return keys


def check_literal_settings(fragment, prose, evidence, records, resolution):
    """Check which run and evidence stage owns a literal value before it enters manuscript prose."""
    findings=[]
    for sentence in re.split(r"[;；。!?]|\.(?=\s+[A-Z])|\bwhereas\b|\bbut\b|而实际",prose,flags=re.I):
        if not NUMBER.search(sentence):continue
        # Split coordinated run clauses so a design for one run cannot validate execution in another.
        clauses=re.split(r",?\s+(?:and|while)\s+(?=(?:run|trial|experiment)\s+[\w-]+)",sentence,flags=re.I)
        for clause in clauses:
            run_ids=re.findall(r"\b(?:run|trial|experiment)\s+([A-Za-z0-9_-]+)\b",clause,re.I)
            named={k[0] for k in resolution if any(k[0].casefold()==v.casefold() for v in run_ids)}
            if not named and fragment.get("run"):named={fragment["run"]}
            phase=fragment.get("phase")
            design=bool(re.search(r"\b(?:plan(?:ned)?|design(?:ed)?|specified|target(?:ed)?|protocol|intended|should|default)\b|设计|拟用|计划|默认",clause,re.I))
            actual=bool(re.search(r"\b(?:actually|executed|used|measured|observed|recorded)\b|实际|实测|实用",clause,re.I))
            stage="planned" if design and not re.search(r"\b(?:actually|executed|observed)\b|实际|实测",clause,re.I) else "observed"
            if design and actual and re.search(r"\b(?:instead|rather than|instead of|changed from|instead used)\b",clause,re.I):
                findings.append("Separate planned and executed values into distinct clauses or verified value slots")
                continue
            for identity,candidates in resolution.items():
                run,scope,field=identity
                if (named and run not in named) or (phase and phase!=scope):continue
                ids=[rid for values in candidates["observation_ids"].values() for rid in values]
                rows=[records[rid] for rid in ids]
                label=rows[0].get("source_field",field)
                spelling=r"[ _-]+".join(re.escape(x) for x in re.split(r"[ _-]+",label) if x)
                if not re.search(r"(?<![\w-])"+spelling+r"(?![\w-])",clause,re.I):continue
                if not named and len({key[0] for key in resolution if key[1:]==identity[1:]})>1:
                    findings.append(f"Literal {field} spans multiple runs; name its run or use a verified value slot")
                    continue
                if stage=="observed":
                    eligible=[records[candidates["selected"]]] if candidates["selected"] else []
                else:
                    eligible=[r for r in rows if r["stage"] in {"planned","default"}]
                # Only bind a numeric literal to its own field, even when runtime records use a unit conversion.
                stated=visible_measurements(unit_alias(clause))
                if not stated and not any(re.search(r"\b"+re.escape(str(r["value"]))+r"\b",clause) for r in rows):
                    continue
                backed=False
                for row in eligible:
                    for amount,unit in stated or {(row["value"],row["unit"])}:
                        if canonical(amount,unit)!=canonical(row["value"],row["unit"]):continue
                        if field_support({**row,"value":amount,"unit":unit},[{"quote":clause}]):
                            backed=True
                if not backed:
                    findings.append(f"Literal {field} does not match {stage} evidence for {run}/{scope}; reconcile sources")
    return list(dict.fromkeys(findings))


def workflow_steps(rows, catalog):
    candidates, rejected, ready = {}, {}, []
    for row in rows:
        sid = row["id"]
        if not stable_id(sid) or sid in candidates:
            raise ValueError("Workflow step IDs must be unique and stable")
        findings = []
        refs = verify_evidence(row.get("evidence", []), catalog, findings, sid)
        action = normalize(row.get("text", ""))
        if not action or not any(action in normalize(ref["quote"]) for ref in refs):
            findings.append("Step text must occur in a verified source excerpt")
        deps = row.get("after", [])
        if not isinstance(deps, list) or any(not stable_id(x) for x in deps):
            raise ValueError(f"Step {sid} needs an array of prerequisite IDs")
        candidates[sid] = {"id":sid, "text":action, "after":deps, "evidence":refs}
        if findings:
            rejected[sid] = findings
    emitted = set()
    remaining = [sid for sid in candidates if sid not in rejected]
    while remaining:
        batch = [sid for sid in remaining if all(dep in emitted for dep in candidates[sid]["after"])]
        if not batch:
            for sid in remaining:
                rejected[sid] = ["Unresolved prerequisite or cycle: " + ", ".join(
                    d for d in candidates[sid]["after"] if d not in emitted)]
            break
        ready.extend(candidates[sid] for sid in batch)
        emitted.update(batch)
        remaining = [sid for sid in remaining if sid not in emitted]
    return ready, rejected


def reconcile(data, base):
    catalog = source_catalog(data["sources"], base)
    records, rejected, grouped = {}, [], defaultdict(list)
    for record in data["observations"]:
        rid = record["id"]
        if not stable_id(rid) or rid in records:
            raise ValueError(f"Invalid or duplicate observation ID {rid!r}")
        row = records[rid] = dict(record)
        stage = row.get("stage")
        scope = group_key(row)
        errors = []
        verified = verify_evidence(row.get("evidence", []), catalog, errors, rid)
        row["evidence"] = verified
        observation_unit = row.get("unit", "")
        if (stage not in STAGES or not verified or row.get("value") is None
                or not isinstance(row.get("value"), (str, int, float)) or isinstance(row.get("value"), bool)
                or not isinstance(observation_unit, str) or not observation_unit.strip()):
            errors.append("Observation needs stage, literal evidence, scalar value and explicit unit")
        elif not matching_content(row.get("value"), observation_unit, verified):
            errors.append("Observed value/unit pair is absent from the cited span")
        elif not field_support(row, verified):
            errors.append("No cited clause binds this field label to the value/unit; supply the literal source_field when names differ")
        if stage == "observed" and not errors:
            run_evidence = [ref for ref in verified if catalog[ref["source"]].get("kind") in OBSERVED_KINDS
                            and catalog[ref["source"]].get("run") == scope[0]
                            and catalog[ref["source"]].get("phase", scope[1]) == scope[1]]
            if not field_support(row, run_evidence):
                errors.append("Observed value and unit need execution/measurement evidence for this run")
        if errors:
            rejected.append({"id": rid, "findings": errors})
            row["state"] = "withheld"
            continue
        normalized = canonical(row["value"], observation_unit)
        grouped[scope].append((rid, normalized))
        row["state"] = "retained"

    resolution = {}
    for key, group in grouped.items():
        buckets = {stage: [(rid, normalized) for rid, normalized in group
                           if records[rid]["stage"] == stage] for stage in STAGES}
        values = {stage: {value for _, value in rows} for stage, rows in buckets.items()}
        observed = values["observed"]
        selected = None
        if len(observed) > 1:
            status = "conflicting_observations"
        elif len(observed) == 1:
            selected = buckets["observed"][0][0]
            status = "verified_with_difference" if any(
                val != next(iter(observed)) for _, val in buckets["planned"] + buckets["default"]
            ) else "verified"
        elif any(len(values[s]) > 1 for s in ("default", "planned")):
            status = "conflicting_plan_or_default"
        else:
            status = "planned_or_default_only"
        resolution[key] = {
            "status": status, "selected": selected,
            "observation_ids": {stage: [rid for rid, _ in values] for stage, values in buckets.items()},
        }

    missing = []
    for req in data.get("required", []):
        key = group_key(req)
        found = resolution.get(key)
        stage = req.get("stage", "observed")
        if stage not in STAGES:
            raise ValueError(f"Unknown requested evidence stage {stage}")
        if not found or (stage == "observed" and not found["selected"]) or (
            stage != "observed" and not found["observation_ids"][stage]
        ):
            missing.append({**req, "reason": found["status"] if found else "no_supported_observation"})

    comparisons = []
    for pair in data.get("comparisons", []):
        left, right, phase = (pair[key] for key in ("left_run", "right_run", "phase"))
        differing, unavailable = [], []
        fields = pair.get("required_fields", [])
        for field in fields:
            a = (resolution.get((left, phase, field)) or {}).get("selected")
            b = (resolution.get((right, phase, field)) or {}).get("selected")
            if a is None or b is None:
                unavailable.append(field)
            elif canonical(records[a]["value"], records[a]["unit"]) != canonical(
                    records[b]["value"], records[b]["unit"]):
                differing.append(field)
        status = "different_conditions" if differing else "insufficient_evidence" if unavailable or not fields \
            else "matched_listed_conditions"
        comparisons.append({**pair, "status": status,
                            "different_fields": differing, "unverified_fields": unavailable})

    section_items, blocked_prose = defaultdict(list), []
    for index, fragment in enumerate(data.get("draft", []), 1):
        section = fragment.get("section")
        current = fragment.get("text", "").strip()
        reasons = []
        evidence = verify_evidence(fragment.get("evidence", []), catalog, reasons, f"draft {index}")
        if section not in HEADINGS or not current or not evidence:
            reasons.append("Draft paragraph needs known section, wording, and direct literal support")
        no_slots = SLOTS.sub("", current)
        reasons.extend(check_literal_settings(fragment,no_slots,evidence,records,resolution))
        visible = {m.group().replace("−", "-") for m in NUMBER.finditer(no_slots)}
        supported = {m.group().replace("−", "-") for ref in evidence for m in NUMBER.finditer(ref["quote"])}
        if visible - supported:
            reasons.append("Number exists in draft but is absent from its linked source")
        quantities = set().union(*(visible_measurements(unit_alias(ref["quote"])) for ref in evidence))
        if visible_measurements(unit_alias(no_slots)) - quantities:
            reasons.append("A literal measurement in the paragraph differs from its evidence. Use the verified value slot.")
        value_ids = []
        for match in SLOTS.finditer(current):
            rid = match.group(1)
            record = records.get(rid)
            value_ids.append(rid)
            if record is None or record["state"] != "retained":
                reasons.append(f"Unknown or withheld observation {rid}")
            elif record["stage"] != "observed":
                reasons.append(f"{rid} can only be used as planned/default context, not as a verified value slot")
            elif resolution[group_key(record)]["selected"] != rid:
                reasons.append(f"{rid} is not the selected observed value for its run/phase/field")
            else:
                if any(fragment.get(key, record[key]) != record[key] for key in ("run", "phase")):
                    reasons.append(f"{rid} conflicts with the paragraph run or phase")
                # A value slot brings its own verified evidence to the rendered paragraph.
                for ref in record["evidence"]:
                    if ref not in evidence:
                        evidence.append(ref)
        if reasons:
            blocked_prose.append({"paragraph": index, "findings": reasons})
            continue
        for rid in value_ids:
            record = records[rid]
            suffix = "" if record["unit"] in {"dimensionless", "count", "identifier", "n/a"} \
                else " " + record["unit"]
            current = current.replace("{{value:" + rid + "}}", str(record["value"]) + suffix)
        section_items[section].append({"text": current, "evidence": evidence, "parameters": value_ids})
    steps, step_errors = workflow_steps(data.get("workflow", []), catalog)
    missing_sections = [section for section in data.get("required_sections", []) if not section_items.get(section)
                        and not (section == "Workflow" and steps)]
    mentioned = {group_key(records[rid]) for fragments in section_items.values()
                 for fragment in fragments for rid in fragment["parameters"]}
    appendix = []
    seen_fields = set()
    for req in data.get("required", []):
        identity = group_key(req)
        chosen = (resolution.get(identity) or {}).get("selected")
        if req.get("stage", "observed") != "observed" or not chosen or identity in mentioned or identity in seen_fields:
            continue
        seen_fields.add(identity)
        item = records[chosen]
        appendix.append({k:item[k] for k in ("id", "run", "phase", "field", "value", "unit", "evidence")})
    summary = []
    for key, value in resolution.items():
        status = value["status"]
        summary.append({"run": key[0], "phase": key[1], "field": key[2], **value})
    incomplete = bool(rejected or missing or blocked_prose or missing_sections or step_errors or not (section_items or steps)
                      or any(x["status"].startswith("conflicting") for x in summary))
    return {
        "case_id": data.get("case_id"), "status": "partial" if incomplete else "assembled",
        "parameters": summary, "observations": records, "withheld_observations": rejected,
        "missing_required_parameters": missing, "missing_required_sections": missing_sections,
        "comparisons": comparisons, "paragraphs": dict(section_items), "withheld_paragraphs": blocked_prose,
        "additional_required_settings": appendix, "workflow_steps":steps, "withheld_steps":step_errors,
        "headings": data.get("headings", {}), "manuscript_title": data.get("manuscript_title"),
        "source_hashes": {sid: hashlib.sha256("\n".join(src["lines"]).encode("utf-8")).hexdigest()
                          for sid, src in catalog.items()},
    }


def report_to_markdown(report):
    draft, table_rows = [], []
    names = report["observations"]
    title = report.get("manuscript_title")
    if title is not None and (not isinstance(title,str) or not title.strip() or "\n" in title):
        raise ValueError("manuscript_title must be a nonempty single line")
    if title:
        draft.extend(["## " + title, ""])
    for heading in HEADINGS:
        if title:
            content = [r["text"] for r in report["paragraphs"].get(heading, [])]
            if heading == "Workflow":
                content.extend(step["text"] for step in report["workflow_steps"])
            if content:
                draft.extend([" ".join(content), ""])
        elif heading == "Workflow" and report["workflow_steps"]:
            draft.extend(["## " + report["headings"].get(heading,heading), ""])
            draft.extend(r["text"] + "\n" for r in report["paragraphs"].get(heading,[]))
            draft.extend(f"{i}. {step['text']}" for i, step in enumerate(report["workflow_steps"], 1))
            draft.append("")
        elif heading in report["paragraphs"]:
            draft.extend(["## " + report["headings"].get(heading, heading), "", *[r["text"] + "\n" for r in report["paragraphs"][heading]]])
    additional = report["additional_required_settings"]
    if additional:
        draft.extend(["## " + report["headings"].get("Additional settings", "Additional experimental settings"), ""])
        draft.extend([md_table(("Run", "Phase", "Setting", "Recorded value", "Unit", "Source"),
                              ((r["run"],r["phase"],r["field"],r["value"],r["unit"],
                                "; ".join(e["original_file"]+" / "+(e.get("original_locator") or
                                          f"lines {e['line']}–{e['end_line']}") for e in r["evidence"]))
                               for r in additional)), ""])
    for row in report["parameters"]:
        for stage, ids in row["observation_ids"].items():
            for oid in ids:
                item = names[oid]
                loc = "; ".join(f"{ref['original_file']} / " + (ref.get("original_locator") or
                                f"lines {ref['line']}–{ref['end_line']}")
                                for ref in item["evidence"])
                table_rows.append((row["run"], row["phase"], row["field"], stage, item["value"],
                                   item["unit"], row["status"], loc))
    table = md_table(("Run", "Phase", "Parameter", "Stage", "Value", "Unit", "Reconciliation",
                      "Evidence transcript locator"), table_rows)
    return "\n".join(draft).rstrip() + "\n", table + "\n"


def review_items(report):
    rows = []
    for sid, errors in report["withheld_steps"].items():
        rows.append((sid, "; ".join(errors), "Which excerpt establishes this action and its prerequisites?"))
    for r in report["missing_required_parameters"]:
        rows.append((f"{r['run']} / {r['phase']} / {r['field']}", r["reason"],
                     f"Which source establishes the {r.get('stage','observed')} value and unit?"))
    for r in report["parameters"]:
        if r["status"].startswith("conflicting") or r["status"] == "verified_with_difference":
            ids = [i for items in r["observation_ids"].values() for i in items]
            values = [f"{report['observations'][i]['stage']} ({i}): {report['observations'][i]['value']} {report['observations'][i]['unit']}" for i in ids]
            question = ("Why did the executed setting differ from the earlier record?"
                        if r["status"] == "verified_with_difference" else
                        "Which conflicting record describes this run and how was it verified?")
            rows.append((f"{r['run']} / {r['phase']} / {r['field']}", ", ".join(values),
                         question))
    for r in report["comparisons"]:
        if r["status"] != "matched_listed_conditions":
            rows.append((f"{r['left_run']} / {r['right_run']} / {r['phase']}", r["status"],
                         "Check differing or unverified conditions: " + ", ".join(r["different_fields"] + r["unverified_fields"])))
    for heading in report["missing_required_sections"]:
        rows.append((heading, "Missing section evidence", "Which source supports this requested section?"))
    return md_table(("Scope", "Evidence issue", "Author question"), rows) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    dirs = parser.add_subparsers(dest="command", required=True)
    index = dirs.add_parser("inventory")
    index.add_argument("root", type=Path)
    index.add_argument("--out", type=Path, required=True)
    build = dirs.add_parser("assemble")
    build.add_argument("plan", type=Path)
    build.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "inventory":
            if not args.root.is_dir():
                raise ValueError("Inventory root must be a directory")
            write_json(args.out, shard(args.root))
            return 0
        report = reconcile(load_json(args.plan), args.plan.resolve().parent)
        draft, table = report_to_markdown(report)
        write_text(args.out / "methods.md", draft)
        write_text(args.out / "parameters.md", table)
        write_text(args.out / "author-queries.md", review_items(report))
        write_json(args.out / "reconciliation.json", report)
    except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
        parser.exit(2, f"{error}\n")
    print(f"{report['status']} parameters={len(report['parameters'])} missing={len(report['missing_required_parameters'])}")
    return 1 if report["status"] == "partial" else 0


if __name__ == "__main__":
    raise SystemExit(main())
