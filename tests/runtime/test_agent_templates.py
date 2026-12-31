"""Native agent templates on the personal-agent engine (Quirón v1 E2, 28/12/2026)."""

from __future__ import annotations

from pathlib import Path

import pytest

from odyssey_runtime import agent_capabilities as caps
from odyssey_runtime import agent_templates
from tests.runtime.test_personal_agents import ALEX, BEA, _op, _runtime, _vault_digest

ROOT = Path(__file__).resolve().parents[2]


def test_quiron_template_is_a_guide_with_bounded_suggestions() -> None:
    template = agent_templates.get("quiron")
    assert agent_templates.template_ids() == ["quiron"]
    es = template["definitions"]["es"]["instructions"]
    for line in (
        "No recomiendas ni buscas cursos",
        "No examinas",
        "Solo lo cambia la persona",
        # #203 (31/12/2026): theory is explained in the conversation; the origin note's content
        # changes only on the person's explicit ask.
        "se la explicas en la conversación",
        "Solo cuando te pide explícitamente completar o editar el contenido",
        "No escribes en sus notas por iniciativa propia",
        # Pedagogy of an explicit «completa esta nota» (31/12/2026): generic, no domain named.
        "el objetivo al que sirve y los conocimientos relacionados",
        "qué problema resuelve",
        "sin plantilla fija ni apartados obligatorios",
        "sin perderlo ni repetirlo",
        "no lo registras como hecho",
    ):
        assert line in es
    assert "No enseñas" not in es
    assert "no pones ejercicios" not in es  # superseded by the person's decision of 31/12
    en = template["definitions"]["en"]["instructions"]
    assert "what problem it solves" in en and "no fixed template" in en
    permissions = agent_templates.permissions("quiron")
    assert caps.autonomous_capabilities(permissions) == [
        "memory.own",
        "notes.editorial",
        "reminders.create",
    ]
    assert permissions["tasks.create"]["mode"] == "propose"
    assert [section["kind"] for section in template["space"]] == [
        "notes", "notes", "schedule", "reminders", "memory",
    ]  # fmt: skip
    knowledge = next(item for item in template["suggested_types"] if item["id"] == "knowledge")
    assert knowledge["properties"][0]["constraints"]["enum"] == [
        "to_explore", "learning", "understood", "applied",
    ]  # fmt: skip


def test_activating_a_template_needs_consent_and_grants_nothing_before(tmp_path) -> None:
    runtime, executed = _runtime(tmp_path)
    before = _vault_digest(tmp_path)
    listed = _op(runtime, ALEX, "olimpo_agents")
    assert [item["template_id"] for item in listed["templates"]] == ["quiron"]
    assert listed["agents"] == []
    begun = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-quiron", template_id="quiron")
    assert begun["conversation_id"] is None  # native activation has no Gaia conversation
    draft = begun["draft"]
    assert draft["template_id"] == "quiron"
    assert draft["definition"]["portrait"] == {"kind": "native", "id": "quiron"}
    assert draft["definition"]["name"] in {"Quirón", "Chiron"}
    assert _op(runtime, ALEX, "olimpo_agents")["agents"] == []  # a draft is not an agent
    with pytest.raises(Exception, match="consent"):
        _op(runtime, ALEX, "gaia_save", draft_id="gaia-quiron", expected_revision=draft["revision"],
            consent={"accepted": True, "permissions_digest": "x", "autonomous": []})  # fmt: skip
    # The person may lower a suggested grant before consenting; the portrait stays native.
    lowered = {**draft["permissions"], "reminders.create": {"mode": "propose"}}
    updated = _op(runtime, ALEX, "gaia_update", draft_id="gaia-quiron",
                  expected_revision=draft["revision"], permissions=lowered,
                  definition={"name": "Quirón", "portrait": {"kind": "native", "id": "quiron"}})["draft"]  # fmt: skip
    with pytest.raises(Exception, match="portrait"):
        _op(runtime, ALEX, "gaia_update", draft_id="gaia-quiron",
            expected_revision=updated["revision"],
            definition={"portrait": {"kind": "native", "id": "hermes"}})  # fmt: skip
    saved = _op(runtime, ALEX, "gaia_save", draft_id="gaia-quiron",
                expected_revision=updated["revision"],
                consent={"accepted": True, "permissions_digest": updated["permissions_digest"],
                         "autonomous": updated["autonomous"]})  # fmt: skip
    agent = saved["agent"]
    assert agent["template_id"] == "quiron" and agent["portrait"]["kind"] == "native"
    assert agent["permission_history"][0]["via"] == "sheet"
    assert agent["permissions"]["reminders.create"]["mode"] == "propose"
    assert [s["id"] for s in agent["space"]] == [
        "goals",
        "knowledge",
        "plan",
        "reviews",
        "progress",
    ]
    assert executed == [] and _vault_digest(tmp_path) == before  # no note, no type published
    # #177: a second activation is a second instance with its own consent, never a copy.
    second = _op(runtime, ALEX, "gaia_begin", draft_id="gaia-quiron-2", template_id="quiron")
    assert second["draft"]["template_id"] == "quiron"
    assert "agent_id" not in second["draft"] or second["draft"]["agent_id"] is None
    # Another account activates its own instance; nothing is shared.
    assert _op(runtime, BEA, "olimpo_agents")["agents"] == []
    other = _op(runtime, BEA, "gaia_begin", draft_id="gaia-quiron", template_id="quiron")
    assert other["draft"]["template_id"] == "quiron"


