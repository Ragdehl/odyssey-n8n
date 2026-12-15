# Iris expanded formats — contract and evidence (15/12/2026)

## Authority and scope

Implementation follows the approved brief `odyssey-iris-expanded-20261215-brief.md`, the active MVP contracts, and ADR 0011. It extends the existing Iris `chart` contract, `InsightsService`, SVG renderer and current Athena public catalog. It adds no model, database, dependency, router, query path for conversation READ, or deployment. Dashboard recipes remain reproducible read-only SQL; conversation READ uses only the exact rows already materialized by Atlas.

## Active flow and consumers

- Dashboard: user question → Atlas read-only evidence → Iris chart recipe → existing query-only SQLite executes recipe → saved recipe/widget → refresh repeats SQL → SVG renderer.
- Conversation READ: Atlas result and materialized SQL evidence → Iris selects a compatible presentation → runtime binds the recipe to the uniquely matching already-materialized table → same SVG renderer. No SQL execution or saved widget occurs in this path.
- Producers: Iris Structured Outputs (`iris_insights_schema.json`, `prompts/iris-insights.txt`). Consumers: `InsightsService._run_widget`, `present_existing_read`, stored widget JSON, conversation visualization envelope, `insights.js` / `insights-chart.js`, and Athena's public guide/demo.

The chart contract retains `type/title/x_column/value_column/series_column` and map fields. New chart-specific column roles are nullable and name columns actually returned by the query. Existing formats and old saved recipes keep their prior fields and behavior. Rows remain SQL values; the renderer never manufactures observations. Thread READ can present a new format only if a materialized table contains all roles that format needs. If unavailable, the READ remains intact and its existing unavailable explanation is surfaced.

## Implemented format blocks

- A: graph, heatmap (calendar and matrix variants), timeline — implementation and focused evidence complete; ready for independent commit.
- B: gantt — pending.
- C: bubble, treemap, stacked_bar, scatter — pending.

## Block A evidence

- Service/READ fixtures: `tests/runtime/test_insights.py`; new-format READ uses only the materialized rows, and graph dashboard reload re-runs the saved read-only recipe against `notes` and `note_links`.
- Conversation durability: `tests/core/test_local_conversations.py`; legacy bar/map and new graph/timeline presentation shapes are retained across reload.
- Renderer and Athena static fixtures: `tests/odyssey_web_insights.test.mjs`; missing heatmap dates remain empty, observed zero remains visible, timeline partial dates have no precise timeline position, demo charts do not expose note navigation.
- Responsive Chromium fixture: `docs/evidence/iris-expanded-20261215/A/smoke.html`, `mobile.png`, `desktop.png`, and `dom.html`. This is a local synthetic render smoke, not the dashboard/thread physical E2E.
- Observed pre-commit checks: `python -m pytest tests/runtime/test_insights.py tests/runtime/test_queued_runtime.py tests/core/test_local_conversations.py -q` — 101 passed; `python -m pytest tests/runtime/test_write_stage_contracts.py -q -m 'not historical_experiment'` — 36 passed, 3 historical tests deselected; `node tests/odyssey_web_insights.test.mjs` — 5 passed; `node tests/odyssey_web_client.test.mjs` — passed; `node tests/odyssey_web_app.test.mjs` — 52 passed; JS syntax checks, schema JSON parse, and `git diff --check` passed.
- Chromium 156.0.8078.108 rendered the static Athena examples at 390×844 and 1365×900; `dom.html` contains 8 SVG charts and one localized demo heading. Screenshots are illustrative local synthetic rendering evidence only. Chromium emitted nonfatal D-Bus diagnostics.

## Existing test limitation

The unfiltered historical Athena contract suite has three pre-existing historical-experiment failures because `docs/experiments/results/first-luna-original45-input-20261127.json` is absent from this worktree. They are marked `historical_experiment`; the focused current contract run deselected them. No fixture was fabricated or restored as part of this feature.

## Evidence boundaries

No live provider call, CLEANROOM campaign, DEV operation, production access, or deploy is included. Unit/renderer tests do not establish physical E2E. Public Athena capability text names only formats enabled in the verified block.
