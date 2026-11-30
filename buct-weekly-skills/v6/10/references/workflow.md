# Evidence-linked literature knowledge graph

## Query the assertion the reader actually asked about

Form a concrete question before choosing graph edges. In a query, optionally specify `polarity` (affirmed or negated), `modality` (observed, author_interpretation or hypothesis), and `assessment` (direct_observation, qualified_or_attributed, inference or conflicted). For example, an outgoing question about observed use in a named paper can include `predicate: uses`, `polarity: affirmed`, `modality: observed` and its actual source_id. The response echoes the filters and preserves each matched edge's supporting excerpts. A query with no qualifying edges means the supplied graph supplies no such evidence. Trace a positive and a negative/control query back to the originals.

## Run a case

1. Read `/input/case.json` and the supplied `task.md`. List actual inputs and identify the question, entity/relation types, output artifacts, and any required queries. Preserve `case_id` and the original `output_contract` fields and types exactly. Work under `/app/work`. Save preliminary `/app/output/result.json` early with known facts, sources and gaps. Ground the graph in the supplied materials, even if a case label points to another domain.
2. Inventory distinct publication versions and record paths, paper IDs and available bibliographic facts. Extract relevant text in reading order, using `pdftotext -layout` where available. Visually inspect tables, figures, and scans when extraction changes the ordering or loses units. Give every passage a PDF page plus section/paragraph, panel, row/column, or a line range for text. Distinguish unreadable and unavailable sources. Keep passages short, with enough adjacent context to resolve referents and experimental conditions.
   - If the case includes `corpus-manifest.json` with `primary-material.json` and `secondary-material.json`, give each paper its own real `source_id` from the manifest and index them independently. The combined `material.json` is a discovery index. Take title, authors, DOI, license and paragraph text from the corresponding paper and manifest entry. Neither a second format nor a repeated identifier represents a second paper. Use the native JATS paragraph ID in each citation. If the case has no PDF, omit PDF pages. Leave a figure-dependent value unresolved when the input supplies only the caption. Use the provided publisher XML to check linearized symbols when relevant.
   - Generate the source index directly from the supplied paper JSON files. In this command, `paper-a` and `paper-b` stand for the actual manifest IDs:

   ```sh
   python3 /skills/weekly-skill/scripts/index_sources.py --manifest /input/corpus-manifest.json --paper paper-a=/input/primary-material.json --paper paper-b=/input/secondary-material.json --out /app/work/sources.json
   ```

   Inspect the source count, native IDs and warnings. Where the supplied JSON uses an unrecognized nesting, first locate the real text and native IDs. If necessary, make a structured copy with fields `paragraph_id` and `text`, record the mapping to the original, and keep original IDs and exact quotes. Standalone PDF or plain-text cases can use the transcribed-passage interface with actual page or line references.
3. Extract entities first. Give each audited identity a stable human-readable key. Record original names as mention forms anchored by exact quotes. A concept may span papers when same-meaning definitions support it. A sample, named model instance or dataset version needs an identical stable identifier or explicit evidence of the same instance. Keep similarly named instances separate otherwise. Record `merge`, `keep_separate` and `unresolved` decisions with quotes from both papers when candidates arise. Keep the original key on a rerun or update and record any reviewed change.
4. Extract directed relations, pinning every edge to one reporting paper. Preserve the comparator, sample/model instance, dataset version, conditions, metric, polarity and modality. Keep repeated measurements and interpretations in their own paper context even for shared nodes. Treat prior work discussed by a paper as attributed and hypotheses as hypotheses. Use a negated edge only for an explicit denial. Compare distinct reports in query explanations rather than making a joint observation. The script flags opposite polarities within identical scopes of a single paper. Cross-paper differences require an explicit scope comparison using the independently cited rows.
5. Build the graph and run the required questions:

   ```sh
   python3 /skills/weekly-skill/scripts/literature_graph.py build /app/work/ledger.json --source-index /app/work/sources.json --out /app/work/graph
   python3 /skills/weekly-skill/scripts/literature_graph.py query /app/work/graph/graph.json /app/work/queries.json --out /app/work/graph/queries.json
   ```

   Omit `--source-index` only for the transcribed-passage route. Correct row errors by re-reading the source. For the revised two-paper case, execute at least three real queries: one anchored to each individual paper and one across both papers that compares a shared term or shows a documented ambiguity. Preserve actual query results including evidence. If the case provides questions, use them and add queries only as needed to meet the minimum. Manually check the actor and target of each key query edge and the scope of any comparison. Review `source_coverage` and `alignments` before finalizing. Both papers need substantive nodes and edges, subject to genuine material limits.
