"""Validate an evidence ledger and export grounded, local RDF nanopublications."""

import argparse
from decimal import Decimal
import json
from pathlib import Path
import re
import sys
import uuid

from evidence import (corpus, digest, entries, lock_to_index, normalized, object_value,
                      require, resolve, text)


PREFIXES = """@prefix np: <http://www.nanopub.org/nschema#> .
@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .
@prefix prov: <http://www.w3.org/ns/prov#> .
@prefix dct: <http://purl.org/dc/terms/> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .
@prefix local: <urn:buct-nanopub:vocab:> .
"""
PREDICATES = {
    "uses", "measures", "reports", "compares", "associates_with", "differs_from",
    "increases", "decreases", "causes", "supports", "contradicts", "has_property",
    "predicts", "other",
}
ROLES = {"direct", "attributed", "inference", "context", "counterevidence"}
POLARITIES = {"affirmed", "negated"}
MODALITIES = {"observed", "author_interpretation", "hypothesis"}
NAMED_NUMBER = re.compile(
    r"(?<!\w)(p(?:[- ]?value)?|n|r(?:²|\^2)?|F1|RMSE|AUC|accuracy|precision|recall)"
    r"\s*(<=|>=|≤|≥|=|<|>)\s*([+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?)",
    re.IGNORECASE,
)
QUANTITY = re.compile(
    r"(?<![\w.])([+\-−]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+\-]?\d+)?)\s*"
    r"(°\s*[CF]|%|ms|µs|μs|ns|s|min|h|kPa|MPa|Pa|mV|V|mA|A|kHz|MHz|GHz|Hz|"
    r"mg|kg|g|µg|μg|mm|cm|µm|μm|nm|mL|µL|μL)(?![A-Za-z])"
)


def claim_key(row):
    return {k: normalized(v) for k, v in row.items() if k in {
        "subject", "predicate", "relation_label", "object", "condition", "polarity", "modality",
        "reporting_source_id",
    }}


def quantities(values):
    matches = set()
    for value in values:
        for number, unit in QUANTITY.findall(value):
            number = Decimal(number.replace("−", "-"))
            unit = normalized(unit).replace(" ", "").replace("μ", "µ")
            matches.add((number, unit))
        for label, op, number in NAMED_NUMBER.findall(value):
            label = label.casefold().replace("²", "^2")
            if label in {"p value", "p-value", "pvalue"}:
                label = "p"
            op = {"≤": "<=", "≥": ">="}.get(op, op)
            matches.add((Decimal(number.replace("−", "-")), label + op))
    return matches


def check_quantities(claim):
    """Flag explicit numbers+units silently substituted into directly observed claims."""
    if (claim["modality"] != "observed" or
            not any(ref["role"] in {"direct", "attributed"} for ref in claim["evidence"])):
        return
    focal = quantities(ref["quote"] for ref in claim["evidence"] if ref["role"] in {"direct", "attributed"})
    context = quantities(ref["quote"] for ref in claim["evidence"] if ref["role"] == "context")
    conditions = quantities([claim["condition"]])
    missing = ((quantities([claim["object"]]) - focal)
               | (conditions - focal - context)
               | (quantities([claim["statement"]]) - focal - (conditions & context)))
    if missing:
        detail = ", ".join(f"{value} {unit}" for value, unit in sorted(missing))
        raise ValueError(f"outcome requires direct/attributed evidence and conditions require scoped support: {detail}")


