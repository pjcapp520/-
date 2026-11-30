#!/usr/bin/env python3
"""Verify an introduction claim graph and assemble a citation-mapped draft."""

import argparse
from collections import OrderedDict
import hashlib
from pathlib import Path
import re

from grounding import load_json, md_table, normalize, source_catalog, stable_id, verify_evidence, write_json, write_text


ROLES = {
    "background": "Background", "prior": "Related work", "comparison": "Related work",
    "gap": "Research gap", "contribution": "Contributions",
    "own_method": None, "own_result": None,
}
GAP_KINDS = {"not_reported", "limited_coverage", "conflicting_results", "design_limitation"}
UNIVERSAL = re.compile(
    r"\b(?:first ever|for the first time|no (?:prior |previous |existing )?(?:work|studies|"
    r"study|research)|(?:the )?first study|never (?:been )?(?:done|studied|tested)|"
    r"nobody|none of the (?!supplied|reviewed))\b|"
    r"尚无任何|从未有人|无人研究|世界首|全球首|填补国内外|率先提出|首次证明",
    re.I
)
NUMBER = re.compile(r"(?<![A-Za-z0-9_.])[-−+]?(?:\d+(?:\.\d+)?|\.\d+)(?:e[-+]?\d+)?(?!\d|\.\d)", re.I)
UNIT = re.compile(r"\s*(%|‰|°[CF]|(?:mm|cm|km|nm|[µμ]m|mL|[µμ]L|mg|kg|mM|kPa|MPa|Pa|Hz|kHz|ms|min|s|h|K|m|g|L)(?![A-Za-z]))")
EXTERNAL_CITE = re.compile(r"\[(?:\d+(?:\s*[,-]\s*\d+)*|@[^\]]+)\]")
SCOPED = {"gap", "comparison", "contribution"}
RANKING = re.compile(r"\b(?:outperform(?:s|ed)?|superior to|more accurate than|less accurate than|"
                     r"significantly (?:higher|lower|better|worse) than)\b|优于|显著高于|显著低于", re.I)


def unique(sequence):
    return list(dict.fromkeys(sequence))


def lexical_number(value):
    return {m.group().lstrip("+").replace("−", "-") for m in NUMBER.finditer(value)}


def measurements(text):
    pairs = set()
    for number in NUMBER.finditer(text):
        unit = UNIT.match(text, number.end())
        if unit:
            pairs.add((number.group().lstrip("+").replace("−", "-"), unit.group(1).replace("µ", "μ")))
    return pairs


def check_attribution(row, parents):
    """Every numeric span in multi-study comparisons must be attributable to its named parent(s)."""
    text = row["text"]
    values = list(NUMBER.finditer(text))
    if not values and not row.get("attributions"):
        return []
    covered = set()
    spans = []
    by_id = {p["id"]: p for p in parents}
    for part in row.get("attributions", []):
        clause, ids = part.get("text", ""), part.get("supports", [])
        if not clause or text.count(clause) != 1 or not ids or any(i not in by_id for i in ids):
            return ["Attribution needs one exact clause and its supported prior claim IDs"]
        a = text.index(clause)
        if any(a < end and start < a + len(clause) for start, end in spans):
            return ["Attribution clauses overlap; split the sentence into distinct supported propositions"]
        spans.append((a, a + len(clause)))
        quotes = " ".join(ref["quote"] for i in ids for ref in by_id[i]["evidence"])
        if lexical_number(clause) - lexical_number(quotes) or measurements(clause) - measurements(quotes):
            return ["Study-specific quantity or unit absent from the evidence for its attributed clause"]
        covered.update(v.start() for v in values if a <= v.start() and v.end() <= a + len(clause))
    return [] if covered == {v.start() for v in values} else ["Attribute each numeric comparison clause to the study that supplied it"]


def cite(ids, style, order, catalog):
    if not ids:
        return ""
    if style == "numeric":
        return "[" + ", ".join(str(order[s]) for s in ids) + "]"
    if style == "author-year":
        return "(" + "; ".join(catalog[s]["author_year"] for s in ids) + ")"
    return "[@" + "; @".join(catalog[s]["bibkey"] for s in ids) + "]"


def attach(text, label):
    if not label:
        return text
    stop = len(text.rstrip(".。!?！？,，;；"))
    return text[:stop].rstrip() + " " + label + text[stop:]


