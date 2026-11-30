"""Build and query a directional scientific literature graph with anchored evidence."""

import argparse
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

from evidence import (corpus, digest, entries, lock_to_index, normalized, object_value,
                      require, resolve, text)


ENTITY_TYPES = {
    "paper", "researcher", "material", "method", "dataset", "instrument", "task", "metric",
    "result", "concept", "condition", "other",
}
PREDICATES = {
    "uses", "measures", "reports", "compares", "outperforms", "associates_with", "differs_from",
    "increases", "decreases", "supports", "contradicts", "part_of", "applies_to", "has_property",
    "evaluated_on", "produced_by", "other",
}
ROLES = {"direct", "attributed", "inference", "context", "counterevidence"}
MODALITIES = {"observed", "author_interpretation", "hypothesis"}
POLARITIES = {"affirmed", "negated"}
GRAPHML = "http://graphml.graphdrawing.org/xmlns"


def mention_present(surface, quote):
    surface = normalized(surface).casefold()
    quote = normalized(quote).casefold()
    if surface.isascii() and surface[0].isalnum() and surface[-1].isalnum():
        return re.search(r"(?<!\w)" + re.escape(surface) + r"(?!\w)", quote) is not None
    return surface in quote


def entity(row, passages):
    key = text(row.get("key"), "entity key")
    kind = text(row.get("type"), "entity type")
    label = text(row.get("label"), "entity label")
    require(kind in ENTITY_TYPES, f"invalid entity type {kind!r}")
    mentions = {}
    for ref in entries(row.get("mentions"), "mentions"):
        ref = object_value(ref, "mention")
        form = text(ref.get("form"), "mention form")
        e = resolve(ref, passages, {"direct", "attributed"})
        require(mention_present(form, e["quote"]), f"mention {form!r} not found in evidence quote")
        e["form"] = form
        mentions[digest(e)] = e
    require(bool(mentions), "entity has no grounded mentions")
    forms = {e["form"] for e in mentions.values()}
    require(any(normalized(form).casefold() == normalized(label).casefold() for form in forms),
            "display label must be a source form")
    result = {
        "node_id": "node-" + digest([kind, key])[:24], "key": key, "type": kind, "label": label,
        "aliases": sorted(forms - {label}),
        "mentions": [e for _, e in sorted(mentions.items())],
    }
    source_ids = sorted({m["source_id"] for m in mentions.values()})
    level = row.get("identity_level", "paper_local")
    require(level in {"concept", "instance", "paper_local"}, "invalid identity_level")
    result.update(source_ids=source_ids, identity_level=level)
    if len(source_ids) > 1:
        require(level != "paper_local", "cross-paper node must declare concept or instance")
        result["alignment_basis"] = text(row.get("alignment_basis"), "cross-paper alignment basis")
        if level == "instance":
            identifier = text(row.get("shared_instance_id"), "shared instance identifier")
            require(all(any(m["source_id"] == sid and identifier in m["quote"]
                            for m in mentions.values()) for sid in source_ids),
                    "shared instance identifier must occur in an original quote in each paper")
            result["shared_instance_id"] = identifier
    if len({normalized(form).casefold() for form in forms}) > 1:
        result["alignment_basis"] = text(row.get("alignment_basis"), "alignment_basis")
    elif row.get("alignment_basis") is not None:
        result["alignment_basis"] = text(row["alignment_basis"], "alignment_basis")
    return result


