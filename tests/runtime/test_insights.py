from __future__ import annotations

import json
import sqlite3
from collections.abc import Mapping, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from odyssey_core.context import ContextIndex, ContextIndexError
from odyssey_core.identity_boundary import AuthenticatedActorContext
from odyssey_core.local_conversations import ConversationRootResolver
from odyssey_runtime.insights import InsightsError, InsightsProviderUnavailable, InsightsService


class FakeIris:
    def __init__(self) -> None:
        self.calls: list[tuple[str, Mapping[str, Any], Sequence[Mapping[str, Any]]]] = []

    def __call__(self, question, atlas_result, evidence, schema, clock):
        self.calls.append((question, atlas_result, evidence))
        return {
            "status": "ready",
            "explanation": "La consulta agregada se puede repetir con la fuente actual.",
            "sql": "SELECT type, COUNT(*) AS value FROM notes GROUP BY type ORDER BY type",
            "chart": {
                "type": "bar",
                "title": "Notes per type",
                "x_column": "type",
                "value_column": "value",
                "series_column": None,
                "x_label": "Type",
                "value_label": "Notes",
                "unit": "",
            },
        }


def _index(path: Path) -> ContextIndex:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path) as db:
        db.executescript("""
            CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT NOT NULL);
            CREATE TABLE notes (id TEXT PRIMARY KEY, path TEXT, type TEXT, primary_name TEXT,
                source_hash TEXT, tags TEXT, embedding BLOB);
            CREATE TABLE note_projection (note_id TEXT PRIMARY KEY, created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL, aliases TEXT NOT NULL, lexical_text TEXT NOT NULL, body_text TEXT NOT NULL);
            CREATE TABLE note_links (source_id TEXT, target_id TEXT, target_text TEXT, label TEXT,
                occurrence_count INTEGER NOT NULL, context TEXT, PRIMARY KEY(source_id,target_id,target_text,label));
            CREATE TABLE properties (note_id TEXT, field TEXT, value TEXT, value_type TEXT);
        """)
        db.executemany(
            "INSERT INTO notes VALUES(?,?,?,?,?,?,?)",
            [
                ("p1", "people/ada.md", "person", "Ada", "a" * 64, "[]", b""),
                ("d1", "docs/guide.md", "document", "Guide", "b" * 64, "[]", b""),
                ("c1", "calendar/2026-12-08.md", "calendar_day", "2026-12-08", "c" * 64, "[]", b""),
            ],
        )
        db.executemany(
            "INSERT INTO note_projection VALUES(?,?,?,?,?,?)",
            [
                ("p1", "2026-12-08T12:00:00.000000Z", "2026-12-08T12:00:00.000000Z", "[]", "", ""),
                ("d1", "2026-12-04T12:00:00.000000Z", "2026-12-04T12:00:00.000000Z", "[]", "", ""),
                ("c1", "2026-11-07T12:00:00.000000Z", "2026-11-07T12:00:00.000000Z", "[]", "", ""),
            ],
        )
        db.executemany(
            "INSERT INTO note_links VALUES(?,?,?,?,?,?)",
            [
                ("p1", "d1", "Guide", "guide", 3, ""),
                ("c1", "d1", "Guide", "guide", 1, ""),
            ],
        )
    return ContextIndex(path)


def _service(tmp_path: Path, *, iris=None, atlas=None, today="2026-12-08"):
    index = _index(tmp_path / "context.sqlite3")
    root = ConversationRootResolver(tmp_path / "state")
    iris_impl = iris or FakeIris()
    atlas_impl = atlas or (
        lambda question, actor, clock: (
            {
                "status": "resolved",
                "answer": "La tabla por tipo se puede agregar con SQL.",
                "explanation": "Consulta ejecutada.",
            },
            (
                {
                    "tool_name": "execute_sql",
                    "arguments": {"sql": "SELECT type, COUNT(*) AS value FROM notes GROUP BY type"},
                    "output": {
                        "columns": ["type", "value"],
                        "rows": [["person", 1], ["document", 1], ["calendar_day", 1]],
                    },
                },
            ),
        )
    )
    service = InsightsService(
        context_index=index,
        root_resolver=root,
        atlas_reader=atlas_impl,
        iris_interpreter=iris_impl,
        clock=lambda: {
            "date": today,
            "time": "12:00:00",
            "timezone": "Europe/Paris",
            "timestamp": f"{today}T12:00:00+01:00",
        },
    )
    return service, iris_impl, index


@pytest.mark.parametrize("atlas_native", [True, False])
def test_thread_visualization_uses_only_materialized_read_rows_and_does_not_save_widget(
    tmp_path: Path,
    atlas_native: bool,
):
    def unexpected_atlas(*_args):
        raise AssertionError("the thread presentation must not open another Atlas search")

    service, iris, index = _service(tmp_path, atlas=unexpected_atlas)
    evidence = [
        {
            "tool_name": "execute_sql",
            "arguments": {
                "sql": "SELECT type, COUNT(*) AS value FROM notes WHERE type = 'document' GROUP BY type"
            },
            "output": {"columns": ["type", "value"], "rows": [["document", 1]]},
        }
    ]

    if atlas_native:
        evidence[0]["sql"] = evidence[0].pop("arguments")["sql"]
        evidence[0]["tool_output"] = evidence[0]["output"]
        evidence[0]["call_id"] = "synthetic-sql-call"

    chart = service.present_existing_read(
        "Show the distribution by note type",
        {"status": "resolved", "answer": "Three types were retrieved."},
        evidence,
        actor_id="trusted-test-actor",
    )

    assert chart["chart"]["type"] == "bar"
    assert chart["columns"] == ["type", "value"]
    assert chart["rows"] == [["document", 1]]
    assert chart["origin"] == "Atlas READ evidence"
    assert chart["scope"] == "rows materialized by this READ"
    assert chart["observed_at"] == "2026-12-08T12:00:00+01:00"
    assert len(iris.calls) == 1
    assert iris.calls[0][2][0]["rows"] == evidence[0]["output"]["rows"]
    assert index.query_sql("SELECT COUNT(*) FROM notes")["rows"] == [[3]]
    assert not list((tmp_path / "state").rglob("*.json"))