6. Map the graph, evidence, query outcomes, status, change records and uncertainties to the actual `output_contract`. Copy only the requested artifacts to `/app/output` and reference real relative paths. Keep graph JSON as the canonical evidence bundle. When a rendered diagram is requested, render the real diagram to PDF or PNG from its editable source. Validate `result.json` using `python3 -m json.tool` and trace each query's returned edge to the source. If material is inaccessible or results are incomplete, preserve valid output and report the limit.

## Native source review, cross-paper queries and contract delivery

Accepted originals for `--paper` include JSON and publisher JATS `.xml` / `.nxml`. XML mode preserves native paragraph IDs, section paths and article metadata; paragraphs missing an ID are reported. Prefer organizer paragraph IDs when publisher XML uses a different coordinate system. Examine XML inline notation for superscripts or alternative formula encodings. The indexer suppresses duplicate copies of an identified DOI/version and warns about foreign paper IDs. Inspect warnings before inferring corpus coverage. Find candidate paragraphs under each paper separately with `python3 /skills/weekly-skill/scripts/find_passages.py /app/work/sources.json "actual research terms" --per-paper 3`. Read the paragraph and nearby definitions before recording a relation.

Each observed edge needs independently attested endpoints in its reporting paper. Simple reversed active/passive statements for “uses,” “measures,” “outperforms” and “supports” are rejected. Other syntactic forms, weak evidence and conflicting experimental scopes require semantic review. A coreference note relies on an antecedent visible in the cited paragraph(s); add a cited context passage to resolve an antecedent from elsewhere. A shared node needs an audited merge decision. Coverage gaps or a paper without an accepted edge produce a partial graph. Original-text offsets `raw_offset`, `raw_end` (exclusive) and `raw_quote` supplement normalized offsets when exact mapping is available.

For different entities with the same surface name, a comparison query can ask one scoped question per paper. This illustrative query uses the two local instance keys chosen while reading the input:

```json
{"id":"q3","question":"Which devices use the two locally named samples, under which conditions?","compare":[{"source_id":"paper-a","entity":"sample-a","direction":"incoming","predicate":"uses"},{"source_id":"paper-b","entity":"sample-b","direction":"incoming","predicate":"uses"}]}
```

Add it to the queries array alongside the actual paper-specific questions. Read each returned `paper_results` subgraph, conditions and alignment decisions, and write a short answer to the research question. Use the executed query rows and graph to finalize the case:

```sh
python3 /skills/weekly-skill/scripts/finish_case.py --case /input/case.json --bundle /app/work/graph/graph.json --queries /app/work/graph/queries.json --fields /app/work/reviewed.json --out /app/output/result.json
```

Exact-name fields, including `nodes`, `edges`, `sources`, `source_coverage`, `alignments`, `queries` and `query_results`, come from the executed artifacts. For different names use e.g. `--bind relations=/bundle/edges` or `--bind answers=/queries/queries` when the field meanings agree. Add case-specific answers, boundaries, change records and requested artifact paths to the reviewed JSON object. Omit `--fields` when unnecessary. Missing required fields or incorrect types are reported before replacing the final file. Check any prose constraints or advanced schema rules separately.

## Ledger and query formats

