"""Rich note content in standard Markdown (Quirón v1 E1, 28/12/2026).

Regression family REG-RICH-FENCE: text inside a fenced block is never a link, a list item or a
fact position, and existing notes keep their facts and backlinks.
"""

from __future__ import annotations

import json

from odyssey_core import rich_blocks, visual_spec
from odyssey_core.atomic_facts import parse_atomic_facts
from odyssey_core.context import extract_wikilink_targets
from odyssey_core.temporal import calendar_day_link_dates

from .test_note_queries import Embedder, schema, service, write  # noqa: F401

CODE_BODY = (
    "Notas de RAG.\n\n"
    "```python\n"
    "# [[people/ada|Ada]] en un comentario\n"
    "- no es un fact\n"
    "[[calendar/days/2026-13-45|mal]]\n"
    "```\n\n"
    "- Revisé el índice con [[people/ada|Ada]].\n"
    "<!-- odyssey:fact request=r1 ordinal=0 -->\n"
)


def test_fenced_text_is_not_a_link_a_day_or_a_list_item() -> None:
    assert extract_wikilink_targets(CODE_BODY) == (("people/ada", "Ada"),)
    assert calendar_day_link_dates(CODE_BODY) == ()
    facts = parse_atomic_facts(CODE_BODY)
    assert [fact.text for fact in facts] == ["Revisé el índice con [[people/ada|Ada]]."]
    masked = rich_blocks.mask_fences(CODE_BODY)
    assert len(masked) == len(CODE_BODY) and masked.count("\n") == CODE_BODY.count("\n")


def test_fences_follow_commonmark_lines() -> None:
    body = "a\n~~~~\n```\nstill code\n~~~~\nb\n````js\nx\n````\n```\nunclosed\n"
    found = rich_blocks.fences(body)
    assert [(f.language, f.content) for f in found] == [
        ("", "```\nstill code\n"),
        ("js", "x\n"),
        ("", "unclosed\n"),
    ]
    assert rich_blocks.fences("text ```inline``` text\n") == ()


def test_detail_projects_code_table_image_and_keeps_fact_locator(tmp_path, schema) -> None:  # noqa: F811
    notes = service(tmp_path, schema)
    vault = tmp_path / "vault"
    write(
        vault, "people/ada.md", "ada", "Ada", "", updated="2026-12-01T00:00:00Z", note_type="person"
    )
    body = (
        CODE_BODY
        + "\n| Modelo | Coste |\n|---|---:|\n| luna | 0,1 \\| 0,2 |\n| sol |\n\n"
        + "![Esquema del índice](assets/3f2a9c1e0b7d.webp)\n"
    )
    write(vault, "projects/rag.md", "rag", "RAG", body, updated="2026-12-01T00:00:00Z")
    notes.context_index.rebuild(notes.repository, schema, Embedder())

    detail = notes.detail("rag")
    kinds = [block.kind for block in detail.body_blocks]
    assert kinds == ["paragraph", "code", "list_item", "table", "image"]
    code = detail.body_blocks[1].data
    assert code["language"] == "python" and "- no es un fact" in code["text"]
    item = detail.body_blocks[2]
    assert item.fact_locator and item.deletable
    assert detail.body_blocks[3].data == {
        "header": ["Modelo", "Coste"],
        "rows": [["luna", "0,1 | 0,2"], ["sol", ""]],
    }
    assert detail.body_blocks[4].data == {"alt": "Esquema del índice", "asset": "3f2a9c1e0b7d.webp"}
    rag = next(b for b in notes.backlinks("ada").items if b.source.id == "rag")
    assert rag.occurrences == 1  # the [[Ada]] inside the code block is not a backlink


