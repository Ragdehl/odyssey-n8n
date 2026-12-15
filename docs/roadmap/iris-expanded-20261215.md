# Iris expanded formats — contract and evidence (15/12/2026)

## Authority and scope

Implementation follows the approved brief `odyssey-iris-expanded-20261215-brief.md`, the active MVP contracts, and ADR 0011. It extends the existing Iris `chart` contract, `InsightsService`, SVG renderer and current Athena public catalog. It adds no model, database, dependency, router, query path for conversation READ, or deployment. Dashboard recipes remain reproducible read-only SQL; conversation READ uses only the exact rows already materialized by Atlas.

## Active flow and consumers

- Dashboard: user question → Atlas read-only evidence → Iris chart recipe → existing query-only SQLite executes recipe → saved recipe/widget → refresh repeats SQL → SVG renderer.
- Conversation READ: Atlas result and materialized SQL evidence → Iris selects a compatible presentation → runtime binds the recipe to the uniquely matching already-materialized table → same SVG renderer. No SQL execution or saved widget occurs in this path.
- Producers: Iris Structured Outputs (`iris_insights_schema.json`, `prompts/iris-insights.txt`). Consumers: `InsightsService._run_widget`, `present_existing_read`, stored widget JSON, conversation visualization envelope, `insights.js` / `insights-chart.js`, and Athena's public guide/demo.

The chart contract retains `type/title/x_column/value_column/series_column` and map fields. New chart-specific column roles are nullable and name columns actually returned by the query. Existing formats and old saved recipes keep their prior fields and behavior. Rows remain SQL values; the renderer never manufactures observations. Thread READ can present a new format only if a materialized table contains all roles that format needs. If unavailable, the READ remains intact and its existing unavailable explanation is surfaced.

## Implemented format blocks

- A: graph, heatmap (calendar and matrix variants), timeline — complete; commit `7ed4dcb0`.
- B: gantt — complete; commit `58e95cc9`. The contract separates planned `start_date_column/end_date_column` from optional actual `actual_start_column/actual_end_column`. A Gantt needs at least one complete observed range; other rows with missing endpoints remain visible. Dependency rows require an explicit dependency ID and task note ID; render only when both IDs occur in the same result.
- C: bubble, treemap, stacked_bar, scatter — complete in its independent commit.

## Block A evidence

- Service/READ fixtures: `tests/runtime/test_insights.py`; new-format READ uses only the materialized rows, and graph dashboard reload re-runs the saved read-only recipe against `notes` and `note_links`.
- Conversation durability: `tests/core/test_local_conversations.py`; legacy bar/map and new graph/timeline presentation shapes are retained across reload.
- Renderer and Athena static fixtures: `tests/odyssey_web_insights.test.mjs`; missing heatmap dates remain empty, observed zero remains visible, timeline partial dates have no precise timeline position, demo charts do not expose note navigation.
- Responsive Chromium fixture: `docs/evidence/iris-expanded-20261215/A/smoke.html`, `mobile.png`, `desktop.png`, and `dom.html`. This is a local synthetic render smoke, not the dashboard/thread physical E2E.
- Observed pre-commit checks: `python -m pytest tests/runtime/test_insights.py tests/runtime/test_queued_runtime.py tests/core/test_local_conversations.py -q` — 101 passed; `python -m pytest tests/runtime/test_write_stage_contracts.py -q -m 'not historical_experiment'` — 36 passed, 3 historical tests deselected; `node tests/odyssey_web_insights.test.mjs` — 5 passed; `node tests/odyssey_web_client.test.mjs` — passed; `node tests/odyssey_web_app.test.mjs` — 52 passed; JS syntax checks, schema JSON parse, and `git diff --check` passed.
- Chromium 156.0.8078.108 rendered the static Athena examples at 390×844 and 1365×900; `dom.html` contains 8 SVG charts and one localized demo heading. Screenshots are illustrative local synthetic rendering evidence only. Chromium emitted nonfatal D-Bus diagnostics.

## Existing test limitation

The unfiltered historical Athena contract suite has three pre-existing historical-experiment failures because `docs/experiments/results/first-luna-original45-input-20261127.json` is absent from this worktree. They are marked `historical_experiment`; the focused current contract run deselected them. No fixture was fabricated or restored as part of this feature.

## Block B evidence

