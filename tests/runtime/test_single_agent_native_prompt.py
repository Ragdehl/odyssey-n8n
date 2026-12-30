"""Assembly of the single agent's native prompt (23/12/2026 refactor, experimental branch).

Static checks only: the self-review sentence stays literal, every diagnostics section name has
its section, the sections are the agent's own files (the chain's stage prompts are untouched),
and no section names tools, fields or stages that the single agent does not have.
"""

from odyssey_runtime.single_agent import agent

SELF_REVIEW = (
    "Before calling submit_plan, review your draft plan once: for each note it creates or changes, "
    "apply VESTA with that note's NoteSchema type and field descriptions (a property is a declared "
    "field of the note; a fact is recorded knowledge); for each fact, apply POLARIS and NOVA. Then "
    "submit. If submit_plan returns technical errors, correct only what they report and submit again."
)


def test_self_review_sentence_is_kept_literally() -> None:
    assert SELF_REVIEW in agent.build_instructions()


def test_every_diagnostics_section_has_a_native_section() -> None:
    text = agent.build_instructions()
    for name in agent.SECTION_NAMES:
        assert f"=== SECTION {name} — " in text
    for _, file_name in agent.SPECIALIST_SECTIONS:
        assert (agent.NATIVE_PROMPTS / file_name).is_file()


def test_sections_do_not_name_absent_tools_fields_or_stages() -> None:
    text = agent.build_instructions()
    for absent in (
        "prepare_",
        "read_atlas",
        "review_feedback",
        "select_sql_members",
        "member_result_id",
        "read_member_evidence",
        "owner_facts",
        "additional_fact_scopes",
        "resolved_properties",
        "core_record",
    ):
        assert absent not in text, absent


def test_vesta_separates_asserted_current_values_from_inferred_completion() -> None:
    """Review of ae541bda: an asserted new state updates a current value; only inferred
    completion must not replace it; a resolved condition applies; stored-value reuse covers
    elements of arrays of reusable strings but not free text or exact identifiers."""
    vesta = (agent.NATIVE_PROMPTS / "vesta.txt").read_text(encoding="utf-8")
    assert "updates the property even without an explicit word of correction" in vesta
    assert "it never replaces a current non-empty value" in vesta
    assert "whose condition is established true (CIRCE) applies its requested change" in vesta
    assert "each element of an array of such strings" in vesta
    assert "nor to exact identifiers, codes, numbers or dates" in vesta


def test_pilot_fixes_for_string_lists_and_calendar_dates() -> None:
    """Live pilot of 54035f9f: a member op on an array of strings was dropped by Core, and a
    Calendar fact lost what it asserted when its date was omitted."""
    vesta = (agent.NATIVE_PROMPTS / "vesta.txt").read_text(encoding="utf-8")
    nova = (agent.NATIVE_PROMPTS / "nova.txt").read_text(encoding="utf-8")
    assert "set the complete resulting list (its current members plus the new value)" in vesta
    assert "keep the date when it is itself what the fact asserts" in nova


def test_battery_fixes_for_read_chains_answers_and_attribute_dates() -> None:
    """Battery of ca76b1cc: READ R08 stopped before the relation chain, R15 left the answer
    empty, and a birth date was recorded on its Calendar day instead of the person."""
    atlas = (agent.NATIVE_PROMPTS / "atlas.txt").read_text(encoding="utf-8")
    polaris = (agent.NATIVE_PROMPTS / "polaris.txt").read_text(encoding="utf-8")
    read = atlas.split("READ: ANSWERS", 1)[1]
    assert read.index("use explore_relations") < read.index("answer_status is resolved")
    assert "When a chain of explicit relations supports the answer" in read
    assert "Every READ unit returns answer and answer_status" in read
    assert "A date that the fact states as an attribute of one of its entities" in polaris


def test_user_facing_language_follows_the_interface_preference_not_note_content() -> None:
    """Battery of ca76b1cc: confirmations in Catalan for Spanish messages in a Catalan fixture.
    Same policy as Atenea and Apolo: interface_language when present, else the message."""
    header = agent.HEADER.read_text(encoding="utf-8")
    assert "uses the supplied interface_language when present" in header
    assert "never the language of note content" in header
    assert "original language of the user's message (never translated)" in header


def test_the_interface_language_reaches_the_agent_input_only_when_present() -> None:
    import inspect

    source = inspect.getsource(agent.SingleAgent.run)
    assert 'variable["interface_language"] = self.interface_language' in source
    assert "interface_language" in inspect.signature(agent.SingleAgent.__init__).parameters