def test_link_card_and_visual_blocks_project_only_safe_fields(tmp_path, schema) -> None:  # noqa: F811
    notes = service(tmp_path, schema)
    card = {
        "url": "https://www.youtube.com/watch?v=abc123DEF45",
        "title": "Charla sobre RAG",
        "source": "YouTube",
        "tags": ["rag", ""],
        "thumbnail": "assets/9a8b7c6d5e4f.jpg",
        "extra": "ignored",
    }
    bad_card = {"url": "javascript:alert(1)", "title": "x"}
    visual = {
        "title": "Neurona",
        "description": "Una entrada con peso",
        "viewBox": [0, 0, 300, 120],
        "params": [{"id": "w", "kind": "slider", "label": "Peso", "min": -2, "max": 2, "value": 1}],
        "derived": [{"id": "y", "expr": "tanh(w * 0.8)"}],
        "elements": [
            {"type": "circle", "cx": 40, "cy": 60, "r": 18, "fill": "accent"},
            {"type": "text", "x": 200, "y": 60, "text": "y = {y:.2f}"},
        ],
    }
    body = "\n".join(
        [
            "```odyssey-link",
            json.dumps(card),
            "```",
            "```odyssey-link",
            json.dumps(bad_card),
            "```",
            "```odyssey-visual",
            json.dumps(visual),
            "```",
            "",
        ]
    )
    write(tmp_path / "vault", "projects/r.md", "r", "R", body, updated="2026-12-01T00:00:00Z")
    notes.context_index.rebuild(notes.repository, schema, Embedder())
    blocks = notes.detail("r").body_blocks
    assert [b.kind for b in blocks] == ["link_card", "code", "visual"]
    assert blocks[0].data == {
        "url": card["url"],
        "title": "Charla sobre RAG",
        "source": "YouTube",
        "tags": ["rag"],
        "thumbnail": "9a8b7c6d5e4f.jpg",
    }
    assert blocks[2].data["spec"]["params"][0]["id"] == "w"
    text = rich_blocks.searchable_text(body)
    assert "Charla sobre RAG" in text and "Neurona" in text and '"url"' not in text


def test_visual_spec_checks_shape_not_meaning() -> None:
    neuron = {
        "viewBox": [0, 0, 300, 120],
        "params": [
            {"id": "x", "kind": "slider", "min": 0, "max": 1, "value": 0.5},
            {"id": "w", "kind": "slider", "min": -2, "max": 2, "value": 1.5},
            {
                "id": "act",
                "kind": "select",
                "options": [{"value": 0, "label": "tanh"}, {"value": 1, "label": "sigmoide"}],
            },
        ],
        "derived": [
            {"id": "z", "expr": "w * x"},
            {"id": "y", "expr": "if(act == 1, sigmoid(z), tanh(z))"},
        ],
        "elements": [
            {
                "type": "line",
                "x1": 40,
                "y1": 60,
                "x2": 150,
                "y2": 60,
                "stroke_width": {"expr": "1 + 3 * abs(w)"},
            },
            {"type": "g", "children": [{"type": "text", "x": 160, "y": 64, "text": "y = {y:.2f}"}]},
        ],
    }
    result = visual_spec.check(neuron)
    assert result.ok, result.errors
    values = visual_spec.values_for(result.spec, {"w": 2.0})
    assert abs(values["y"] - __import__("math").tanh(1.0)) < 1e-9
    assert visual_spec.values_for(result.spec, {"act": 1})["y"] > 0.5
    rejected = {
        "script": {"elements": [{"type": "script"}]},
        "href": {"elements": [{"type": "rect", "href": "https://x"}]},
        "foreign": {"elements": [{"type": "foreignObject"}]},
        "style": {"elements": [{"type": "rect", "fill": "url(#x)"}]},
        "eval": {
            "derived": [{"id": "a", "expr": "__import__('os')"}],
            "elements": [{"type": "rect"}],
        },
        "cycle": {
            "derived": [{"id": "a", "expr": "b + 1"}, {"id": "b", "expr": "a + 1"}],
            "elements": [{"type": "rect"}],
        },
        "unknown": {"elements": [{"type": "text", "text": "{nope}"}]},
        "too_many": {"elements": [{"type": "rect"}] * 301},
        "path": {"elements": [{"type": "path", "d": "M0 0 <script>"}]},
    }
    for name, spec in rejected.items():
        assert not visual_spec.check(spec).ok, name


def test_expression_parser_fuzz_never_raises_outside_its_error() -> None:
    import random

    alphabet = list("0123456789+-*/^()<>=!&|,. xywabtanhsigmoid") + ["tanh(", "if(", "max("]
    rng = random.Random(2812)
    for _ in range(3000):
        expr = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 30)))
        try:
            tree = visual_spec.parse_expression(expr)
        except visual_spec.VisualSpecError:
            continue
        value = visual_spec.evaluate(tree, {"x": 1.0, "y": -2.0, "w": 0.5, "a": 3.0, "b": 0.0})
        assert isinstance(value, float)