def test_unknown_or_malformed_template_and_space_are_refused(tmp_path) -> None:
    runtime, _ = _runtime(tmp_path)
    with pytest.raises(Exception, match="template not found"):
        _op(runtime, ALEX, "gaia_begin", draft_id="gaia-x", template_id="../hermes")
    with pytest.raises(agent_templates.AgentTemplateError):
        agent_templates.check_space([{"kind": "html", "id": "x"}])
    with pytest.raises(agent_templates.AgentTemplateError):
        agent_templates.check_space([{"kind": "notes", "id": "a", "types": []}])


def _activate(runtime, actor=ALEX):
    draft = _op(runtime, actor, "gaia_begin", draft_id="gaia-quiron", template_id="quiron")["draft"]
    consent = {
        "accepted": True,
        "permissions_digest": draft["permissions_digest"],
        "autonomous": draft["autonomous"],
    }
    return _op(
        runtime,
        actor,
        "gaia_save",
        draft_id="gaia-quiron",
        expected_revision=draft["revision"],
        consent=consent,
    )["agent"]


def test_agent_space_composes_existing_views_and_reports_what_it_cannot_read(tmp_path) -> None:
    runtime, _ = _runtime(tmp_path)
    agent = _activate(runtime)
    _op(runtime, ALEX, "agent_memory", agent_id=agent["agent_id"], action="add", kind="state", expected_revision=0,
        text="Vamos por el módulo 2.")  # fmt: skip
    space = _op(runtime, ALEX, "agent_space", agent_id=agent["agent_id"])
    by_id = {section["id"]: section for section in space["sections"]}
    assert list(by_id) == ["goals", "knowledge", "plan", "reviews", "progress"]
    # 28/12: goals is the generic Objetivo role; until the person prepares it with Hefesto or
    # chooses an existing type for it (test_agent_onboarding), the section names it missing.
    assert by_id["goals"].get("missing_types") == ["goal"], by_id["goals"].get("reason")
    # The knowledge type is created by the person with Hefesto; until then the section says so.
    assert (
        by_id["knowledge"]["missing_types"] == ["knowledge"] and by_id["knowledge"]["items"] == []
    )
    assert by_id["plan"].get("unavailable") is True  # no Calendar service in this runtime
    assert [item["text"] for item in by_id["progress"]["items"]] == ["Vamos por el módulo 2."]
    # The space is the person's own view: another account cannot open this agent's space.
    with pytest.raises(Exception, match="agent not found"):
        _op(runtime, BEA, "agent_space", agent_id=agent["agent_id"])


def test_every_earlier_quiron_text_reads_as_the_current_one_and_an_edited_one_stays() -> None:
    """Instances store the texts they were activated with (#177): each earlier template text
    (git history, all refs) reads as today's in its language; a text the person edited does not."""
    import json
    from pathlib import Path

    history = json.loads(
        (
            Path(__file__).resolve().parents[1] / "fixtures" / "quiron-instructions-history.json"
        ).read_text(encoding="utf-8")
    )["texts"]
    template = agent_templates.get("quiron")
    assert len(history) == 6
    for row in history:
        agent = {"template_id": "quiron", "instructions": row["instructions"]}
        current = template["definitions"][row["language"]]["instructions"]
        assert agent_templates.current_instructions(agent) == current
    edited = {"template_id": "quiron", "instructions": history[0]["instructions"] + " Mío."}
    assert agent_templates.current_instructions(edited) == edited["instructions"]


