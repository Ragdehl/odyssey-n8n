# Apolo/Circe physical closeout review — 2026-12-16

## Scope and current disposition

This is a closeout review of the existing worktree at source `HEAD 13cdac6a434b9767645b6501d681cea58106c0a0` on `feat/hermes-nested-references-20261215`. The worktree remains dirty across Core, Runtime, active prompts, tests, and experiment evidence. No code or prompt was edited as part of this closeout; the historical fixtures and evidence below were restored verbatim.

**Do not merge or deploy from this review.** Runtime/bóveda evidence exists, but it does not identify the executed source-code SHA and does not cover UI → n8n → runtime on the same frozen revision. The current dirty worktree therefore has no same-huella full E2E certificate. DEV functional work and PROD remain untouched.

## Physical evidence inspected and preserved

The source evidence was supplied from `/tmp/odyssey-final-budget-20261216-IoJN1N` and `/tmp/odyssey-vesta-medium-final-20261216-72e3bv`; copies are under [`closeout-evidence/`](closeout-evidence/). These are canonical `RuntimeComposition.execute_product` runs against isolated synthetic vaults with a live provider. The recorded outcomes include physical Markdown changes, isolated-vault Git commits, reload checks, Apolo review records, and same-request replay evidence. All included case records report `outcome=completed`, `reload_pending=false`, and `replay_unchanged=true`.

The final-budget traces contain N13, EVENT-KNOWN-SCHOOL, and EVENT-KNOWN-DISTRICT. Their Apolo decisions are `accept`, and their replay records are unchanged. Where Vesta ran, its property calls use `reasoning.effort=medium` and `max_output_tokens=4096`; the DISTRICT friendship remains in note text without corresponding properties. The user accepted that limitation. EVENT-NEW is present in the vesta-medium-final trace set; its Apolo decision is `accept` and replay is unchanged, but its Vesta property call uses `medium/1400`, not the required `medium/4096`. Do not combine it with the 4096 configuration as if it were the same run. The file set also includes a SCHOOL log without a matching `evidence.json` in that second directory.

The `git_head` values in these case JSON files are commits in each temporary synthetic vault. They are not the Odyssey source revision. The evidence records do not establish which exact source tree produced every execution. A successful Apolo decision and replay prove those recorded cases/effects only; they do not prove the full UI/n8n path.

## Restored historical inputs

- Restored `docs/experiments/results/first-luna-original45-input-20261127.json` from the historical semantic-reference-lab worktree. SHA-256: `9134f80322f3f7b600c559ecf4b23a6e8e0db22c1387e85de9c3555070a914c4`; 45 cases. The file is locally excluded by the shared Git `info/exclude`, so it is available to tests but is not currently visible as an ordinary untracked change.
- Restored the original `luna-v4-low-original45-live-20261127.jsonl` and the 19 JSONL files under `live-resolution-c-backlinks-20261127/` from that historical worktree. The Luna receipt matches the frozen expected SHA-256 `222e42f329cf92a93390b9fe37631123ec9b94e8565b18c630846136642dbd63`; the existing Atlas loader validates 46 calls across the 19 receipts for the 45 frozen cases.

## Verification run

Offline fixture/receipt tests:

```text
/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q \
  tests/experiments/test_diagnostic_variants.py \
  tests/experiments/test_luna_v5_log_live.py \
  tests/experiments/test_luna_stability_live.py \
  tests/experiments/test_first_luna_live_contract.py
31 passed in 0.83s
```

Existing Core/Runtime tests for the changed modules:

```text
/home/ragdehl/projects/odyssey/.venv/bin/python -m pytest -q \
  tests/core/test_application.py tests/core/test_pending_work.py \
  tests/core/test_vault_repository.py tests/core/test_write_pipeline.py \
  tests/core/test_write_proposals.py tests/runtime/test_runtime_boundary.py \
  tests/runtime/test_write_stage_contracts.py
353 passed, 7 subtests passed in 22.16s
```

The first attempt at the second command ran in the sandbox: 320 passed, while 33 loopback HTTP tests failed at local socket creation with `EPERM`. After native host approval for the same offline command, the complete selection passed. No provider calls were made by either test command. `git diff --check` was clean.

These are targeted offline suites, not a full repository run and not UI/n8n E2E certification. The reported earlier 350 passing cases were not independently reproduced as a full run in this closeout.

## Diff and generality review

The inspected dirty diff spans 25 tracked files and adds `odyssey_runtime/prompts/apolo-write-review.txt`; it also includes changes to active Hermes, Polaris, Nova, Gaia, Circe, Orfeo, and Vesta prompts. Those existing changes were left intact. No case IDs or fixture-specific names (N13, EVENT-KNOWN-SCHOOL, EVENT-KNOWN-DISTRICT, EVENT-NEW, Sant Andreu, Escola Marina, or Alba) were found in the changed Core/Runtime code or prompts. The reviewed implementation routes effects through shared request, proposal, repository, and RuntimeComposition paths rather than branches keyed to those physical examples.

This is a local read-only review, not an independent Generality sign-off. The change is broad and still dirty; prompt/input provenance for a single frozen source revision is not demonstrated across the physical cases, and targeted offline tests do not close that gap. The reviewed evidence therefore supports useful physical case results and the accepted DISTRICT limitation, but not release readiness.

## Remaining requirements before any merge/deploy

1. Freeze one exact source revision and record its SHA alongside the test/evidence run; resolve the Vesta `4096` versus `1400` trace mismatch without another live campaign unless separately authorized.
2. Obtain UI → n8n → runtime → Markdown/Git → reload/replay E2E evidence against that same frozen revision, with only the permitted isolated synthetic actor, vault, and indexes.
3. Complete an independent read-only Generality review against that exact diff/SHA and reconcile its findings.
4. Run the required existing test selection against that frozen revision and confirm it is green; then follow the existing merge and DEV deploy procedure. After deploy, only non-mutating health/version/provenance checks are allowed.

Until those requirements are evidenced, stop before merge and DEV deploy. No live campaign or new test infrastructure was created.

## Handoff to ChatGPT

ChatGPT should perform the prescribed final UI/n8n E2E only after the candidate source revision and effective AI inputs/settings are frozen and identified. Use the existing isolated synthetic CLEANROOM procedure, retain the exact SHA and physical evidence, and do not treat the direct `RuntimeComposition.execute_product` cases above as UI/n8n certification. If the required same-huella evidence cannot be produced without a live campaign or new infrastructure, report the exact missing boundary and stop before merge/deploy.
