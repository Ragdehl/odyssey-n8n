# DEV candidate and focused sequence — 2026-12-07

## Scope

This record covers the authorized Hermes/Vesta/Nova and frontend candidate, the n8n snapshot compatibility adjustment, and one isolated synthetic father-to-birthday sequence. It is not the deferred regression campaign and is not a browser-to-n8n WRITE certification.

## Focused sequence

The canonical `RuntimeComposition` ran in one process against a fresh temporary vault using the product NoteSchema. The initial vault contained only its synthetic SELF person; a pre-call scan confirmed there was no Juan note. Vault, state, pending work, and indexes were isolated under `/tmp`; only the existing DEV embedding-model cache was read to load the local embedder.

1. `Mi padre se llama Juan` completed. It created one Juan person note with `relationship_to_user: ["father"]`; the stable ID was `b3e7b9c0-d5f6-4763-b6d0-68f690659ca2`. The SELF note contains the natural fact `Mi padre se llama [[Juan - b3e7b9c0-d5f6-4763-b6d0-68f690659ca2|Juan]]`.
2. `Mi padre nació el 23 de octubre de 1956` completed. It reused the same Juan ID, persisted `birth_date: "1956-10-23"`, created Calendar Day `date:1956-10-23`, and did not create another Juan note. The Calendar fact links both SELF and Juan. The date is stored by Calendar; Nova rendered the wording as `El padre de mí (Juan) nació.` This preserves the asserted relation and birth event but is an unnatural rewording of the original possessive. It is a known text-quality limitation, not a lost date or identity.

Both turns returned `ANSWER` and committed their vault history changes. Raw/parsed stage records, responses, and resulting Markdown are in [`sequence/`](sequence/). The traces show Atlas recovery, binding, Polaris, Vesta, Nova, Core lowering, persistence, and index-backed follow-up across the two turns. The first turn skipped Gaia because Atlas had resolved its references.

## n8n compatibility

`workflows/odyssey-online.ts` now accepts affected-note snapshots version 3 in the existing snapshot projection while retaining versions 1 and 2. Version 3 is already emitted by Core and consumed by the browser; n8n had only admitted version 2, which dropped the attached fact/title payload on the response path. This is a one-condition compatibility extension, not a new semantic check.

## Focused checks

- `node --test tests/odyssey_web_app.test.mjs tests/odyssey_web_client.test.mjs tests/odyssey_web_notes.test.mjs` — passed (3 test files).
- `/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest tests/core/test_note_result_snapshots.py tests/runtime/test_runtime_process_safety.py::test_runtime_snapshot_carries_only_materialized_facts_per_affected_note tests/test_odyssey_web_static.py -q` — 23 passed.
- The broader focused edited-module run across Core conversations/application/snapshots and write-stage contracts — 110 passed, 9 failed at fixture loading because the archived files under `nova-v1-chain-20261128`, `kronos-compact-20261129`, and `global-stages-live-multiunit-20261130/.../N21.json` are absent from this checkout. No failing assertion established a product regression; those cases remain unverified.
- `git diff --check` — passed.

The browser UI did not submit the synthetic writes: the sequence was run directly through the canonical runtime to keep DEV notes untouched. DEV publication and read-only route/assets smoke results are recorded in the delivery summary.

## Repository hook result

The local commit hook invoked the repository-wide pytest suite despite this delivery being limited to focused checks. It collected 2,049 tests and finished with 1,910 passed, 80 skipped, 2 xfailed, and 57 failed. Observed failures span frozen benchmark expectations and absent or drifted historical experiment fixtures; this run was not adjudicated as a regression campaign. The canonical NoteSchema hook passed. The full suite will not be rerun under this authorization.