@pytest.mark.parametrize(
    ("chart", "columns", "rows"),
    [
        (
            {
                "type": "graph",
                "title": "Relations",
                "row_kind_column": "kind",
                "node_id_column": "node_id",
                "node_label_column": "node",
                "node_type_column": "type",
                "source_id_column": "source_id",
                "source_label_column": "source",
                "source_type_column": "source_type",
                "target_id_column": "target_id",
                "target_label_column": "target",
                "target_type_column": "target_type",
                "edge_label_column": "link_label",
                "occurrence_count_column": "occurrences",
                "note_id_column": None,
                "series_column": None,
            },
            [
                "kind",
                "node_id",
                "node",
                "type",
                "source_id",
                "source",
                "source_type",
                "target_id",
                "target",
                "target_type",
                "link_label",
                "occurrences",
            ],
            [
                [
                    "edge",
                    None,
                    None,
                    None,
                    "p1",
                    "Ada",
                    "person",
                    "d1",
                    "Guide",
                    "document",
                    "ref",
                    2,
                ],
                [
                    "node",
                    "c1",
                    "2026-11-07",
                    "calendar_day",
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                ],
            ],
        ),
        (
            {
                "type": "heatmap",
                "title": "Days",
                "mode": "calendar",
                "x_column": "day",
                "value_column": "count",
                "series_column": None,
            },
            ["day", "count"],
            [["2026-12-01", 0], ["2026-12-03", 2]],
        ),
        (
            {
                "type": "timeline",
                "title": "Events",
                "x_column": "date",
                "label_column": "event",
                "note_id_column": "id",
                "series_column": None,
            },
            ["date", "event", "id"],
            [["2026-12", "Partial date", None], ["2026-12-03", "Full date", "d1"]],
        ),
    ],
)
def test_thread_new_formats_use_only_materialized_rows(tmp_path: Path, chart, columns, rows):
    class SelectedIris(FakeIris):
        def __call__(self, question, atlas_result, evidence, schema, clock):
            return {
                "status": "ready",
                "explanation": "Columns are present in READ evidence.",
                "sql": "SELECT selected_table",
                "chart": chart,
            }

    service, _iris, _index_obj = _service(
        tmp_path,
        iris=SelectedIris(),
        atlas=lambda *_: (_ for _ in ()).throw(AssertionError("no second Atlas call")),
    )
    result = service.present_existing_read(
        "Show this visualization",
        {"answer": "READ remains available"},
        [
            {
                "arguments": {"sql": "SELECT selected_table"},
                "output": {"columns": columns, "rows": rows},
            }
        ],
        actor_id="actor",
    )
    assert result["chart"] == chart
    assert result["columns"] == columns
    assert result["rows"] == rows
    assert result["origin"] == "Atlas READ evidence"


def test_thread_graph_reports_missing_materialized_roles_without_failing_read(tmp_path: Path):
    class GraphIris(FakeIris):
        def __call__(self, *_args):
            return {
                "status": "ready",
                "explanation": "The graph roles are absent.",
                "sql": "SELECT * FROM notes",
                "chart": {
                    "type": "graph",
                    "title": "Links",
                    "row_kind_column": "kind",
                    "node_id_column": "node_id",
                    "node_label_column": "name",
                    "node_type_column": "type",
                    "source_id_column": "source",
                    "source_label_column": "source_name",
                    "source_type_column": "source_type",
                    "target_id_column": "target",
                    "target_label_column": "target_name",
                    "target_type_column": "target_type",
                    "edge_label_column": "label",
                    "occurrence_count_column": "count",
                },
            }

    service, _iris, index_obj = _service(tmp_path, iris=GraphIris())
    with pytest.raises(InsightsProviderUnavailable, match="columns needed"):
        service.present_existing_read(
            "Show my note links",
            {"answer": "Preserved READ"},
            [
                {
                    "arguments": {"sql": "SELECT id FROM notes"},
                    "output": {"columns": ["id"], "rows": [["p1"]]},
                }
            ],
            actor_id="actor",
        )


def test_saved_graph_recipe_reloads_with_real_note_link_rows(tmp_path: Path):
    graph_sql = """
        SELECT 'node' AS kind, n.id AS node_id, n.primary_name AS node_label, n.type AS node_type,
               NULL AS source_id, NULL AS source_label, NULL AS source_type,
               NULL AS target_id, NULL AS target_label, NULL AS target_type,
               NULL AS edge_label, NULL AS occurrences
        FROM notes n
        UNION ALL
        SELECT 'edge', NULL, NULL, NULL, source.id, source.primary_name, source.type,
               target.id, target.primary_name, target.type, l.label, l.occurrence_count
        FROM note_links l JOIN notes source ON source.id=l.source_id JOIN notes target ON target.id=l.target_id
        ORDER BY kind, node_id, source_id, target_id
    """

    class GraphIris(FakeIris):
        def __call__(self, *_args):
            return {
                "status": "ready",
                "explanation": "Directed note links from the index.",
                "sql": graph_sql,
                "chart": {
                    "type": "graph",
                    "title": "Note relations",
                    "mode": None,
                    "x_column": None,
                    "y_column": None,
                    "value_column": None,
                    "series_column": None,
                    "x_measure_column": None,
                    "y_measure_column": None,
                    "area_column": None,
                    "x_label": "",
                    "y_label": "",
                    "value_label": "",
                    "unit": "",
                    "latitude_column": None,
                    "longitude_column": None,
                    "note_id_column": None,
                    "label_column": None,
                    "row_kind_column": "kind",
                    "node_id_column": "node_id",
                    "node_label_column": "node_label",
                    "node_type_column": "node_type",
                    "source_id_column": "source_id",
                    "source_label_column": "source_label",
                    "source_type_column": "source_type",
                    "target_id_column": "target_id",
                    "target_label_column": "target_label",
                    "target_type_column": "target_type",
                    "edge_label_column": "edge_label",
                    "occurrence_count_column": "occurrences",
                    "start_date_column": None,
                    "end_date_column": None,
                    "dependency_column": None,
                },
            }

    service, _iris, index_obj = _service(tmp_path, iris=GraphIris())
    actor = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    created = service.handle("create", {"question": "Show my actual note links"}, actor)["widget"]
    assert created["chart"]["type"] == "graph"
    assert len(created["rows"]) == 5
    reloaded_service = InsightsService(
        context_index=index_obj,
        root_resolver=service.root_resolver,
        atlas_reader=service.atlas_reader,
        iris_interpreter=GraphIris(),
        clock=service.clock,
    )
    board = reloaded_service.handle("dashboard", {}, actor)
    graph = next(widget for widget in board["widgets"] if widget["kind"] == "custom")
    assert graph["chart"]["type"] == "graph"
    assert len(graph["rows"]) == 5
    assert any(row[0] == "edge" and row[10] == "guide" and row[11] == 3 for row in graph["rows"])


