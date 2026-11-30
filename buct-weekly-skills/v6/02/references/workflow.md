# Academic language polishing

Use when the request asks for language revision, including a clean copy plus a modification record. Diagnose genre, audience, language, dialect and edit depth from the supplied task or manuscript. Keep author-defined terminology and fact scope.

## Protect the author's decision rule

Read the polished text as an independent reader applying its threshold. The patch audit compares upper/lower bounds and endpoint inclusion at each explicit value, including English and Chinese wording. Inspect the whole sentence around each reported binding. Resolve a flag only with the exact original condition and a justification. If two bounds with the same value refer to different groups, inspect group attribution manually. Use `word_revision.py` for the identical check in ordinary Word text.

## Work in Harbor

1. Read `/input/case.json`, task.md, the knowledge base and the actual manuscript. Honor case_id and the exact output_contract, filenames and any requested redline. Use /app/work for intermediate files and /app/output for actual outputs. Save a valid partial result.json early, with real status, source references, uncertainty and changes. For an editable Office deliverable, use the pinned document and rendering tools and verify a real PDF/PNG preview. Keep all unsupported case requirements visible.
2. Use the UTF-8 Markdown, LaTeX or text original directly if possible. For PDF or DOCX, build a faithful text transcript with a separate original paragraph/page map and preserve the original styles and structural objects in the editable document. Copy outputs into the requested artifact only after checking the mapped paragraph. Do not infer original wording from a filename.
3. Run the inventory command. Read block IDs, exact offsets, source SHA-256 and warnings. Work per section using this immutable source. Keep case-sensitive terms or abbreviations that should not drift in protected_terms. If the brief permits consistent renaming, first verify glossary equivalence, then audit that rename separately across all sections. Keep tables, figures, display math, commands and citations in their places.
4. Propose exact edits on nonoverlapping spans. Correct objective grammar first, then clarity and academic register. Prefer the smallest correction that fulfills the brief. Keep independent original/revised pairs for meaningful edits. In a second pass, compare entailment both ways for each affected scientific sentence. Verify who/what, comparator and direction, negation scope, inclusion/exclusion, causal support, unit, timeframe, and which claim each citation backs. For joined or rewritten sentences confirm that every separate original assertion still holds. Leave unresolved factual ambiguity as an author query.
5. Apply the plan and review rejected operations. A relation or binding flag may be explicitly resolved per edit only after confirming equivalence from the original. The script preserves frozen fenced blocks and does not accept a changed protected measurement, reference, equation or locked term. If a case explicitly requires changing one of those, keep credible source evidence and record a separate authorized change outside the protected-text tool. Check paragraph coverage, then deliver the actual complete clean text, a diff or requested redline, source-based changes and questions for review. For DOCX preview the actual saved version.

## Tool

Python 3.10+ standard library and UTF-8 input. From the Skill folder, or using /skills/weekly-skill as the folder in Harbor:

~~~
python3 scripts/revise.py inventory manuscript.md --out inventory.json
python3 scripts/revise.py apply manuscript.md edits.json --out revised
~~~

Plan fields are source_sha256 from the inventory (hash of decoded UTF-8 text), optional protected_terms, and edits. Each edit has block, exact before, after, type and reason. Give zero-based block-local character start when before occurs repeatedly. Include an optional review_resolution mapping from relation or binding to the evidence-based explanation. Do not use it to hide known drift.

The script writes revised.txt, changes.diff and audit.json. Exit 0 means every operation applied, 1 means readable partial output with rejected edits left in original form, and 2 means an invalid input or unavailable file. The diff is an audit artifact. Use the case-requested editable format and preserve the original structure. Structured checks flag many identity/relation changes but cannot certify semantic equivalence or writing quality. Audit foreign-script subscripts, vector notation, complex math, discipline terminology and bookmarks in the original view where relevant.

## Native Word and editable review

Use the Word path for a supplied DOCX. It retains the original package, tables, styles and inline formatting and reopens the saved copy to verify its body text. Copy both hashes from its inventory into your edit plan. Each locator records the original OOXML paragraph position. A paragraph containing a field, hyperlink, drawing, tracked revision or other complex run is preserved. Use a structure-aware editor for requested changes there. Check headers, footnotes and text boxes separately when in scope. For explicit tracked changes deliver actual Word revisions using the native document tool.

~~~sh
python3 scripts/word_revision.py inventory source.docx --out inventory.json
python3 scripts/word_revision.py apply source.docx edits.json --out /app/output/revised.docx --audit /app/work/audit.json --review /app/output/review.tsv
~~~

The UTF-8 TSV gives original and final paragraph context for each edit, exact replaced span, type, reason and locator. Every untouched text block has a coverage row. Plain-text apply also writes review.tsv. For a bilingual brief, retain linked original/target segments and use the approved term list in both languages. Record each terminology decision with its preferred form, observed variant, rationale and location. List conflicting glossary entries as author questions.

## Publish the requested result

Create the actual editable artifact using the case filenames and language. For requested Word output, preserve the original template or convert the completed draft using the pinned document tools, render the saved DOCX with the installed Office renderer, and inspect the resulting pages. Keep scientific evidence tied to original file/page, paragraph, table or row, including when a transcript was used.

Write a small answer.json in /app/work with the case's actual fields, types and input ID. Use an object such as {"$content":"build/draft.md"} to insert a local text artifact directly as a string, or {"$json":"build/audit.json"} to insert parsed structured evidence. Choose the actual filenames and map meaningful subfields when the contract requires them. Include only real output paths and unresolved items. The following command illustrates publication; repeat --artifact for each required artifact and preview. Use the installed Skill path when invoking from another directory.

~~~sh
python3 scripts/publish.py /input/case.json /app/work/answer.json --out /app/output/result.json --artifact manuscript.md
~~~

The publisher checks supported mapping, field-list and simple JSON Schema contracts, case identity and named local files before atomic publication. If the case uses prose or a contract structure the helper cannot interpret, complete the original specification directly, reopen result.json, and verify every requested field and actual output. A file signature check complements visual inspection; scientific validity still requires comparison with the original material.

## Illustrative example

For a synthetic manuscript containing “The values was 12 mm (Lee 2021).”, read source_sha256 and p0001 from inventory.json. In edits.json add:

~~~json
{"block":"p0001","before":"values was","after":"values were","type":"agreement","reason":"Plural subject requires a plural verb."}
~~~

This should preserve “12 mm (Lee 2021)” and write a token-level change record. A proposed swap of “2 mm” and “4 mm” between protected group labels is held for direct comparison. A change from mM to mm is rejected. No scores or official case outputs are implied.