def build_claim(row, passages):
    from claim_scope import check_scope, predicate_negative
    fields = ("subject", "predicate", "object", "polarity", "modality", "condition", "statement")
    claim = {k: text(row.get(k), k) for k in fields}
    require(claim["predicate"] in PREDICATES, "invalid predicate")
    if claim["predicate"] == "other":
        claim["relation_label"] = text(row.get("relation_label"), "custom relation label")
    require(claim["polarity"] in POLARITIES, "invalid polarity")
    require(claim["modality"] in MODALITIES, "invalid modality")
    support = {}
    for ref in entries(row.get("evidence"), "evidence"):
        item = resolve(ref, passages, ROLES)
        if item["role"] in {"inference", "attributed", "counterevidence"}:
            text(item.get("note"), f"{item['role']} rationale")
        support[digest(item)] = item
    claim["evidence"] = list(support.values())
    roles = {item["role"] for item in support.values()}
    require(roles & {"direct", "attributed", "inference"}, "no linked supporting excerpt")
    origins = {item["source_id"] for item in support.values() if item["role"] != "counterevidence"}
    require(len(origins) == 1, "one assertion must use one reporting paper for support and scope")
    claim["reporting_source_id"] = next(iter(origins))
    quotes=[e["quote"] for e in claim["evidence"] if e["role"] in {"direct","attributed"}]
    issues=check_scope(claim["statement"],quotes,claim["polarity"],claim["modality"])
    if issues:
        raise ValueError("; ".join(issues))
    if quotes and predicate_negative(claim["statement"]) and claim["polarity"]=="affirmed" and not predicate_negative(claim["object"]):
        raise ValueError("negated wording and affirmed polarity disagree; check the scope of the predicate")
    claim["assessment"] = (
        "conflicted" if "counterevidence" in roles
        else "directly_grounded" if "direct" in roles
        else "attributed_report" if "attributed" in roles
        else "inferential"
    )
    claim["uncertainty"] = [text(v, "uncertainty") for v in entries(row.get("uncertainty", []),
                                                                   "uncertainty")]
    if claim["assessment"] != "directly_grounded" or claim["modality"] != "observed":
        require(bool(claim["uncertainty"]), "qualified, hypothetical or disputed claim needs uncertainty")
    check_quantities(claim)
    return claim


def compile_ledger(data):
    sources, passages = corpus(data)
    claims = {}
    rejected = []
    for index, row in enumerate(entries(data.get("claims"), "claims"), 1):
        try:
            claim = build_claim(object_value(row, "claim"), passages)
            key = digest(claim_key(claim))
            if key not in claims:
                claims[key] = claim
            elif claims[key]["statement"] == claim["statement"]:
                combined = claims[key]
                evidence = {digest(ref): ref for ref in combined["evidence"] + claim["evidence"]}
                combined["evidence"] = list(evidence.values())
                combined["uncertainty"] = sorted(set(combined["uncertainty"] + claim["uncertainty"]))
                if "conflicted" in {combined["assessment"], claim["assessment"]}:
                    combined["assessment"] = "conflicted"
                elif "directly_grounded" in {combined["assessment"], claim["assessment"]}:
                    combined["assessment"] = "directly_grounded"
            else:
                raise ValueError(f"claim {key[:12]} repeats with different text; reconcile wording")
        except ValueError as exc:
            rejected.append({"row": index, "reason": str(exc)})
    compiled_sources = []
    for source_id, s in sorted(sources.items()):
        compiled_sources.append({**s, "id": source_id})
    published = []
    for key, claim in sorted(claims.items()):
        claim["claim_id"] = "claim-" + key[:24]
        claim["evidence"].sort(key=digest)
        source_ids = sorted({item["source_id"] for item in claim["evidence"]})
        claim["source_ids"] = source_ids
        evidence_sources = [sources[source] for source in source_ids]
        claim["nanopub_id"] = "urn:uuid:" + str(uuid.uuid5(
            uuid.NAMESPACE_URL, "buct-nanopub:" + digest([claim, evidence_sources])))
        published.append(claim)
    return {
        "schema": "buct-nanopublication/v3",
        "status": "success" if published and not rejected else "partial" if published else "unable",
        "publications": published, "sources": compiled_sources, "rejected": rejected,
        "source_coverage": {sid: sum(p["reporting_source_id"] == sid for p in published)
                            for sid in sorted(sources)},
        "provenance_mode": data.get("provenance_mode", "agent_transcribed_passages"),
        "source_warnings": data.get("source_warnings", []),
    }


def iri(value):
    return "<" + value + ">"


def lit(value):
    return json.dumps(str(value), ensure_ascii=False)


def triple(subject, relation, value):
    return f"  {subject} {relation} {value} ."


def graph(name, statements):
    return "\n".join([f"{name} {{", *statements, "}"])