def test_gantt_recipe_keeps_planned_actual_and_missing_dates_on_reload(tmp_path: Path):
    gantt_sql = """
        SELECT n.id AS task_id, n.primary_name AS task,
          MAX(CASE WHEN p.field='planned_start_at' THEN p.value END) AS planned_start,
          MAX(CASE WHEN p.field='planned_end_at' THEN p.value END) AS planned_end,
          MAX(CASE WHEN p.field='actual_start_at' THEN p.value END) AS actual_start,
          MAX(CASE WHEN p.field='actual_end_at' THEN p.value END) AS actual_end,
          MAX(CASE WHEN p.field='depends_on' THEN p.value END) AS depends_on
        FROM notes n LEFT JOIN properties p ON p.note_id=n.id
        GROUP BY n.id, n.primary_name ORDER BY n.id
    """

    class GanttIris(FakeIris):
        def __call__(self, *_args):
            return {
                "status": "ready",
                "explanation": "Planned and actual dates are read from task properties.",
                "sql": gantt_sql,
                "chart": {
                    "type": "gantt",
                    "title": "Task schedule",
                    "x_column": "task",
                    "start_date_column": "planned_start",
                    "end_date_column": "planned_end",
                    "actual_start_column": "actual_start",
                    "actual_end_column": "actual_end",
                    "note_id_column": "task_id",
                    "dependency_column": "depends_on",
                    "value_label": "Planned",
                    "y_label": "Actual",
                },
            }

    service, _iris, index_obj = _service(tmp_path, iris=GanttIris())
    with sqlite3.connect(index_obj.path) as db:
        db.executemany(
            "INSERT INTO properties VALUES(?,?,?,?)",
            [
                ("p1", "planned_start_at", "2026-12-01", "date"),
                ("p1", "planned_end_at", "2026-12-10", "date"),
                ("p1", "actual_start_at", "2026-12-02", "date"),
                ("p1", "actual_end_at", "2026-12-12", "date"),
                ("d1", "planned_start_at", "2026-12-08", "date"),
                ("d1", "planned_end_at", "2026-12-16", "date"),
                ("d1", "depends_on", "p1", "note"),
            ],
        )
    actor = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    created = service.handle("create", {"question": "Show project schedule"}, actor)["widget"]
    assert created["chart"]["type"] == "gantt"
    assert len(created["rows"]) == 3
    dependency_row = next(row for row in created["rows"] if row[0] == "d1")
    assert dependency_row[6] == "p1" and dependency_row[4] is None
    reloaded = InsightsService(
        context_index=index_obj,
        root_resolver=service.root_resolver,
        atlas_reader=service.atlas_reader,
        iris_interpreter=GanttIris(),
        clock=service.clock,
    ).handle("dashboard", {}, actor)
    gantt = next(widget for widget in reloaded["widgets"] if widget["kind"] == "custom")
    assert gantt["rows"] == created["rows"]


def test_thread_gantt_without_any_complete_range_remains_unavailable(tmp_path: Path):
    query = "SELECT task_id, task, planned_start, planned_end FROM tasks"

    class GanttIris(FakeIris):
        def __call__(self, *_args):
            return {
                "status": "ready",
                "explanation": "No complete task range was observed.",
                "sql": query,
                "chart": {
                    "type": "gantt",
                    "title": "Schedule",
                    "x_column": "task",
                    "start_date_column": "planned_start",
                    "end_date_column": "planned_end",
                },
            }

    service, _iris, _index_obj = _service(tmp_path, iris=GanttIris())
    with pytest.raises(InsightsProviderUnavailable, match="no complete planned or actual Gantt"):
        service.present_existing_read(
            "Show schedule",
            {"answer": "Two tasks were found."},
            [
                {
                    "arguments": {"sql": query},
                    "output": {
                        "columns": ["task_id", "task", "planned_start", "planned_end"],
                        "rows": [["t1", "Task", None, None]],
                    },
                }
            ],
            actor_id="actor",
        )


def test_distribution_and_comparison_recipes_execute_and_reload_from_synthetic_index(
    tmp_path: Path,
):
    service, _iris, index_obj = _service(tmp_path)
    with sqlite3.connect(index_obj.path) as db:
        db.executemany(
            "INSERT INTO properties VALUES(?,?,?,?)",
            [
                ("p1", "stack-a", "5", "increase"),
                ("p1", "stack-a", "-2", "decrease"),
                ("d1", "stack-b", "0", "increase"),
                ("d1", "stack-b", None, "decrease"),
                ("p1", "metric_x", "-4", "number"),
                ("p1", "metric_y", "-2", "number"),
                ("p1", "metric_area", "16", "number"),
                ("d1", "metric_x", "0", "number"),
                ("d1", "metric_y", "0", "number"),
                ("d1", "metric_area", "0", "number"),
                ("c1", "metric_x", "3", "number"),
                ("c1", "metric_y", "5", "number"),
                ("c1", "metric_area", "25", "number"),
            ],
        )

    cases = {
        "bubble": (
            "SELECT type AS category, COUNT(*) AS amount FROM notes GROUP BY type ORDER BY type",
            {"type": "bubble", "x_column": "category", "value_column": "amount"},
        ),
        "treemap": (
            "SELECT type AS category, COUNT(*) AS amount FROM notes GROUP BY type ORDER BY type",
            {"type": "treemap", "x_column": "category", "value_column": "amount"},
        ),
        "stacked_bar": (
            "SELECT field AS category, value_type AS series, CAST(value AS REAL) AS amount FROM properties WHERE field LIKE 'stack-%' ORDER BY field, value_type",
            {
                "type": "stacked_bar",
                "x_column": "category",
                "series_column": "series",
                "value_column": "amount",
            },
        ),
        "scatter": (
            "SELECT n.id AS note_id, n.type AS series, CAST(x.value AS REAL) AS x, CAST(y.value AS REAL) AS y, CAST(a.value AS REAL) AS area FROM notes n JOIN properties x ON x.note_id=n.id AND x.field='metric_x' JOIN properties y ON y.note_id=n.id AND y.field='metric_y' JOIN properties a ON a.note_id=n.id AND a.field='metric_area' ORDER BY n.id",
            {
                "type": "scatter",
                "x_measure_column": "x",
                "y_measure_column": "y",
                "area_column": "area",
                "series_column": "series",
                "note_id_column": "note_id",
            },
        ),
    }

    for kind, (query, roles) in cases.items():

        class FormatIris(FakeIris):
            def __call__(self, *_args, kind=kind, query=query, roles=roles):
                return {
                    "status": "ready",
                    "explanation": f"Observed {kind} values.",
                    "sql": query,
                    "chart": {
                        "title": kind,
                        "x_label": "X",
                        "y_label": "Y",
                        "value_label": "Count",
                        "unit": "",
                        **roles,
                    },
                }

        service.iris_interpreter = FormatIris()
        created = service.handle(
            "create",
            {"question": f"Show {kind}"},
            AuthenticatedActorContext("11111111-1111-4111-8111-111111111111"),
        )["widget"]
        assert created["chart"]["type"] == kind and created["state"] == "ready"
        if kind == "stacked_bar":
            assert {row[2] for row in created["rows"]} >= {5.0, -2.0, 0.0, None}
        if kind == "scatter":
            assert any(row[2] < 0 for row in created["rows"]) and any(
                row[2] == 0 for row in created["rows"]
            )

    board = service.handle(
        "dashboard", {}, AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    )
    loaded = [widget for widget in board["widgets"] if widget["kind"] == "custom"]
    assert {widget["chart"]["type"] for widget in loaded} == set(cases)
    assert all(widget["state"] == "ready" for widget in loaded)