def relation(row, nodes, passages):
    subjects = ("subject", "object")
    endpoints = {field: text(row.get(field), field) for field in subjects}
    require(all(key in nodes for key in endpoints.values()),
            f"unknown or rejected endpoint in {endpoints}")
    rel = {field: text(row.get(field), field)
           for field in ("predicate", "condition", "polarity", "modality")}
    require(rel["predicate"] in PREDICATES, "invalid relation predicate")
    if rel["predicate"] == "other":
        rel["predicate_label"] = text(row.get("predicate_label"), "predicate_label")
    require(rel["polarity"] in POLARITIES, "invalid relation polarity")
    require(rel["modality"] in MODALITIES, "invalid relation modality")
    refs = {}
    for ref in entries(row.get("evidence"), "edge evidence"):
        e = resolve(ref, passages, ROLES)
        if e["role"] in {"attributed", "inference", "counterevidence"}:
            text(e.get("note"), f"{e['role']} note")
        refs[digest(e)] = e
    support = [e for e in refs.values() if e["role"] in {"direct", "attributed", "inference"}]
    require(bool(support), "no evidence supporting relation")
    supporters = {e["source_id"] for e in support}
    require(len(supporters) == 1,
            "one edge must report one paper; keep cross-paper synthesis in query interpretation")
    source_id = next(iter(supporters))
    require(all(e["source_id"] == source_id or e["role"] == "counterevidence" for e in refs.values()),
            "condition/antecedent must come from the reporting paper")
    if row.get("source_id") is not None:
        require(row["source_id"] == source_id, "stated edge paper differs from supporting evidence")
    require(all(source_id in nodes[key]["source_ids"] for key in endpoints.values()),
            "each edge endpoint must have an attested mention in the reporting paper")
    origin_refs = [item for item in refs.values()
                   if item["source_id"] == source_id and item["role"] != "counterevidence"]
    local_forms = {key: {m["form"] for m in nodes[key]["mentions"] if m["source_id"] == source_id}
                   for key in endpoints.values()}
    require(all(any(mention_present(form, e["quote"]) for e in origin_refs
                    for form in {m["form"] for m in nodes[key]["mentions"]
                                 if m["source_id"] == source_id})
                for key in endpoints.values())
            or (bool(str(row.get("coreference_note") or "").strip())
                and all(any(mention_present(form, passages[e["passage_id"]]["text"])
                            for e in origin_refs for form in local_forms[key])
                        for key in endpoints.values())),
            "endpoint form absent from evidence; include context or an explicit coreference_note")
    if rel["predicate"] in DIRECTIONAL_VERBS and endpoints["subject"] != endpoints["object"]:
        direct = [e["quote"] for e in support if e["role"] == "direct"]
        s_forms, o_forms = local_forms[endpoints["subject"]], local_forms[endpoints["object"]]
        if s_forms.isdisjoint(o_forms):
            expressions = DIRECTIONAL_VERBS[rel["predicate"]]
            require(not explicit_order(direct, o_forms, s_forms, expressions)
                    or explicit_order(direct, s_forms, o_forms, expressions),
                    "direct quote explicitly names endpoints in the opposite direction")
    from claim_scope import check_scope
    quotes=[e["quote"] for e in support if e["role"] in {"direct","attributed"}]
    text_to_check=" ".join((nodes[endpoints["subject"]]["label"],rel.get("predicate_label",rel["predicate"]).replace("_"," "),
                            nodes[endpoints["object"]]["label"]))
    issues=check_scope(text_to_check,quotes,rel["polarity"],rel["modality"])
    if issues:
        raise ValueError("; ".join(issues))
    if row.get("coreference_note") is not None:
        rel["coreference_note"] = text(row["coreference_note"], "coreference_note")
    values = {
        **{k: nodes[v]["node_id"] for k, v in endpoints.items()},
        **{k: normalized(v) for k, v in rel.items() if k != "coreference_note"},
        "source_id": source_id,
    }
    return {
        **values, "condition": normalized(rel["condition"]),
        "edge_id": "edge-" + digest(values)[:24], "evidence": refs,
        "coreference_notes": [rel["coreference_note"]] if "coreference_note" in rel else [],
    }


def grade_edge(edge):
    roles = {e["role"] for e in edge["evidence"]}
    if "counterevidence" in roles or edge["opposing_edges"]:
        return "conflicted"
    if "direct" in roles and edge["modality"] == "observed":
        return "direct_observation"
    if "direct" in roles or "attributed" in roles:
        return "qualified_or_attributed"
    return "inference"


# Only verify short, unambiguous active/passive constructions with both named endpoints.
# A paraphrase or a more complex syntax remains a semantic review task.
DIRECTIONAL_VERBS = {
    "uses": (r"use[sd]?", r"(?:is|are|was|were) used by"),
    "outperforms": (r"outperform(?:s|ed)?", r"(?:is|are|was|were) outperformed by"),
    "supports": (r"support(?:s|ed)?", r"(?:is|are|was|were) supported by"),
    "measures": (r"measure[sd]?", r"(?:is|are|was|were) measured by"),
}