def trig_document(ledger):
    sources = {s["id"]: s for s in ledger["sources"]}
    graphs = [PREFIXES]
    for claim in ledger["publications"]:
        base = claim["nanopub_id"]
        np = iri(base)
        head, assertion, provenance, pubinfo, record = (
            iri(base + suffix) for suffix in ("#head", "#assertion", "#provenance", "#pubinfo", "#claim")
        )
        graphs.append(graph(head, [triple(np, p, v) for p, v in (
            ("a", "np:Nanopublication"), ("np:hasAssertion", assertion),
            ("np:hasProvenance", provenance), ("np:hasPublicationInfo", pubinfo),
        )]))
        properties = {
            "subject": "subjectLabel", "object": "objectLabel", "polarity": "polarity",
            "modality": "modality", "condition": "condition", "statement": "statement",
            "assessment": "assessment", "claim_id": "claimId", "relation_label": "relationLabel",
            "reporting_source_id": "reportingSourceId",
        }
        subject=iri("urn:uuid:"+str(uuid.uuid5(uuid.NAMESPACE_URL,digest([claim["reporting_source_id"],claim["subject"]]))))
        obj=iri("urn:uuid:"+str(uuid.uuid5(uuid.NAMESPACE_URL,digest([claim["reporting_source_id"],claim["object"]]))))
        predicate=("local:"+claim["predicate"] if claim["predicate"]!="other" else
                   iri("urn:uuid:"+str(uuid.uuid5(uuid.NAMESPACE_URL,digest(["relation",claim["relation_label"]])))))
        graphs.append(graph(assertion, [
            triple(record, "a", "local:ScopedClaim"),
            triple(record,"a","rdf:Statement"),triple(record,"rdf:subject",subject),
            triple(record,"rdf:predicate",predicate),triple(record,"rdf:object",obj),
            triple(subject,"rdfs:label",lit(claim["subject"])),triple(obj,"rdfs:label",lit(claim["object"])),
            triple(record, "local:relation", "local:" + claim["predicate"]),
            *(triple(record, "local:" + mapped, lit(claim[k]))
              for k, mapped in properties.items() if k in claim),
            *(triple(record, "local:uncertainty", lit(message))
              for message in claim["uncertainty"]),
        ]))
        facts = []
        for sid in claim["source_ids"]:
            source = sources[sid]
            sid_node = iri(base + "#source-" + digest(sid)[:16])
            for k in ("id", "title", "file", "doi", "year", "version", "license", "input_sha256"):
                if source.get(k) is not None:
                    facts.append(triple(sid_node, "local:" + k, lit(source[k])))
            facts.extend(triple(sid_node, "dct:creator", lit(a)) for a in source.get("authors", []))
        for e in claim["evidence"]:
            evidence = iri(base + "#evidence-" + digest(e)[:16])
            source_iri = iri(base + "#source-" + digest(e["source_id"])[:16])
            link = {"counterevidence":"local:hasCounterevidence", "context":"local:hasContext"}.get(
                e["role"], "prov:wasDerivedFrom")
            facts.extend([
                triple(assertion, link, evidence),
                triple(evidence, "prov:wasDerivedFrom", source_iri),
                *(triple(evidence, "local:" + field, lit(e[field]))
                  for field in ("passage_id", "paragraph_id", "locator", "quote", "role",
                                "offset", "end", "raw_quote", "raw_offset", "raw_end", "note",
                                "locator_kind","physical_page","bbox_pt","first_line","last_line")
                  if field in e),
            ])
        graphs.append(graph(provenance, facts))
        graphs.append(graph(pubinfo, [
            triple(np, "dct:conformsTo", iri("https://nanopub.net/guidelines/working_draft/")),
            triple(np, "dct:hasVersion", lit("buct-nanopublication/v3")),
            triple(np, "local:publicationStatus", lit("local_draft")),
        ]))
    return "\n\n".join(graphs) + "\n"


def write(path, text_value):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        stream.write(text_value)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledger", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--source-index", type=Path)
    parser.add_argument("--validate-rdf",action="store_true",help="Parse TriG, verify the four named graphs, and export N-Quads (RDFLib 7+)")
    args = parser.parse_args()
    try:
        raw = json.loads(args.ledger.read_text(encoding="utf-8"))
        data = object_value(raw, "ledger")
        if args.source_index is not None:
            data = lock_to_index(data, json.loads(args.source_index.read_text(encoding="utf-8")))
        ledger = compile_ledger(data)
        rendered = trig_document(ledger)
        args.out.mkdir(parents=True, exist_ok=True)
        write(args.out / "nanopublications.json", json.dumps(ledger, ensure_ascii=False,
                                                             indent=2, allow_nan=False) + "\n")
        write(args.out / "nanopublications.trig", rendered)
        if args.validate_rdf:
            from rdf_check import validate
            check=validate(args.out,ledger)
            write(args.out/"rdf-check.json",json.dumps(check,ensure_ascii=False,indent=2)+"\n")
            if check["status"]!="verified":
                print(check["reason"],file=sys.stderr)
                return 1
    except (OSError, ValueError, RecursionError) as exc:
        print(f"Cannot export ledger: {exc}", file=sys.stderr)
        return 2
    print(f"{len(ledger['publications'])} publication(s); {len(ledger['rejected'])} rejected row(s)")
    return 0 if ledger["status"] == "success" else 1


if __name__ == "__main__":
    raise SystemExit(main())
