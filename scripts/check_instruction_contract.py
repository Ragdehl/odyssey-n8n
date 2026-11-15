#!/usr/bin/env python3
"""Read-only coherence gate for current Odyssey recovery instructions and schema.

Checks active directives, skill discovery, native subagents and type registries.
Does not rewrite historical records or pronounce behavioral E2E success.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ACTIVE_AGENTS = (
    "AGENTS.md",
    ".codex/AGENTS.md",
    "odyssey_core/AGENTS.md",
    "odyssey_runtime/AGENTS.md",
    "tests/AGENTS.md",
    "docs/AGENTS.md",
    "workflows/AGENTS.md",
    "ops/agent-team/AGENTS.md",
)
CORE_DOCS = (
    "docs/architecture/odyssey-core-note-mvp-contract.md",
    "docs/architecture/instruction-map-recovery.md",
    "docs/architecture/generic-semantic-execution.md",
    ".agents/skills/odyssey-domain-contract/SKILL.md",
    ".agents/skills/odyssey-domain-contract/references/notes.md",
    ".agents/skills/odyssey-domain-contract/references/messages.md",
    ".agents/skills/odyssey-domain-contract/references/testing-and-reporting.md",
)
SKILLS = (
    "architecture-challenge",
    "dev-e2e",
    "diagnose-first",
    "generality",
    "implement-change",
    "live-provider",
    "llm-stage",
    "post-merge",
    "pr-feedback",
    "results",
    "skill-steward",
    "start-work",
    "ux",
    "verify-change",
)
ROLES = ("builder", "generality", "quality", "testing", "performance")
SEMANTIC_RULE = "generic-semantic-execution.md"
RETIRED = {"concept", "journal_entry"}
PRODUCTION_TYPES = {"person", "project", "document", "calendar_day"}
TEST_EXTRA = {"book", "place", "vehicle"}


def _require(ok: bool, message: str, failures: list[str]) -> None:
    if not ok:
        failures.append(message)


def validate() -> list[str]:
    failures: list[str] = []
    production = json.loads((ROOT / "config/note-schema.json").read_text(encoding="utf-8"))
    test = json.loads(
        (ROOT / "tests/fixtures/odyssey-test-note-schema.json").read_text(encoding="utf-8")
    )
    ptypes = {x["id"] for x in production["types"]}
    ttypes = {x["id"] for x in test["types"]}
    _require(ptypes == PRODUCTION_TYPES, f"Unexpected product types {sorted(ptypes)}", failures)
    _require(
        ttypes == PRODUCTION_TYPES | TEST_EXTRA, f"Unexpected test types {sorted(ttypes)}", failures
    )
    _require(not (ptypes | ttypes) & RETIRED, "Retired types reintroduced", failures)
    _require(
        [x.get("managed_by") for x in production["types"] if x["id"] == "calendar_day"]
        == ["calendar"],
        "Calendar Day owner invalid",
        failures,
    )
    _require(
        production["metadata_fields"] == test["metadata_fields"],
        "Different metadata protocol in test schema",
        failures,
    )
    _require(
        production["schema_version"] == test["schema_version"], "Different schema version", failures
    )
    all_docs = ACTIVE_AGENTS + CORE_DOCS
    for rel in all_docs:
        p = ROOT / rel
        _require(p.is_file(), f"Missing active instruction: {rel}", failures)
        if not p.is_file():
            continue
        body = p.read_text(encoding="utf-8")
        _require(bool(body.strip()), f"Empty active instruction: {rel}", failures)
        for bad in (
            "Hola debe responder",
            "Hola → responder sin escribir",
            "solo una nota modificada por fact",
            "Responder siempre usando IA natural en READ",
        ):
            _require(bad not in body, f"Stale active requirement {bad!r} in {rel}", failures)
    # The rule must be discoverable from every live entry point. This is a
    # STRUCTURAL guard; only a code-path audit can prove semantic generality.
    for rel in ACTIVE_AGENTS + CORE_DOCS:
        if rel == "docs/architecture/generic-semantic-execution.md":
            continue
        p = ROOT / rel
        if p.is_file():
            _require(
                SEMANTIC_RULE in p.read_text(encoding="utf-8"),
                f"General semantic execution rule is not linked from {rel}",
                failures,
            )
    semantic = ROOT / "docs/architecture/generic-semantic-execution.md"
    if semantic.is_file():
        text = semantic.read_text(encoding="utf-8")
        for phrase in (
            "orden",
            "tipo ordinario",
            "managed_by",
            "FAIL",
            "NoteSchema",
            "IA",
            "comportamientos aprobados",
        ):
            _require(phrase in text, f"Semantic contract misses {phrase!r}", failures)
    for suffix in SKILLS:
        rel = f".codex/skills/odyssey-{suffix}/SKILL.md"
        p = ROOT / rel
        _require(p.is_file(), f"Missing restored skill: {rel}", failures)
        if not p.is_file():
            continue
        body = p.read_text(encoding="utf-8")
        _require(
            body.startswith("---\n") and f"name: odyssey-{suffix}\n" in body[:240],
            f"Malformed skill frontmatter: {rel}",
            failures,
        )
        _require(
            "AGENTS.md" in body and "odyssey-core-note-mvp-contract" in body,
            f"Skill misses current contract: {rel}",
            failures,
        )
        _require(SEMANTIC_RULE in body, f"Skill misses generic execution rule: {rel}", failures)
    for name in ROLES:
        p = ROOT / f".codex/agents/{name}.toml"
        _require(p.is_file(), f"Missing native Codex agent {name}", failures)
        _require(
            (ROOT / f"ops/agent-team/{name}.md").is_file(), f"Missing role brief {name}", failures
        )
        if p.is_file():
            role = tomllib.loads(p.read_text(encoding="utf-8"))
            _require(
                role.get("name") == name
                and bool(role.get("developer_instructions"))
                and bool(role.get("description")),
                f"Invalid agent TOML {name}",
                failures,
            )
            _require(
                SEMANTIC_RULE in role.get("developer_instructions", ""),
                f"Agent profile does not require semantic generality: {name}",
                failures,
            )
            brief = ROOT / f"ops/agent-team/{name}.md"
            if brief.is_file():
                _require(
                    SEMANTIC_RULE in brief.read_text(encoding="utf-8"),
                    f"Agent brief does not require semantic generality: {name}",
                    failures,
                )
            # Role TOMLs do not enforce sandbox; the host must launch reviewers read-only.
            _require("sandbox_mode" not in role, f"Misleading sandbox override in {name}", failures)
    _require(
        (ROOT / "ops/agent-team/review.schema.json").is_file(),
        "Missing auditor verdict schema",
        failures,
    )
    autonomous_policy = ROOT / "ops/agent-team/autonomous-mvp-policy.md"
    _require(autonomous_policy.is_file(), "Missing current autonomous MVP policy", failures)
    if autonomous_policy.is_file():
        mandate = autonomous_policy.read_text(encoding="utf-8")
        for principle in ("9 casos ACEPTADOS", "7 USD", "X03", "read-only"):
            _require(principle in mandate, f"Autonomous MVP policy misses {principle!r}", failures)
    for rel in (
        "AGENTS.md",
        ".codex/skills/odyssey-start-work/SKILL.md",
        "ops/agent-team/README.md",
    ):
        _require(
            "autonomous-mvp-policy.md" in (ROOT / rel).read_text(encoding="utf-8"),
            f"Autonomous approval absent from {rel}",
            failures,
        )
    contract = (ROOT / "docs/architecture/odyssey-core-note-mvp-contract.md").read_text(
        encoding="utf-8"
    )
    for phrase in (
        "Guille",
        "Calendar",
        "contenido",
        "tests/fixtures/odyssey-test-note-schema.json",
        "replay",
    ):
        _require(phrase in contract, f"Missing current product principle: {phrase}", failures)
    return failures


if __name__ == "__main__":
    errors = validate()
    for item in errors:
        print("FAIL:", item)
    if errors:
        print(f"Instruction contract: {len(errors)} error(s)")
        raise SystemExit(1)
    print(
        f"PASS: {len(ACTIVE_AGENTS)} AGENTS, {len(CORE_DOCS)} contract docs, {len(SKILLS)} skills, {len(ROLES)} agent profiles, 2 schemas"
    )