def explicit_order(quotes, first, second, expressions):
    def alternatives(forms):
        return "(?:" + "|".join(re.escape(normalized(f)) for f in sorted(forms)) + ")"

    def pattern(left, verb, right):
        return r"(?<!\w)" + alternatives(left) + r"\s+" + verb + r"\s+(?:(?:the|a|an)\s+)?" + alternatives(right) + r"(?!\w)"

    active, passive = expressions
    matcher = re.compile(pattern(first, active, second) + "|" + pattern(second, passive, first),
                         flags=re.IGNORECASE)
    return any(matcher.search(normalized(q)) for q in quotes)


def audit_alignments(rows, nodes, passages):
    decisions, rejected = [], []
    for i, raw in enumerate(entries(rows, "alignment_decisions"), 1):
        try:
            row = object_value(raw, "alignment decision")
            disposition = text(row.get("decision"), "decision")
            require(disposition in {"merge", "keep_separate", "unresolved"}, "invalid decision")
            keys = [text(item, "node key") for item in entries(row.get("node_keys"), "node_keys")]
            require(len(set(keys)) == len(keys) and all(key in nodes for key in keys),
                    "alignment requires distinct existing node keys")
            require(len(keys) == 1 if disposition == "merge" else len(keys) >= 2,
                    "merge uses its one resulting node; other decisions compare at least two")
            basis = text(row.get("basis"), "alignment basis")
            evidence = [resolve(e, passages, {"direct", "context"})
                        for e in entries(row.get("evidence"), "alignment evidence")]
            source_ids = sorted({e["source_id"] for e in evidence})
            require(len(source_ids) >= 2, "cross-paper alignment needs evidence from two papers")
            for key in keys:
                attested_in = {m["source_id"] for m in nodes[key]["mentions"]
                               if any(e["source_id"] == m["source_id"]
                                      and mention_present(m["form"], e["quote"]) for e in evidence)}
                require(bool(attested_in), f"alignment quotes do not name {key!r}")
                if disposition == "merge":
                    require(attested_in == set(nodes[key]["source_ids"]),
                            "merge audit must name the entity in each paper used in the resulting node")
            if disposition == "merge":
                require(set(source_ids) == set(nodes[keys[0]]["source_ids"]),
                        "merge audit must cover each paper used in the resulting node")
            decisions.append({"decision": disposition, "node_ids": [nodes[k]["node_id"] for k in keys],
                              "basis": basis, "source_ids": source_ids, "evidence": evidence})
        except ValueError as exc:
            rejected.append({"kind": "alignment", "row": i, "reason": str(exc)})
    return decisions, rejected


def build(data):
    sources, passages = corpus(data)
    rejected = []
    nodes = {}
    for i, row in enumerate(entries(data.get("nodes"), "nodes"), 1):
        try:
            node = entity(object_value(row, "node"), passages)
            require(node["key"] not in nodes, f"duplicate entity key {node['key']!r}")
            nodes[node["key"]] = node
        except ValueError as exc:
            rejected.append({"kind": "node", "row": i, "reason": str(exc)})
    edges = {}
    for i, row in enumerate(entries(data.get("edges"), "edges"), 1):
        try:
            edge = relation(object_value(row, "edge"), nodes, passages)
            eid = edge["edge_id"]
            if eid in edges:
                edges[eid]["evidence"].update(edge["evidence"])
                edges[eid]["coreference_notes"].extend(edge["coreference_notes"])
            else:
                edges[eid] = edge
        except ValueError as exc:
            rejected.append({"kind": "edge", "row": i, "reason": str(exc)})
    by_claim = {}
    for edge in edges.values():
        identity = tuple(edge.get(k) for k in
                         ("subject", "predicate", "predicate_label", "object", "condition", "modality",
                          "source_id"))
        by_claim.setdefault(identity, {})[edge["polarity"]] = edge["edge_id"]
    for group in by_claim.values():
        for eid in group.values():
            edge = edges[eid]
            edge["coreference_notes"] = sorted(set(edge["coreference_notes"]))
            edge["evidence"] = [e for _, e in sorted(edge["evidence"].items())]
            edge["opposing_edges"] = sorted(other for other in group.values() if other != eid)
            edge["evidence_status"] = grade_edge(edge)
    decisions, invalid_alignments = audit_alignments(data.get("alignment_decisions", []), nodes, passages)
    rejected.extend(invalid_alignments)
    coverage = {source_id: {
        "nodes": sum(source_id in node["source_ids"] for node in nodes.values()),
        "edges": sum(edge["source_id"] == source_id for edge in edges.values()),
    } for source_id in sorted(sources)}
    gaps = [{"source_id": sid, "reason": "no supported edge for paper"}
            for sid, counts in coverage.items() if counts["edges"] == 0]
    merged = {nid for row in decisions if row["decision"] == "merge" for nid in row["node_ids"]}
    gaps += [{"node_id": node["node_id"], "reason": "shared entity lacks reviewed merge decision"}
             for node in nodes.values() if len(node["source_ids"]) > 1 and node["node_id"] not in merged]
    return {
        "schema": "buct-literature-graph/v3",
        "status": "success" if nodes and not (rejected or gaps) else "partial" if nodes else "unable",
        "sources": [{**s, "id": key} for key, s in sorted(sources.items())],
        "nodes": sorted(nodes.values(), key=lambda n: n["node_id"]),
        "edges": [e for _, e in sorted(edges.items())],
        "alignments": decisions, "source_coverage": coverage, "rejected": rejected,
        "coverage_gaps": gaps,
        "provenance_mode": data.get("provenance_mode", "agent_transcribed_passages"),
        "source_warnings": data.get("source_warnings", []),
    }


