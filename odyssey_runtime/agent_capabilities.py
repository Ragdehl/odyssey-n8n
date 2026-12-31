"""Capabilities a personal agent may be granted, and how a grant decides (Olimpo phase 2, 23/12/2026).

Not every agent has every tool. Each capability is either a bounded technical tool that reuses an
existing Core flow, or a semantic delegation to a native specialist (Hermes, Iris, Hefesto,
Atenea), which keeps its own contract. A person grants each capability one mode:

- ``off``: the default for every capability;
- ``consult``: read or ask, with no effect;
- ``propose``: prepare an effect that only happens after the person confirms it;
- ``autonomous``: a bounded effect without asking each time, only where the capability allows it,
  within its limits and after an explicit consent at save time.

Phase 2 only stores and simulates grants: nothing here executes a tool or calls another agent.
The contract is enforced by Core at execution time (phase 3); it is technical (known IDs, allowed
modes, limits), never a semantic check of what an AI said.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from typing import Any

MODES = ("off", "consult", "propose", "autonomous")
TOOL = "tool"
DELEGATION = "delegation"

# The executor names the existing flow that will run the capability in phase 3; ``None`` means
# the contract is defined but no bounded executor exists yet (it is said so, not improvised).
CAPABILITIES: dict[str, dict[str, Any]] = {
    "notes.read": {
        "kind": TOOL,
        "effect": "read",
        "modes": ("off", "consult"),
        "executor": "single-agent read tools (search_semantic, read_notes, explore_relations, "
        "read_atomic_facts); never execute_sql",
    },
    # #203 (31/12/2026): the agent completes or edits the editorial content of the note a
    # thread was opened from, only when the person asks for it explicitly in that message. The
    # change is applied at once (no per-block confirmation, the person's decision of 31/12) by
    # the same revision-checked edit as the notebook, with its Git history and an undo; the
    # history of facts never changes and blocks the agent does not name are kept byte for byte.
    "notes.editorial": {
        "kind": TOOL,
        "effect": "editorial_write",
        "modes": ("off", "autonomous"),
        "executor": "editorial content of the origin note (edit_note_content), with undo",
    },
    "calendar.read": {
        "kind": TOOL,
        "effect": "read",
        "modes": ("off", "consult"),
        "executor": "calendar month, day, schedule and actionable",
    },
    "reminders.read": {
        "kind": TOOL,
        "effect": "read",
        "modes": ("off", "consult"),
        "executor": "reminders list",
    },
    "reminders.create": {
        "kind": TOOL,
        "effect": "bounded_write",
        "modes": ("off", "propose", "autonomous"),
        "executor": "reminders create",
        "limits": {"max_per_day": (1, 10, 3)},
    },
    "reminders.change_own": {
        "kind": TOOL,
        "effect": "bounded_write",
        "modes": ("off", "propose", "autonomous"),
        "executor": "reminders update and cancel, only for reminders this agent created",
        "limits": {"max_per_day": (1, 10, 3)},
    },
    # Edgar's decision 24/12/2026 (option B): a task is a note, so it is written by Hermes in the
    # ordinary write flow after the person confirms; one write path, never autonomous.
    "tasks.create": {
        "kind": DELEGATION,
        "effect": "semantic_write",
        "modes": ("off", "propose"),
        "executor": "Hermes: the confirmed request goes to the ordinary write flow",
        "specialist": "odyssey",
    },
    "events.create": {
        "kind": TOOL,
        "effect": "bounded_write",
        "modes": ("off", "propose"),
        "executor": None,
    },
    "memory.own": {
        "kind": TOOL,
        "effect": "own_memory",
        "modes": ("off", "autonomous"),
        "executor": "agent memory store (operational memory of this agent only)",
    },
    # Periodic follow-up (Quirón v1, 28/12/2026; design agent-autonomy.md §4–5, D1): the person
    # lets the agent look in on its own at the times they choose, at most max_per_week. Core runs
    # those turns; inside one, anything that changes the person's data stays a proposal (D3).
    "agent.scheduled_activation": {
        "kind": TOOL,
        "effect": "scheduled_activation",
        "modes": ("off", "autonomous"),
        "executor": "periodic activation turns (executor only with ODYSSEY_AGENT_ACTIVATIONS=1)",
        "limits": {"max_per_week": (1, 14, 3)},
    },
    "delegate.hermes.memory": {
        "kind": DELEGATION,
        "effect": "semantic_write",
        "modes": ("off", "consult", "propose"),
        "executor": "Hermes: the single agent and Core write flow, with its confirmations",
        "specialist": "odyssey",
    },
    "delegate.iris.visualize": {
        "kind": DELEGATION,
        "effect": "read",
        "modes": ("off", "consult"),
        "executor": "Iris insights over the person's own notes",
        "specialist": "iris",
    },
    "delegate.hefesto.schema": {
        "kind": DELEGATION,
        "effect": "schema_proposal",
        "modes": ("off", "propose"),
        "executor": "Hefesto draft; publishing stays the person's own approval in the Forge",
        "specialist": "hefesto",
        "separate_approval": "schema_publication",
    },
    "delegate.atenea.support": {
        "kind": DELEGATION,
        "effect": "support",
        "modes": ("off", "consult", "propose"),
        "executor": "Atenea guide and its editable report draft",
        "specialist": "athena_guide",
        "separate_approval": "github_submission",
    },
}

# Capabilities with a bounded executor wired for a personal agent's own turn (phase 3, 24/12):
# the rest stay defined and simulated, and Core refuses them.
EXECUTABLE_NOW = frozenset(
    {
        "notes.read",
        "notes.editorial",
        "reminders.create",
        "reminders.change_own",
        "reminders.read",
        "memory.own",
        "tasks.create",
        "delegate.hermes.memory",
        "delegate.iris.visualize",
        "delegate.atenea.support",
        "delegate.hefesto.schema",
    }
)

# Delegations whose bounded executor is Hermes' ordinary write flow (phase 3, 24/12): after the
# person confirms, the request is sent as the person's own message to a new conversation.
HERMES_DELEGATIONS = frozenset({"tasks.create", "delegate.hermes.memory"})

# Delegations handed to a native agent as the person's own confirmed message in a new
# conversation: the value is the explicit ``@`` selection (None: Odyssey's ordinary entry, Hermes).
# The person always confirms the exact text first, whatever the grant mode, because it is sent in
# their name; publishing a schema or sending to GitHub stays a separate approval there.
HANDOFF_DELEGATIONS: dict[str, str | None] = {
    "tasks.create": None,
    "delegate.hermes.memory": None,
    "delegate.atenea.support": "athena_guide",
    "delegate.hefesto.schema": "hefesto",
}
# Modes in which a handoff may be proposed (consulting Atenea is asking for help; consulting
# Hermes would not let it write, so it is not a handoff).
HANDOFF_MODES: dict[str, frozenset[str]] = {
    "tasks.create": frozenset({"propose"}),
    "delegate.hermes.memory": frozenset({"propose"}),
    "delegate.atenea.support": frozenset({"consult", "propose"}),
    "delegate.hefesto.schema": frozenset({"propose"}),
}
# Read-only consultations Core runs at once, with no data change: Iris prepares a chart from the
# person's notes with her existing recipe, shown in the agent's thread and never saved.
CONSULT_DELEGATIONS = frozenset({"delegate.iris.visualize"})
DELEGATION_IDS = tuple(
    sorted(key for key, spec in CAPABILITIES.items() if spec["kind"] == DELEGATION)
)

# Effects that never run without asking: they are not offered in autonomous mode at all.
_NEVER_AUTONOMOUS = frozenset({"semantic_write", "schema_proposal", "support"})


class AgentPermissionError(ValueError):
    """A permission set does not fit the capability contract; nothing was stored."""


def catalogue() -> list[dict[str, Any]]:
    """The catalogue as data for Gaia and the page: IDs, kinds, effects, modes and limits."""
    rows = []
    for capability_id, spec in CAPABILITIES.items():
        row = {
            "id": capability_id,
            "kind": spec["kind"],
            "effect": spec["effect"],
            "modes": list(spec["modes"]),
            "available_now": capability_id in EXECUTABLE_NOW,
            "executor_exists": spec["executor"] is not None,
        }
        if "limits" in spec:
            row["limits"] = {
                key: {"min": low, "max": high, "default": default}
                for key, (low, high, default) in spec["limits"].items()
            }
        if "specialist" in spec:
            row["specialist"] = spec["specialist"]
        if "separate_approval" in spec:
            row["separate_approval"] = spec["separate_approval"]
        rows.append(row)
    return rows


def default_permissions() -> dict[str, dict[str, Any]]:
    """Every capability off: a new agent can do nothing until the person decides."""
    return {capability_id: {"mode": "off"} for capability_id in CAPABILITIES}


def normalize_permissions(value: Any) -> dict[str, dict[str, Any]]:
    """Check a permission set against the contract and fill omitted capabilities as off.

    Technical only: known capability IDs, a mode the capability offers, integer limits within
    range. Autonomous grants carry their limits (defaults when omitted), so the stored record
    always says how far an autonomous capability may go.
    """
    if not isinstance(value, Mapping):
        raise AgentPermissionError("permissions must be an object")
    unknown = set(value) - set(CAPABILITIES)
    if unknown:
        raise AgentPermissionError("permissions name an unknown capability")
    result = default_permissions()
    for capability_id, grant in value.items():
        spec = CAPABILITIES[capability_id]
        if not isinstance(grant, Mapping) or set(grant) - {"mode", "limits"}:
            raise AgentPermissionError("a permission grant is invalid")
        mode = grant.get("mode")
        if mode not in spec["modes"]:
            raise AgentPermissionError("a permission mode is not offered by its capability")
        if mode == "autonomous" and spec["effect"] in _NEVER_AUTONOMOUS:
            raise AgentPermissionError("this capability never runs autonomously")
        normalized: dict[str, Any] = {"mode": mode}
        limits_spec = spec.get("limits", {})
        limits = grant.get("limits", {})
        if not isinstance(limits, Mapping) or set(limits) - set(limits_spec):
            raise AgentPermissionError("permission limits are invalid")
        if mode == "autonomous" and limits_spec:
            normalized["limits"] = {}
            for key, (low, high, default) in limits_spec.items():
                amount = limits.get(key, default)
                if type(amount) is not int or not low <= amount <= high:
                    raise AgentPermissionError("a permission limit is out of range")
                normalized["limits"][key] = amount
        elif limits:
            raise AgentPermissionError("limits apply only to autonomous grants")
        result[capability_id] = normalized
    return result


def autonomous_capabilities(permissions: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """The capabilities granted in autonomous mode, which need their own explicit consent."""
    return sorted(key for key, grant in permissions.items() if grant.get("mode") == "autonomous")


def permissions_digest(permissions: Mapping[str, Any]) -> str:
    """A stable digest of exactly what the person is shown before consenting."""
    encoded = json.dumps(permissions, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def effective_mode(permissions: Mapping[str, Mapping[str, Any]], capability_id: str) -> str:
    """The mode Core honours: a stored mode the contract no longer offers is only ever lowered.

    A grant saved under an earlier contract (``tasks.create`` autonomous before 24/12) is read as
    ``propose`` when the capability offers it, else ``off``; it is never widened.
    """
    spec = CAPABILITIES.get(capability_id)
    mode = permissions.get(capability_id, {"mode": "off"}).get("mode", "off")
    if spec is None or mode in spec["modes"]:
        return mode if mode in MODES else "off"
    lowered = [item for item in spec["modes"] if MODES.index(item) < MODES.index(mode)]
    return lowered[-1] if mode in MODES and lowered else "off"


def effective_permissions(
    permissions: Mapping[str, Mapping[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Stored grants as Core honours them now (see ``effective_mode``); limits kept as stored."""
    result: dict[str, dict[str, Any]] = {}
    for capability_id, grant in permissions.items():
        mode = effective_mode(permissions, capability_id)
        if mode == grant.get("mode"):
            result[capability_id] = dict(grant)
        else:
            result[capability_id] = {"mode": mode}
    return result