def safe_filter(data, source_root):
    catalog = source_catalog(data["sources"], source_root)
    roles = data.get("required_roles", ["background", "prior", "gap", "contribution"])
    if any(r not in ROLES for r in roles):
        raise ValueError("required_roles contains an unknown role")
    claims = {}
    for original in data["claims"]:
        cid = original["id"]
        if not stable_id(cid) or cid in claims:
            raise ValueError(f"Invalid or duplicate claim ID {cid!r}")
        claims[cid] = {**original, "errors": [], "input_evidence": original.get("evidence", [])}
    for cid, row in claims.items():
        role = row.get("role")
        status = row.get("status", "supported")
        reasons = row["errors"]
        text = row.get("text", "").strip()
        verified = verify_evidence(row["input_evidence"], catalog, reasons, cid)
        row["evidence"] = verified
        row["sources"] = unique(x["source"] for x in verified)
        if status not in {"supported", "missing", "uncertain", "conflict"}:
            reasons.append("Unknown claim status")
        if status != "supported":
            if not row.get("reason"):
                reasons.append("Omitted claim needs a reason")
            row["blocked_reason"] = row.get("reason", "Unresolved claim")
            continue
        if role not in ROLES or not text or EXTERNAL_CITE.search(text):
            reasons.append("Provide a recognized role and plain claim text without numeric or Pandoc citation marks")
        if role in SCOPED and not row.get("scope", "").strip():
            reasons.append("A comparison, gap, or contribution must state its evidence scope")
        if role in {"gap", "contribution"} and UNIVERSAL.search(text):
            reasons.append("Unbounded novelty/absence. Replace with a claim scoped to the reviewed corpus or study.")
        if role in {"background", "prior", "own_method", "own_result"} and not verified:
            reasons.append("No verified literal evidence for direct claim")
        if role == "prior" and not any(catalog[s].get("kind") == "prior" for s in row["sources"]):
            reasons.append("Prior-work claim needs a source designated prior")
        if role in {"own_method", "own_result"} and not any(
                catalog[s].get("kind") == "own" for s in row["sources"]):
            reasons.append("Own-study evidence must point to materials designated own")
        if role in {"background", "prior", "own_method", "own_result"}:
            from claim_scope import check_scope
            reasons.extend(check_scope(text,[ref["quote"] for ref in verified]))
            tokens = set().union(*(lexical_number(ref["quote"]) for ref in verified))
            ungrounded = lexical_number(text) - tokens
            if ungrounded:
                reasons.append(f"Claim introduces quantities absent from its quotes: {', '.join(sorted(ungrounded))}")
            verified_pairs = set().union(*(measurements(ref["quote"]) for ref in verified))
            if measurements(text) - verified_pairs:
                reasons.append("Unit or measurement differs from its verified source")

    for cid, row in claims.items():
        role, reasons = row.get("role"), row["errors"]
        if row.get("status", "supported") != "supported" or role not in SCOPED:
            continue
        supporting = row.get("supports", [])
        valid_types = {"gap": {"prior"}, "comparison": {"prior"},
                       "contribution": {"own_method", "own_result"}}[role]
        parents = [claims[x] for x in supporting if x in claims]
        eligible = [x for x in parents if x["role"] in valid_types and not x["errors"]
                    and x.get("status", "supported") == "supported"]
        if not supporting or len(eligible) != len(supporting) or len(set(supporting)) != len(supporting):
            reasons.append("Missing, invalid, or duplicate supporting claim of the required role")
            continue
        row["resolved_support"] = [x["id"] for x in eligible]
        if role == "gap" and row.get("gap_kind") not in GAP_KINDS:
            reasons.append("Set gap_kind to a bounded inference from the reviewed material")
        if role == "gap" and row.get("gap_kind") == "conflicting_results" and len(
                {s for x in eligible for s in x["sources"]}) < 2:
            reasons.append("A conflicting-results gap needs distinct studies")
        if role == "comparison":
            basis = row.get("basis")
            reasons.extend(check_attribution(row, eligible))
            if len({s for x in eligible for s in x["sources"]}) < 2:
                reasons.append("Comparison needs at least two distinct prior-study sources")
            elif basis == "quantitative" or RANKING.search(row["text"]):
                contexts = [x.get("context", {}) for x in eligible]
                required = ("setting", "population", "metric", "unit")
                if (any(not all(normalize(str(c.get(k, ""))) for k in required) for c in contexts)
                        or len({tuple(normalize(str(c.get(k, ""))) if k == "unit"
                                      else normalize(str(c.get(k, ""))).casefold() for k in required)
                                for c in contexts}) != 1):
                    reasons.append("Quantitative comparison has incompatible or undocumented setting, population, metric, or unit")
            elif basis != "qualitative":
                reasons.append("Specify a qualitative or quantitative comparison basis")
        if role == "contribution":
            maturity = row.get("maturity")
            if maturity not in {"proposed", "implemented", "evaluated"}:
                reasons.append("Specify proposed, implemented, or evaluated maturity")
            elif maturity == "evaluated" and not any(x["role"] == "own_result" for x in eligible):
                reasons.append("Evaluated contribution requires own result evidence")
        source_quotes = [ref["quote"] for parent in eligible for ref in parent["evidence"]] + [
            ref["quote"] for ref in row["evidence"]]
        values = set().union(*(lexical_number(quote) for quote in source_quotes))
        if lexical_number(row["text"]) - values:
            reasons.append("Claim introduces a number absent from the support chain")
        if measurements(row["text"]) - set().union(*(measurements(q) for q in source_quotes)):
            reasons.append("Source chain does not support the stated measurement and unit")
        for parent in eligible:
            row["sources"].extend(parent["sources"])
        row["sources"] = unique(row["sources"])

    for row in claims.values():
        if row.get("role") == "contribution" and "addresses" in row:
            targets = row["addresses"]
            if not isinstance(targets, list) or not targets or any(
                not isinstance(cid, str) or cid not in claims or claims[cid].get("role") != "gap"
                or claims[cid]["errors"] or claims[cid].get("status","supported") != "supported"
                for cid in targets
            ):
                row["errors"].append("Contribution must address a supported, scoped gap in this manuscript")

    sections = OrderedDict()
    citation_style = data.get("citation_style", "numeric")
    if citation_style not in {"numeric", "author-year", "pandoc"}:
        raise ValueError("Unsupported citation_style")
    reference_order = {}
    references = {}
    claim_map = []
    ordered_sections = unique(x for x in ROLES.values() if x)
    group_order = {}
    for row in claims.values():
        sec = ROLES.get(row.get("role"))
        group = row.get("group", "") or ""
        group_order.setdefault((sec, group), len(group_order))
    for cid, row in sorted(
        claims.items(), key=lambda pair: (
            ordered_sections.index(ROLES[pair[1]["role"]])
            if ROLES.get(pair[1].get("role")) else len(ordered_sections),
            group_order[(ROLES.get(pair[1].get("role")), pair[1].get("group", "") or "")]
        )
    ):
        sec = ROLES.get(row.get("role"))
        if sec is None or row["errors"] or row.get("status", "supported") != "supported":
            continue
        ids = [s for s in row["sources"] if catalog[s].get("kind") != "own"]
        for sid in ids:
            candidate = catalog[sid]
            label = candidate.get("author_year") if citation_style == "author-year" else candidate.get("bibkey")
            if citation_style == "author-year" and not label:
                row["errors"].append(f"Missing confirmed author-year label for {sid}")
            elif citation_style == "pandoc" and not stable_id(label):
                row["errors"].append(f"Missing confirmed bibliography key for {sid}")
        if row["errors"]:
            continue
        for sid in ids:
            if sid not in reference_order:
                reference_order[sid] = len(reference_order) + 1
                candidate = catalog[sid]
                references[sid] = {k: candidate.get(k) for k in
                                   ("origin", "citation", "bibkey", "author_year", "version")}
            if not references[sid]["citation"]:
                references[sid]["metadata_issue"] = "Complete citation absent from supplied source metadata"
        inline = cite(ids, citation_style, reference_order, catalog)
        rendered_text = row["text"].strip()
        attributed = set()
        parts = []
        for part in row.get("attributions", []) if row["role"] == "comparison" else []:
            clause = part["text"]
            owners = unique(s for parent in part["supports"] for s in claims[parent]["sources"] if s in ids)
            offset = rendered_text.index(clause)
            parts.append((offset, clause, cite(owners, citation_style, reference_order, catalog)))
            attributed.update(owners)
        for offset, clause, label in sorted(parts, reverse=True):
            rendered_text = rendered_text[:offset] + attach(clause,label) + rendered_text[offset + len(clause):]
        rendered_text = attach(rendered_text, cite([s for s in ids if s not in attributed], citation_style, reference_order, catalog))
        sections.setdefault(sec, OrderedDict()).setdefault(row.get("group", "") or "", []).append(
            (rendered_text, cid)
        )
        source_map = [ref for sup in row.get("resolved_support", []) for ref in claims[sup]["evidence"]]
        claim_map.append({"id": cid, "role": row["role"], "text": row["text"], "section": sec,
                          "group": row.get("group"), "scope": row.get("scope"),
                          "attributions": row.get("attributions", []),
                          "supports": row.get("resolved_support", []), "sources": row["sources"],
                          "evidence": row["evidence"], "inherited_evidence": source_map, "citation": inline,
                          "rendered_text": rendered_text, "addresses": row.get("addresses", [])})

    written_roles = {row["role"] for row in claim_map}
    gaps = [r for r in roles if r not in written_roles]
    blocked = [{"id": cid, "role": row.get("role"), "reason": row.get("blocked_reason"),
                "findings": row["errors"]} for cid, row in claims.items() if row["errors"]
               or row.get("blocked_reason")]
    lines = []
    for sec in ordered_sections:
        if sec not in sections:
            continue
        lines.extend(["## " + data.get("headings", {}).get(sec, sec), ""])
        for group, passages in sections[sec].items():
            if group:
                lines.extend(["### " + normalize(group), ""])
            lines.extend([" ".join(text for text, _ in passages), ""])
    layout = data.get("narrative")
    layout_issue = None
    if layout is not None:
        groups = layout.get("paragraphs") if isinstance(layout,dict) else None
        title = layout.get("title") if isinstance(layout,dict) else None
        if (isinstance(title, str) and title.strip() and "\n" not in title and isinstance(groups,list) and groups
                and all(isinstance(g,list) and g for g in groups)
                and [cid for g in groups for cid in g] == [r["id"] for r in claim_map]):
            sentences = {r["id"]:r["rendered_text"] for r in claim_map}
            lines = ["## " + title, ""]
            for group in groups:
                lines.extend([" ".join(sentences[cid] for cid in group), ""])
        else:
            layout_issue = "The narrative layout must place every rendered claim exactly once in citation order"
    if references:
        lines.extend(["## " + data.get("references_title", "References"), ""])
        for sid, reference in references.items():
            title = reference["citation"] or f"{sid} — incomplete citation metadata"
            number = reference_order[sid]
            lines.append(f"{number}. {title}" if citation_style == "numeric" else f"- {title}")
    compare = [row for row in claims.values() if row.get("role") == "prior"]
    matrix = md_table(["Claim", "Route", "Finding", "Setting", "Population", "Metric", "Unit", "Evidence"],
                      ((r["id"], r.get("group"), r["text"], r.get("context", {}).get("setting"),
                        r.get("context", {}).get("population"), r.get("context", {}).get("metric"),
                        r.get("context", {}).get("unit"), "; ".join(
                            f"{ref['original_file']} / {ref.get('original_locator') or ('lines ' + str(ref['line']) + '–' + str(ref['end_line']))}"
                            for ref in r["evidence"]))
                       for r in compare if not r["errors"] and r.get("status", "supported") == "supported"))
    prior_ids = {s for row in claim_map if row["role"] == "prior" for s in row["sources"]}
    missing_sources = [s for s in unique(data.get("required_prior_sources", [])) if s not in prior_ids]
    report = {
        "status": "partial" if blocked or gaps or missing_sources or layout_issue or any(r.get("metadata_issue") for r in references.values())
        else "assembled",
        "case_id": data.get("case_id"), "rendered_claims": claim_map, "unresolved": blocked,
        "narrative_issue": layout_issue,
        "missing_required_roles": gaps, "missing_required_prior_sources": missing_sources, "references": references,
        "bibliographic_source_order": list(reference_order),
        "source_hashes": {sid: hashlib.sha256("\n".join(src["lines"]).encode("utf-8")).hexdigest()
                          for sid, src in catalog.items()},
    }
    return "\n".join(lines).rstrip() + "\n", matrix + "\n", report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("plan", type=Path)
    p.add_argument("--out", type=Path, required=True)
    args = p.parse_args()
    try:
        draft, matrix, report = safe_filter(load_json(args.plan), args.plan.resolve().parent)
        write_text(args.out / "draft.md", draft)
        write_text(args.out / "related-work-matrix.md", matrix)
        write_json(args.out / "claim-map.json", report)
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as error:
        p.exit(2, f"{error}\n")
    print(f"{report['status']} rendered={len(report['rendered_claims'])} withheld={len(report['unresolved'])}")
    return 1 if report["status"] == "partial" else 0


if __name__ == "__main__":
    raise SystemExit(main())
