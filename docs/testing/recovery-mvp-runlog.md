# Recovery MVP run log

## Phase 1/8 — matrix and baseline

- Date: 2026-11-14
- Branch: `recovery/pre-router-mvp-20261113`
- Starting HEAD: `b87f0723` (`docs: record recovery continuation cases`)
- Matrix, fixtures and baseline test commit: `cfc1b48d` (`test: add recovery MVP baseline matrix and fixtures`)
- Source baseline: Oct 1 pre-Router commit `431dbf3050e8ef54bc5467ce4311ec1b53bf6095`.
- Work: created [recovery-mvp-test-matrix.md](recovery-mvp-test-matrix.md), canonical reusable synthetic Git-vault fixture under `tests/recovery_mvp`, and offline M00–M03 tests. Tests cover clean fixture state and schema presence, fiscal guard constants, a zero-effect greeting outcome, an evidence-grounded existing-note answer, and a deliberately missing note that cannot be answered.
- Commands/results: `pytest -q tests/recovery_mvp/test_baseline.py` → 4 passed. Full `pytest -q` → 1,521 passed, 80 skipped, 52 subtests passed. The first M03 attempt exposed that its synthetic clarification code mapped to `CLARIFY`; the test now exercises a completed empty retrieval, which correctly maps to `CANNOT_ANSWER / NO_RELEVANT_EVIDENCE`. Ruff check/format and canonical note schema hooks passed on the final test files. `python3 -m compileall -q tests/recovery_mvp` and `git diff --check` passed.
- Real status: M01/M02/M03 remain blocked by provider budget. M02's prior real read is historical charter evidence only. No provider calls or service startup in this phase.
- Historical facts carried forward: read and update passed against the original route on Nov 14; Jardinería creation failed `UNREPRESENTABLE_REQUEST`; self write without a synthetic binding returned `self_identity_unavailable`; unknown-note real check was budget-blocked; update commit skipped because the real vault was pre-dirty.
- Full suite initially could not bind local HTTP sockets under the workspace sandbox; rerunning with the requested socket permission passed. No production/network/provider call was made.
- Latest repo status after the baseline commit: clean on `recovery/pre-router-mvp-20261113`. Later phases update matrix rows and append run-log entries; do not claim offline outcomes as real E2E.
