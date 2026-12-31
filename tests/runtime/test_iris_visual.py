"""Iris's visual mode (Quirón v1, 28/12/2026), offline: synthetic outputs stand in for the model.

The fixtures in ``tests/fixtures/iris-visual`` play what Iris might return for different requests
(a neuron with sliders, a form mock-up with states, a project panel with filters and selection,
an architecture diagram, a process with a failure path, a supply/demand simulation). They are
test data, not product templates: no code path knows any of them. The tests check that Core
accepts each as drawable, that controls change what is computed, that the person's data path
(charts) is unchanged and still reachable, and that the effective chart prompt is byte-identical.
"""

from __future__ import annotations

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from odyssey_core import visual_spec
from odyssey_core.local_conversations import LocalConversationStore
from odyssey_runtime import conversation_agents, insights
from tests.runtime.test_shared_engine import (  # noqa: F401 - fixture used by name
    ANA,
    world,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "fixtures" / "iris-visual"
SPECS = {
    path.stem: json.loads(path.read_text())
    for path in sorted(FIXTURES.glob("*.json"))
    if not path.stem.startswith("live-")
}


class _Visual:
    """A synthetic Iris in visual mode: returns what it is given and records each call."""

    def __init__(self, output):
        self.output, self.calls = output, []
        self.last_request, self.last_usage = None, None

    def __call__(self, request, **context):
        self.calls.append({"request": request, **context})
        self.last_request = {"model": "synthetic"}
        self.last_usage = {"input_tokens": 10, "output_tokens": 20}
        return self.output


def _ready(spec, message="Aquí está."):
    return {
        "explanation": "synthetic",
        "status": "ready",
        "message": message,
        "visual_json": json.dumps(spec),
    }


def _service(visual, consult=None):
    service = insights.InsightsService.__new__(insights.InsightsService)
    service.iris_visual_interpreter = visual
    service._interface_language = lambda actor: "es"
    service.consult = consult or (lambda question, actor_id: pytest.fail("no chart expected"))
    return service


@pytest.mark.parametrize("name", sorted(SPECS))
def test_each_kind_of_illustration_is_drawable_and_marked_as_iris_s(name) -> None:
    visual = _Visual(_ready(SPECS[name]))
    result = _service(visual).illustrate("dibújalo", actor_id="a")
    assert result["kind"] == "visual" and result["dropped"] == []
    assert result["spec"]["origin"] == "iris"  # Core marks it, not the model
    assert visual_spec.check(result["spec"]).ok  # it reopens from a note exactly
    (call,) = visual.calls
    assert call["grammar"] == insights.visual_grammar()  # one source of the limits
    assert call["interface_language"] == "es" and call["previous_visual"] is None


def test_controls_change_the_result_thickness_colour_and_text_of_the_neuron() -> None:
    spec = visual_spec.check(SPECS["neuron"]).spec
    low = visual_spec.values_for(spec, {"w1": -3})
    high = visual_spec.values_for(spec, {"w1": 3})
    assert low["y"] < 0.1 < 0.8 < high["y"]
    arrow = next(e for e in spec["elements"] if e["type"] == "arrow")
    width = visual_spec.parse_expression(arrow["stroke_width"]["expr"])
    assert visual_spec.evaluate(width, high) == visual_spec.evaluate(width, low) == 7.0
    assert arrow["stroke"]["when"] == "w1 < 0"  # colour follows the sign of the weight
    body = next(e for e in spec["elements"] if e["type"] == "circle" and "mix" in e.get("fill", {}))
    assert body["fill"] == {"mix": ["#3b4cc0", "#f2b134"], "t": "y"}


def test_mock_ups_change_state_by_clicking_their_own_elements() -> None:
    form = visual_spec.check(SPECS["form"]).spec
    actions = []

    def walk(elements):
        for element in elements:
            if "action" in element:
                actions.append(element["action"])
            walk(element.get("children", ()))

    walk(form["elements"])
    assert {"set": "step", "value": 2.0} in actions and {"set": "step", "value": 0.0} in actions
    assert visual_spec.values_for(form, {"step": 1, "terms": 1})["can_send"] == 1.0
    assert visual_spec.values_for(form, {"step": 1, "terms": 0})["can_send"] == 0.0
    panel = visual_spec.check(SPECS["project_panel"]).spec
    assert [p["kind"] for p in panel["params"]] == ["buttons", "state"]


def test_core_refuses_actions_and_colours_outside_the_grammar() -> None:
    base = {"params": [{"id": "s", "kind": "state", "value": 0}], "viewBox": [0, 0, 100, 100]}
    for element in (
        {"type": "rect", "x": 0, "y": 0, "width": 5, "height": 5, "action": {"set": "zz", "value": 1}},
        {"type": "rect", "x": 0, "y": 0, "width": 5, "height": 5, "action": {"run": "alert(1)"}},
        {"type": "rect", "x": 0, "y": 0, "width": 5, "height": 5, "fill": {"mix": ["red", "#000"], "t": "s"}},
        {"type": "text", "x": 0, "y": 0, "text": "{s:label}"},  # s has no option labels
        {"type": "foreignObject"},
    ):  # fmt: skip
        assert not visual_spec.check({**base, "elements": [element]}).ok, element
    # Generated: one undrawable element is left out and said; the rest is drawn.
    lenient = visual_spec.check(
        {**base, "elements": [{"type": "script"}, {"type": "circle", "cx": 1, "cy": 1, "r": 1}]},
        lenient=True,
    )
    assert lenient.ok and len(lenient.spec["elements"]) == 1 and len(lenient.dropped) == 1


def test_a_request_about_the_person_s_data_goes_to_the_unchanged_chart_path() -> None:
    asked = []

    def consult(question, actor_id):
        asked.append(question)
        return {"chart": {"chart": {"type": "bar"}, "rows": []}, "explanation": "chart mode"}

    visual = _Visual(
        {"explanation": "needs notes", "status": "needs_data", "message": "", "visual_json": ""}
    )
    result = _service(visual, consult).illustrate("mis prácticas por semana", actor_id="a")
    assert result["kind"] == "chart" and asked == ["mis prácticas por semana"]
    assert result["visual_explanation"] == "needs notes"
    clarify = _Visual(
        {"explanation": "x", "status": "clarify", "message": "¿De qué proceso?", "visual_json": ""}
    )
    said = _service(clarify).illustrate("dibuja el proceso", actor_id="a")
    assert [call.name for call in said.pop("provider_calls")] == ["iris_visual"]
    assert said == {
        "kind": "text",
        "status": "clarify",
        "message": "¿De qué proceso?",
        "explanation": "x",
    }


def test_the_chart_contract_is_byte_identical_and_the_visual_prompt_has_no_recipes() -> None:
    for path in (
        "odyssey_runtime/prompts/iris-insights.txt",
        "odyssey_runtime/iris_insights_schema.json",
    ):
        committed = subprocess.run(
            ["git", "show", f"aabc225d:{path}"], cwd=ROOT, capture_output=True, text=True,
            check=False,
        )  # fmt: skip
        if committed.returncode == 0:
            assert (ROOT / path).read_text(encoding="utf-8") == committed.stdout, path
    prompt = (ROOT / "odyssey_runtime/prompts/iris-visual.txt").read_text(encoding="utf-8")
    for section in ("OBJECTIVE", "INPUT", "OUTPUT FIELDS", "CONSTRAINTS"):
        assert f"\n{section}\n" in f"\n{prompt}"
    for fixture_word in ("neuron", "neurona", "formulario", "supply", "oferta"):
        assert fixture_word not in prompt.lower()


def test_the_visual_call_payload_is_strict_bounded_and_puts_the_request_last(monkeypatch) -> None:
    sent = {}

    class _Responses:
        def create(self, **payload):
            sent.update(payload)
            return types.SimpleNamespace(
                output_text=json.dumps(_ready(SPECS["process"])), usage=None
            )

    fake = types.ModuleType("openai")
    fake.OpenAI = lambda max_retries=0: types.SimpleNamespace(responses=_Responses())
    monkeypatch.setitem(sys.modules, "openai", fake)
    output = insights.OpenAIIrisVisual()(
        "dibuja el proceso de pedido", interface_language="es", grammar=insights.visual_grammar()
    )
    assert output["status"] == "ready"
    assert sent["text"]["format"]["strict"] is True and sent["store"] is False
    data = json.loads(sent["input"])
    assert list(data)[-1] == "request" and data["interface_language"] == "es"
    size = len(sent["instructions"].encode()) + len(sent["input"].encode())
    assert size < 12_000  # instructions + grammar + request, before conversation context


def test_addressing_iris_draws_her_illustration_in_the_thread_and_it_persists(world) -> None:  # noqa: F811
    runtime = world["host"].composition(ANA)
    assert conversation_agents.IRIS in conversation_agents.addressable_agents(ANA.stable_user_id)
    visual = _Visual(_ready(SPECS["neuron"], "Una neurona: mueve los deslizadores."))
    runtime.insights_service.iris_visual_interpreter = visual
    result = runtime.execute_product(
        "dibuja una neurona con un peso que pueda cambiar",
        "iris-1",
        "thread-i",
        ANA,
        None,
        addressed_agent="iris",
    )
    assert result["status"] == "completed", result
    assert result.get("speaker_id") == "iris"
    (presentation,) = result["presentations"]
    assert presentation["speaker_id"] == "iris"
    assert presentation["text"] == "Una neurona: mueve los deslizadores."
    assert presentation["visual"]["origin"] == "iris"
    assert visual.calls[0]["request"] == "dibuja una neurona con un peso que pueda cambiar"
    # The action payloads keep no copy of the visual (the presentation is its one channel).
    assert all("visual" not in (a.get("apolo") or {}) for a in result["actions"])
    root = runtime.conversation_root_resolver.resolve(ANA.stable_user_id)
    store = LocalConversationStore(root, "thread-i")
    turns = store.load_main_page()["turns"]
    assert [(t["role"], t.get("addressed_agent")) for t in turns] == [("user", "iris")]
    # The delivery path stores the assistant turn with this presentation; reloading shows it.
    store.append_turn(
        request_id="iris-1",
        role="assistant",
        text=result["message"],
        created_at="2026-12-28T12:00:00Z",
        speaker_id="iris",
        presentations=result["presentations"],
    )
    stored = store.load_main_page()["turns"][-1]
    assert stored["presentations"][0]["visual"] == presentation["visual"]
    # A follow-up («now make it red») gives Iris the illustration she drew last in this thread.
    visual.output = _ready(SPECS["neuron"], "Ahora en rojo.")
    runtime.execute_product(
        "ahora en rojo", "iris-3", "thread-i", ANA, None, addressed_agent="iris"
    )
    assert visual.calls[-1]["previous_visual"] == presentation["visual"]
    broken = {
        **presentation,
        "visual": {**presentation["visual"], "elements": [{"type": "script"}]},
    }
    with pytest.raises(Exception, match="visual"):
        store.append_turn(
            request_id="iris-2", role="assistant", text="x", created_at="2026-12-28T12:01:00Z",
            speaker_id="iris", presentations=[broken],
        )  # fmt: skip


def test_reg_iris_live_font_weight_kept_the_text_of_a_mock_up() -> None:
    """REG-IRIS-FONT-WEIGHT (live 28/12): Iris wrote CSS weights ("600"); Core accepted only
    normal/bold, so the lenient check left out every text of the form. Real synthetic output."""
    raw = json.loads((FIXTURES / "live-form-fontweight.json").read_text())
    checked = visual_spec.check(raw, lenient=True)
    assert checked.ok and checked.dropped == []
    texts = []

    def walk(elements):
        for element in elements:
            if element["type"] == "text":
                texts.append(element)
            walk(element.get("children", ()))

    walk(checked.spec["elements"])
    assert len(texts) >= 6 and {t.get("font_weight") for t in texts} - {None} <= set(
        visual_spec.FONT_WEIGHTS
    )
    assert insights.visual_grammar()["font_weights"] == list(visual_spec.FONT_WEIGHTS)
    assert not visual_spec.check(
        {"elements": [{"type": "text", "x": 0, "y": 0, "text": "a", "font_weight": "heavy"}]}
    ).ok


def test_auto_text_colour_and_routed_arrows_are_drawable() -> None:
    """28/12: ``auto`` contrasts with what is behind (drawn by the page); an arrow may bend."""
    spec = {
        "viewBox": [0, 0, 200, 100],
        "elements": [
            {"type": "rect", "x": 0, "y": 0, "width": 80, "height": 40, "fill": "#e0f2fe"},
            {"type": "text", "x": 4, "y": 20, "text": "a", "fill": "auto"},
            {
                "type": "text",
                "x": 4,
                "y": 30,
                "text": "b",
                "fill": {"when": "1", "then": "auto", "else": "ink"},
            },
            {"type": "arrow", "points": [[0, 50], [60, 50], [60, 90]]},
        ],
    }
    checked = visual_spec.check(spec)
    assert checked.ok, checked.errors
    assert not visual_spec.check(
        {"elements": [{"type": "text", "x": 0, "y": 0, "text": "a", "fill": "contrast"}]}
    ).ok
    for name in ("live-panel-contrast", "live-process-overlap"):
        raw = json.loads((FIXTURES / f"{name}.json").read_text())
        assert visual_spec.check(raw, lenient=True).dropped == []


def test_visual_expression_parity_fixture_matches_the_reference_evaluator() -> None:
    """Parity contract with visual.js (28/12): the shared fixture is what Python computes; the
    page's test checks the same fixture (tests/odyssey_web_iris_visual.test.mjs)."""
    fixture = json.loads((ROOT / "tests/fixtures/visual-parity.json").read_text())
    assert len(fixture["cases"]) > 400
    for case in fixture["cases"]:
        got = visual_spec.evaluate(visual_spec.parse_expression(case["expr"]), case["values"])
        assert got == case["expected"] or (
            not case["exact"] and abs(got - case["expected"]) <= 1e-12 * max(1, abs(got))
        ), case
    named = {case["expr"]: case["expected"] for case in fixture["cases"]}
    assert (named["round(2.5)"], named["round(-1.5)"], named["round(1.25, 1)"]) == (3, -2, 1.3)
    assert named["1e400"] == 0 and named["1 / 0"] == 0


def test_the_cost_of_an_iris_answer_counts_every_call_she_made() -> None:
    """28/12: on the chart path the message cost counts Iris's visual call, Atlas's calls and
    her chart call, as the stage's provider calls (it counted only the visual call before)."""
    from odyssey_core.cost_estimate import estimate_cost
    from odyssey_core.observability import OperationalOutcome, ProviderCallEvidence

    usage = {"input_tokens": 1000, "cached_input_tokens": 0, "output_tokens": 500}
    visual = _Visual(
        {"explanation": "needs notes", "status": "needs_data", "message": "", "visual_json": ""}
    )
    atlas = ProviderCallEvidence(
        "atlas_sql", OperationalOutcome.COMPLETED, model="gpt-6-luna", usage=usage
    )
    chart = ProviderCallEvidence(
        "iris_chart", OperationalOutcome.COMPLETED, model="gpt-6-luna", usage=usage
    )

    def consult(question, actor_id):
        return {
            "chart": {"chart": {}, "rows": []},
            "explanation": "",
            "provider_calls": [atlas, chart],
        }

    result = _service(visual, consult).illustrate("cuántas notas", actor_id="a")
    calls = result["provider_calls"]
    assert [call.name for call in calls] == ["iris_visual", "atlas_sql", "iris_chart"]
    rates = {
        "input_per_million": 0.10,
        "cached_input_per_million": 0.01,
        "output_per_million": 0.50,
    }
    pricing = {"as_of": "2026-12-28", "models": {"gpt-6-luna": rates, "synthetic": rates}}
    cost = estimate_cost(
        ((call.name, {"model": call.model, "usage": call.usage}) for call in calls), pricing
    )
    by_agent = {row["agent"]: row["calls"] for row in cost["by_agent"]}
    assert by_agent == {"iris": 2, "atlas_sql": 1}
    # The synthetic visual call: 10 in, 20 out; Atlas and chart: 1000 in, 500 out each.
    expected = (10 * 0.10 + 20 * 0.50 + 2 * (1000 * 0.10 + 500 * 0.50)) / 1_000_000
    assert abs(cost["amount_usd"] - expected) < 1e-9


def test_crear_con_iris_from_a_note_is_her_addressed_turn_in_that_note_s_thread(world) -> None:  # noqa: F811
    """#187 (31/12/2026): a note's «Crear con Iris» opens the note's thread addressed to Iris.

    The same two existing inputs the page already sends (the origin note and «@Iris») reach Iris
    unchanged; nothing is written to the note until the person keeps the result.
    """
    runtime = world["host"].composition(ANA)
    visual = _Visual(_ready(SPECS["architecture"], "Un esquema de las etapas."))
    runtime.insights_service.iris_visual_interpreter = visual
    before = (runtime.notes_service.repository.root / "people/ana-demo.md").read_bytes()
    result = runtime.execute_product(
        "un esquema de las etapas del proyecto",
        "iris-n1",
        "thread-n",
        ANA,
        None,
        addressed_agent="iris",
        origin_note_id="ana-demo",
    )
    assert result["status"] == "completed", result
    (presentation,) = result["presentations"]
    assert presentation["speaker_id"] == "iris" and presentation["visual"]["origin"] == "iris"
    assert visual.calls[0]["request"] == "un esquema de las etapas del proyecto"
    root = runtime.conversation_root_resolver.resolve(ANA.stable_user_id)
    from odyssey_runtime import note_origins

    assert (
        note_origins.read_origin(root, "thread-n", runtime.queue_workspace)["note_id"] == "ana-demo"
    )
    assert (runtime.notes_service.repository.root / "people/ana-demo.md").read_bytes() == before
