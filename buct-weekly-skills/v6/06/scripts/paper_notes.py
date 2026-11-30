"""Validate note claims against anchored excerpts and export section-aware notes."""

import argparse
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
from pathlib import Path
import re

from source_index import check_ref, norm, read, write


ROLES = ("question", "data", "method", "result", "conclusion", "limitation")
STATUSES = {"supported", "inferred", "not_reported", "uncertain", "conflict"}
LINKS = {"supports", "qualifies", "contrasts", "derived_from"}
UNIT = (r"(?:%|‰|°[CF]|[μµunmckMG]?(?:g|m|L|s|Hz|Pa|V|W|J)|K)"
        r"(?:[²³]|[−-]?[123])?(?:/(?:ha|min|h|s|mL|L|g|kg)(?:[²³])?)?(?![A-Za-z])")
NUMBER = r"[+\-−]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:[eE][+\-−]?[0-9]+)?"
QUANTITY = re.compile(rf"(?<![A-Za-z0-9_.])({NUMBER})[ \t]*({UNIT})?")


def decimal(value):
    try:
        result = Decimal(str(value).replace("−", "-"))
    except InvalidOperation as exc:
        raise ValueError(f"invalid measurement value {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"nonfinite measurement {value!r}")
    return result.normalize()


def unit_key(unit):
    return unit.strip().replace("µ", "μ").replace("−", "-")


def quantities(text):
    return {(decimal(value), unit_key(unit or "")) for value, unit in QUANTITY.findall(text)}


def table_measurement(measurement, block, quotes):
    """Bind a value to its row and named column instead of the row's union of numbers."""
    headers, cells = block.get("column_headers") or [], block.get("cells") or []
    header = norm(measurement.get("column_header", ""))
    indices = [i for i, text in enumerate(headers) if norm(text or "") == header]
    if not header or len(indices) != 1 or indices[0] >= len(cells):
        return None, "absent or ambiguous column header at cited table row"
    if measurement.get("row_label") and (not cells or norm(cells[0].get("text") or "")
                                          != norm(measurement["row_label"])):
        return None, "row label differs from the cited table row"
    column = indices[0]
    raw = norm(cells[column].get("text") or "")
    amount, unit = decimal(measurement["value"]), unit_key(measurement.get("unit", ""))
    # A bare numeric cell may inherit its unit from a named column, e.g. "Drift (mm)".
    declared = {unit_key(v.strip()) for v in re.findall(r"[\[(]([^\])]+)[\])]", header)}
    candidates = {(v, found) for v, found in quantities(raw)}
    bound = (amount, unit) in candidates or ((amount, "") in candidates and unit in declared)
    in_excerpt = (raw and any(re.search(r"(?<![\w.])" + re.escape(raw) + r"(?![\w.])", q)
                              for q in quotes))
    if not bound or not in_excerpt:
        return None, "quantity or unit does not match the cited column and excerpt"
    return {"table_id": block.get("table_id"), "row": block.get("row_number"),
            "column": column + 1, "header": header, "cell_text": raw,
            "bbox_pt": cells[column].get("bbox")}, None


def verify_derivation(rule, evidence, index, claim):
    values = []
    locations = []
    sources = set()
    for side in ("first", "second"):
        operand = rule[side]
        refs = [r for r in evidence if r["anchor"] == operand["anchor"]]
        if not refs:
            raise ValueError("operand needs a cited anchor")
        amount, unit = decimal(operand["value"]), unit_key(operand["unit"])
        quotes = [r["quote"] for r in refs]
        locator = {"anchor": operand["anchor"]}
        if operand.get("column_header"):
            cell, error = table_measurement(operand, index[operand["anchor"]], quotes)
            if error:
                raise ValueError(error)
            locator.update(cell)
        else:
            excerpt = norm(operand["quote"])
            block_text = norm(index[operand["anchor"]]["text"])
            if (not excerpt or block_text.count(excerpt) != 1 or not any(excerpt in q for q in quotes)
                    or (amount, unit) not in quantities(excerpt)):
                raise ValueError("operand requires a unique excerpt that contains its value and unit")
            locator.update(quote=excerpt, start=block_text.index(excerpt), end=block_text.index(excerpt)+len(excerpt))
        sources.update(r["source"] for r in refs)
        values.append((amount, unit))
        locations.append(locator)
    (first, unit), (second, other_unit) = values
    if not unit or unit != other_unit or len(sources) != 1 or locations[0] == locations[1]:
        raise ValueError("operands require distinct locations, one source and matching explicit units")
    op = rule["operation"]
    if op == "difference":
        result, result_unit = second - first, unit
    elif op == "percent_change" and first != 0:
        result, result_unit = (second - first) * 100 / first, "%"
    else:
        raise ValueError("unsupported operation or zero percent-change baseline")
    if "places" in rule:
        places = rule["places"]
        if type(places) is not int or not 0 <= places <= 10:
            raise ValueError("places must be an integer from 0 to 10")
        result = result.quantize(Decimal(1).scaleb(-places))
    if (result, result_unit) != (decimal(rule["value"]), unit_key(rule["unit"])) or (result, result_unit) not in quantities(claim):
        raise ValueError("calculated result differs from the stated value, unit or note text")
    return {"operation": op, "value": str(result), "unit": result_unit, "operand_locations": locations}


def worksheet(index_file, note_file, roles):
    index = {block["id"]: block for block in index_file["blocks"]}
    notes = note_file["notes"]
    known, reviewed = set(), []
    id_counts = Counter(row["id"] for row in notes)
    errors, review = [], []
    for row in notes:
        key, role, claim, status = (row[k] for k in ("id", "role", "claim", "status"))
        if not all(isinstance(value, str) and value.strip() for value in (key, role, claim, status)):
            raise ValueError("Every note requires nonempty id, role, claim, and status strings")
        reasons = []
        if id_counts[key] != 1:
            reasons.append("duplicate note ID")
        known.add(key)
        if status not in STATUSES:
            reasons.append(f"unknown status: {status}")
        if status != "supported" and not row.get("reason"):
            reasons.append("non-supported status needs a reason")

        evidence = []
        for ref in row.get("evidence", []):
            try:
                block, quote = check_ref(index, ref)
                evidence.append({"anchor": block["id"], "quote": quote, "source": block["source"],
                                 "locator": block["locator"], "ordinal": block["ordinal"],
                                 "page": block.get("page"), "section": block.get("section"),
                                 "bbox_pt": block.get("bbox_pt")})
            except ValueError as exc:
                reasons.append(str(exc))
        if status in {"supported", "inferred"} and not evidence:
            reasons.append("no verified evidence")
        if status == "conflict" and len({(e["anchor"], e["quote"]) for e in evidence}) < 2:
            reasons.append("conflict requires two independently locatable alternatives")

        numbers = set().union(*(quantities(e["quote"]) for e in evidence))
        table_bindings = []
        for measurement in row.get("measurements", []):
            ref_id = measurement.get("anchor")
            if "column_header" in measurement or "row_label" in measurement:
                quotes = [e["quote"] for e in evidence if e["anchor"] == ref_id]
                binding, err = table_measurement(measurement, index.get(ref_id, {}), quotes)
                if err:
                    reasons.append(err)
                else:
                    table_bindings.append({"anchor": ref_id, **binding})
                    numbers.add((decimal(measurement["value"]), unit_key(measurement.get("unit", ""))))
                continue
            backing = ({item for e in evidence if e["anchor"] == ref_id for item in quantities(e["quote"])}
                       if ref_id else numbers)
            amount, unit = decimal(measurement["value"]), unit_key(measurement.get("unit", ""))
            if (amount, unit) not in backing:
                reasons.append(f"measurement {measurement['value']} {unit} is absent from its cited excerpt")

        calculation = None
        if "derivation" in row:
            try:
                if status != "inferred":
                    raise ValueError("label a computed result as inferred")
                calculation = verify_derivation(row["derivation"], evidence, index, claim)
            except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
                reasons.append(f"invalid derivation: {exc}")
        if status == "supported":
            from claim_scope import check_scope
            reasons.extend(check_scope(claim,[e["quote"] for e in evidence]))
            claim_amounts = quantities(claim)
            for amount, unit in sorted(claim_amounts - numbers):
                if unit:
                    reasons.append(f"reported prose measurement {amount} {unit} does not occur in its cited evidence")
                elif amount not in {x for x, _ in numbers}:
                    review.append({"id": key, "message": f"check unmatched prose quantity {amount} {unit}".rstrip()})
            if role == "result" and not row.get("scope"):
                review.append({"id": key, "message": "state population, comparator or setting when reported"})
        reviewed.append({**row, "evidence": evidence, "verified_cells": table_bindings,
                         "verified_derivation": calculation, "valid": not reasons})
        errors.extend({"id": key, "message": reason} for reason in reasons)

    for row in reviewed:
        for link in row.get("links", []):
            if (link.get("type") not in LINKS or link.get("target") not in known or
                    id_counts[link["target"]] != 1 or link["target"] == row["id"]):
                row["valid"] = False
                errors.append({"id": row["id"], "message": "invalid note relation or target"})
    present = {row["role"] for row in reviewed if row["valid"]}
    missing = [role for role in roles if role not in present]
    if missing:
        review.extend({"id": None, "message": f"required note role not documented: {role}"} for role in missing)
    reviewed.sort(key=lambda row: min((e["ordinal"] for e in row["evidence"]), default=len(index) + 1))
    input_sections = list(dict.fromkeys((b["source"], b.get("section")) for b in index.values()
                                        if b.get("section")))
    section_map = [{"source": source, "section": section,
                    "note_ids": [r["id"] for r in reviewed if r["valid"] and any(
                        e["source"] == source and e.get("section") == section for e in r["evidence"])]}
                   for source, section in input_sections]
    return {"notes": reviewed, "section_map": section_map,
            "roles": dict(Counter(row["role"] for row in reviewed if row["valid"])),
            "missing_roles": missing, "errors": errors, "review": review,
            "status": "partial" if errors or missing else "review" if review else "checked"}


def markdown(path, notes):
    sections = {}
    for note in notes:
        loc = note["evidence"][0] if note["evidence"] else {}
        heading = (loc.get("source", "Unresolved") + " — " +
                   (loc.get("section") or "Notes")).replace("\n", " ")
        sections.setdefault(heading, []).append(note)
    lines = ["# Structured literature notes", ""]
    for section, entries in sections.items():
        lines.extend([f"## {section}", ""])
        for n in entries:
            sources = "; ".join(f"{e['source']} {e['locator']} [{e['anchor']}]" for e in n["evidence"])
            statement = n["claim"].replace("\n", " ")
            lines.append(f"- **{n['id']} · {n['role']} · {n['status']}** {statement}")
            if n.get("scope"):
                lines.append(f"  Scope: {n['scope']}")
            if sources:
                lines.append(f"  Sources: {sources}")
            for e in n["evidence"]:
                lines.append(f"  > {e['quote']} [{e['anchor']}]")
            if n.get("links"):
                lines.append("  Links: " + ", ".join(f"{link['type']} {link['target']}" for link in n["links"]))
            if n.get("reason"):
                lines.append(f"  Boundary: {n['reason']}")
        lines.append("")
    Path(path).write_text("\n".join(lines), encoding="utf-8")


def tsv(path, notes):
    with Path(path).open("w", newline="", encoding="utf-8") as file:
        writer = csv.writer(file, delimiter="\t")
        writer.writerow(["id", "role", "status", "claim", "scope", "sources", "anchors"])
        for n in notes:
            writer.writerow([n["id"], n["role"], n["status"], n["claim"], n.get("scope", ""),
                             "; ".join(e["source"] for e in n["evidence"]),
                             "; ".join(e["anchor"] for e in n["evidence"])])


def search(notes, queries, role):
    results = []
    for row in notes:
        terms = [row["claim"], row.get("scope", ""), *row.get("keywords", [])]
        terms.extend(item.get(key) or "" for item in row.get("evidence", [])
                     for key in ("quote", "source", "locator", "section"))
        searchable = norm(" ".join(terms)).casefold()
        if row["valid"] and (role is None or role == row["role"]) and all(
                norm(query).casefold() in searchable for query in queries):
            results.append(row)
    return {"count": len(results), "results": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check")
    check.add_argument("index")
    check.add_argument("notes")
    check.add_argument("--out", required=True)
    check.add_argument("--roles", default=",".join(ROLES))
    check.add_argument("--markdown")
    check.add_argument("--tsv")
    query = commands.add_parser("search")
    query.add_argument("report")
    query.add_argument("terms", nargs="+")
    query.add_argument("--role")
    query.add_argument("--out", required=True)
    args = parser.parse_args()
    try:
        if args.command == "search":
            result = search(read(args.report)["notes"], args.terms, args.role)
            write(args.out, result)
            print(f"{result['count']} matching notes")
            return 0
        result = worksheet(read(args.index), read(args.notes),
                           [role.strip() for role in args.roles.split(",") if role.strip()])
        write(args.out, result)
        valid = [row for row in result["notes"] if row["valid"]]
        if args.markdown:
            markdown(args.markdown, valid)
        if args.tsv:
            tsv(args.tsv, valid)
        print(result["status"], result["roles"])
        return 0 if result["status"] == "checked" else 1
    except (OSError, TypeError, ValueError, KeyError, AttributeError) as exc:
        parser.exit(2, f"paper_notes: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
