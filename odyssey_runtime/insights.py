"""Deterministic Insights widgets and the independent Iris chart stage."""

from __future__ import annotations

import json
import math
import os
import sqlite3
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from odyssey_core.context import ContextIndex, ContextIndexError, query_readonly_sql
from odyssey_core.identity_boundary import AuthenticatedActorContext, ExternalPrincipal
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_core.observability import (
    OperationalOutcome,
    ProviderCallEvidence,
    normalize_provider_usage,
)

_MAX_CHART_ROWS = 200
_MAX_THREAD_CHART_BYTES = 48 * 1024
_MAX_WIDGETS = 40
_MAX_QUESTION_LENGTH = 2048

_CHART_COLUMN_ROLES = {
    "graph": (
        "row_kind_column",
        "node_id_column",
        "node_label_column",
        "node_type_column",
        "source_id_column",
        "source_label_column",
        "source_type_column",
        "target_id_column",
        "target_label_column",
        "target_type_column",
        "edge_label_column",
        "occurrence_count_column",
    ),
    "heatmap": ("x_column", "value_column"),
    "timeline": ("x_column", "label_column"),
    "gantt": ("x_column",),
    "bubble": ("x_column", "value_column"),
    "treemap": ("x_column", "value_column"),
    "stacked_bar": ("x_column", "value_column", "series_column"),
    "scatter": ("x_measure_column", "y_measure_column"),
}
_SUPPORTED_CHART_TYPES = {
    "bar",
    "line",
    "donut",
    "kpi",
    "map",
    "graph",
    "heatmap",
    "timeline",
    "gantt",
    "bubble",
    "treemap",
    "stacked_bar",
    "scatter",
}


# Roles a chart kind cannot be drawn without (Iris DEV bug 25/12/2026: a bar saved without
# ``value_column`` drew an empty axis). A missing one makes the chart contract unusable for Core,
# exactly like a role naming a column the query does not return.
_MANDATORY_CHART_ROLES = {
    "bar": ("x_column", "value_column"),
    "line": ("x_column", "value_column"),
    "donut": ("x_column", "value_column"),
    "kpi": ("value_column",),
    "heatmap": ("x_column", "value_column"),
    "bubble": ("x_column", "value_column"),
    "treemap": ("x_column", "value_column"),
    "stacked_bar": ("x_column", "value_column", "series_column"),
    "scatter": ("x_measure_column", "y_measure_column"),
    "timeline": ("x_column", "label_column"),
    "gantt": ("x_column",),
    "map": ("latitude_column", "longitude_column"),
}
# Kinds whose contract has a single measure and no ``y_column`` role.
_SINGLE_MEASURE_CHART_TYPES = frozenset({"bar", "line", "donut", "kpi"})


def _normalize_chart_roles(chart: Mapping[str, Any]) -> dict[str, Any]:
    """Return the chart with its measure in the role its kind reads.

    For a single-measure kind (bar, line, donut, kpi) ``y_column`` is not a role; a recipe that
    named its measure there and left ``value_column`` empty (recipes saved before 25/12/2026)
    keeps meaning that column, now as ``value_column``. Nothing else is inferred.
    """
    normalized = dict(chart)
    y_column = normalized.get("y_column")
    if (
        normalized.get("type") in _SINGLE_MEASURE_CHART_TYPES
        and not normalized.get("value_column")
        and isinstance(y_column, str)
        and y_column
    ):
        normalized["value_column"] = y_column
        normalized["y_column"] = None
    return normalized


def _missing_chart_roles(chart: Mapping[str, Any]) -> tuple[str, ...]:
    roles = list(_MANDATORY_CHART_ROLES.get(str(chart.get("type")), ()))
    if chart.get("type") == "heatmap" and chart.get("mode") == "matrix":
        roles.append("y_column")
    return tuple(role for role in roles if not (isinstance(chart.get(role), str) and chart[role]))


def _chart_columns(chart: Mapping[str, Any]) -> tuple[str, ...]:
    if _missing_chart_roles(chart):
        # An unusable contract: no set of columns can satisfy it.
        return ("",)
    roles = list(_CHART_COLUMN_ROLES.get(str(chart.get("type")), ()))
    if chart.get("type") == "heatmap" and chart.get("mode") == "matrix":
        roles.append("y_column")
    if chart.get("type") == "gantt":
        roles.extend(
            role
            for role in (
                "start_date_column",
                "end_date_column",
                "actual_start_column",
                "actual_end_column",
                "dependency_column",
            )
            if chart.get(role)
        )
        if chart.get("dependency_column"):
            roles.append("note_id_column")
    if chart.get("type") == "bubble" and chart.get("series_column"):
        roles.append("series_column")
    if chart.get("type") == "scatter" and chart.get("area_column"):
        roles.append("area_column")
    if chart.get("type") == "scatter" and chart.get("series_column"):
        roles.append("series_column")
    if chart.get("type") == "map":
        roles.extend(("latitude_column", "longitude_column", "note_id_column", "label_column"))
    elif chart.get("type") in {"bar", "line", "donut"}:
        roles.extend(("x_column", "value_column"))
        if chart.get("series_column"):
            roles.append("series_column")
    elif chart.get("type") == "kpi":
        roles.append("value_column")
    if chart.get("type") in {
        "graph",
        "timeline",
        "gantt",
        "bubble",
        "treemap",
        "stacked_bar",
        "scatter",
    } and chart.get("note_id_column"):
        roles.append("note_id_column")
    return tuple(
        dict.fromkeys(
            chart.get(role)
            for role in roles
            if isinstance(chart.get(role), str) and chart.get(role)
        )
    )


def _gantt_has_date_range(chart: Mapping[str, Any]) -> bool:
    plan = bool(chart.get("start_date_column")) and bool(chart.get("end_date_column"))
    actual = bool(chart.get("actual_start_column")) and bool(chart.get("actual_end_column"))
    pairs_match = bool(chart.get("start_date_column")) == bool(
        chart.get("end_date_column")
    ) and bool(chart.get("actual_start_column")) == bool(chart.get("actual_end_column"))
    return (plan or actual) and pairs_match


def _gantt_has_observed_range(
    chart: Mapping[str, Any], columns: Sequence[str], rows: Sequence[Sequence[Any]]
) -> bool:
    pairs = (
        (chart.get("start_date_column"), chart.get("end_date_column")),
        (chart.get("actual_start_column"), chart.get("actual_end_column")),
    )
    return any(
        isinstance(start, str)
        and isinstance(end, str)
        and start in columns
        and end in columns
        and any(
            isinstance(row, Sequence)
            and len(row) == len(columns)
            and isinstance(row[columns.index(start)], str)
            and row[columns.index(start)].strip()
            and isinstance(row[columns.index(end)], str)
            and row[columns.index(end)].strip()
            for row in rows
        )
        for start, end in pairs
    )