def test_thread_visualization_binds_to_selected_read_table_not_first_matching_columns(
    tmp_path: Path,
):
    service, iris, _index_obj = _service(tmp_path)
    selected_sql = "SELECT type, COUNT(*) AS value FROM notes GROUP BY type ORDER BY type"
    evidence = [
        {
            "arguments": {"sql": "SELECT type, value FROM earlier_search"},
            "output": {"columns": ["type", "value"], "rows": [["person", 1]]},
        },
        {
            "arguments": {"sql": selected_sql},
            "output": {"columns": ["type", "value"], "rows": [["person", 1], ["document", 2]]},
        },
    ]
    chart = service.present_existing_read(
        "Show the selected counts", {}, evidence, actor_id="actor"
    )
    assert chart["rows"] == evidence[1]["output"]["rows"]
    evidence[1]["arguments"]["sql"] = "SELECT type, value FROM later_search"
    with pytest.raises(InsightsProviderUnavailable, match="without a unique source"):
        service.present_existing_read("Show the selected counts", {}, evidence, actor_id="actor")


@pytest.mark.parametrize(
    "question",
    ["Muestra mis lugares guardados en un mapa", "Montre mes lieux enregistrés sur une carte"],
)
def test_thread_map_uses_only_read_coordinates_and_note_ids(tmp_path: Path, question: str):
    class MapIris(FakeIris):
        def __call__(self, *_args):
            self.calls.append((_args[0], _args[1], _args[2]))
            return {
                "status": "ready",
                "explanation": "The READ returned two locations with approximate coordinates.",
                "sql": "SELECT id AS note_id, primary_name AS label, CAST(lat.value AS REAL) AS latitude, CAST(lon.value AS REAL) AS longitude FROM notes JOIN properties AS lat ON lat.note_id = notes.id AND lat.field = 'latitude' JOIN properties AS lon ON lon.note_id = notes.id AND lon.field = 'longitude' WHERE type = 'location'",
                "chart": {
                    "type": "map",
                    "title": "Locations",
                    "x_column": "longitude",
                    "value_column": "latitude",
                    "series_column": None,
                    "x_label": "",
                    "value_label": "",
                    "unit": "",
                    "latitude_column": "latitude",
                    "longitude_column": "longitude",
                    "note_id_column": "note_id",
                    "label_column": "label",
                },
            }

    iris = MapIris()
    service, _iris, _index_obj = _service(tmp_path, iris=iris)
    evidence = [
        {
            "arguments": {
                "sql": "SELECT id AS note_id, primary_name AS label, 43.611 AS latitude, 1.499 AS longitude FROM notes WHERE type = 'location'"
            },
            "output": {
                "columns": ["note_id", "label", "latitude", "longitude"],
                "rows": [
                    ["balma-id", "Balma", "43.611", "1.499"],
                    ["lyon-id", "Lyon", 45.764, 4.835],
                    ["place-without-coordinates", "Unlocated", None, None],
                ],
            },
        },
        {
            "arguments": {
                "sql": "SELECT id AS note_id, primary_name AS label, latitude, longitude FROM notes WHERE type = 'location' AND 0"
            },
            "output": {
                "columns": ["note_id", "label", "latitude", "longitude"],
                "rows": [],
            },
        },
    ]
    result = service.present_existing_read(question, {}, evidence, actor_id="actor")
    assert result["chart"]["type"] == "map"
    assert result["rows"] == [
        ["balma-id", "Balma", 43.611, 1.499],
        ["lyon-id", "Lyon", 45.764, 4.835],
    ]
    assert evidence[0]["output"]["rows"][0][2:] == ["43.611", "1.499"]
    assert result["omitted_rows"] == 1
    assert result["origin"] == "Atlas READ evidence"
    assert iris.calls[0][0] == question


@pytest.mark.parametrize(
    "latitude,longitude,note_id", [(91, 1, "place"), (43, 181, "place"), (43, 1, "")]
)
def test_thread_map_does_not_present_invalid_coordinates_or_missing_note_identity(
    tmp_path: Path,
    latitude: float,
    longitude: float,
    note_id: str,
):
    class MapIris(FakeIris):
        def __call__(self, *_args):
            return {
                "status": "ready",
                "explanation": "Map proposal.",
                "sql": "SELECT note_id, label, latitude, longitude FROM locations",
                "chart": {
                    "type": "map",
                    "title": "Locations",
                    "x_column": "longitude",
                    "value_column": "latitude",
                    "series_column": None,
                    "x_label": "",
                    "value_label": "",
                    "unit": "",
                    "latitude_column": "latitude",
                    "longitude_column": "longitude",
                    "note_id_column": "note_id",
                    "label_column": "label",
                },
            }

    service, _iris, _index_obj = _service(tmp_path, iris=MapIris())
    evidence = [
        {
            "arguments": {"sql": "SELECT note_id, label, latitude, longitude FROM locations"},
            "output": {
                "columns": ["note_id", "label", "latitude", "longitude"],
                "rows": [[note_id, "Place", latitude, longitude]],
            },
        }
    ]
    with pytest.raises(InsightsProviderUnavailable, match="no rows with usable coordinates"):
        service.present_existing_read("Show locations on a map", {}, evidence, actor_id="actor")


