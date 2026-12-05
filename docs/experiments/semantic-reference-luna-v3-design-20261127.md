# Luna V3: refinement of semantic boundaries

Scope: isolated Phase 1B, no product or resolver changes. User authorized High comparison followed by prompt review on 27/11. V2 and all evidence preserved. Same compact schema/model/clock. V3 is a separate prompt draft, not executed or certified.

## Evidence and rationale

V2 low/medium returned 24/24 valid JSON each. Intent, dates and SELF robust in both. Medium corrects N21 selection and N23 type in both runs, but N09 R1 still treats the newly asserted relation as identifying evidence for its endpoint. Medium still produces a string 'null' as category in N17 R2, and owner remains inconsistent for reports of an occurrence. Generality independent low-only diagnosis (read-only, `/tmp/odyssey-luna-v2-ambiguity-review-20261127.log`): no proven contradictory instructions; underspecified boundaries for identification, anchors, owner and permissive types, occasional noncompliance with marker rules. High is running with V2 frozen; no change to that experiment.

## Replacements in V3

| V2 obligation | V3 replacement / reason |
|---|---|
| Every relevant identity and relation, anchor/member roles | Define reference and selection-only anchor; distinguish separately referable identity from purely descriptive conditions. Preserve nested evidence and direction without imposing graph or treating identifying anchor as asserted participant. |
| Marker placement and unique references | Preserve original identifying wording, add one marker, no glosses inside proposition, maintain implicit participants and co-reference. |
| Description + selection_context | Distinguish newly asserted content from identity description and presupposed selection evidence. New relation not a pre-existing filter for either endpoint. Describe roles without assuming stored relations. Preserve all material conditions, including uncertainty. |
| type_hint and source | Clarify semantic category vs literal name vs provenance. Explicit vs inferred evidence; JSON null for both when unsupported. No type lists or technical filters. |
| Owner independent of SELF/agent | Distinguish topic of knowledge from participant and occurrence report as a whole; preserve nonidentity topic without forcing an owner, Calendar separate from semantics. |

Intent, proposition fidelity, SELF, time (including READ scope), conversation context and execution boundaries remain verbatim from audited V2. No case examples, names, wording heuristics, new validator, schema edits or integration. The free string schema can still accept semantically incorrect values; this comparison isolates prompt changes, not full structured equivalence. Generality will review independent of implementation. Later run V3 only after audit and user review/authorization, with original 24 cases at low and separate unseen assessment before integration.

## Independent review and correction — 11:43 CET

Generality first review found the selection/description boundary, anchors, types and owner refinements suitable but returned FAIL because the converse of the marker/reference invariant was no longer explicit. Restored a single bidirectional invariant in the existing marker paragraph. No other prompt changes, schema changes or validators. A second read-only review is required before considering V3 ready.

V2 High completed 24/24 parseable JSON at the same frozen prompt and schema as Low/Medium; mean input 1889.9 tokens, output 750.9, latency 9.06 s. High retains correct intent, expressed date precision and all 4 SELF claims, avoids invalid type labels, but N21 R1 uses the newly asserted employment relation in Nébula's selection_context. Medium N21 R2 exhibits the same issue on Nébula rather than the subject. Thus increased effort alone does not eliminate the issue. High N09 R2 adds closing marker syntax and N17 R2 adds a referent for the queried unknown person: these are representation/consumer questions, not evidence of failed understanding. No V3 provider run yet.

## Final independent re-review — PASS

At 11:50 CET the independent Generality re-review confirms PASS for the isolated V3 prompt after restoring the bidirectional marker/reference invariant. No new contradiction or weakening of reviewed semantic obligations; no changes to product or schema. Frozen V3 SHA-256 `f15c0bb268ec7c6b0ea43bcdc9ac00f678d09502280912dd8c6a16d43b30e238`. All V2 low/medium/high runs complete (24 each), V3 provider run not started. Next comparison V3 low versus V2 low/high with original 24 cases, same model, schema and fixed clock, separate output; subject to explicit user review/authorization as per lab protocol. Remaining guard budget observed USD 3.796622.