def decide(
    permissions: Mapping[str, Mapping[str, Any]],
    capability_id: str,
    *,
    used_today: int = 0,
) -> dict[str, Any]:
    """What a grant allows for one action, with no effect: the simulation and phase-3 contract.

    ``decision`` is ``not_granted``, ``consult`` (read or ask), ``proposal`` (prepared, waits for
    the person), ``autonomous`` (bounded effect) or ``limit_reached`` (autonomous grant used up
    today; it becomes a proposal). ``separate_approval`` names an approval no grant replaces.
    ``executor_exists`` false means phase 3 still has to build the bounded executor.
    """
    spec = CAPABILITIES.get(capability_id)
    if spec is None:
        return {"capability_id": capability_id, "decision": "unknown_capability"}
    grant = permissions.get(capability_id, {"mode": "off"})
    mode = effective_mode(permissions, capability_id)
    decision = {
        "off": "not_granted",
        "consult": "consult",
        "propose": "proposal",
        "autonomous": "autonomous",
    }[mode]
    if decision == "autonomous":
        cap = grant.get("limits", {}).get("max_per_day")
        if isinstance(cap, int) and used_today >= cap:
            decision = "limit_reached"
    result: dict[str, Any] = {
        "capability_id": capability_id,
        "kind": spec["kind"],
        "decision": decision,
        "effects": "none",
        "executor_exists": spec["executor"] is not None,
    }
    if "specialist" in spec:
        result["specialist"] = spec["specialist"]
    if "separate_approval" in spec and decision != "not_granted":
        result["separate_approval"] = spec["separate_approval"]
    return result