def test_thread_visualization_does_not_call_iris_without_sql_evidence(tmp_path: Path):
    service, iris, _index_obj = _service(tmp_path)
    with pytest.raises(InsightsProviderUnavailable, match="no executed SQL rows"):
        service.present_existing_read("Show this", {"answer": "Observed"}, [], actor_id="actor")
    assert not iris.calls


def test_thread_visualization_does_not_call_iris_for_incomplete_or_truncated_read_evidence(
    tmp_path: Path,
):
    service, iris, _index_obj = _service(tmp_path)
    with pytest.raises(InsightsProviderUnavailable, match="does not contain the columns"):
        service.present_existing_read(
            "Show values by type",
            {"answer": "Observed"},
            [
                {
                    "arguments": {"sql": "SELECT id FROM notes"},
                    "output": {"columns": ["id"], "rows": [["d1"]]},
                }
            ],
            actor_id="actor",
        )
    assert len(iris.calls) == 1
    with pytest.raises(InsightsProviderUnavailable, match="no executed SQL rows"):
        service.present_existing_read(
            "Show values by type",
            {"answer": "Observed"},
            [
                {
                    "arguments": {"sql": "SELECT type, value FROM notes"},
                    "output": {
                        "columns": ["type", "value"],
                        "rows": [["document", 1] for _ in range(41)],
                    },
                }
            ],
            actor_id="actor",
        )
    assert len(iris.calls) == 1


def test_thread_visualization_explains_renderer_limit_without_truncating(tmp_path: Path):
    class TooManyBars(FakeIris):
        def __call__(self, *_args):
            return {
                "status": "ready",
                "explanation": "There are thirteen categories.",
                "sql": "SELECT type AS label, 1 AS value FROM notes UNION ALL SELECT 'a',1 UNION ALL SELECT 'b',1 UNION ALL SELECT 'c',1 UNION ALL SELECT 'd',1 UNION ALL SELECT 'e',1 UNION ALL SELECT 'f',1 UNION ALL SELECT 'g',1 UNION ALL SELECT 'h',1 UNION ALL SELECT 'i',1 UNION ALL SELECT 'j',1",
                "chart": {
                    "type": "bar",
                    "title": "Categories",
                    "x_column": "label",
                    "value_column": "value",
                    "series_column": None,
                    "x_label": "Type",
                    "value_label": "Count",
                    "unit": "",
                },
            }

    service, _iris, _index_obj = _service(tmp_path, iris=TooManyBars())
    with pytest.raises(
        InsightsProviderUnavailable, match="exceeds this chart format's renderer limit"
    ):
        service.present_existing_read(
            "Show category counts",
            {"answer": "Observed"},
            [
                {
                    "tool_name": "execute_sql",
                    "arguments": {"sql": "SELECT 1"},
                    "output": {
                        "columns": ["label", "value"],
                        "rows": [[str(index), 1] for index in range(13)],
                    },
                }
            ],
            actor_id="actor",
        )


def _dashboard(service: InsightsService, actor="11111111-1111-4111-8111-111111111111"):
    return service.handle("dashboard", {}, AuthenticatedActorContext(actor))


def test_default_widgets_are_reproducible_and_include_zero_days(tmp_path: Path):
    service, _iris, _index_obj = _service(tmp_path)
    result = _dashboard(service)
    widgets = {widget["kind"]: widget for widget in result["widgets"]}
    assert len(result["widgets"]) == 4
    assert widgets["total"]["rows"] == [[3]]
    assert widgets["created_30_days"]["state"] == "ready"
    assert len(widgets["created_30_days"]["rows"]) == 30
    assert widgets["created_30_days"]["rows"][-1] == ["2026-12-08", 1]
    assert sum(row[1] for row in widgets["created_30_days"]["rows"]) == 2
    assert widgets["by_type"]["state"] == "ready"
    assert widgets["most_referenced"]["rows"][0][1:] == ["Guide", 4]
    assert widgets["total"]["question"] == "insights.q.total"


def test_refresh_recalculates_from_index_and_clock_without_iris(tmp_path: Path):
    service, iris, index = _service(tmp_path)
    _dashboard(service)
    assert not iris.calls
    with sqlite3.connect(index.path) as db:
        db.execute(
            "INSERT INTO notes VALUES(?,?,?,?,?,?,?)",
            ("p2", "people/eve.md", "person", "Eve", "d" * 64, "[]", b""),
        )
        db.execute(
            "INSERT INTO note_projection VALUES(?,?,?,?,?,?)",
            ("p2", "2026-12-08T15:00:00.000000Z", "2026-12-08T15:00:00.000000Z", "[]", "", ""),
        )
    service.clock = lambda: {
        "date": "2026-12-09",
        "time": "09:00:00",
        "timezone": "Europe/Paris",
        "timestamp": "2026-12-09T09:00:00+01:00",
    }
    second = _dashboard(service)
    widgets = {widget["kind"]: widget for widget in second["widgets"]}
    assert widgets["total"]["rows"] == [[4]]
    assert widgets["created_30_days"]["rows"][0][0] == "2026-11-10"
    assert widgets["created_30_days"]["rows"][-1] == ["2026-12-09", 0]
    assert not iris.calls


def test_widget_crud_layout_and_persistence_are_actor_scoped(tmp_path: Path):
    service, iris, _index_obj = _service(tmp_path)
    actor = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    created = service.handle("create", {"question": "Show my notes per type"}, actor)
    widget = created["widget"]
    assert widget["state"] == "ready"
    assert widget["rows"]
    assert iris.calls[0][0] == "Show my notes per type"
    assert iris.calls[0][2][0]["sql"].startswith("SELECT type")
    all_widgets = _dashboard(service, "11111111-1111-4111-8111-111111111111")["widgets"]
    custom = next(item for item in all_widgets if item["kind"] == "custom")
    assert custom["question"] == "Show my notes per type"
    layouts = [
        {
            "id": item["id"],
            "order": position,
            "width": "wide" if item["id"] == widget["id"] else "normal",
            "height": "tall",
        }
        for position, item in enumerate(all_widgets)
    ]
    assert service.handle("layout", {"widgets": layouts}, actor) == {"saved": True}
    edited = service.handle(
        "edit", {"widget_id": widget["id"], "question": "Show notes by type"}, actor
    )
    assert edited["widget"]["question"] == "Show notes by type"
    assert edited["widget"]["layout"] == {
        "order": widget["layout"]["order"],
        "width": "wide",
        "height": "tall",
    }
    service.handle("delete", {"widget_id": widget["id"]}, actor)
    assert all(
        item["kind"] != "custom"
        for item in _dashboard(service, "11111111-1111-4111-8111-111111111111")["widgets"]
    )
    other_actor = _dashboard(service, "22222222-2222-4222-8222-222222222222")
    assert len(other_actor["widgets"]) == 4
    assert all(item["kind"] != "custom" for item in other_actor["widgets"])


