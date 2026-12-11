# Polaris/Nova live cases and focal replay — 2026-12-11

Eight real in-process Polaris/Nova calls used synthetic fixtures. The archived JSON files preserve the original case inputs, resolved bindings, stage outputs, provider request/response evidence, and lowering observation. They contain no credentials. These are chain observations, not physical E2E certification.

## Live observations

| Case | Observed result |
| --- | --- |
| D1 | Semantic result accepted in the supplied review. |
| D2 | Polaris selected Ada and Noa as explicit owners; Nova returned one owner fact per person, each containing its own owner marker. The pre-fix lowering created a self-link for those explicit owners. |
| D3 | Semantic result accepted in the supplied review. |
| D4 | Semantic result accepted in the supplied review with Nébula resolved. The original owner facts each preserve their Nébula reference. |
| C1 | No safe owner; accepted as the previously known limitation. |
| C2 | Semantic result accepted in the supplied review. |
| C3 | Semantic result accepted in the supplied review. |
| C4 | Nova asks for clarification because the supplied set is incomplete. |

See `traces/{D1,D2,D3,D4,C1,C2,C3,C4}.json` for the recorded evidence.

## Exact trace replays and synthetic mutation

The proposal-lowering tests replay the recorded D2 and D4 Polaris/Nova values through the current `lower_write_proposal` implementation:

- D2 now lowers to two owner facts with no self-links and retains both owners.
- D4 with its recorded resolved Nébula binding lowers both facts with their Nébula links and retains both owners.
- A separate synthetic mutation changes only D4 binding `r1` from resolved to unresolved and leaves the pending marker in only Ada's owner fact. Lowering preserves both owner facts, materializes “Nébula” into visible text, records pending metadata only on Ada's fact, and does not fabricate a link or reject the write.
- A focused synthetic test also exercises a secondary resolved group reference in an owner fact and a collection member whose stable ID collides with authenticated SELF. SELF reuses its existing ref and is not duplicated; group membership remains in fact metadata.

The D2/D4 tests and group/SELF coverage are in `tests/core/test_write_proposals.py`. Physical synthetic persistence and rollback coverage reuse `test_distributive_collection_fact_persists_on_every_resolved_member` and `test_atomic_write_failure_restores_owner_and_removes_new_identity`.

## Verification scope

The focused proposal/runtime suites completed with **58 passed, 3 deselected** (the three deselected cases require historical result files absent from this worktree). The focused physical persistence and atomic rollback checks passed. An earlier unfiltered invocation reported **119 passed, 3 failed**; each failure was a `FileNotFoundError` for one of those absent historical experiment artifacts, before reaching the focal logic. No provider calls were made during replay, and no DEV, deployment, or global certification was performed.
