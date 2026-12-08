"""Deterministic Insights widgets and the independent Iris chart stage."""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
from datetime import datetime
from hashlib import sha256
from pathlib import Path
from threading import RLock
from typing import Any, Callable, Mapping, Sequence
from uuid import uuid4

from odyssey_core.context import ContextIndex, ContextIndexError
from odyssey_core.identity_boundary import AuthenticatedActorContext, ExternalPrincipal
from odyssey_core.local_conversations import ConversationRootResolver

_MAX_CHART_ROWS = 200
_MAX_WIDGETS = 40
_MAX_QUESTION_LENGTH = 2048

_DEFAULTS: tuple[dict[str, Any], ...] = (
    {
        "id": "notes-created-30-days", "kind": "created_30_days", "question_key": "insights.q.created",
        "chart": {"type": "line", "title_key": "insights.createdTitle", "x_column": "day",
                  "value_column": "value", "series_column": None, "x_label_key": "insights.day",
                  "value_label_key": "insights.notes", "unit": ""},
        "layout": {"order": 0, "width": "wide", "height": "tall"},
    },
    {
        "id": "notes-by-type", "kind": "by_type", "question_key": "insights.q.types",
        "chart": {"type": "donut", "title_key": "insights.typesTitle", "x_column": "type",
                  "value_column": "value", "series_column": None, "x_label_key": "insights.type",
                  "value_label_key": "insights.notes", "unit": ""},
        "layout": {"order": 1, "width": "normal", "height": "normal"},
    },
    {
        "id": "most-referenced-notes", "kind": "most_referenced", "question_key": "insights.q.referenced",
        "chart": {"type": "bar", "title_key": "insights.referencedTitle", "x_column": "label",
                  "value_column": "value", "series_column": None, "x_label_key": "insights.note",
                  "value_label_key": "insights.references", "unit": ""},
        "layout": {"order": 2, "width": "normal", "height": "normal"},
    },
    {
        "id": "total-notes", "kind": "total", "question_key": "insights.q.total",
        "chart": {"type": "kpi", "title_key": "insights.totalTitle", "x_column": None,
                  "value_column": "value", "series_column": None, "x_label_key": "",
                  "value_label_key": "insights.notes", "unit": ""},
        "layout": {"order": 3, "width": "compact", "height": "normal"},
    },
)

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
        atlas_reader: Callable[[str, str, Mapping[str, str]], tuple[Mapping[str, Any], Sequence[Mapping[str, Any]]]],
        iris_interpreter: Callable[[str, Mapping[str, Any], Sequence[Mapping[str, Any]], Sequence[Mapping[str, str]], Mapping[str, str]], Mapping[str, Any]] | None = None,
        clock: Callable[[], Mapping[str, str]],
    ) -> None:
        self.context_index = context_index
        self.root_resolver = root_resolver
        self.atlas_reader = atlas_reader
        self.iris_interpreter = iris_interpreter or OpenAIInsightsIris()
        self.clock = clock
        self.workspace_id = sha256(str(context_index.path.resolve()).encode("utf-8")).hexdigest()[:20]
        self._lock = RLock()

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
            store_path = self.root_resolver.resolve(actor_id) / "insights" / f"{self.workspace_id}.json"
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
                widget, rendered = self._create(str(payload["question"]), actor_id, None)
                widget["layout"]["order"] = len(state["widgets"])
                state["widgets"].append(widget)
                self._save(store_path, state)
                rendered["layout"] = dict(widget["layout"])
                return {"widget": rendered, "explanation": widget.get("explanation", "")}
            if operation == "edit":
                if set(payload) != {"widget_id", "question"} or not isinstance(payload.get("widget_id"), str):
                    raise InsightsError("Edit request is invalid")
                current = self._find_widget(state, payload["widget_id"])
                replacement, rendered = self._create(str(payload["question"]), actor_id, current)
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

    def _dashboard(self, state: Mapping[str, Any]) -> dict[str, Any]:
        widgets = sorted(state["widgets"], key=lambda item: (item["layout"]["order"], item["id"]))
        return {"workspace": self.workspace_id, "widgets": [self._run_widget(widget) for widget in widgets]}

    def _run_widget(self, widget: Mapping[str, Any]) -> dict[str, Any]:
        question = widget.get("question")
        if question is None:
            question = widget["question_key"]
        try:
            _, params = self._clock_values()
            sql = _BUILTIN_SQL[widget["kind"]] if widget["kind"] in _BUILTIN_SQL else widget["recipe_sql"]
            result = self.context_index.query_sql(sql, params, row_limit=_MAX_CHART_ROWS)
            chart = dict(widget["chart"])
            columns = result["columns"]
            value_column = chart["value_column"]
            x_column = chart.get("x_column")
            if value_column not in columns or (x_column and x_column not in columns):
                raise InsightsError("Saved chart fields no longer match their query")
            values = [row[columns.index(value_column)] for row in result["rows"]]
            if any(not isinstance(value, (int, float)) or isinstance(value, bool) for value in values):
                raise InsightsError("Chart query returned a non-numeric measure")
            return {
                "id": widget["id"], "kind": widget["kind"], "question": question,
                "chart": chart, "layout": dict(widget["layout"]),
                "state": "ready" if result["rows"] else "empty",
                "columns": columns, "rows": result["rows"],
            }
        except (ContextIndexError, sqlite3.Error, KeyError, TypeError, ValueError, InsightsError):
            return {
                "id": widget["id"], "kind": widget["kind"], "question": question,
                "chart": dict(widget["chart"]), "layout": dict(widget["layout"]),
                "state": "error", "columns": [], "rows": [],
            }

    def _create(
        self, question: str, actor_id: str, current: Mapping[str, Any] | None
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        question = question.strip()
        if not question or len(question) > _MAX_QUESTION_LENGTH:
            raise InsightsError("The chart question is empty or too long")
        clock, _params = self._clock_values()
        try:
            atlas_result, raw_evidence = self.atlas_reader(question, actor_id, clock)
            evidence = _bounded_atlas_evidence(raw_evidence)
            if not any(item.get("sql") for item in evidence):
                raise InsightsProviderUnavailable("Atlas did not execute a reproducible SQL query")
            proposal = self.iris_interpreter(
                question, atlas_result, evidence, self.context_index.sql_schema(), clock
            )
        except InsightsProviderUnavailable:
            raise
        except Exception as error:
            raise InsightsProviderUnavailable("Atlas or Iris could not prepare this chart") from error
        if proposal.get("status") != "ready":
            explanation = proposal.get("explanation")
            raise InsightsProviderUnavailable(
                explanation if isinstance(explanation, str) and explanation else "Iris could not form a reproducible chart."
            )
        recipe_sql = proposal.get("sql")
        chart = proposal.get("chart")
        if not isinstance(recipe_sql, str) or not recipe_sql.strip() or not isinstance(chart, Mapping):
            raise InsightsProviderUnavailable("Iris did not provide a reproducible chart recipe")
        widget = {
            "id": current["id"] if current else f"insight-{uuid4().hex}",
            "kind": "custom", "question": question,
            "recipe_sql": recipe_sql.strip(), "chart": dict(chart),
            "layout": dict(current["layout"]) if current else {"order": 4, "width": "normal", "height": "normal"},
            "explanation": str(proposal.get("explanation", "")),
        }
        rendered = self._run_widget(widget)
        if rendered["state"] == "error":
            raise InsightsProviderUnavailable("The chart recipe could not be reproduced against current evidence")
        return widget, rendered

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
            if item["width"] not in {"compact", "normal", "wide"} or item["height"] not in {"normal", "tall"}:
                raise InsightsError("Widget size is invalid")
            by_id[identifier]["layout"] = {key: item[key] for key in ("order", "width", "height")}
            seen.add(identifier)

    def _load(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {"version": 1, "workspace": self.workspace_id, "widgets": [json.loads(json.dumps(item)) for item in _DEFAULTS]}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise InsightsError("Saved Insights dashboard is unavailable") from error
        if data.get("version") != 1 or data.get("workspace") != self.workspace_id or not isinstance(data.get("widgets"), list):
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


class OpenAIInsightsIris:
    """One low-effort Structured Outputs call, made only for explicit widget creation/editing."""

    def __init__(self) -> None:
        self.last_usage: dict[str, int] | None = None

    def __call__(
        self,
        question: str,
        atlas_result: Mapping[str, Any],
        evidence: Sequence[Mapping[str, Any]],
        schema: Sequence[Mapping[str, str]],
        clock: Mapping[str, str],
    ) -> Mapping[str, Any]:
        from openai import OpenAI

        prompt_root = Path(__file__).parent
        instructions = (prompt_root / "prompts/iris-insights.txt").read_text(encoding="utf-8")
        output_schema = json.loads((prompt_root / "iris_insights_schema.json").read_text(encoding="utf-8"))
        payload = {
            "model": os.environ.get("ODYSSEY_IRIS_MODEL", "gpt-5.6-luna"),
            "reasoning": {"effort": "low"}, "store": False, "max_output_tokens": 1600,
            "instructions": instructions,
            "input": json.dumps({
                "question": question, "atlas_result": atlas_result,
                "atlas_sql_evidence": list(evidence), "sqlite_schema": list(schema),
                "workspace_clock": dict(clock),
                "sql_bindings_available": ["insights_today", "insights_now", "insights_timezone"],
            }, ensure_ascii=False, separators=(",", ":")),
            "text": {"format": {"type": "json_schema", "name": "iris_insights_recipe", "strict": True, "schema": output_schema}},
        }
        response = OpenAI(max_retries=0).responses.create(**payload)
        usage = getattr(response, "usage", None)
        if usage is not None:
            self.last_usage = {
                name: int(getattr(usage, name, 0) or 0)
                for name in ("input_tokens", "output_tokens", "total_tokens")
            }
        text = getattr(response, "output_text", "")
        if not isinstance(text, str) or not text:
            raise InsightsProviderUnavailable("Iris returned no structured chart recipe")
        try:
            return json.loads(text)
        except json.JSONDecodeError as error:
            raise InsightsProviderUnavailable("Iris returned an unreadable chart recipe") from error


def _bounded_atlas_evidence(evidence: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Give Iris the executed SQL and a bounded sample of its actual result, never runtime traces."""
    projected: list[dict[str, Any]] = []
    for item in evidence:
        if not isinstance(item, Mapping):
            continue
        arguments = item.get("arguments") if isinstance(item.get("arguments"), Mapping) else {}
        output = item.get("output") if isinstance(item.get("output"), Mapping) else {}
        sql = arguments.get("sql")
        columns = output.get("columns")
        rows = output.get("rows")
        if not isinstance(sql, str) or not isinstance(columns, list) or not isinstance(rows, list):
            continue
        projected.append({
            "sql": sql,
            "columns": columns[:32],
            "rows": rows[:40],
            "actual_row_count": len(rows),
            "sample_truncated": len(rows) > 40,
        })
    return projected[-8:]