def test_create_requires_executed_atlas_sql_and_does_not_save_unreproducible_recipe(tmp_path: Path):
    def no_sql(question, actor, clock):
        return {"status": "resolved", "answer": "12", "explanation": ""}, ()

    service, _iris, _index_obj = _service(tmp_path, atlas=no_sql)
    with pytest.raises(InsightsProviderUnavailable):
        service.handle(
            "create",
            {"question": "Count all notes"},
            AuthenticatedActorContext("11111111-1111-4111-8111-111111111111"),
        )
    assert len(_dashboard(service)["widgets"]) == 4


@pytest.mark.parametrize("include_note_names", [False, True])
def test_forge_iris_preview_calculates_from_multicolumn_synthetic_rows_without_atlas_or_workspace(
    tmp_path: Path, include_note_names: bool
):
    observed = {}

    def iris(question_value, atlas_result, evidence, schema, clock, column_semantics):
        observed.update(
            question=question_value,
            atlas=atlas_result,
            evidence=list(evidence),
            schema=list(schema),
            clock=dict(clock),
            column_semantics=list(column_semantics),
        )
        sql = (
            "SELECT forge_note_name AS note, "
            "ROUND(c_1 * 1.0 / c_2, 2) AS price_per_area "
            "FROM forge_example ORDER BY note"
            if include_note_names
            else "SELECT c_0, ROUND(c_1 * 1.0 / c_2, 2) AS price_per_area "
            "FROM forge_example ORDER BY c_0"
        )
        return {
            "status": "ready",
            "explanation": "Rendered from the isolated synthetic sample.",
            "sql": sql,
            "chart": {
                "type": "bar",
                "title": question_value,
                "x_column": "note" if include_note_names else "c_0",
                "value_column": "price_per_area",
                "series_column": None,
                "x_label": "Apartment",
                "value_label": "Price per area (€/m²)",
                "unit": "€/m²",
            },
        }

    service, _unused_iris, real_index = _service(tmp_path, iris=iris)
    real_path = real_index.path
    table = {
        "columns": [
            {"property_id": "label", "value_type": "string"},
            {"property_id": "price", "value_type": "integer"},
            {"property_id": "area", "value_type": "integer"},
        ],
        "rows": [
            {"label": "A", "price": 180000, "area": 60},
            {"label": "B", "price": 210000, "area": 75},
            {"label": "C", "price": 225000, "area": 65},
            {"label": "D", "price": 195000, "area": 70},
        ],
    }
    note_names = (
        [
            "Fictional home north",
            "Fictional home east",
            "Fictional home south",
            "Fictional home west",
        ]
        if include_note_names
        else None
    )
    result = service.preview_synthetic(
        "Create a fictional apartment type",
        table,
        chart_question="Compare price per area",
        note_names=note_names,
        identity_semantics=(
            {
                "metadata_field_id": "name",
                "value_type": "string",
                "meaning": "Canonical human-readable identity; independent of the creation-time filename label.",
                "constraints": {"non_empty": True},
                "provenance": "NoteSchema.metadata_fields[name]",
            }
            if include_note_names
            else None
        ),
        column_semantics=[
            {
                "property_id": "label",
                "visible_name": "Listing",
                "meaning": "Fictional listing identifier.",
                "definition": "Identifier for a fictional listing.",
                "value_type": "string",
                "constraints": {},
            },
            {
                "property_id": "price",
                "visible_name": "Price",
                "meaning": "Asking price.",
                "definition": "Asking price in euros.",
                "value_type": "integer",
                "unit": "€",
                "constraints": {},
            },
            {
                "property_id": "area",
                "visible_name": "Area",
                "meaning": "Living area.",
                "definition": "Living area in square metres.",
                "value_type": "integer",
                "unit": "m²",
                "constraints": {},
            },
        ],
    )

    assert result["state"] == "ready"
    assert result["synthetic"] is True
    assert result["rows"] == (
        [
            ["Fictional home east", 2800.0],
            ["Fictional home north", 3000.0],
            ["Fictional home south", 3461.54],
            ["Fictional home west", 2785.71],
        ]
        if include_note_names
        else [["A", 3000.0], ["B", 2800.0], ["C", 3461.54], ["D", 2785.71]]
    )
    assert result["chart"]["type"] == "bar"
    assert observed["question"] == "Compare price per area"
    assert observed["atlas"] is None
    assert result["column_semantics"][1]["unit"] == "€"
    assert observed["column_semantics"][2]["property_id"] == "area"
    assert observed["column_semantics"][2]["sql_alias"] == "c_2"
    assert observed["column_semantics"][2]["unit"] == "m²"
    assert observed["clock"] == {"date": "2026-01-01", "time": "12:00:00", "timezone": "UTC"}
    assert observed["evidence"][0]["sql"] == "SELECT * FROM forge_example"
    if include_note_names:
        assert observed["column_semantics"][-1] == {
            "sql_alias": "forge_note_name",
            "metadata_field_id": "name",
            "visible_name": "Note name",
            "meaning": "Canonical human-readable identity; independent of the creation-time filename label.",
            "value_type": "string",
            "constraints": {"non_empty": True},
            "provenance": "NoteSchema.metadata_fields[name]",
        }
        assert observed["evidence"][0]["columns"] == [
            "forge_note_name",
            "c_0",
            "c_1",
            "c_2",
        ]
        assert observed["evidence"][0]["rows"] == [
            ["Fictional home north", "A", 180000, 60],
            ["Fictional home east", "B", 210000, 75],
            ["Fictional home south", "C", 225000, 65],
            ["Fictional home west", "D", 195000, 70],
        ]
    else:
        assert observed["evidence"][0]["rows"] == [
            ["A", 180000, 60],
            ["B", 210000, 75],
            ["C", 225000, 65],
            ["D", 195000, 70],
        ]
    assert [item["name"] for item in observed["schema"]] == ["forge_example"]
    assert not list((tmp_path / "state").rglob("*.json"))
    assert real_index.path == real_path