- In indexed mode `sources` and `passages` are generated. Cite a pair of `source_id` and `paragraph_id` or a combined `passage_id` such as `paper-a::p-7`. Ledger text or metadata cannot override the index. For manual PDF/plain-text mode use `sources` with `id`, `title`, and `file`, and `passages` with `id`, `source_id`, `locator`, and `text`. Optional bibliographic fields include `authors`, `year`, `doi` and `version`.
- `nodes`: `key` (unique), `type`, `label` (an attested form), and `mentions` (one or more evidence items with additional `form`). Shared entities require `identity_level` of `concept` or `instance` plus `alignment_basis`. Use `shared_instance_id` for shared instances. The literal identifier needs independent supporting quotes in every linked paper. Paper-local nodes default to `paper_local`. The script assigns the stable node ID from type and key.
- `edges`: `subject` and `object` refer to node keys, `predicate` uses the script's controlled terms, and `other` requires `predicate_label`. Also supply `condition`, `polarity` (`affirmed` or `negated`), `modality` (`observed`, `author_interpretation`, or `hypothesis`), and `evidence`. Use `coreference_note` only if evidence refers to an endpoint through an explicit, verifiable antecedent instead of a recorded name. Write an explicit unknown condition if none is reported. Repeated equivalent edges merge evidence while preserving separate scoped and opposed edges.
- Evidence items have `passage_id`, `quote`, `role`, optional `offset`, and optional `note`. Roles are `direct`, `attributed`, `inference`, `context`, and `counterevidence`. The attributed, inference, and counterevidence roles require a note on edges. Mentions use direct or attributed. Quotes must match the anchored text after NFC and whitespace normalization. A repeated quote requires a zero-based offset in that normalized string. Evidence offsets refer to Unicode character positions, end exclusive.
- `alignment_decisions` entries contain `decision`, `node_keys`, `basis`, and `evidence` from both papers. For `merge`, give the resulting node's one key and mention evidence from each paper. For `keep_separate` or `unresolved`, give the compared keys and quoted mentions. Explain the distinguishing definition, qualifier or instance identifier in `basis`.
- Query input is an array of objects with unique `id`, `entity` (key, node ID, label, or unambiguous alias), `direction` (`incoming`, `outgoing`, or default `either`), optional `predicate`, exact `condition`, `source_id` and node `type`. Query output contains matched nodes and edges with evidence, along with `unknown_entity`, `ambiguous_entity`, or `no_supported_relation` when applicable. Report the searched scope for empty results.
- `graph.json` retains nodes, edges, source registry, IDs, conflicts and rejects. `graph.graphml` is directed with compact visible labels and original node/edge provenance as data. Build exit 0 indicates structural success, exit 1 includes a partial or empty valid result and rejection descriptions, and exit 2 indicates bad input or an I/O failure. Structural validation verifies exact evidence matching, identity references and orientation fields. Semantic entailment and same-entity judgments require inspection.

## Minimal synthetic example

Illustrative `ledger.json`:

```json
{
  "sources": [{"id":"p1","title":"Synthetic metrology","file":"synthetic.txt"}],
  "passages": [{"id":"a1","source_id":"p1","locator":"Methods, lines 1–2","text":"The calibration procedure uses plate A at 24 °C."}],
  "nodes": [
    {"key":"calibration","type":"method","label":"calibration procedure","mentions":[{"form":"calibration procedure","passage_id":"a1","quote":"calibration procedure","role":"direct"}]},
    {"key":"plate-a","type":"material","label":"plate A","mentions":[{"form":"plate A","passage_id":"a1","quote":"plate A","role":"direct"}]}
  ],
  "edges": [{"subject":"calibration","predicate":"uses","object":"plate-a","condition":"24 °C","polarity":"affirmed","modality":"observed","evidence":[{"passage_id":"a1","quote":"uses plate A at 24 °C","role":"direct"}],"coreference_note":"The complete sentence begins with the method name as subject."}]
}
```

From this Skill directory, run `python3 scripts/literature_graph.py build ledger.json --out graph`. With query input `[{"id":"q1","entity":"calibration","direction":"outgoing","predicate":"uses"}]`, run `python3 scripts/literature_graph.py query graph/graph.json queries.json --out graph/queries.json`. The illustrative answer is a matching edge to plate A at 24 °C and its Methods locator. Prefer the complete sentence as edge evidence when it is short and contains both endpoints.

Dependencies are Python 3.10+ standard library and the case runtime's source readers. The scripts run offline.