def _activated(runtime, actor, draft_id, permissions=None):
    draft = _op(runtime, actor, "gaia_begin", draft_id=draft_id, template_id="quiron")["draft"]
    if permissions is not None:
        draft = _op(runtime, actor, "gaia_update", draft_id=draft_id,
                    expected_revision=draft["revision"], permissions=permissions)["draft"]  # fmt: skip
    return _op(runtime, actor, "gaia_save", draft_id=draft_id, expected_revision=draft["revision"],
               consent={"accepted": True, "permissions_digest": draft["permissions_digest"],
                        "autonomous": draft["autonomous"]})["agent"]  # fmt: skip


def test_an_earlier_instance_is_offered_the_new_capability_and_grants_it_with_consent(
    tmp_path,
) -> None:
    """Mobile report 31/12/2026: an instance activated before #203 never showed
    ``notes.editorial`` in its sheet (only granted capabilities were listed; widening needed
    Gaia). The sheet now offers each capability the template suggests above what the
    instance holds; nothing is raised until the person consents to that exact set, and the
    grant is traced like any other change from the sheet."""
    runtime, executed = _runtime(tmp_path)
    before = _vault_digest(tmp_path)
    base = agent_templates.permissions("quiron")
    earlier = _activated(runtime, ALEX, "gaia-old", {**base, "notes.editorial": {"mode": "off"}})
    assert earlier["permissions"]["notes.editorial"]["mode"] == "off"
    listed = next(a for a in _op(runtime, ALEX, "olimpo_agents")["agents"]
                  if a["agent_id"] == earlier["agent_id"])  # fmt: skip
    offers = {row["capability_id"]: row for row in listed["grant_offers"]}
    assert set(offers) == {"notes.editorial"}
    offer = offers["notes.editorial"]
    assert (offer["mode"], offer["current_mode"]) == ("autonomous", "off")
    # Showing the offer granted nothing; a grant without its consent is refused.
    assert listed["permissions"]["notes.editorial"]["mode"] == "off"
    with pytest.raises(Exception, match="consent"):
        _op(runtime, ALEX, "personal_agent_permissions", agent_id=earlier["agent_id"],
            expected_revision=listed["revision"], permissions=offer["permissions"])  # fmt: skip
    granted = _op(runtime, ALEX, "personal_agent_permissions", agent_id=earlier["agent_id"],
                  expected_revision=listed["revision"], permissions=offer["permissions"],
                  consent={"accepted": True, "permissions_digest": offer["permissions_digest"],
                           "autonomous": offer["autonomous"]})["agent"]  # fmt: skip
    assert granted["permissions"]["notes.editorial"]["mode"] == "autonomous"
    assert granted["grant_offers"] == []
    last = granted["permission_history"][-1]
    assert last["via"] == "sheet" and len(last["changes"]) == 1
    # Every other grant is unchanged.
    assert {k: v for k, v in granted["permissions"].items() if k != "notes.editorial"} == {
        k: v for k, v in earlier["permissions"].items() if k != "notes.editorial"}  # fmt: skip
    assert executed == [] and _vault_digest(tmp_path) == before


def test_a_new_instance_has_nothing_to_offer_and_a_missing_capability_is_offered() -> None:
    from odyssey_runtime import personal_agents

    full = {"template_id": "quiron", "permissions": agent_templates.permissions("quiron")}
    assert personal_agents.grant_offers(full) == []
    # A record saved before the capability existed simply lacks it.
    legacy = {k: v for k, v in full["permissions"].items() if k != "notes.editorial"}
    offers = personal_agents.grant_offers({"template_id": "quiron", "permissions": legacy})
    assert [row["capability_id"] for row in offers] == ["notes.editorial"]
    # An agent written with Gaia (no template) is never offered anything here.
    assert personal_agents.grant_offers({"permissions": {}}) == []


