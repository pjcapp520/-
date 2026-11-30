# Evidence-mapped introduction and related work

Use for a manuscript introduction, related work, contribution verification or a bounded literature gap. Separate evidence extraction from drafting so that a polished sentence does not acquire support merely by sounding plausible.

## Write the connection between the gap and the contribution

Start from the comparison a reader needs. Name what the studies measured, their settings and what the supplied evidence leaves open. For a sentence comparing studies, give each exact clause its own `attributions` entry. The assembler places the corresponding citation beside that clause, including qualitative comparisons. List the literature the case explicitly requires under `required_prior_sources`; review any ID missing from the rendered related work. A contribution can list `addresses:["gap-id"]` to connect it to a supported gap. State what was implemented, what was evaluated and under which conditions. Read the assembled paragraphs continuously; revise claim text and group ordering until the final background leads to the question and the contribution actually answers it.

For a short manuscript introduction, use the checked claim IDs from the first run to set an optional plan field such as `"narrative":{"title":"Introduction","paragraphs":[["question","prior-a","prior-b","comparison"],["gap","contribution"]]}`. Include each rendered claim exactly once in its existing citation order. The assembler emits continuous paragraphs and retains the reference list and evidence map. A missing clause or an order mismatch leaves the sectioned draft available for repair.

## Run the actual case

1. Read /input/case.json, task.md and material. Use the actual case_id, output_contract, required filenames, style and language. Save an honest partial /app/output/result.json early with real status, sources, uncertainty and changes. Work under /app/work. For Office render and inspect a real preview of the actual deliverable. Use line-stable faithful UTF-8 source transcripts beside the plan for mechanical verification. Record the original PDF page or table/section and original material path on each evidence ref when available.
2. Inventory each source and distinguish primary prior study, review/secondary material and our own methods/results. For each literature route note setting, population or dataset, metric, unit, evidence outcome and limitations. Compare only at the largest scope all studies actually support. Numerical cross-study ranking requires equivalent conditions and credible normalization. If those are absent, compare study design qualitatively and state the boundary. Abstract-only conclusions are marked as such.
3. Draft claim-sized sentences from the evidence table. Background locates the concrete scientific problem. Related work compares research routes and tradeoffs rather than listing abstracts. Derive each gap from a bounded prior-work result or stated limitation. Keep corpus gaps distinct from universal absence. Link each contribution to the corresponding own-study method or result, and state whether the contribution is proposed, implemented or evaluated. Keep authors' interpretation distinct from observed evidence.
4. Compose the plan in the schema below, then run the assembler. Read every withheld claim and incomplete reference. Repair source alignment, simplify overbroad statements or record an open item. Read the whole draft as prose, check placement of each citation and transition between problems, routes, gaps and contributions, and carry the claim map into the requested artifact. The tool checks citation, quantities and evidence linkage. Review entailment, comparisons and metadata against the original yourself.

## Local tool

Requires Python 3.10+ standard library. Copy UTF-8 transcripts under the plan directory. Use /skills/weekly-skill/scripts/assemble.py in Harbor.

~~~
python3 scripts/assemble.py plan.json --out build
~~~

Plan JSON fields:

- sources objects have id, path relative to the plan, kind (prior, own, or review/background as appropriate), origin source label, version when known and citation when available. Use author_year for author-year and bibkey for Pandoc, populated only from real material. Numeric mode cites in final reading order.
- claims objects have id, role, text, status (supported unless missing, uncertain, or conflict) and evidence. Evidence objects have source, line (one-based transcript line), quote, optional end_line, and optional original_locator. Quotes are checked in the specified range. Keep the scope small enough for precise verification.
- Use roles background, prior, comparison, gap, contribution, own_method, or own_result. For prior claims use group for the method route and context with setting, population, metric and unit when preparing a quantitative comparison. Use suitable claim groups for topical organization. Comparison requires basis qualitative or quantitative, plus scope and supports containing prior IDs. Gap requires scope, prior supports, and gap_kind chosen from not_reported, limited_coverage, conflicting_results, design_limitation. Contribution requires scope, supports pointing to own_method/own_result, and maturity proposed, implemented, or evaluated. Unresolved claims need a reason.
- Optional required_roles defaults to background/prior/gap/contribution. Set it to the sections the actual request needs. Optional headings maps English canonical section keys to case language titles, references_title changes the bibliography heading, and citation_style is numeric, author-year or pandoc. For a different mandated style, adapt formatting from the verified claim map.

The tool returns draft.md, related-work-matrix.md and claim-map.json. Exit 0 means assembled, 1 means partial with named review items, and 2 indicates invalid input or unavailable files. Fill all actual result.json fields and attach only the formats and supporting materials the case permits. Avoid inserting invented URLs, versions, result sizes or page numbers when a source is incomplete.

## Study-specific attribution

For a comparison with quantities, add attributions to the comparison claim. Each entry has text (an exact contiguous clause of the comparison sentence) and supports (the prior claim IDs that own the quantity). Attribute a study's number separately from its comparator. The assembler checks covered numeric spans and common unit spellings against the appropriate evidence. For example, in a synthetic contrast between sensor routes one clause could be {"text":"the contact sensor recorded 4 mm","supports":["contact-study"]}. Check direction, outcome denominator, axis definitions, cohorts, acquisition conditions and uncertainty directly in the primary tables. Report incompatible settings as distinct descriptive results. Use primary evidence for reported effects and identify review-based context explicitly.

Build the final introduction around the scientific question in the brief. Organize the related work by explanatory differences between approaches, with a concrete limitation and transition where evidence permits. Close the chain by stating which own-study method or result addresses each identified gap and which aspect remains open. A literature matrix is a companion to the finished prose. Its finding column and original locator let a reader audit each row. The claim map includes the complete rendered claim wording, section, group and clause attributions.

## Publish the requested result

Create the actual editable artifact using the case filenames and language. For requested Word output, preserve the original template or convert the completed draft using the pinned document tools, render the saved DOCX with the installed Office renderer, and inspect the resulting pages. Keep scientific evidence tied to original file/page, paragraph, table or row, including when a transcript was used.

Write a small answer.json in /app/work with the case's actual fields, types and input ID. Use an object such as {"$content":"build/draft.md"} to insert a local text artifact directly as a string, or {"$json":"build/audit.json"} to insert parsed structured evidence. Choose the actual filenames and map meaningful subfields when the contract requires them. Include only real output paths and unresolved items. The following command illustrates publication; repeat --artifact for each required artifact and preview. Use the installed Skill path when invoking from another directory.

~~~sh
python3 scripts/publish.py /input/case.json /app/work/answer.json --out /app/output/result.json --artifact manuscript.md
~~~

The publisher checks supported mapping, field-list and simple JSON Schema contracts, case identity and named local files before atomic publication. If the case uses prose or a contract structure the helper cannot interpret, complete the original specification directly, reopen result.json, and verify every requested field and actual output. A file signature check complements visual inspection; scientific validity still requires comparison with the original material.

## Illustrative example

Given a synthetic transcript p.txt line 1 containing “The trials were performed at 10 °C.” and a source entry with id prior-a, kind prior, path p.txt and its supplied metadata, a prior claim is:

~~~json
{"id":"trial","role":"prior","text":"The supplied trial was conducted at 10 °C.","evidence":[{"source":"prior-a","line":1,"quote":"The trials were performed at 10 °C."}]}
~~~

A gap linked through supports ["trial"] can say the supplied trial leaves higher-temperature performance unmeasured, with scope “supplied trial” and gap_kind limited_coverage. “No one has ever tested warmer conditions” would require evidence beyond this corpus.