- `tests/runtime/test_insights.py`: reads explicit planned/actual task properties from a synthetic index, preserves task rows without actual dates, reloads the same saved recipe, and keeps a READ without any complete observed range unavailable.
- `tests/core/test_local_conversations.py`: Gantt presentation survives conversation storage/reload; a one-sided plan pair is rejected. `tests/odyssey_web_client.test.mjs`: the browser accepts complete Gantt roles and rejects an incomplete column pair.
- `tests/odyssey_web_insights.test.mjs`: localized Athena fixture renders nine formats including Gantt, retains missing actual data, and exposes no fictional note navigation. A focused renderer test checks planned/actual bars, missing rows, keyboard note navigation, and only the dependency present in the result (with direction visible).
- Responsive Chromium evidence: `docs/evidence/iris-expanded-20261215/B/smoke.html`, `mobile.png`, `desktop.png`, and `dom.html`. At 1365×900 the saved DOM contains 9 SVG charts, 3 Gantt bars, both planned and actual example dates, and a dependency whose two task IDs are present. This remains a local fixture, not physical dashboard/thread E2E; D-Bus diagnostics were nonfatal.
- Focused results: runtime/core/queued pytest — 103 passed; Athena contracts excluding the three marked historical experiments — 36 passed, 3 deselected; Insights web — 6 passed; web client — 52 passed; web app — 52 passed; Ruff, JavaScript syntax, schema JSON parse, and `git diff --check` passed.
- Downstream impact: Iris schema and prompt now emit the Gantt type and optional actual-date/dependency roles. `InsightsService` checks dashboard recipe columns and thread materialized evidence without running another thread query. Conversation storage and browser response validation retain these roles across reload. The shared SVG renderer shows both ranges and only evidenced dependency links. Athena can select a bounded static Gantt demo; the public capability catalog advertises it. Existing five formats and A formats remain enabled.

## Block C evidence

- `tests/runtime/test_insights.py`: each distribution/comparison format executes a saved SQL recipe over the synthetic index and reloads it. The fixtures include negative and zero scatter axes, a zero-area row, and signed/missing stacked-bar measures.
- `tests/core/test_local_conversations.py` and `tests/odyssey_web_client.test.mjs`: the C role shapes persist and reload; zero/negative Cartesian values and signed/missing stacked values are accepted, while negative area values are rejected.
- `tests/odyssey_web_insights.test.mjs`: checks bubble area ratios, treemap tile area ratios, signed stacks and observed zero/missing distinction, Cartesian axes at negative/zero/positive values, and all 13 localized static demo formats without fictional note navigation.
- Downstream impact: Iris schema/prompt add the four C types and their explicit column roles. `InsightsService` validates numeric/category/series columns and domain limits when executing existing dashboard SQL or binding already-materialized READ evidence. Conversation persistence and browser validation keep the same roles. The shared SVG renderer draws distributions and comparison axes; Athena's bounded static selector and public capability catalog can describe all confirmed formats.
- Responsive Chromium evidence: `docs/evidence/iris-expanded-20261215/C/smoke.html`, `mobile-full.png`, `desktop-full.png`, `mobile.png`, `desktop.png`, and `dom.html`. At 1365×1900 the DOM contains all 13 SVG examples, including bubble, treemap, signed/missing stacked bars and scatter; the 390×2600 capture keeps the same single-column flow. These are local static examples, not physical dashboard/thread E2E. Chromium emitted nonfatal D-Bus diagnostics.
- Focused results: runtime Insights plus queued runtime — 72 passed; conversation core — 32 passed; Athena contracts excluding the three marked historical experiments — 36 passed, 3 deselected; Insights renderer — 7 passed; web client — 52 passed; web app — 52 passed. Ruff format/check, JavaScript syntax, schema JSON parse, and `git diff --check` passed.
- The tests establish saved dashboard execution/reload, conversation contract persistence, renderer behavior, and browser validation. They do not establish live-provider behavior or a physical dashboard/thread flow; those remain outside this approved implementation phase.

## Evidence boundaries

No live provider call, CLEANROOM campaign, DEV operation, production access, or deploy is included. Unit/renderer tests do not establish physical E2E. Public Athena capability text names only formats enabled in the verified block.

## Independent deployment-asset correction
The original A–C candidate imported a new browser module `insights-demo.js` from app.js, but the existing n8n static workflow and DEV public route inventory do not expose that path. A filesystem-based Chromium smoke test would not detect that missing route. Fold the unchanged localized demo fixtures and rendering function into the already served shared chart module `insights-chart.js`. Update browser imports, test imports and runnable smoke fixtures; retain historical captured DOM as evidence. No new public routes, workflow edits, or Cloudflare changes. Verify imports, renderer and app regressions on this correction; isolated physical E2E is still outstanding.