def answer(graph, row):
    row = object_value(row, "query")
    qid = text(row.get("id"), "query id")
    if "compare" in row:
        items = entries(row["compare"], "comparison items")
        require(len(items) >= 2, "compare requires a scoped question for each paper")
        parts = []
        for i, item in enumerate(items):
            item = object_value(item, "comparison item")
            text(item.get("source_id"), "comparison source_id")
            require("compare" not in item, "nested comparisons are unsupported")
            parts.append(answer(graph, {**item, "id": f"{qid}-{i+1}"}))
        require(len({p["source_id"] for p in parts}) == len(parts),
                "use one distinct paper per comparison item")
        ids = {n["node_id"] for part in parts for n in part["nodes"]}
        states={p["status"] for p in parts}
        status=("matched" if states=={"matched"} else "no_supported_relation_in_scope"
                if states=={"no_supported_relation"} else "incomplete_comparison")
        return {"id": qid, "question": row.get("question"), "scope": "cross_paper",
                "status":status,"searched_sources":[p["source_id"] for p in parts],
                "paper_results": parts, "alignments": [a for a in graph.get("alignments", [])
                                                      if set(a["node_ids"]) <= ids]}
    entity_name = text(row.get("entity"), "query entity")
    direction = row.get("direction", "either")
    require(direction in {"incoming", "outgoing", "either"}, "invalid query direction")
    kind, predicate, condition = (row.get(k) for k in ("type", "predicate", "condition"))
    if kind is not None:
        require(kind in ENTITY_TYPES, "invalid query entity type")
    if predicate is not None:
        require(predicate in PREDICATES, "invalid query predicate")
    if condition is not None:
        condition = normalized(text(condition, "query condition"))
    filters = {}
    for key, allowed in (("polarity", POLARITIES), ("modality", MODALITIES),
                         ("assessment", {"conflicted", "direct_observation", "qualified_or_attributed", "inference"})):
        if key in row:
            require(row[key] in allowed, f"invalid query {key}")
            filters[key] = row[key]
    source_id = row.get("source_id")
    if source_id is not None:
        source_id = text(source_id, "query source_id")
        require(any(s["id"] == source_id for s in graph["sources"]), "unknown query paper")
    nodes = {n["node_id"]: n for n in graph["nodes"]}
    def resolve_entity(name):
        exact=[n for n in nodes.values() if name in {n["node_id"],n["key"]}]
        folded=normalized(name).casefold()
        return exact or [n for n in nodes.values() if any(folded==normalized(form).casefold() for form in [n["label"],*n["aliases"]])]
    candidates = resolve_entity(entity_name)
    candidates = [n for n in candidates if (kind is None or n["type"] == kind)
                  and (source_id is None or source_id in n["source_ids"])]
    response = {"id": qid, "question": row.get("question"), "entity": entity_name, "direction": direction,
                "predicate": predicate, "condition": condition, "source_id": source_id, **filters}
    peer=None
    if "other_entity" in row:
        name=text(row["other_entity"],"other_entity")
        peers=resolve_entity(name);response["other_entity"]=name
        if len(peers)!=1:
            return {**response,"status":"ambiguous_entity" if peers else "unknown_entity","nodes":peers,"edges":[],"sources":[]}
        peer=peers[0]["node_id"]
    if len(candidates) != 1:
        return {**response, "status": "ambiguous_entity" if candidates else "unknown_entity",
                "nodes": candidates, "edges": []}
    anchor = candidates[0]["node_id"]
    relevant = set()
    matches = []
    for edge in graph["edges"]:
        outgoing = edge["subject"] == anchor and direction in {"outgoing", "either"}
        incoming = edge["object"] == anchor and direction in {"incoming", "either"}
        if ((outgoing or incoming) and predicate in (None, edge["predicate"])
                and (peer is None or (outgoing and edge["object"]==peer) or (incoming and edge["subject"]==peer))
                and condition in (None, edge["condition"])
                and source_id in (None, edge["source_id"])
                and all((edge.get("evidence_status") if k == "assessment" else edge.get(k)) == value
                        for k, value in filters.items())):
            matches.append(edge)
            relevant.update((edge["subject"], edge["object"]))
    relevant.add(anchor)
    source_ids = {e["source_id"] for edge in matches for e in edge["evidence"]}
    return {
        **response, "status": "matched" if matches else "no_supported_relation",
        "nodes": [nodes[n] for n in sorted(relevant)], "edges": matches,
        "sources": [s for s in graph["sources"] if s["id"] in source_ids],
    }