def test_forge_iris_preview_rejects_mutating_recipe_without_touching_workspace(tmp_path: Path):
    def mutating_iris(*_args):
        return {
            "status": "ready",
            "explanation": "test seam",
            "sql": "DELETE FROM forge_example",
            "chart": {
                "type": "bar",
                "title": "x",
                "x_column": "category",
                "value_column": "value",
                "series_column": None,
                "x_label": "x",
                "value_label": "y",
                "unit": "",
            },
        }

    service, _iris, workspace_index = _service(tmp_path, iris=mutating_iris)
    with pytest.raises(InsightsProviderUnavailable, match="temporary database"):
        service.preview_synthetic(
            "Create a type",
            {"columns": [{"property_id": "label"}], "rows": [{"label": "A"}]},
            chart_question="Count by category",
        )
    assert workspace_index.query_sql("SELECT COUNT(*) FROM notes")["rows"] == [[3]]


def test_iris_adapter_marks_evidence_origin_without_provider_call_or_prompt_change(monkeypatch):
    payloads = []
    monkeypatch.delenv("ODYSSEY_IRIS_MODEL", raising=False)

    class FakeOpenAI:
        def __init__(self, *, max_retries):
            assert max_retries == 0
            self.responses = SimpleNamespace(create=self.create)

        def create(self, **payload):
            payloads.append(payload)
            return SimpleNamespace(
                output_text="{}",
                usage=SimpleNamespace(
                    input_tokens=25,
                    output_tokens=12,
                    input_tokens_details=SimpleNamespace(cached_tokens=4, cache_write_tokens=3),
                    output_tokens_details=SimpleNamespace(reasoning_tokens=5),
                ),
            )

    monkeypatch.setitem(__import__("sys").modules, "openai", SimpleNamespace(OpenAI=FakeOpenAI))
    from odyssey_runtime.insights import OpenAIInsightsIris

    iris = OpenAIInsightsIris()
    schema = [{"name": "fixture", "sql": "CREATE TABLE fixture (value INTEGER)"}]
    clock = {"date": "2026-01-01", "time": "12:00:00", "timezone": "UTC"}
    columns = [
        {
            "sql_alias": "c_0",
            "property_id": "price",
            "visible_name": "Prix",
            "meaning": "Prix demandé.",
            "definition": "Prix demandé en euros.",
            "value_type": "integer",
            "unit": "€",
            "constraints": {},
        }
    ]
    iris(
        "count fictional rows",
        None,
        [
            {
                "source": "forge_synthetic",
                "sql": "SELECT * FROM fixture",
                "columns": ["value"],
                "rows": [[4]],
            }
        ],
        schema,
        clock,
        columns,
        interface_language="fr",
    )
    iris(
        "count workspace rows",
        {"answer": "4"},
        [{"sql": "SELECT COUNT(*) FROM notes", "columns": ["count"], "rows": [[4]]}],
        schema,
        clock,
    )

    synthetic = json.loads(payloads[0]["input"])
    workspace = json.loads(payloads[1]["input"])
    assert [payload["model"] for payload in payloads] == ["gpt-6-luna", "gpt-6-luna"]
    assert synthetic["analysis_profile"] == "forge_synthetic"
    assert synthetic["atlas_result"] is None
    assert (
        synthetic["evidence_provenance"]
        == "Hefesto fictional sample; executed in temporary SQLite; Atlas not called"
    )
    assert synthetic["analysis_clock"] == clock
    assert synthetic["clock_provenance"] == "fixed synthetic UTC clock"
    assert synthetic["executed_sql_evidence"][0]["source"] == "forge_synthetic"
    assert synthetic["column_semantics"] == columns
    assert synthetic["interface_language"] == "fr"
    assert "atlas_sql_evidence" not in synthetic
    assert "interface_language" not in workspace
    assert set(workspace) == {
        "question",
        "atlas_result",
        "atlas_sql_evidence",
        "sqlite_schema",
        "workspace_clock",
        "sql_bindings_available",
    }
    assert workspace["atlas_result"] == {"answer": "4"}
    assert workspace["atlas_sql_evidence"][0]["sql"] == "SELECT COUNT(*) FROM notes"
    assert payloads[0]["instructions"] == payloads[1]["instructions"]
    assert payloads[0]["text"] == payloads[1]["text"]
    assert payloads[0]["instructions"] == Path(
        "odyssey_runtime/prompts/iris-insights.txt"
    ).read_text(encoding="utf-8")
    assert payloads[0]["text"]["format"]["schema"] == json.loads(
        Path("odyssey_runtime/iris_insights_schema.json").read_text(encoding="utf-8")
    )
    assert iris.last_usage == {
        "input_tokens": 25,
        "cached_input_tokens": 4,
        "cache_write_tokens": 3,
        "output_tokens": 12,
        "reasoning_tokens": 5,
    }
    assert iris.last_response == "{}"
    assert iris.last_latency_ms is not None


def test_widget_limit_is_consistent_with_layout_transport_and_precedes_provider_calls(
    tmp_path: Path,
):
    service, iris, _index_obj = _service(tmp_path)
    actor_id = "11111111-1111-4111-8111-111111111111"
    actor = AuthenticatedActorContext(actor_id)
    state_path = (
        service.root_resolver.resolve(actor_id) / "insights" / f"{service.workspace_id}.json"
    )
    state = service._load(state_path)
    state["widgets"] = [
        {
            **state["widgets"][position % 4],
            "id": f"fixture-{position}",
            "layout": {"order": position, "width": "normal", "height": "normal"},
        }
        for position in range(40)
    ]
    service._save(state_path, state)
    with pytest.raises(InsightsError):
        service.handle("create", {"question": "Show notes by type"}, actor)
    assert not iris.calls


def test_read_only_authorizer_rejects_mutation_and_limits_chart_rows(tmp_path: Path):
    service, _iris, index = _service(tmp_path)
    with pytest.raises(sqlite3.DatabaseError):
        index.query_sql("DELETE FROM notes")
    with pytest.raises(ContextIndexError):
        index.query_sql("SELECT id FROM notes", row_limit=2)
    assert index.query_sql("SELECT date(:insights_today)", {"insights_today": "2026-12-08"})[
        "rows"
    ] == [["2026-12-08"]]
    assert index.query_sql(
        "SELECT odyssey_local_date('2026-03-28T23:30:00Z', :insights_timezone)",
        {"insights_timezone": "Europe/Paris"},
    )["rows"] == [["2026-03-29"]]
    with pytest.raises(InsightsError):
        service.handle(
            "create",
            {"question": "Count notes", "sql": "SELECT 1"},
            AuthenticatedActorContext("11111111-1111-4111-8111-111111111111"),
        )