def _chart_measure_columns(chart: Mapping[str, Any]) -> tuple[str, ...]:
    roles = {
        "bar": ("value_column",),
        "line": ("value_column",),
        "donut": ("value_column",),
        "kpi": ("value_column",),
        "heatmap": ("value_column",),
        "bubble": ("value_column",),
        "treemap": ("value_column",),
        "stacked_bar": ("value_column",),
        "scatter": ("x_measure_column", "y_measure_column"),
    }.get(str(chart.get("type")), ())
    if chart.get("type") == "scatter" and chart.get("area_column"):
        roles = (*roles, "area_column")
    if chart.get("type") == "graph" and chart.get("occurrence_count_column"):
        roles = (*roles, "occurrence_count_column")
    return tuple(chart[key] for key in roles if isinstance(chart.get(key), str) and chart[key])


def _chart_category_columns(chart: Mapping[str, Any]) -> tuple[str, ...]:
    roles = {
        "bubble": ("x_column",),
        "treemap": ("x_column",),
        "stacked_bar": ("x_column", "series_column"),
    }.get(str(chart.get("type")), ())
    return tuple(chart[key] for key in roles if isinstance(chart.get(key), str) and chart[key])


def _has_category_values(
    chart: Mapping[str, Any], columns: Sequence[str], rows: Sequence[Sequence[Any]]
) -> bool:
    roles = _chart_category_columns(chart)
    if not roles:
        return chart.get("type") not in {"bubble", "treemap", "stacked_bar"}
    return all(
        column in columns
        and all(
            len(row) == len(columns)
            and row[columns.index(column)] is not None
            and (
                not isinstance(row[columns.index(column)], str)
                or row[columns.index(column)].strip()
            )
            for row in rows
        )
        for column in roles
    )


_DEFAULTS: tuple[dict[str, Any], ...] = (
    {
        "id": "notes-created-30-days",
        "kind": "created_30_days",
        "question_key": "insights.q.created",
        "chart": {
            "type": "line",
            "title_key": "insights.createdTitle",
            "x_column": "day",
            "value_column": "value",
            "series_column": None,
            "x_label_key": "insights.day",
            "value_label_key": "insights.notes",
            "unit": "",
        },
        "layout": {"order": 0, "width": "wide", "height": "tall"},
    },
    {
        "id": "notes-by-type",
        "kind": "by_type",
        "question_key": "insights.q.types",
        "chart": {
            "type": "donut",
            "title_key": "insights.typesTitle",
            "x_column": "type",
            "value_column": "value",
            "series_column": None,
            "x_label_key": "insights.type",
            "value_label_key": "insights.notes",
            "unit": "",
        },
        "layout": {"order": 1, "width": "normal", "height": "normal"},
    },
    {
        "id": "most-referenced-notes",
        "kind": "most_referenced",
        "question_key": "insights.q.referenced",
        "chart": {
            "type": "bar",
            "title_key": "insights.referencedTitle",
            "x_column": "label",
            "value_column": "value",
            "series_column": None,
            "x_label_key": "insights.note",
            "value_label_key": "insights.references",
            "unit": "",
        },
        "layout": {"order": 2, "width": "normal", "height": "normal"},
    },
    {
        "id": "total-notes",
        "kind": "total",
        "question_key": "insights.q.total",
        "chart": {
            "type": "kpi",
            "title_key": "insights.totalTitle",
            "x_column": None,
            "value_column": "value",
            "series_column": None,
            "x_label_key": "",
            "value_label_key": "insights.notes",
            "unit": "",
        },
        "layout": {"order": 3, "width": "compact", "height": "normal"},
    },
)


def _normalize_map_rows(
    chart: Mapping[str, Any], columns: Sequence[str], rows: Sequence[Any]
) -> list[list[Any]]:
    """Return renderable rows with decimal-text coordinates converted only for display."""
    fields = ("latitude_column", "longitude_column", "note_id_column", "label_column")
    names = [chart.get(field) for field in fields]
    if any(not isinstance(name, str) or name not in columns for name in names):
        return []
    latitude_index, longitude_index, note_id_index, label_index = (
        columns.index(name) for name in names
    )
    normalized = []
    for row in rows:
        if not isinstance(row, (list, tuple)) or len(row) != len(columns):
            continue
        if not isinstance(row[note_id_index], str) or not row[note_id_index].strip():
            continue
        if not isinstance(row[label_index], str) or not row[label_index].strip():
            continue
        coordinates = []
        for value, minimum, maximum in (
            (row[latitude_index], -90, 90),
            (row[longitude_index], -180, 180),
        ):
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                break
            try:
                coordinate = float(value.strip()) if isinstance(value, str) else float(value)
            except ValueError:
                break
            if not math.isfinite(coordinate) or not minimum <= coordinate <= maximum:
                break
            coordinates.append(coordinate)
        if len(coordinates) != 2:
            continue
        normalized_row = list(row)
        normalized_row[latitude_index], normalized_row[longitude_index] = coordinates
        normalized.append(normalized_row)
    return normalized


_BUILTIN_SQL = {
    "created_30_days": """
        WITH RECURSIVE days(day, ordinal) AS (
            SELECT date(:insights_today, '-29 days'), 0
            UNION ALL SELECT date(day, '+1 day'), ordinal + 1 FROM days WHERE ordinal < 29
        )
        SELECT days.day AS day, COUNT(n.id) AS value
        FROM days
        LEFT JOIN note_projection p ON odyssey_local_date(p.created_at, :insights_timezone) = days.day
        LEFT JOIN notes n ON n.id = p.note_id
        GROUP BY days.day ORDER BY days.day
    """,
    "by_type": "SELECT type, COUNT(*) AS value FROM notes GROUP BY type ORDER BY value DESC, type",
    "most_referenced": """
        SELECT n.id, COALESCE(NULLIF(n.primary_name, ''), n.id) AS label,
               SUM(l.occurrence_count) AS value
        FROM note_links l JOIN notes n ON n.id = l.target_id
        GROUP BY n.id, n.primary_name ORDER BY value DESC, label LIMIT 10
    """,
    "total": "SELECT COUNT(*) AS value FROM notes",
}


class InsightsError(ValueError):
    """An invalid Insights request or an unavailable reproducible result."""


class InsightsProviderUnavailable(RuntimeError):
    """Atlas or Iris could not complete the requested analytical interpretation."""