def graphml(graph):
    root = ET.Element("graphml", xmlns=GRAPHML)
    declarations = {
        "n_label": ("node", "label"), "n_kind": ("node", "entity_type"),
        "n_provenance": ("node", "provenance_json"), "e_predicate": ("edge", "predicate"),
        "e_scope": ("edge", "condition"), "e_polarity": ("edge", "polarity"),
        "e_source": ("edge", "source_id"),
        "e_provenance": ("edge", "provenance_json"),
    }
    for key, (target, name) in declarations.items():
        ET.SubElement(root, "key", {"id": key, "for": target,
                                    "attr.name": name, "attr.type": "string"})
    g = ET.SubElement(root, "graph", id="literature", edgedefault="directed")
    for node in graph["nodes"]:
        element = ET.SubElement(g, "node", id=node["node_id"])
        for key, value in (("n_label", node["label"]), ("n_kind", node["type"]),
                           ("n_provenance", json.dumps(node, ensure_ascii=True, allow_nan=False))):
            ET.SubElement(element, "data", key=key).text = value
    for edge in graph["edges"]:
        element = ET.SubElement(g, "edge", id=edge["edge_id"], source=edge["subject"], target=edge["object"])
        for key, value in (("e_predicate", edge["predicate"]), ("e_scope", edge["condition"]),
                           ("e_polarity", edge["polarity"]), ("e_source", edge["source_id"]),
                           ("e_provenance", json.dumps(edge, ensure_ascii=True, allow_nan=False))):
            ET.SubElement(element, "data", key=key).text = value
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
                    encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    construct = commands.add_parser("build")
    construct.add_argument("ledger", type=Path)
    construct.add_argument("--out", required=True, type=Path)
    construct.add_argument("--source-index", type=Path)
    ask = commands.add_parser("query")
    ask.add_argument("graph", type=Path)
    ask.add_argument("queries", type=Path)
    ask.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    try:
        if args.command == "build":
            data = object_value(read_json(args.ledger), "ledger")
            if args.source_index is not None:
                data = lock_to_index(data, read_json(args.source_index))
            graph = build(data)
            write_json(args.out / "graph.json", graph)
            (args.out / "graph.graphml").write_bytes(graphml(graph))
            print(f"{len(graph['nodes'])} nodes; {len(graph['edges'])} edges; "
                  f"{len(graph['rejected'])} rejected row(s)")
            return 0 if graph["status"] == "success" else 1
        graph = object_value(read_json(args.graph), "graph")
        require(graph.get("schema") in {"buct-literature-graph/v2", "buct-literature-graph/v3"},
                "unsupported graph schema")
        queries = entries(read_json(args.queries), "queries")
        results = [answer(graph, q) for q in queries]
        require(len({r["id"] for r in results}) == len(results), "duplicate query id")
        write_json(args.out, {"schema": "buct-literature-query/v1", "queries": results})
        print(f"{len(results)} query result(s)")
    except (OSError, ValueError, KeyError, TypeError, RecursionError) as exc:
        print(f"Graph operation failed: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