def test_persisted_recipe_is_rerun_with_current_clock_bindings(tmp_path: Path):
    seen: list[dict[str, str]] = []

    class ClockIris(FakeIris):
        def __call__(self, question, atlas_result, evidence, schema, clock):
            seen.append(dict(clock))
            return {
                "status": "ready",
                "explanation": "ok",
                "sql": "SELECT date(:insights_today) AS day, COUNT(*) AS value FROM notes",
                "chart": {
                    "type": "line",
                    "title": "Today",
                    "x_column": "day",
                    "value_column": "value",
                    "series_column": None,
                    "x_label": "Day",
                    "value_label": "Notes",
                    "unit": "",
                },
            }

    service, _iris, _index_obj = _service(tmp_path, iris=ClockIris())
    actor = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")
    created = service.handle("create", {"question": "Count notes today"}, actor)["widget"]
    assert created["rows"] == [["2026-12-08", 3]]
    assert seen
    service.clock = lambda: {
        "date": "2026-12-10",
        "time": "10:00:00",
        "timezone": "Europe/Paris",
        "timestamp": "2026-12-10T10:00:00+01:00",
    }
    refreshed = _dashboard(service, "11111111-1111-4111-8111-111111111111")
    dynamic = next(item for item in refreshed["widgets"] if item["kind"] == "custom")
    assert dynamic["rows"] == [["2026-12-10", 3]]


def test_a_personal_agent_consulting_iris_gets_the_same_chart_and_the_dashboard_is_untouched(
    tmp_path: Path,
):
    """Olimpo 24/12: consulting Iris runs her existing recipe read only; nothing is saved."""
    service, iris, _index_obj = _service(tmp_path)
    actor_id = "11111111-1111-4111-8111-111111111111"
    before = _dashboard(service, actor_id)["widgets"]
    result = service.consult("Show my notes per type", actor_id=actor_id)
    assert result["chart"]["state"] == "ready" and result["chart"]["rows"]
    assert "layout" not in result["chart"]
    assert iris.calls[0][0] == "Show my notes per type"
    assert _dashboard(service, actor_id)["widgets"] == before


# Iris DEV bug 25/12/2026 («Notes creades per setmana»): Iris returned a bar with the measure in
# ``y_column`` and ``value_column`` null; Core saved it and the page drew an empty axis.
_WEEKLY_SQL = (
    "SELECT strftime('%Y-%W', created_at) AS week, COUNT(*) AS notes_created "
    "FROM note_projection GROUP BY week ORDER BY week"
)
_WEEKLY_CHART = {
    "type": "bar",
    "title": "Notes creades per setmana",
    "x_column": "week",
    "y_column": "notes_created",
    "value_column": None,
    "series_column": None,
    "x_label": "Setmana",
    "y_label": "Notes creades",
    "value_label": "",
    "unit": "",
}
_ACTOR = AuthenticatedActorContext("11111111-1111-4111-8111-111111111111")


def _weekly_service(tmp_path: Path, chart: Mapping[str, Any]):
    class WeeklyIris(FakeIris):
        def __call__(self, *_args):
            return {
                "status": "ready",
                "explanation": "Weekly counts.",
                "sql": _WEEKLY_SQL,
                "chart": dict(chart),
            }

    def atlas(question, actor, clock):
        return (
            {"status": "resolved", "answer": "Counts per week.", "explanation": "Executed."},
            (
                {
                    "tool_name": "execute_sql",
                    "arguments": {"sql": _WEEKLY_SQL},
                    "output": {
                        "columns": ["week", "notes_created"],
                        "rows": [["2026-44", 1], ["2026-48", 1], ["2026-49", 1]],
                    },
                },
            ),
        )

    return _service(tmp_path, iris=WeeklyIris(), atlas=atlas)


def test_iris_bar_with_its_measure_in_y_column_is_saved_with_value_column_and_reloads(
    tmp_path: Path,
):
    service, _iris, _index_obj = _weekly_service(tmp_path, _WEEKLY_CHART)
    created = service.handle("create", {"question": "Notes creades per setmana"}, _ACTOR)["widget"]
    assert created["state"] == "ready"
    assert (
        created["chart"]["value_column"] == "notes_created" and created["chart"]["y_column"] is None
    )
    assert created["columns"] == ["week", "notes_created"]
    assert [row[1] for row in created["rows"]] == [1, 1, 1]  # positive values reach the renderer
    board = service.handle("dashboard", {}, _ACTOR)
    [loaded] = [widget for widget in board["widgets"] if widget["kind"] == "custom"]
    assert loaded["state"] == "ready" and loaded["chart"]["value_column"] == "notes_created"
    assert loaded["rows"] == created["rows"]


def test_a_recipe_saved_before_the_fix_is_read_with_its_named_measure_without_rewriting_it(
    tmp_path: Path,
):
    service, _iris, _index_obj = _weekly_service(tmp_path, _WEEKLY_CHART)
    legacy = {
        "id": "insight-legacy",
        "kind": "custom",
        "question": "Notes creades per setmana",
        "recipe_sql": _WEEKLY_SQL,
        "chart": dict(_WEEKLY_CHART),
        "layout": {"order": 4, "width": "normal", "height": "normal"},
    }
    rendered = service._run_widget(legacy)
    assert rendered["state"] == "ready"
    assert rendered["chart"]["value_column"] == "notes_created"
    assert sum(row[1] for row in rendered["rows"]) == 3
    assert legacy["chart"]["value_column"] is None  # the stored recipe itself is not changed


@pytest.mark.parametrize(
    "chart",
    [
        {**_WEEKLY_CHART, "y_column": None},  # no measure at all
        {
            **_WEEKLY_CHART,
            "type": "heatmap",
            "mode": "calendar",
        },  # y_column is not a calendar heatmap's measure
    ],
)
def test_a_chart_without_its_measure_is_not_saved_and_an_old_one_shows_an_honest_error(
    tmp_path: Path, chart
):
    service, _iris, _index_obj = _weekly_service(tmp_path, chart)
    with pytest.raises(InsightsProviderUnavailable):
        service.handle("create", {"question": "Notes creades per setmana"}, _ACTOR)
    assert not [
        w for w in service.handle("dashboard", {}, _ACTOR)["widgets"] if w["kind"] == "custom"
    ]
    rendered = service._run_widget(
        {
            "id": "insight-old",
            "kind": "custom",
            "question": "q",
            "recipe_sql": _WEEKLY_SQL,
            "chart": dict(chart),
            "layout": {"order": 4, "width": "normal", "height": "normal"},
        }
    )
    assert rendered["state"] == "error" and rendered["rows"] == []