def test_each_quiron_instance_has_its_own_preferences_with_the_default_as_fallback(
    tmp_path,
) -> None:
    """31/12/2026 (the person's request after a theory note on MCP blocked them): each Quirón
    instance shows an editable text on how the person wants to learn and have notes written.
    An instance that never changed it, earlier or new, reads the template's default; a saved
    text is the instance's own, kept apart from other instances and never replaced by a later
    default; it reaches the model in ``agent.preferences``; it grants nothing and writes no
    note."""
    from odyssey_runtime import agent_chat

    runtime, executed = _runtime(tmp_path)
    before = _vault_digest(tmp_path)
    first = _activated(runtime, ALEX, "gaia-one")
    second = _activated(runtime, ALEX, "gaia-two")
    default = agent_templates.get("quiron")["definitions"]["es"]["preferences"]["default"]
    assert default.startswith("Empieza por un problema real y familiar para mí.")
    # Activation stores no text: earlier instances and new ones alike read the default.
    assert "preferences" not in first and "preferences" not in second

    def view(agent, **changes):
        return _op(runtime, ALEX, "agent_instance", agent_id=agent["agent_id"],
                   language="es", **changes)  # fmt: skip

    shown = view(first)["preferences"]
    assert (shown["text"], shown["customized"]) == (default, False)
    assert shown["label"] and shown["hint"]
    # Saving the default unchanged keeps the instance on the default.
    same = view(first, expected_revision=first["revision"], preferences=default + "\n")
    assert same["preferences"]["customized"] is False
    # The person rewrites it for the first instance only.
    own = "Usa analogías de cocina y termina con tres preguntas."
    saved = view(first, expected_revision=same["agent"]["revision"], preferences=own)
    assert (saved["preferences"]["text"], saved["preferences"]["customized"]) == (own, True)
    assert view(second)["preferences"]["text"] == default
    # Permissions, consent and their history are untouched: preferences are no grant.
    assert saved["agent"]["permissions"] == first["permissions"]
    assert saved["agent"]["permission_history"] == first["permission_history"]
    # What the model receives, for each instance.
    stored = {first["agent_id"]: saved["agent"], second["agent_id"]: view(second)["agent"]}

    def received(agent_id):
        context = agent_chat.turn_context(
            stored[agent_id], memory={"entries": []}, journal={"proposals": [], "actions": []},
            history=[], reminders=None, message="Completa esta nota", language="es",
            clock={"now": "2026-12-31T10:00:00+01:00", "timezone": "Europe/Madrid"},
            local_date="2026-12-31")  # fmt: skip
        return context["agent"]["preferences"], context["grants"]

    assert received(first["agent_id"])[0] == own
    assert received(first["agent_id"])[1] == received(second["agent_id"])[1]
    assert received(second["agent_id"])[0] == default
    # Whatever the template's default becomes, the person's text is the instance's own.
    assert agent_templates.current_preferences(stored[first["agent_id"]], "es") == own
    # Empty means none; null reads the default again.
    cleared = view(first, expected_revision=saved["agent"]["revision"], preferences="")
    assert cleared["preferences"]["text"] == "" and cleared["preferences"]["customized"] is True
    reset = view(first, expected_revision=cleared["agent"]["revision"], preferences=None)
    assert reset["preferences"] == {**shown}
    with pytest.raises(Exception, match="too long"):
        view(first, expected_revision=reset["agent"]["revision"], preferences="x" * 3001)
    assert executed == [] and _vault_digest(tmp_path) == before


def test_preferences_exist_only_where_a_template_offers_them() -> None:
    assert agent_templates.preferences({"name": "Euterpe"}, "es") is None
    assert agent_templates.current_preferences({"name": "Euterpe"}, "es") is None
    english = agent_templates.preferences({"template_id": "quiron"}, "en")
    assert english["text"].startswith("Start from a real problem")
    assert (
        agent_templates.current_preferences({"template_id": "quiron", "preferences": ""}, "es")
        is None
    )


def test_quiron_adds_an_iris_diagram_for_a_system_unless_the_preferences_say_otherwise() -> None:
    """DEV feedback 31/12/2026: Quirón never asked Iris for a diagram (0 of 7 completions, even
    with the rule in the configurable default preferences: REG-QUIRON-DEFAULT-DIAGRAM). The
    person's decision: the rule lives in Quirón's own instructions, not in the shared prompt
    nor in code; the instance's explicit preferences prevail. Earlier instructions read as the
    current ones; an own preference text is kept and is what the model receives."""
    template = agent_templates.get("quiron")
    for language, words in (
        (
            "es",
            (
                "añades también un bloque visual",
                "Iris solo ve tu petición",
                "mandan sus preferencias",
            ),
        ),
        (
            "en",
            ("also add a visual block", "Iris only sees your request", "their preferences prevail"),
        ),
    ):
        instructions = template["definitions"][language]["instructions"]
        assert all(word in instructions for word in words), language
        default = template["definitions"][language]["preferences"]["default"]
        assert (
            "Iris" in default and "Iris solo ve" not in default and "Iris only sees" not in default
        )
    own = {"template_id": "quiron", "preferences": "Solo texto breve, sin esquemas."}
    assert agent_templates.current_preferences(own, "es") == "Solo texto breve, sin esquemas."
    shared = (ROOT / "odyssey_runtime" / "prompts" / "personal-agent.txt").read_text("utf-8")
    assert "bloque visual: pides a Iris" not in shared and "Iris solo ve" not in shared