class InsightsService:
    """Actor-owned recipes over the current workspace's rebuildable context index."""

    def __init__(
        self,
        *,
        context_index: ContextIndex,
        root_resolver: ConversationRootResolver,
        atlas_reader: Callable[
            [str, str, Mapping[str, str]], tuple[Mapping[str, Any], Sequence[Mapping[str, Any]]]
        ],
        iris_interpreter: Callable[
            [
                str,
                Mapping[str, Any] | None,
                Sequence[Mapping[str, Any]],
                Sequence[Mapping[str, str]],
                Mapping[str, str],
            ],
            Mapping[str, Any],
        ]
        | None = None,
        clock: Callable[[], Mapping[str, str]],
        iris_visual_interpreter: Callable[..., Mapping[str, Any]] | None = None,
    ) -> None:
        self.context_index = context_index
        # Iris's visual mode (Quirón v1, 28/12/2026): its own instructions; charts keep theirs.
        self.iris_visual_interpreter = iris_visual_interpreter or OpenAIIrisVisual()
        self.root_resolver = root_resolver
        self.atlas_reader = atlas_reader
        self.iris_interpreter = iris_interpreter or OpenAIInsightsIris()
        self.clock = clock
        self.workspace_id = sha256(str(context_index.path.resolve()).encode("utf-8")).hexdigest()[
            :20
        ]
        self._lock = RLock()
        self.last_thread_iris_attempted = False
        self.last_thread_iris_completed = False

    def handle(
        self,
        operation: str,
        payload: Mapping[str, Any],
        authenticated_actor: AuthenticatedActorContext | None = None,
        external_principal: ExternalPrincipal | None = None,
        *,
        resolved_actor: str | None = None,
    ) -> dict[str, Any]:
        if (authenticated_actor is None) == (external_principal is None) and resolved_actor is None:
            raise InsightsError("An authenticated actor is required")
        if resolved_actor is not None:
            actor_id = resolved_actor
        elif authenticated_actor is not None:
            actor_id = authenticated_actor.stable_user_id
        else:
            # External principals must already have been mapped by RuntimeComposition.
            raise InsightsError("An authenticated actor is required")
        with self._lock:
            store_path = (
                self.root_resolver.resolve(actor_id) / "insights" / f"{self.workspace_id}.json"
            )
            state = self._load(store_path)
            if operation in {"dashboard", "refresh"}:
                if payload:
                    raise InsightsError("Dashboard request has unexpected fields")
                return self._dashboard(state)
            if operation == "create":
                if set(payload) != {"question"}:
                    raise InsightsError("Create request is invalid")
                if len(state["widgets"]) >= _MAX_WIDGETS:
                    raise InsightsError("This workspace dashboard has reached its widget limit")
                widget, rendered = self._create(
                    str(payload["question"]), actor_id, None, self._interface_language(actor_id)
                )
                widget["layout"]["order"] = len(state["widgets"])
                state["widgets"].append(widget)
                self._save(store_path, state)
                rendered["layout"] = dict(widget["layout"])
                return {"widget": rendered, "explanation": widget.get("explanation", "")}
            if operation == "edit":
                if set(payload) != {"widget_id", "question"} or not isinstance(
                    payload.get("widget_id"), str
                ):
                    raise InsightsError("Edit request is invalid")
                current = self._find_widget(state, payload["widget_id"])
                replacement, rendered = self._create(
                    str(payload["question"]), actor_id, current, self._interface_language(actor_id)
                )
                state["widgets"][state["widgets"].index(current)] = replacement
                self._save(store_path, state)
                rendered["layout"] = dict(replacement["layout"])
                return {"widget": rendered, "explanation": replacement.get("explanation", "")}
            if operation == "delete":
                if set(payload) != {"widget_id"} or not isinstance(payload.get("widget_id"), str):
                    raise InsightsError("Delete request is invalid")
                widget = self._find_widget(state, payload["widget_id"])
                state["widgets"].remove(widget)
                self._save(store_path, state)
                return self._dashboard(state)
            if operation == "layout":
                if set(payload) != {"widgets"} or not isinstance(payload.get("widgets"), list):
                    raise InsightsError("Layout request is invalid")
                self._apply_layout(state, payload["widgets"])
                self._save(store_path, state)
                return {"saved": True}
            raise InsightsError("Unsupported Insights operation")

    def _clock_values(self) -> tuple[dict[str, str], dict[str, str]]:
        value = dict(self.clock())
        date = value.get("date")
        time = value.get("time")
        timezone = value.get("timezone")
        if not all(isinstance(item, str) and item for item in (date, time, timezone)):
            raise InsightsError("Workspace clock is unavailable")
        params = {
            "insights_today": date,
            "insights_now": value.get("timestamp") or f"{date}T{time}",
            "insights_timezone": timezone,
        }
        return value, params

    def _interface_language(self, actor_id: str) -> str | None:
        from odyssey_core.local_conversations import LocalConversationStore

        language = LocalConversationStore.load_interface_language(
            self.root_resolver.resolve(actor_id)
        )
        return language if language in {"es", "ca", "fr", "en"} else None

    def _dashboard(self, state: Mapping[str, Any]) -> dict[str, Any]:
        widgets = sorted(state["widgets"], key=lambda item: (item["layout"]["order"], item["id"]))
        presentation = {
            "workspace": self.workspace_id,
            "widgets": [self._run_widget(widget) for widget in widgets],
        }
        return presentation

    def _run_widget(self, widget: Mapping[str, Any]) -> dict[str, Any]:
        question = widget.get("question")
        if question is None:
            question = widget["question_key"]
        try:
            _, params = self._clock_values()
            sql = (
                _BUILTIN_SQL[widget["kind"]]
                if widget["kind"] in _BUILTIN_SQL
                else widget["recipe_sql"]
            )
            result = self.context_index.query_sql(sql, params, row_limit=_MAX_CHART_ROWS)
            chart = _normalize_chart_roles(widget["chart"])
            columns = result["columns"]
            if chart.get("type") not in _SUPPORTED_CHART_TYPES:
                raise InsightsError("Saved chart format is not enabled in this block")
            if chart.get("type") == "gantt" and not _gantt_has_observed_range(
                chart, columns, result["rows"]
            ):
                raise InsightsError("Gantt query has no complete planned or actual date range")
            value_column = chart.get("value_column")
            x_column = chart.get("x_column")
            if chart.get("type") == "graph":
                required = _chart_columns(chart)
                if not required or any(column not in columns for column in required):
                    raise InsightsError("Saved graph fields no longer match its query")
                valid_rows = result["rows"]
                omitted_rows = 0
            elif chart.get("type") == "map":
                valid_rows = _normalize_map_rows(chart, columns, result["rows"])
                if x_column not in columns or value_column not in columns or not valid_rows:
                    raise InsightsError("Saved map fields no longer match its query")
                omitted_rows = len(result["rows"]) - len(valid_rows)
            else:
                required = _chart_columns(chart)
                if not required or any(column not in columns for column in required):
                    raise InsightsError("Saved chart fields no longer match their query")
                if not _has_category_values(chart, columns, result["rows"]):
                    raise InsightsError("Chart query has missing category or series values")
                measure_columns = _chart_measure_columns(chart)
                for measure in measure_columns:
                    values = [row[columns.index(measure)] for row in result["rows"]]
                    if any(
                        value is None
                        and chart.get("type") != "heatmap"
                        and not (chart.get("type") == "stacked_bar")
                        and not (
                            chart.get("type") == "scatter" and measure == chart.get("area_column")
                        )
                        and not (
                            chart.get("type") == "graph"
                            and measure == chart.get("occurrence_count_column")
                        )
                        or value is not None
                        and (
                            not isinstance(value, (int, float))
                            or isinstance(value, bool)
                            or not math.isfinite(value)
                        )
                        for value in values
                    ):
                        raise InsightsError("Chart query returned a non-numeric measure")
                    if chart.get("type") in {"bubble", "treemap"} or (
                        chart.get("type") == "scatter" and measure == chart.get("area_column")
                    ):
                        if any(
                            isinstance(value, (int, float))
                            and not isinstance(value, bool)
                            and value < 0
                            for value in values
                        ):
                            raise InsightsError("Chart size measures cannot be negative")
                valid_rows = result["rows"]
                omitted_rows = 0
            return {
                "id": widget["id"],
                "kind": widget["kind"],
                "question": question,
                "chart": chart,
                "layout": dict(widget["layout"]),
                "state": "ready" if result["rows"] else "empty",
                "columns": columns,
                "rows": valid_rows,
                **({"omitted_rows": omitted_rows} if omitted_rows else {}),
            }
        except (ContextIndexError, sqlite3.Error, KeyError, TypeError, ValueError, InsightsError):
            return {
                "id": widget["id"],
                "kind": widget["kind"],
                "question": question,
                "chart": _normalize_chart_roles(widget["chart"]),
                "layout": dict(widget["layout"]),
                "state": "error",
                "columns": [],
                "rows": [],
            }

    def _create(
        self,
        question: str,
        actor_id: str,
        current: Mapping[str, Any] | None,
        interface_language: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        question = question.strip()
        if not question or len(question) > _MAX_QUESTION_LENGTH:
            raise InsightsError("The chart question is empty or too long")
        clock, _params = self._clock_values()
        try:
            atlas_result, raw_evidence = self.atlas_reader(question, actor_id, clock)
            evidence = _bounded_sql_evidence(raw_evidence)
            if not any(item.get("sql") for item in evidence):
                raise InsightsProviderUnavailable("Atlas did not execute a reproducible SQL query")
            proposal = self.iris_interpreter(
                question,
                atlas_result,
                evidence,
                self.context_index.sql_schema(),
                clock,
                **({"interface_language": interface_language} if interface_language else {}),
            )
        except InsightsProviderUnavailable:
            raise
        except Exception as error:
            raise InsightsProviderUnavailable(
                "Atlas or Iris could not prepare this chart"
            ) from error
        if proposal.get("status") != "ready":
            explanation = proposal.get("explanation")
            raise InsightsProviderUnavailable(
                explanation
                if isinstance(explanation, str) and explanation
                else "Iris could not form a reproducible chart."
            )
        chart = proposal.get("chart")
        if isinstance(chart, Mapping):
            chart = _normalize_chart_roles(chart)
        if (
            isinstance(chart, Mapping)
            and chart.get("type") == "gantt"
            and not _gantt_has_date_range(chart)
        ):
            raise InsightsProviderUnavailable("Iris returned an incomplete Gantt date range")
        recipe_sql = proposal.get("sql")
        if (
            not isinstance(recipe_sql, str)
            or not recipe_sql.strip()
            or not isinstance(chart, Mapping)
        ):
            raise InsightsProviderUnavailable("Iris did not provide a reproducible chart recipe")
        widget = {
            "id": current["id"] if current else f"insight-{uuid4().hex}",
            "kind": "custom",
            "question": question,
            "recipe_sql": recipe_sql.strip(),
            "chart": dict(chart),
            "layout": dict(current["layout"])
            if current
            else {"order": 4, "width": "normal", "height": "normal"},
            "explanation": str(proposal.get("explanation", "")),
        }
        rendered = self._run_widget(widget)
        if rendered["state"] == "error":
            raise InsightsProviderUnavailable(
                "The chart recipe could not be reproduced against current evidence"
            )
        return widget, rendered

    def consult(self, question: str, *, actor_id: str) -> dict[str, Any]:
        """Iris's chart for one question, computed as a widget is but never saved (read only).

        Used when a personal agent consults Iris: the same Atlas evidence, Iris recipe and
        reproduction as ``create``; the dashboard is not touched. Bounded like a thread chart.
        """
        with self._lock:
            widget, rendered = self._create(
                question, actor_id, None, self._interface_language(actor_id)
            )
            calls = [
                call
                for call in getattr(self.atlas_reader, "last_provider_calls", ())
                if isinstance(call, ProviderCallEvidence)
            ]
            chart_call = provider_call("iris_chart", self.iris_interpreter)
            if chart_call is not None:
                calls.append(chart_call)
        rendered.pop("layout", None)
        result = {"chart": rendered, "explanation": widget.get("explanation", "")}
        if len(json.dumps(result, ensure_ascii=False, default=str).encode()) > (
            _MAX_THREAD_CHART_BYTES
        ):
            raise InsightsProviderUnavailable("The chart is too large to show in a thread")
        # Kept out of the size bound and of what the thread shows: only for the request's cost.
        return {**result, "provider_calls": calls}

    def illustrate(
        self,
        request: str,
        *,
        actor_id: str,
        conversation: Sequence[Mapping[str, Any]] = (),
        previous_visual: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Iris's answer to a request for a picture: an illustration, a chart, or words.

        Iris decides in visual mode. ``ready``: Core checks that the specification can be drawn
        (leaving out an element it cannot draw, as the page does) and marks it as Iris's
        illustration. ``needs_data``: the request is about the person's recorded information,
        so chart mode answers it exactly as a consulted chart (Atlas, recipe, reproduction).
        Nothing is saved; nothing judges what the picture means.
        """
        from odyssey_core import visual_spec

        request = request.strip()
        if not request or len(request) > _MAX_QUESTION_LENGTH:
            raise InsightsError("The request is empty or too long")
        language = self._interface_language(actor_id)
        context = [
            {"role": str(turn.get("role", "")), "text": str(turn.get("text", ""))[:600]}
            for turn in list(conversation)[-6:]
            if isinstance(turn, Mapping)
        ]
        # Every provider call this answer made, for its cost: the visual call and, on the chart
        # path, Atlas's calls and the chart recipe call.
        calls: list[ProviderCallEvidence] = []
        try:
            output = self.iris_visual_interpreter(
                request,
                conversation_context=context,
                previous_visual=dict(previous_visual) if previous_visual else None,
                interface_language=language,
                grammar=visual_grammar(),
            )
        except InsightsProviderUnavailable:
            raise
        except Exception as error:
            raise InsightsProviderUnavailable("Iris could not prepare this visual") from error
        finally:
            visual_call = provider_call("iris_visual", self.iris_visual_interpreter)
            if visual_call is not None:
                calls.append(visual_call)
        status = output.get("status")
        explanation = str(output.get("explanation") or "")
        message = str(output.get("message") or "").strip()
        if status == "needs_data":
            consulted = self.consult(request, actor_id=actor_id)
            calls.extend(consulted.pop("provider_calls", ()))
            return {
                "kind": "chart",
                **consulted,
                "visual_explanation": explanation,
                "provider_calls": calls,
            }
        if status != "ready":
            return {
                "kind": "text",
                "status": status,
                "message": message,
                "explanation": explanation,
                "provider_calls": calls,
            }
        try:
            spec = json.loads(output.get("visual_json") or "")
        except (TypeError, json.JSONDecodeError) as error:
            raise InsightsProviderUnavailable("Iris returned an unreadable visual") from error
        if isinstance(spec, dict):
            spec = {**spec, "origin": "iris"}
        checked = visual_spec.check(spec, lenient=True)
        if not checked.ok or checked.spec is None:
            raise InsightsProviderUnavailable(
                "Iris's visual cannot be drawn: " + "; ".join(checked.errors)
            )
        return {
            "kind": "visual",
            "spec": checked.spec,
            "message": message or checked.spec.get("title", ""),
            "explanation": explanation,
            "dropped": checked.dropped,
            "provider_calls": calls,
        }

    def present_existing_read(
        self,
        question: str,
        atlas_result: Mapping[str, Any],
        atlas_evidence: Sequence[Mapping[str, Any]],
        *,
        actor_id: str,
        interface_language: str | None = None,
    ) -> dict[str, Any]:
        """Present a chart using only columns and rows already returned by this READ.

        Iris may describe a recipe, but this thread path never executes that SQL. If the READ did
        not materialize the requested chart columns and values, the caller preserves the READ and
        reports the visualization as unavailable. Persistent Insights recipes keep their own
        existing query behavior through ``_run_widget``.
        """
        self.last_thread_iris_attempted = False
        self.last_thread_iris_completed = False
        if not isinstance(actor_id, str) or not actor_id.strip():
            raise InsightsError("A trusted request actor is required")
        question = question.strip()
        if not question or len(question) > _MAX_QUESTION_LENGTH:
            raise InsightsError("The visualization question is empty or too long")
        clock, _params = self._clock_values()
        evidence = _bounded_sql_evidence(atlas_evidence)
        if not evidence or any(item.get("sample_truncated") for item in evidence):
            raise InsightsProviderUnavailable("The READ produced no executed SQL rows for Iris")
        try:
            self.last_thread_iris_attempted = True
            proposal = self.iris_interpreter(
                question,
                atlas_result,
                evidence,
                self.context_index.sql_schema(),
                clock,
                **({"interface_language": interface_language} if interface_language else {}),
            )
            self.last_thread_iris_completed = True
        except Exception as error:
            raise InsightsProviderUnavailable(
                "Iris could not prepare this visualization"
            ) from error
        if proposal.get("status") != "ready":
            explanation = proposal.get("explanation")
            raise InsightsProviderUnavailable(
                explanation
                if isinstance(explanation, str) and explanation
                else "Iris could not form a reproducible visualization."
            )
        chart = proposal.get("chart")
        if isinstance(chart, Mapping):
            chart = _normalize_chart_roles(chart)
        if (
            isinstance(chart, Mapping)
            and chart.get("type") == "gantt"
            and not _gantt_has_date_range(chart)
        ):
            raise InsightsProviderUnavailable("Iris returned an incomplete Gantt date range")
        recipe_sql = proposal.get("sql")
        if (
            not isinstance(chart, Mapping)
            or not isinstance(recipe_sql, str)
            or not recipe_sql.strip()
        ):
            raise InsightsProviderUnavailable("Iris did not provide a reproducible chart recipe")
        candidates = []
        for item in evidence:
            evidence_columns = item.get("columns")
            evidence_rows = item.get("rows")
            if not isinstance(evidence_columns, list) or not isinstance(evidence_rows, list):
                continue
            if len(set(evidence_columns)) != len(evidence_columns):
                continue
            if chart.get("type") == "map":
                if all(column in evidence_columns for column in _chart_columns(chart)):
                    candidates.append(item)
            elif _chart_columns(chart) and all(
                column in evidence_columns for column in _chart_columns(chart)
            ):
                candidates.append(item)
        if not candidates:
            raise InsightsProviderUnavailable(
                "The READ evidence does not contain the columns needed by this visualization"
            )
        # Prefer the exact executed query Iris selected. Never execute a new recipe,
        # or choose between distinct compatible tables merely by their list order.
        exact = [item for item in candidates if item["sql"].strip() == recipe_sql.strip()]
        candidates = exact or candidates
        nonempty = [item for item in candidates if item["rows"]]
        if nonempty:
            candidates = nonempty
        selected = candidates[0]
        columns, chart_evidence = selected["columns"], selected["rows"]
        if any(
            item["columns"] != columns or item["rows"] != chart_evidence for item in candidates[1:]
        ):
            raise InsightsProviderUnavailable(
                "Several READ tables match the chart columns without a unique source"
            )
        if not chart_evidence:
            raise InsightsProviderUnavailable("The READ contains no rows to visualize")
        if chart.get("type") not in _SUPPORTED_CHART_TYPES:
            raise InsightsProviderUnavailable(
                "The requested chart format is unsupported by the renderer"
            )
        if (
            (chart.get("type") == "bar" and len(chart_evidence) > 12)
            or (chart.get("type") == "line" and len(chart_evidence) > 30)
            or (chart.get("type") == "kpi" and len(chart_evidence) != 1)
        ):
            raise InsightsProviderUnavailable(
                "The complete READ evidence exceeds this chart format's renderer limit"
            )
        omitted_map_rows = 0
        if chart.get("type") == "map":
            if chart.get("value_column") not in columns or chart.get("x_column") not in columns:
                raise InsightsProviderUnavailable(
                    "The READ evidence does not contain the map coordinate columns"
                )
            valid_rows = _normalize_map_rows(chart, columns, chart_evidence)
            omitted_map_rows = len(chart_evidence) - len(valid_rows)
            chart_evidence = valid_rows
            if not chart_evidence:
                raise InsightsProviderUnavailable(
                    "The READ contains no rows with usable coordinates and note references"
                )
        else:
            required = _chart_columns(chart)
            if not required or any(column not in columns for column in required):
                raise InsightsProviderUnavailable(
                    "The READ evidence does not contain the columns needed by this visualization"
                )
            if chart.get("type") == "gantt" and not _gantt_has_observed_range(
                chart, columns, chart_evidence
            ):
                raise InsightsProviderUnavailable(
                    "The READ rows contain no complete planned or actual Gantt date range"
                )
            if not _has_category_values(chart, columns, chart_evidence):
                raise InsightsProviderUnavailable(
                    "The READ rows contain missing category or series values for this visualization"
                )
            invalid_rows = any(
                not isinstance(row, list) or len(row) != len(columns) for row in chart_evidence
            )
            for measure in _chart_measure_columns(chart):
                idx = columns.index(measure)
                invalid_rows = invalid_rows or any(
                    not (
                        row[idx] is None
                        and (
                            measure == chart.get("occurrence_count_column")
                            or chart.get("type") == "heatmap"
                            or chart.get("type") == "stacked_bar"
                            or chart.get("type") == "scatter"
                            and measure == chart.get("area_column")
                        )
                    )
                    and (
                        not isinstance(row[idx], (int, float))
                        or isinstance(row[idx], bool)
                        or not math.isfinite(row[idx])
                    )
                    for row in chart_evidence
                )
            for cell_role in (
                "row_kind_column",
                "node_id_column",
                "source_id_column",
                "target_id_column",
                "start_date_column",
                "end_date_column",
                "actual_start_column",
                "actual_end_column",
            ):
                role = chart.get(cell_role)
                if role and role in columns:
                    idx = columns.index(role)
                    invalid_rows = invalid_rows or any(
                        cell is not None and not isinstance(cell, str)
                        for cell in (row[idx] for row in chart_evidence)
                    )
            if chart.get("type") in {"bubble", "treemap", "graph"}:
                for measure in _chart_measure_columns(chart):
                    idx = columns.index(measure)
                    invalid_rows = invalid_rows or any(
                        isinstance(row[idx], (int, float)) and row[idx] < 0
                        for row in chart_evidence
                    )
            if chart.get("type") == "scatter" and chart.get("area_column"):
                idx = columns.index(chart["area_column"])
                invalid_rows = invalid_rows or any(
                    isinstance(row[idx], (int, float)) and row[idx] < 0 for row in chart_evidence
                )
        if chart.get("type") != "map" and invalid_rows:
            raise InsightsProviderUnavailable(
                "The READ evidence does not contain the numeric values required by this visualization"
            )
        rendered = {
            "chart": dict(chart),
            "columns": list(columns),
            "rows": [list(row) for row in chart_evidence],
        }
        presentation = {
            "chart": dict(rendered["chart"]),
            "columns": list(rendered["columns"]),
            "rows": [list(row) for row in rendered["rows"]],
            "origin": "Atlas READ evidence",
            "scope": "rows materialized by this READ",
            "workspace": self.workspace_id,
            "observed_at": clock.get("timestamp") or f"{clock['date']}T{clock['time']}",
            "explanation": str(proposal.get("explanation", "")),
        }
        if chart.get("type") == "map" and omitted_map_rows:
            presentation["omitted_rows"] = omitted_map_rows
        if (
            len(json.dumps(presentation, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
            > _MAX_THREAD_CHART_BYTES
        ):
            raise InsightsProviderUnavailable(
                "The complete visualization exceeds the saved presentation size limit"
            )
        return presentation

    def preview_synthetic(
        self,
        question: str,
        table: Mapping[str, Any],
        *,
        chart_question: str,
        column_semantics: Sequence[Mapping[str, Any]] = (),
        note_names: Sequence[str] | None = None,
        identity_semantics: Mapping[str, Any] | None = None,
        interface_language: str | None = None,
    ) -> dict[str, Any]:
        """Ask the existing Iris adapter for a chart over a disposable synthetic SQLite file.

        This path never resolves the workspace index or actor store. The only data inserted into
        the temporary database is the explicit fictional sample prepared by Hefesto.
        """
        if (
            not isinstance(question, str)
            or not question.strip()
            or len(question) > _MAX_QUESTION_LENGTH
        ):
            raise InsightsError("Synthetic chart question is invalid")
        if (
            not isinstance(chart_question, str)
            or not chart_question.strip()
            or len(chart_question) > _MAX_QUESTION_LENGTH
        ):
            raise InsightsError("Synthetic chart question is invalid")
        columns = table.get("columns") if isinstance(table, Mapping) else None
        rows = table.get("rows") if isinstance(table, Mapping) else None
        if (
            not isinstance(columns, Sequence)
            or isinstance(columns, (str, bytes))
            or not 1 <= len(columns) <= 12
        ):
            raise InsightsError("Synthetic chart columns are invalid")
        if (
            not isinstance(rows, Sequence)
            or isinstance(rows, (str, bytes))
            or not 1 <= len(rows) <= 12
        ):
            raise InsightsError("Synthetic chart sample is invalid")
        semantic_by_id = {
            str(item["property_id"]): item
            for item in column_semantics
            if isinstance(item, Mapping) and isinstance(item.get("property_id"), str)
        }
        property_ids: list[str] = []
        sql_types: list[str] = []
        for column in columns:
            if not isinstance(column, Mapping) or not isinstance(column.get("property_id"), str):
                raise InsightsError("Synthetic chart column is invalid")
            property_ids.append(column["property_id"])
            semantic = semantic_by_id.get(column["property_id"], {})
            value_type = semantic.get("value_type", column.get("value_type", "string"))
            sql_types.append(
                {"integer": "INTEGER", "number": "REAL", "float": "REAL", "boolean": "INTEGER"}.get(
                    value_type, "TEXT"
                )
            )
        if len(set(property_ids)) != len(property_ids):
            raise InsightsError("Synthetic chart columns must have unique property IDs")
        iris_column_semantics = []
        for index, column in enumerate(columns):
            property_id = str(column["property_id"])
            semantic = semantic_by_id.get(property_id, {})
            value_type = column.get("value_type", "string")
            metadata = {
                "sql_alias": f"c_{index}",
                "property_id": property_id,
                "visible_name": semantic.get("visible_name", property_id),
                "meaning": semantic.get("meaning", ""),
                "definition": semantic.get("definition", ""),
                "value_type": value_type,
                "constraints": semantic.get("constraints", column.get("constraints", {})),
            }
            unit = semantic.get("unit", column.get("unit"))
            if isinstance(unit, str) and unit:
                metadata["unit"] = unit
            iris_column_semantics.append(metadata)
        normalized: list[tuple[Any, ...]] = []
        for row in rows:
            if not isinstance(row, Mapping) or set(row) != set(property_ids):
                raise InsightsError("Synthetic chart sample is invalid")
            values = tuple(row[key] for key in property_ids)
            if any(
                not isinstance(value, (str, int, float, bool))
                or isinstance(value, float)
                and not math.isfinite(value)
                for value in values
            ):
                raise InsightsError("Synthetic chart sample contains an unsupported value")
            normalized.append(values)
        if note_names is not None and (
            len(note_names) != len(normalized)
            or any(not isinstance(value, str) for value in note_names)
        ):
            raise InsightsError("Synthetic note identities are invalid")
        iris_column_semantics = list(iris_column_semantics)
        if note_names is not None:
            identity = dict(identity_semantics or {})
            iris_column_semantics.append(
                {
                    "sql_alias": "forge_note_name",
                    "metadata_field_id": identity.get("metadata_field_id", "name"),
                    "visible_name": "Note name",
                    "meaning": identity.get("meaning", ""),
                    "value_type": identity.get("value_type", "string"),
                    "constraints": identity.get("constraints", {}),
                    "provenance": identity.get("provenance", "NoteSchema.metadata_fields[name]"),
                }
            )

        # A Forge preview is fully isolated from the active workspace, including its clock.
        clock = {"date": "2026-01-01", "time": "12:00:00", "timezone": "UTC"}
        parameters = {
            "insights_today": clock["date"],
            "insights_now": f"{clock['date']}T{clock['time']}Z",
            "insights_timezone": clock["timezone"],
        }
        with tempfile.TemporaryDirectory(prefix="odyssey-forge-iris-") as temporary_root:
            index_path = Path(temporary_root) / "forge-example.sqlite3"
            aliases = [f"c_{index}" for index in range(len(columns))]
            declaration = ", ".join(
                f"{alias} {sql_type}" for alias, sql_type in zip(aliases, sql_types, strict=True)
            )
            if note_names is not None:
                declaration = f"forge_note_name TEXT, {declaration}"
            with sqlite3.connect(index_path) as connection:
                connection.execute(f"CREATE TABLE forge_example ({declaration})")
                placeholders = ",".join("?" for _ in range(len(aliases) + (note_names is not None)))
                if note_names is not None:
                    normalized = [
                        (note_name, *row)
                        for note_name, row in zip(note_names, normalized, strict=True)
                    ]
                connection.executemany(
                    f"INSERT INTO forge_example VALUES ({placeholders})", normalized
                )
            sql_schema_rows = query_readonly_sql(
                index_path,
                "SELECT name, sql FROM sqlite_schema WHERE type='table' AND name='forge_example'",
                row_limit=1,
            )["rows"]
            sql_schema = [{"name": item[0], "sql": item[1]} for item in sql_schema_rows]
            atlas_sql = "SELECT * FROM forge_example"
            atlas_output = query_readonly_sql(index_path, atlas_sql, parameters, row_limit=12)
            evidence = [
                {
                    "tool_name": "execute_sql",
                    "arguments": {"sql": atlas_sql},
                    "output": atlas_output,
                }
            ]
            bounded_evidence = _bounded_sql_evidence(evidence, source="forge_synthetic")
            if not bounded_evidence:
                raise InsightsProviderUnavailable(
                    "Synthetic SQL did not produce bounded Iris evidence."
                )
            try:
                with self._lock:
                    proposal = self.iris_interpreter(
                        chart_question,
                        None,
                        bounded_evidence,
                        sql_schema,
                        clock,
                        iris_column_semantics,
                        **(
                            {"interface_language": interface_language} if interface_language else {}
                        ),
                    )
            except Exception as error:
                raise InsightsProviderUnavailable(
                    "Iris could not prepare the synthetic chart."
                ) from error
            if proposal.get("status") != "ready":
                message = proposal.get("explanation")
                raise InsightsProviderUnavailable(
                    message
                    if isinstance(message, str) and message
                    else "Iris could not prepare this example."
                )
            chart = proposal.get("chart")
            if isinstance(chart, Mapping):
                chart = _normalize_chart_roles(chart)
            sql = proposal.get("sql")
            if (
                not isinstance(sql, str)
                or not sql.strip()
                or not isinstance(chart, Mapping)
                or chart.get("type") not in {"bar", "line", "donut", "kpi"}
            ):
                raise InsightsProviderUnavailable("Iris did not return a usable chart contract.")
            try:
                result = query_readonly_sql(
                    index_path, sql.strip(), parameters, row_limit=_MAX_CHART_ROWS
                )
            except (ContextIndexError, sqlite3.Error, TypeError, ValueError) as error:
                raise InsightsProviderUnavailable(
                    "Iris chart SQL could not run in the temporary database."
                ) from error
            columns = result["columns"]
            x_column = chart.get("x_column")
            value_column = chart.get("value_column")
            if value_column not in columns or (x_column and x_column not in columns):
                raise InsightsProviderUnavailable(
                    "Iris chart columns do not match its executed SQL."
                )
            values = [row[columns.index(value_column)] for row in result["rows"]]
            if any(
                not isinstance(value, (int, float)) or isinstance(value, bool) for value in values
            ):
                raise InsightsProviderUnavailable("Iris chart measure is not numeric.")
            return {
                "state": "ready" if result["rows"] else "empty",
                "synthetic": True,
                "label": "Synthetic example — not workspace data",
                "question": question,
                "chart_question": chart_question,
                "column_semantics": iris_column_semantics,
                "chart": dict(chart),
                "columns": columns,
                "rows": result["rows"],
                "explanation": str(proposal.get("explanation", "")),
            }

    @staticmethod
    def _find_widget(state: Mapping[str, Any], widget_id: str) -> dict[str, Any]:
        for widget in state["widgets"]:
            if widget.get("id") == widget_id:
                return widget
        raise InsightsError("Widget does not exist in this actor workspace")

    @staticmethod
    def _apply_layout(state: dict[str, Any], layouts: Sequence[Mapping[str, Any]]) -> None:
        if len(layouts) != len(state["widgets"]):
            raise InsightsError("Layout must include every current widget exactly once")
        by_id = {widget["id"]: widget for widget in state["widgets"]}
        seen: set[str] = set()
        for item in layouts:
            if not isinstance(item, Mapping) or set(item) != {"id", "order", "width", "height"}:
                raise InsightsError("Widget layout is invalid")
            identifier = item["id"]
            if identifier not in by_id or identifier in seen:
                raise InsightsError("Widget layout identity is invalid")
            order = item["order"]
            if not isinstance(order, int) or isinstance(order, bool) or order < 0:
                raise InsightsError("Widget order is invalid")
            if item["width"] not in {"compact", "normal", "wide"} or item["height"] not in {
                "normal",
                "tall",
            }:
                raise InsightsError("Widget size is invalid")
            by_id[identifier]["layout"] = {key: item[key] for key in ("order", "width", "height")}
            seen.add(identifier)

    def _load(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {
                "version": 1,
                "workspace": self.workspace_id,
                "widgets": [json.loads(json.dumps(item)) for item in _DEFAULTS],
            }
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise InsightsError("Saved Insights dashboard is unavailable") from error
        if (
            data.get("version") != 1
            or data.get("workspace") != self.workspace_id
            or not isinstance(data.get("widgets"), list)
        ):
            raise InsightsError("Saved Insights dashboard belongs to another workspace or version")
        return data

    @staticmethod
    def _save(path: Path, data: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(path.parent, 0o700)
        fd, temp_name = tempfile.mkstemp(prefix=".insights-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(data, handle, ensure_ascii=False, separators=(",", ":"))
                handle.flush()
                os.fsync(handle.fileno())
            os.chmod(temp_name, 0o600)
            os.replace(temp_name, path)
        except Exception:
            try:
                os.unlink(temp_name)
            except OSError:
                pass
            raise


def _structured_call(
    holder: Any, client_class: Any, payload: dict[str, Any], *, empty: str, unreadable: str
) -> Mapping[str, Any]:
    """One Structured Outputs call for either Iris mode: the same transport and evidence.

    Records on ``holder`` what each mode always recorded (request, raw response, usage,
    latency, error kind) so traces and costs read both modes alike; prompts, schemas and
    limits stay with each mode.
    """
    holder.last_request = payload
    holder.last_response = None
    holder.last_usage = None
    holder.last_error = None
    started = time.perf_counter()
    try:
        response = client_class(max_retries=0).responses.create(**payload)
    except Exception as error:
        holder.last_error = {
            "type": type(error).__name__,
            "code": getattr(error, "code", None),
            "status_code": getattr(error, "status_code", None),
        }
        raise
    finally:
        holder.last_latency_ms = (time.perf_counter() - started) * 1000
    holder.last_usage = normalize_provider_usage(response)
    text = getattr(response, "output_text", "")
    if not isinstance(text, str) or not text:
        raise InsightsProviderUnavailable(empty)
    holder.last_response = text
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise InsightsProviderUnavailable(unreadable) from error


def provider_call(name: str, interpreter: Any) -> ProviderCallEvidence | None:
    """The last call an Iris interpreter made, as the operational trace records calls."""
    request = getattr(interpreter, "last_request", None)
    usage = getattr(interpreter, "last_usage", None)
    error = getattr(interpreter, "last_error", None)
    if not isinstance(request, Mapping) and usage is None and error is None:
        return None
    return ProviderCallEvidence(
        name=name,
        outcome=OperationalOutcome.FAILED if error else OperationalOutcome.COMPLETED,
        duration_ms=getattr(interpreter, "last_latency_ms", None),
        model=request.get("model") if isinstance(request, Mapping) else None,
        usage=dict(usage) if isinstance(usage, Mapping) else None,
    )


class OpenAIInsightsIris:
    """One low-effort Structured Outputs call, made only for explicit widget creation/editing."""

    def __init__(self, *, max_request_bytes: int | None = None) -> None:
        self.last_usage: dict[str, int] | None = None
        self.last_request: dict[str, Any] | None = None
        self.last_response: str | None = None
        self.last_latency_ms: float | None = None
        self.last_error: dict[str, object] | None = None
        self.max_request_bytes = max_request_bytes

    def __call__(
        self,
        question: str,
        atlas_result: Mapping[str, Any] | None,
        evidence: Sequence[Mapping[str, Any]],
        schema: Sequence[Mapping[str, str]],
        clock: Mapping[str, str],
        column_semantics: Sequence[Mapping[str, Any]] | None = None,
        *,
        interface_language: str | None = None,
    ) -> Mapping[str, Any]:
        from openai import OpenAI

        prompt_root = Path(__file__).parent
        instructions = (prompt_root / "prompts/iris-insights.txt").read_text(encoding="utf-8")
        output_schema = json.loads(
            (prompt_root / "iris_insights_schema.json").read_text(encoding="utf-8")
        )
        synthetic = any(item.get("source") == "forge_synthetic" for item in evidence)
        input_data = {
            "question": question,
            "atlas_result": atlas_result,
            "sqlite_schema": list(schema),
            "sql_bindings_available": ["insights_today", "insights_now", "insights_timezone"],
        }
        if interface_language in {"es", "ca", "fr", "en"}:
            input_data["interface_language"] = interface_language
        if synthetic:
            input_data.update(
                {
                    "analysis_profile": "forge_synthetic",
                    "executed_sql_evidence": list(evidence),
                    "evidence_provenance": "Hefesto fictional sample; executed in temporary SQLite; Atlas not called",
                    "analysis_clock": dict(clock),
                    "clock_provenance": "fixed synthetic UTC clock",
                    "column_semantics": list(column_semantics or ()),
                }
            )
        else:
            # Keep the ordinary Atlas input shape byte-for-byte compatible with its current prompt.
            input_data["atlas_sql_evidence"] = list(evidence)
            input_data["workspace_clock"] = dict(clock)
        payload = {
            "model": os.environ.get("ODYSSEY_IRIS_MODEL", "gpt-6-luna"),
            "reasoning": {"effort": "low"},
            "store": False,
            "max_output_tokens": 1600,
            "instructions": instructions,
            "input": json.dumps(input_data, ensure_ascii=False, separators=(",", ":")),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "iris_insights_recipe",
                    "strict": True,
                    "schema": output_schema,
                }
            },
        }
        request_size = len(
            json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        )
        if self.max_request_bytes is not None and request_size > self.max_request_bytes:
            raise InsightsProviderUnavailable(
                "Iris request exceeds the configured request-size ceiling"
            )
        return _structured_call(
            self,
            OpenAI,
            payload,
            empty="Iris returned no structured chart recipe",
            unreadable="Iris returned an unreadable chart recipe",
        )


def visual_grammar() -> dict[str, Any]:
    """The drawable limits Core enforces, as Iris's visual mode receives them (one source)."""
    from odyssey_core import visual_spec

    return {
        "element_types": sorted(visual_spec.ELEMENT_TYPES),
        "control_kinds": ["slider", "toggle", "select", "buttons", "state"],
        "functions": sorted(visual_spec.FUNCTIONS),
        "max_controls": visual_spec.MAX_PARAMS,
        "max_derived": visual_spec.MAX_DERIVED,
        "max_elements": visual_spec.MAX_ELEMENTS,
        "max_group_depth": visual_spec.MAX_DEPTH,
        "max_expression_length": visual_spec.MAX_EXPR,
        "max_text_length": visual_spec.MAX_TEXT,
        "max_points": visual_spec.MAX_POINTS,
        "max_options": visual_spec.MAX_OPTIONS,
        "font_weights": list(visual_spec.FONT_WEIGHTS),
        "text_anchors": ["start", "middle", "end"],
    }


class OpenAIIrisVisual:
    """Iris in visual mode: one Structured Outputs call with its own instructions and schema."""

    def __init__(self) -> None:
        self.last_usage: dict[str, int] | None = None
        self.last_request: dict[str, Any] | None = None
        self.last_response: str | None = None
        self.last_latency_ms: float | None = None
        self.last_error: dict[str, object] | None = None

    def __call__(
        self,
        request: str,
        *,
        conversation_context: Sequence[Mapping[str, str]] = (),
        previous_visual: Mapping[str, Any] | None = None,
        interface_language: str | None = None,
        grammar: Mapping[str, Any],
    ) -> Mapping[str, Any]:
        from openai import OpenAI

        root = Path(__file__).parent
        input_data: dict[str, Any] = {
            "grammar": dict(grammar),
            "conversation_context": list(conversation_context),
        }
        if previous_visual:
            input_data["previous_visual"] = dict(previous_visual)
        if interface_language in {"es", "ca", "fr", "en"}:
            input_data["interface_language"] = interface_language
        input_data["request"] = request  # variable data last, after the stable part
        payload = {
            "model": os.environ.get("ODYSSEY_IRIS_MODEL", "gpt-6-luna"),
            "reasoning": {"effort": "low"},
            "store": False,
            "max_output_tokens": 9000,
            "instructions": (root / "prompts/iris-visual.txt").read_text(encoding="utf-8"),
            "input": json.dumps(input_data, ensure_ascii=False, separators=(",", ":")),
            "text": {
                "format": {
                    "type": "json_schema",
                    "name": "iris_visual",
                    "strict": True,
                    "schema": json.loads(
                        (root / "iris_visual_schema.json").read_text(encoding="utf-8")
                    ),
                }
            },
        }
        return _structured_call(
            self,
            OpenAI,
            payload,
            empty="Iris returned no visual",
            unreadable="Iris returned an unreadable visual",
        )


def _bounded_sql_evidence(
    evidence: Sequence[Mapping[str, Any]], *, source: str | None = None
) -> list[dict[str, Any]]:
    """Give Iris executed SQL and a bounded sample of actual rows, never runtime traces."""
    projected: list[dict[str, Any]] = []
    for item in evidence:
        if not isinstance(item, Mapping):
            continue
        arguments = item.get("arguments") if isinstance(item.get("arguments"), Mapping) else {}
        output = item.get("output") if isinstance(item.get("output"), Mapping) else {}
        # Atlas records executed SQL at the top level; Forge's synthetic evidence
        # uses the tool-arguments representation. Both carry actual result rows.
        sql = item.get("sql", arguments.get("sql"))
        columns = output.get("columns")
        rows = output.get("rows")
        if not isinstance(sql, str) or not isinstance(columns, list) or not isinstance(rows, list):
            continue
        item_projection = {
            "sql": sql,
            "columns": columns[:32],
            "rows": rows[:40],
            "actual_row_count": len(rows),
            "sample_truncated": len(rows) > 40,
        }
        if source is not None:
            item_projection["source"] = source
        projected.append(item_projection)
    return projected[-8:]
